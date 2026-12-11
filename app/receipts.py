"""Shift-acceptance receipts for comparing recommendation versions.

Two stations open shifts against whichever recommendation version is live.  Each
opened shift belongs to the version that was live *when it was opened*, forever.
An acceptance receipt records that one volunteer accepted one shift; a shift is
"filled" when it has at least one acceptance, no matter how many volunteers
accept it.

The weekend comparison is deliberately station-stratified.  Combining the two
stations into one rate is confounded by the shift mix: if the high-fill station
opens more shifts over time, the combined rate rises even when neither station
improves.  The receipt therefore standardises to the weekend shift plan.
"""

import re

from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import integer, text

SHIFT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$")
RECEIPT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$")
EPSILON = 1e-9


def _shift_id(value):
    value = text(value, "shift_id", 80)
    if not SHIFT.fullmatch(value):
        raise BusinessError("shift_id has unsupported characters")
    return value


def _receipt_id(value):
    value = text(value, "receipt_id", 96)
    if not RECEIPT.fullmatch(value):
        raise BusinessError("receipt_id has unsupported characters")
    return value


def open_shift(db, payload):
    payload = dict(payload)
    if set(payload) != {"shift_id", "station", "version"}:
        raise BusinessError("A shift needs exactly shift_id, station and version")
    key = _shift_id(payload["shift_id"])
    station = text(payload["station"], "station", 60)
    version = integer(payload["version"], "version", 1)
    row = db.execute("SELECT station,version FROM shift_opens WHERE shift_id=?", (key,)).fetchone()
    if row is not None:
        if (row["station"], row["version"]) != (station, version):
            raise Conflict("Shift was already opened under a different station or version",
                           details={"shift_id": key, "station": row["station"], "version": row["version"]})
        return {"shift_id": key, "station": station, "version": version, "created": False}
    db.execute("INSERT INTO shift_opens(shift_id,station,version) VALUES (?,?,?)", (key, station, version))
    return {"shift_id": key, "station": station, "version": version, "created": True}


def accept_shift(db, payload):
    payload = dict(payload)
    if set(payload) != {"receipt_id", "shift_id", "volunteer_id"}:
        raise BusinessError("An acceptance needs exactly receipt_id, shift_id and volunteer_id")
    key = _receipt_id(payload["receipt_id"])
    shift = _shift_id(payload["shift_id"])
    volunteer = text(payload["volunteer_id"], "volunteer_id", 80)
    opened = db.execute("SELECT version,station FROM shift_opens WHERE shift_id=?", (shift,)).fetchone()
    if opened is None:
        raise Missing("Shift was never opened")
    saved = db.execute("SELECT shift_id,volunteer_id FROM shift_acceptances WHERE receipt_id=?",
                       (key,)).fetchone()
    if saved is not None:
        if (saved["shift_id"], saved["volunteer_id"]) != (shift, volunteer):
            raise Conflict("Acceptance receipt belongs to different content",
                           details={"receipt_id": key})
        return {"receipt_id": key, "shift_id": shift, "volunteer_id": volunteer,
                "version": opened["version"], "recorded": False}
    # The same volunteer accepting the same shift under a fresh receipt is still one
    # acceptance: a filled shift is all that matters, so record the replay as a duplicate.
    existing = db.execute("SELECT receipt_id FROM shift_acceptances WHERE shift_id=? AND volunteer_id=?",
                          (shift, volunteer)).fetchone()
    if existing is not None:
        return {"receipt_id": key, "shift_id": shift, "volunteer_id": volunteer,
                "version": opened["version"], "recorded": False}
    db.execute("INSERT OR IGNORE INTO shift_acceptances(receipt_id,shift_id,volunteer_id) VALUES (?,?,?)",
               (key, shift, volunteer))
    stored = db.execute("SELECT receipt_id FROM shift_acceptances WHERE shift_id=? AND volunteer_id=?",
                        (shift, volunteer)).fetchone()
    return {"receipt_id": key, "shift_id": shift, "volunteer_id": volunteer,
            "version": opened["version"], "recorded": stored["receipt_id"] == key}


def _version_stats(db, versions):
    """One statement, one snapshot: per (version, station) opened and filled shifts."""
    wanted = sorted({int(version) for version in versions})
    if not wanted:
        return {}
    marks = ",".join("?" for _ in wanted)
    rows = db.execute(
        "SELECT o.version AS version, o.station AS station, "
        "COUNT(DISTINCT o.shift_id) AS opened, "
        "COUNT(DISTINCT a.shift_id) AS filled "
        "FROM shift_opens AS o "
        "LEFT JOIN shift_acceptances AS a ON a.shift_id=o.shift_id "
        f"WHERE o.version IN ({marks}) "
        "GROUP BY o.version, o.station ORDER BY o.version, o.station",
        wanted,
    ).fetchall()
    stats = {version: {} for version in wanted}
    for row in rows:
        stats[row["version"]][row["station"]] = {
            "opened": row["opened"], "filled": row["filled"],
        }
    return stats


