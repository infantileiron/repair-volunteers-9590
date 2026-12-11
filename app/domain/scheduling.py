from datetime import date


def check_day(day):
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day:
        raise ValueError("day 须为 YYYY-MM-DD")


def check_window(start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= 1440:
        raise ValueError("start、end 须为同日 0 至 1440 的分钟整数，且按时间递增")


def parse_slot(data):
    if not isinstance(data, dict) or set(data) - {"day", "start", "end", "skills", "language", "limit"}:
        raise ValueError("班次需求字段不受支持")
    day, start, end = data.get("day"), data.get("start"), data.get("end")
    check_day(day)
    check_window(start, end)
    skills = data.get("skills")
    if not isinstance(skills, dict) or not skills or len(skills) > 12 or not all(
        isinstance(skill, str) and 1 <= len(skill) <= 32 and type(level) is int and 1 <= level <= 4
        for skill, level in skills.items()
    ):
        raise ValueError("skills 须为技能到 1 至 4 级的非空映射")
    language = data.get("language")
    if not isinstance(language, str) or not 1 <= len(language.strip()) <= 30:
        raise ValueError("请指定当班沟通语言")
    limit = data.get("limit", 10)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit 须为 1 至 50 的整数")
    query = {"day": day, "start": start, "end": end, "skills": dict(skills), "language": language}
    return query, limit


def overlaps(one, two):
    return one["day"] == two["day"] and max(one["start"], two["start"]) < min(one["end"], two["end"])


def covers(windows, slot):
    return any(start <= slot["start"] and slot["end"] <= end for start, end in windows)


def normalize_windows(windows):
    if not isinstance(windows, list) or len(windows) > 12:
        raise ValueError("windows 须为至多 12 段余暇时段")
    intervals = []
    for window in windows:
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError("每段须为两个分钟整数")
        check_window(*window)
        intervals.append(window.copy())
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged
