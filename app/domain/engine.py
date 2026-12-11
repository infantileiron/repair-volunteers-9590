from collections import Counter

from .scheduling import covers, overlaps, parse_slot


def active(records, kind):
    return [r for r in records if r.get("kind") == kind and not r.get("withdrawn")]


def rank(records, policy, slot):
    confirmed = [r for r in active(records, "assignment") if r["status"] == "assigned"]
    excluded, items = Counter(), []
    for row in active(records, "volunteer"):
        assignments = [r for r in confirmed if r["volunteer_id"] == row["id"]]
        if policy["training"] not in row["training"]:
            reason = "training"
        elif any(row["skills"].get(skill, 0) < level for skill, level in slot["skills"].items()):
            reason = "skill"
        elif slot["language"] not in row["languages"]:
            reason = "language"
        elif not covers(row["availability"].get(slot["day"], []), slot):
            reason = "availability"
        elif any(overlaps(r["slot"], slot) for r in assignments):
            reason = "assigned_overlap"
        else:
            skills = sum(row["skills"][skill] for skill in slot["skills"])
            language = min(3, len(row["languages"]))
            workload = row["shifts"] + len(assignments)
            score = skills * policy["skill_weight"] + language * policy["language_bonus"] - workload * policy["workload_penalty"]
            items.append({"id": row["id"], "call_sign": row["call_sign"], "score": score,
                          "evidence": {"skills": skills, "languages": language, "workload": workload}})
            continue
        excluded[reason] += 1
    items.sort(key=lambda row: (-row["score"], row["evidence"]["workload"], row["id"]))
    return items, dict(sorted(excluded.items()))


def evaluate(query, records, policy, context):
    slot, limit = parse_slot(query)
    items, excluded = rank(records, policy, slot)
    return {"items": items[:limit], "metadata": {"slot": slot, "excluded": excluded, "qualified": len(items)}}