def _rate(cell):
    if not cell or not cell["opened"]:
        return None
    return round(cell["filled"] / cell["opened"], 6)


def _stations(stats):
    return sorted({station for version in stats.values() for station in version})


def _even_plan(stations, total=100):
    """Default weekend assumption: ``total`` shifts split as evenly as possible.

    With two stations this is the 50/50 plan, which is also the task's weekend.  This
    only fills in weights for the standardised per-100 metric; callers that know the real
    weekend split pass ``weekend`` explicitly.
    """
    plan = {}
    remaining = total
    for index, station in enumerate(stations):
        share = remaining // (len(stations) - index)
        plan[station] = share
        remaining -= share
    return plan


def _plan(stations, weekend):
    if weekend is None:
        return _even_plan(stations)
    if not isinstance(weekend, dict) or not weekend:
        raise BusinessError("weekend plan must map station names to shift counts")
    plan = {}
    for station, count in weekend.items():
        station = text(station, "station", 60)
        plan[station] = integer(count, f"weekend shifts for {station}", 0, 100_000)
    if sum(plan.values()) <= 0:
        raise BusinessError("weekend plan must open at least one shift")
    return plan


def _check_known(plan, stats, version):
    for station in plan:
        if station not in stats.get(version, {}):
            raise BusinessError(f"Version {version} has no opened shifts for station {station}",
                                details={"version": version, "station": station})


def _weighted_change(plan, current_rates, previous_rates):
    total = sum(plan.values())
    if total <= 0:
        raise BusinessError("weekend plan must open at least one shift")
    change = sum(plan[station] / total * (current_rates[station] - previous_rates[station])
                 for station in plan)
    return round(change * 100, 6)  # filled shifts per 100 weekend shifts


def _recommendation(plan, current, previous, stats):
    current_rates = {station: _rate(stats[current].get(station)) for station in plan}
    previous_rates = {station: _rate(stats[previous].get(station)) for station in plan}
    candidate_expected = round(sum(plan[s] * current_rates[s] for s in plan), 6)
    previous_expected = round(sum(plan[s] * previous_rates[s] for s in plan), 6)

    # ``changes`` always shows what the candidate would do per station, whichever version
    # wins, so the planner can see the cost even when the recommendation is to stay put.
    changes = {station: round(plan[station] * (current_rates[station] - previous_rates[station]), 6)
               for station in plan}
    loses = sorted((value, station) for station, value in changes.items() if value < -EPSILON)
    wins = sorted((-value, station) for station, value in changes.items() if value > EPSILON)
    cost_bearer = loses[0][1] if loses else None
    cost = loses[0][0] if loses else 0.0
    gain_bearer = wins[0][1] if wins else None

    if candidate_expected > previous_expected + EPSILON:
        selected = current
        gain = candidate_expected - previous_expected
        reason = (f"按周末 {sum(plan.values())} 班，第 {current} 版比第 {previous} 版预计多接 "
                  f"{gain:.2f} 班（"
                  + "、".join(f"{station} {changes[station]:+.2f}" for station in sorted(changes))
                  + f"），建议采用第 {current} 版")
        if cost_bearer is not None:
            reason += (f"；{gain_bearer}因此多接 {-wins[0][0]:.2f} 班，"
                       f"代价由{cost_bearer}承担，预计少接 {-cost:.2f} 班")
        reason += "。"
    else:
        selected = previous
        reason = (f"按周末 {sum(plan.values())} 班，第 {current} 版相对第 {previous} 版没有净增益"
                  f"（{candidate_expected:.2f} 对 {previous_expected:.2f} 班），建议维持第 {previous} 版")
        if cost_bearer is not None and gain_bearer is not None:
            reason += (f"；若改用第 {current} 版，{gain_bearer}可多接 {-wins[0][0]:.2f} 班，"
                       f"但{cost_bearer}会少接 {-cost:.2f} 班，在周末班量下两相抵消")
        elif cost_bearer is not None:
            reason += f"；若改用第 {current} 版，{cost_bearer}会少接 {-cost:.2f} 班，无人受益"
        reason += "。"

    return {
        "version": selected,
        "selected_version": selected,
        "candidate_version": current,
        "previous_version": previous,
        "candidate_expected_filled": candidate_expected,
        "previous_expected_filled": previous_expected,
        "station_changes": changes,
        "gain_bearer": gain_bearer if candidate_expected > previous_expected + EPSILON else None,
        "cost_bearer": cost_bearer if candidate_expected > previous_expected + EPSILON else None,
        "cost_shifts": cost if candidate_expected > previous_expected + EPSILON else 0.0,
        "reason": reason,
    }


