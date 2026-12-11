import hashlib
import json

from .engine import active, rank
from .scheduling import check_day, covers, normalize_windows, parse_slot


def _note(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 160:
        raise ValueError("理由须为 1 至 160 字")
    return value.strip()


def _request(payload, records, policy):
    if set(payload) != {"volunteer_id", "slot"} or not isinstance(payload["volunteer_id"], str):
        raise ValueError("须指定义工和班次需求")
    slot, _ = parse_slot(payload["slot"])
    volunteer = payload["volunteer_id"]
    if not any(r["id"] == volunteer for r in rank(records, policy, slot)[0]):
        raise ValueError("该义工当前不满足班次条件")
    key = json.dumps([volunteer, slot], ensure_ascii=False, sort_keys=True).encode()
    rid = "assign-" + hashlib.sha256(key).hexdigest()[:24]
    previous = next((r for r in active(records, "assignment") if r["id"] == rid), None)
    if previous and previous["status"] in {"queued", "assigned"}:
        raise ValueError("同一义工同一班次已有待审或已派记录")
    row = {"id": rid, "kind": "assignment", "volunteer_id": volunteer, "slot": slot,
           "status": "queued", "attempt": (previous["attempt"] + 1 if previous else 1)}
    return {"changes": [row], "response": row}


def _decision(command, payload, records, policy, context):
    review = command == "review-shift"
    expected = {"id", "reason", "decision"} if review else {"id", "reason"}
    if set(payload) != expected:
        raise ValueError("派班动作缺少必要字段")
    reason = _note(payload["reason"])
    if review and context.get("role") != "publisher":
        raise ValueError("只有发布员可以复核派班")
    row = next((r for r in active(records, "assignment") if r["id"] == payload["id"]), None)
    if row is None or row["status"] not in ({"queued"} if review else {"queued", "assigned"}):
        raise ValueError("当前状态不允许该动作")
    outcome = payload.get("decision", "cancelled")
    if review and outcome not in ("assigned", "returned"):
        raise ValueError("复核决定须为 assigned 或 returned")
    if outcome == "assigned" and not any(
        r["id"] == row["volunteer_id"] for r in rank(records, policy, row["slot"])[0]
    ):
        raise ValueError("余暇或重叠状态已变更，请重新推荐")
    changed = dict(row, status=outcome, reason=reason)
    return {"changes": [changed], "response": changed}


def _availability(payload, records):
    if set(payload) != {"id", "day", "windows"}:
        raise ValueError("须提供义工编号、日期及余暇时段")
    day = payload["day"]
    check_day(day)
    windows = normalize_windows(payload["windows"])
    row = next((r for r in active(records, "volunteer") if r["id"] == payload["id"]), None)
    if row is None:
        raise ValueError("义工编号不存在")
    changed = dict(row, availability={**row["availability"], day: windows})
    affected = sorted(r["id"] for r in active(records, "assignment")
                      if r["status"] == "assigned" and r["volunteer_id"] == row["id"]
                      and r["slot"]["day"] == day and not covers(windows, r["slot"]))
    return {"changes": [changed], "response": {"id": row["id"], "affected_assignments": affected}}


def apply(command, payload, records, policy, context):
    if command == "request-shift":
        return _request(payload, records, policy)
    if command in ("review-shift", "cancel-shift"):
        return _decision(command, payload, records, policy, context)
    if command == "replace-availability":
        return _availability(payload, records)
    raise ValueError("未知义工队列动作")
