import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import receipts
from app.errors import BusinessError, Conflict, Forbidden, Missing
from app.service import CatalogService
from tests.support import CatalogCase, PUBLISHER, VIEWER

# Five versions trialled 1000 shifts each.  East opens 500,600,700,800,900 and always
# fills 80/100; West opens 500,400,300,200,100 and always fills 20/100.  Neither
# station ever changes, yet the combined rate rises six points every version because
# East's share grows 50% -> 90%.
VERSIONS = {1: (500, 500), 2: (600, 400), 3: (700, 300), 4: (800, 200), 5: (900, 100)}
EAST_RATE = 0.80
WEST_RATE = 0.20


def build_trial(db, versions, rates):
    """Load a whole weekend trial in one transaction so tests stay fast."""
    for version, (east, west) in versions.items():
        for station, opened in (("east", east), ("west", west)):
            rate = rates[station]
            for index in range(opened):
                shift = f"{station}-v{version}-{index}"
                receipts.open_shift(db, {"shift_id": shift, "station": station, "version": version})
                if index < round(opened * rate):
                    receipts.accept_shift(db, {
                        "receipt_id": f"r-{shift}", "shift_id": shift,
                        "volunteer_id": f"vol-{station}-{index % 9}",
                    })


class ReceiptTests(CatalogCase):
    def setUp(self):
        super().setUp()
        self.seed()
        with self.catalog.store.transaction(write=True) as db:
            build_trial(db, VERSIONS, {"east": EAST_RATE, "west": WEST_RATE})

    def weekend(self, version=5, previous=4):
        return self.catalog.shift_receipt(PUBLISHER, version, previous, {"east": 50, "west": 50})

    def test_version_fill_rates_are_flat_but_aggregate_climbs(self):
        for version in VERSIONS:
            other = 2 if version == 1 else 1
            receipt = self.catalog.shift_receipt(PUBLISHER, version, other, {"east": 50, "west": 50})
            self.assertEqual(receipt["stations"]["east"]["rate"], 0.8)
            self.assertEqual(receipt["stations"]["west"]["rate"], 0.2)
        # All four consecutive pairs report +6 combined points, yet no station moved.
        for previous, current in zip(range(1, 5), range(2, 6)):
            with self.subTest(pair=(previous, current)):
                receipt = self.catalog.shift_receipt(PUBLISHER, current, previous, {"east": 50, "west": 50})
                self.assertEqual(receipt["aggregate_rate_change_pp"], 6.0)
                self.assertEqual(receipt["per_hundred_shift_change"], 0.0)
                self.assertEqual(receipt["mix_effect_pp"], 6.0)

    def test_receipt_reports_weekend_change_and_actual_filled(self):
        receipt = self.weekend()
        self.assertEqual(receipt["per_hundred_shift_change"], 0.0)
        self.assertEqual(receipt["weekend_shift_change"], 0.0)
        self.assertEqual(receipt["weekend_expected_filled"], 50.0)
        self.assertEqual(receipt["actual_filled_shifts"], 740)
        self.assertEqual(receipt["actual_filled_by_station"], {"east": 720, "west": 20})

    def test_no_net_gain_keeps_previous_version(self):
        receipt = self.weekend()
        self.assertEqual(receipt["recommendation"]["selected_version"], 4)
        self.assertIn("维持第 4 版", receipt["recommendation"]["reason"])

    def test_trade_off_reports_cost_bearer(self):
        # East 80%->90%, West 20%->14% at a 50/50 weekend plan: net +2 per 100, and the
        # West station is the one that pays for it.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        service = CatalogService(Path(folder.name) / "tradeoff.sqlite3")
        service.seed()
        with service.store.transaction(write=True) as db:
            for version, rates in ((1, {"east": 0.80, "west": 0.20}),
                                   (3, {"east": 0.90, "west": 0.14})):
                for station in ("east", "west"):
                    for index in range(500):
                        shift = f"{station}-{version}-{index}"
                        receipts.open_shift(db, {"shift_id": shift, "station": station, "version": version})
                        if index < round(500 * rates[station]):
                            receipts.accept_shift(db, {"receipt_id": f"x-{shift}", "shift_id": shift,
                                                       "volunteer_id": f"v-{index}"})
        receipt = service.shift_receipt(PUBLISHER, 3, 1, {"east": 50, "west": 50})
        self.assertAlmostEqual(receipt["per_hundred_shift_change"], 2.0, places=6)
        self.assertAlmostEqual(receipt["weekend_shift_change"], 2.0, places=6)
        self.assertEqual(receipt["recommendation"]["selected_version"], 3)
        self.assertEqual(receipt["recommendation"]["cost_bearer"], "west")
        self.assertAlmostEqual(receipt["recommendation"]["cost_shifts"], -3.0, places=6)
        self.assertIn("代价由west承担", receipt["recommendation"]["reason"])

    def test_weekend_plan_drives_the_per_hundred_change(self):
        # Same flat trial, but weighting one station only still yields no change because
        # neither station moved between versions.
        for plan in ({"east": 0, "west": 100}, {"east": 100, "west": 0}):
            receipt = self.catalog.shift_receipt(PUBLISHER, 5, 4, plan)
            self.assertEqual(receipt["per_hundred_shift_change"], 0.0)
        west_only = self.catalog.shift_receipt(PUBLISHER, 5, 4, {"east": 0, "west": 100})
        self.assertEqual(west_only["weekend_expected_filled"], 20.0)
        balanced = self.weekend()
        self.assertEqual(balanced["weekend_expected_filled"], 50.0)
    def test_weekend_plan_changes_the_magnitude_of_a_real_move(self):
        # Version 3 (in its own database) moves East 80->90 and West 20->14.  Weighting
        # shifts toward East raises the per-100 gain; shifting toward West lowers it.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        service = CatalogService(Path(folder.name) / "plan.sqlite3")
        service.seed()
        with service.store.transaction(write=True) as db:
            for version, rates in ((1, {"east": 0.80, "west": 0.20}),
                                   (2, {"east": 0.90, "west": 0.14})):
                for station in ("east", "west"):
                    for index in range(500):
                        shift = f"{station}-{version}-{index}"
                        receipts.open_shift(db, {"shift_id": shift, "station": station, "version": version})
                        if index < round(500 * rates[station]):
                            receipts.accept_shift(db, {"receipt_id": f"x-{shift}", "shift_id": shift,
                                                       "volunteer_id": f"v-{index}"})
        east_heavy = service.shift_receipt(PUBLISHER, 2, 1, {"east": 90, "west": 10})
        west_heavy = service.shift_receipt(PUBLISHER, 2, 1, {"east": 10, "west": 90})
        self.assertAlmostEqual(east_heavy["per_hundred_shift_change"], 8.4, places=6)
        self.assertAlmostEqual(west_heavy["per_hundred_shift_change"], -4.4, places=6)
        self.assertEqual(east_heavy["weekend_expected_filled"], 90 * 0.9 + 10 * 0.14)
        self.assertEqual(west_heavy["weekend_expected_filled"], 10 * 0.9 + 90 * 0.14)

    def test_acceptance_replay_and_multi_volunteer_do_not_inflate(self):
        before = self.weekend()
        opened = self.catalog.open_shift(PUBLISHER, {"shift_id": "east-v5-extra", "station": "east",
                                                     "version": 5})
        self.assertTrue(opened["created"])
        duplicate = self.catalog.open_shift(PUBLISHER, {"shift_id": "east-v5-extra", "station": "east",
                                                        "version": 5})
        self.assertFalse(duplicate["created"])
        one = self.catalog.accept_shift(PUBLISHER, {"receipt_id": "replay-1", "shift_id": "east-v5-extra",
                                                    "volunteer_id": "vol-one"})
        replay = self.catalog.accept_shift(PUBLISHER, {"receipt_id": "replay-1", "shift_id": "east-v5-extra",
                                                       "volunteer_id": "vol-one"})
        second = self.catalog.accept_shift(PUBLISHER, {"receipt_id": "replay-2", "shift_id": "east-v5-extra",
                                                       "volunteer_id": "vol-two"})
        new_receipt_same_volunteer = self.catalog.accept_shift(PUBLISHER, {
            "receipt_id": "replay-3", "shift_id": "east-v5-extra", "volunteer_id": "vol-one"})
        self.assertTrue(one["recorded"])
        self.assertFalse(replay["recorded"])
        self.assertTrue(second["recorded"])
        self.assertFalse(new_receipt_same_volunteer["recorded"])
        after = self.weekend()
        self.assertEqual(after["actual_filled_shifts"], before["actual_filled_shifts"] + 1)
        self.assertEqual(after["stations"]["east"]["filled"], before["stations"]["east"]["filled"] + 1)

    def test_late_acceptance_keeps_open_time_version(self):
        reached = {}
        for attempt in range(2):
            try:
                self.catalog.open_shift(PUBLISHER, {"shift_id": "east-v4-late", "station": "east",
                                                     "version": 4})
            except Conflict:
                pass
            result = self.catalog.accept_shift(PUBLISHER, {"receipt_id": f"late-{attempt}",
                                                           "shift_id": "east-v4-late",
                                                           "volunteer_id": f"vol-late-{attempt}"})
            reached[attempt] = result
        self.assertEqual(reached[0]["version"], 4)
        receipt = self.weekend()
        self.assertEqual(receipt["stations"]["east"]["previous"]["filled"], 641)

    def test_conflicting_replay_and_unknown_shift(self):
        with self.assertRaises(Conflict):
            self.catalog.open_shift(PUBLISHER, {"shift_id": "east-v5-0", "station": "west", "version": 5})
        with self.assertRaises(Conflict):
            self.catalog.accept_shift(PUBLISHER, {"receipt_id": "r-east-v5-0", "shift_id": "east-v5-0",
                                                  "volunteer_id": "someone-else"})
        with self.assertRaises(Missing):
            self.catalog.accept_shift(PUBLISHER, {"receipt_id": "ghost", "shift_id": "never-opened",
                                                  "volunteer_id": "vol"})
        with self.assertRaises(BusinessError):
            self.catalog.shift_receipt(PUBLISHER, 5, 4, {"east": 50, "atlantis": 1})

    def test_viewer_is_gated_from_receipt_and_writes(self):
        for action, payload in (
            ("open_shift", {"shift_id": "viewer-open", "station": "east", "version": 5}),
            ("accept_shift", {"receipt_id": "viewer-accept", "shift_id": "east-v5-0",
                              "volunteer_id": "vol"}),
        ):
            with self.subTest(action=action), self.assertRaises(Forbidden):
                getattr(self.catalog, action)(VIEWER, payload)
        with self.assertRaises(Forbidden):
            self.catalog.shift_receipt(VIEWER, 5, 4, {"east": 50, "west": 50})

    def test_four_concurrent_readers_agree_and_finish_under_60ms(self):
        def read(_):
            started = time.perf_counter()
            receipt = self.weekend()
            return time.perf_counter() - started, receipt

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(read, range(4)))
        timings = [elapsed for elapsed, _ in results]
        self.assertLess(max(timings), 0.060)
        snapshots = {(receipt["actual_filled_shifts"], receipt["per_hundred_shift_change"],
                      receipt["weekend_expected_filled"]) for _, receipt in results}
        self.assertEqual(len(snapshots), 1)

    def test_snapshot_writes_between_reads_stay_reconciled(self):
        def write(_):
            for index in range(20):
                shift = f"live-{index}"
                self.catalog.open_shift(PUBLISHER, {"shift_id": shift, "station": "east", "version": 5})
                self.catalog.accept_shift(PUBLISHER, {"receipt_id": f"live-r-{index}", "shift_id": shift,
                                                      "volunteer_id": f"vol-{index}"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(write, 0)
            baseline = self.weekend()
            writer.result()
        final = self.weekend()
        for receipt in (baseline, final):
            self.assertEqual(receipt["stations"]["east"]["filled"] + receipt["stations"]["west"]["filled"],
                             receipt["actual_filled_shifts"])