def receipt(db, version, previous=None, weekend=None):
    version = integer(version, "version", 1)
    previous = version - 1 if previous is None else integer(previous, "previous", 1)
    if previous == version:
        raise BusinessError("previous version must differ from version")
    stats = _version_stats(db, {version, previous})
    for label, candidate in (("Version", version), ("Previous version", previous)):
        if not stats.get(candidate):
            raise Missing(f"{label} has no opened shifts")
    plan = _plan(_stations(stats), weekend)
    _check_known(plan, stats, version)
    _check_known(plan, stats, previous)

    current_rates = {station: _rate(stats[version].get(station)) for station in plan}
    previous_rates = {station: _rate(stats[previous].get(station)) for station in plan}
    total_plan = sum(plan.values())

    per_station = {}
    for station in plan:
        per_station[station] = {
            "opened": stats[version][station]["opened"],
            "filled": stats[version][station]["filled"],
            "rate": current_rates[station],
            "previous": {"opened": stats[previous][station]["opened"],
                         "filled": stats[previous][station]["filled"],
                         "rate": previous_rates[station]},
            "weekend_shifts": plan[station],
            "expected_filled": round(plan[station] * current_rates[station], 6),
            "previous_expected_filled": round(plan[station] * previous_rates[station], 6),
            "change": round(plan[station] * (current_rates[station] - previous_rates[station]), 6),
        }

    per_hundred_change = _weighted_change(plan, current_rates, previous_rates)
    weekend_change = round(sum(per_station[s]["change"] for s in plan), 6)
    weekend_expected = round(sum(plan[s] * current_rates[s] for s in plan), 6)
    previous_weekend_expected = round(sum(plan[s] * previous_rates[s] for s in plan), 6)

    current_filled = sum(stats[version][station]["filled"] for station in stats[version])
    current_opened = sum(stats[version][station]["opened"] for station in stats[version])
    previous_filled = sum(stats[previous][station]["filled"] for station in stats[previous])
    previous_opened = sum(stats[previous][station]["opened"] for station in stats[previous])

    current_aggregate = round(current_filled / current_opened, 6) if current_opened else None
    previous_aggregate = round(previous_filled / previous_opened, 6) if previous_opened else None
    aggregate_pp = (round((current_aggregate - previous_aggregate) * 100, 6)
                    if current_aggregate is not None and previous_aggregate is not None else None)
    adjusted_pp = per_hundred_change  # same scale: percentage points == filled shifts per 100
    mix_effect = round(aggregate_pp - adjusted_pp, 6) if aggregate_pp is not None else None

    recommendation = _recommendation(plan, version, previous, stats)
    summary = (f"周末两站共 {total_plan} 班（"
               + "、".join(f"{station} {plan[station]}" for station in sorted(plan))
               + f"）：百班接单变化 {per_hundred_change:+.2f} 班；"
               f"第 {version} 版实接 {current_filled} 班；"
               + recommendation["reason"])
    if mix_effect is not None and abs(mix_effect) > EPSILON:
        summary += (f"（合并口径显示 {aggregate_pp:+.2f} 个百分点，但其中 {mix_effect:+.2f} 个百分点"
                    "来自两站开班量占比变化，不是任一站接单能力的变化。）")

    return {
        "version": version,
        "previous_version": previous,
        "mix_adjusted": True,
        "definitions": {
            "per_hundred_shift_change": "百班接单变化（按周末班量分站标准化，单位：班/百班）",
            "actual_filled_shifts": "本版实接班数（按开班时版本归属，去重到班）",
            "recommendation": "周末用版建议",
        },
        "weekend_plan": plan,
        "weekend_plan_assumed": weekend is None,
        "per_hundred_shift_change": per_hundred_change,
        "weekend_shift_change": weekend_change,
        "weekend_expected_filled": weekend_expected,
        "previous_weekend_expected_filled": previous_weekend_expected,
        "aggregate_rate_change_pp": aggregate_pp,
        "mix_effect_pp": mix_effect,
        "stations": per_station,
        "actual_filled_shifts": current_filled,
        "actual_opened_shifts": current_opened,
        "actual_filled_by_station": {station: stats[version][station]["filled"]
                                     for station in sorted(stats[version])},
        "previous_actual_filled_shifts": previous_filled,
        "recommendation": recommendation,
        "summary": summary,
    }
