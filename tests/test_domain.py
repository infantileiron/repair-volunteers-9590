import unittest

from app.domain.contracts import DEMOS, DEMO_SLOT, OTHER_POLICY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


class VolunteersTests(unittest.TestCase):
    def test_demos(self):
        for query, expected in DEMOS:
            result = evaluate(query, RECORDS[::-1], POLICY, {})["items"]
            self.assertEqual(result[0]["id"] if result else None, expected)

    def test_policy_preview_requires_current_training(self):
        self.assertEqual(evaluate(DEMO_SLOT, RECORDS, OTHER_POLICY, {})["metadata"]["excluded"], {"training": 4})

    def test_language_failure_is_explicit(self):
        result = evaluate(dict(DEMO_SLOT, language="cantonese"), RECORDS, POLICY, {})
        self.assertEqual(result["metadata"]["excluded"]["language"], 1)

    def test_confirmed_only_blocks_overlap_and_cancel_unblocks(self):
        queued = apply("request-shift", {"volunteer_id": "vol-qin", "slot": DEMO_SLOT}, RECORDS, POLICY, {})["changes"][0]
        context = {"role": "publisher"}
        confirmed = apply("review-shift", {"id": queued["id"], "decision": "assigned", "reason": "核准"},
                          [*RECORDS, queued], POLICY, context)["changes"][0]
        self.assertEqual(evaluate(DEMO_SLOT, [*RECORDS, queued], POLICY, {})["items"][0]["id"], "vol-qin")
        self.assertEqual(evaluate(DEMO_SLOT, [*RECORDS, confirmed], POLICY, {})["items"][0]["id"], "vol-wen")
        cancelled = apply("cancel-shift", {"id": confirmed["id"], "reason": "义工请假"},
                          [*RECORDS, confirmed], POLICY, {})["changes"][0]
        self.assertEqual(evaluate(DEMO_SLOT, [*RECORDS, cancelled], POLICY, {})["items"][0]["id"], "vol-qin")

    def test_second_id_overlapping_approval_rechecked(self):
        first = apply("request-shift", {"volunteer_id": "vol-qin", "slot": DEMO_SLOT}, RECORDS, POLICY, {})["changes"][0]
        other = apply("request-shift", {"volunteer_id": "vol-qin", "slot": dict(DEMO_SLOT, end=660)}, RECORDS, POLICY, {})["changes"][0]
        confirmed = dict(first, status="assigned")
        with self.assertRaisesRegex(ValueError, "时段|状态|余暇"):
            apply("review-shift", {"id": other["id"], "decision": "assigned", "reason": "核准"},
                  [*RECORDS, confirmed, other], POLICY, {"role": "publisher"})

    def test_availability_reports_affected_assignments(self):
        queued = apply("request-shift", {"volunteer_id": "vol-qin", "slot": DEMO_SLOT}, RECORDS, POLICY, {})["changes"][0]
        result = apply("replace-availability", {"id": "vol-qin", "day": DEMO_SLOT["day"], "windows": [[780, 860], [860, 900]]},
                       [*RECORDS, dict(queued, status="assigned")], POLICY, {})
        self.assertEqual(result["response"]["affected_assignments"], [queued["id"]])
        self.assertEqual(result["changes"][0]["availability"][DEMO_SLOT["day"]], [[780, 900]])

    def test_invalid_clock_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(dict(DEMO_SLOT, start=True), RECORDS, POLICY, {})
