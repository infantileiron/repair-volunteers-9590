PROFILE = {
    "title": "补轮公益社·自行车补胎义工荐班",
    "summary": "公益自行车补胎班按课堂培训、技能、沟通语言和当前可用时段推荐义工，派班复核与取消记录可追溯。",
    "direction": "多约束推荐、分数说明与审核队列",
    "object": "义工档案、余暇时段、审核单、已派和取消班次",
    "outcome": "推荐合乎登记条件的义工，取消后即时释放重叠时段并可再次派班",
    "workflow": [
        "08:10 更新周末补胎班的需要与方言协助",
        "08:25 读取培训和可用时段推荐前三位",
        "08:30 编辑给第一候选人建立待审派班",
        "08:45 发布员复核，锁定该义工重叠时段",
        "09:00 接到取消后撤销派班，回看重新计算的候选名单",
    ],
}
RECORDS = [
    {"id": "vol-qin", "kind": "volunteer", "call_sign": "秦志愿", "training": ["clinic-tooling"],
     "skills": {"puncture": 3, "intake": 2}, "languages": ["mandarin", "cantonese"],
     "availability": {"2026-12-12": [[540, 720], [780, 900]]}, "shifts": 1},
    {"id": "vol-wen", "kind": "volunteer", "call_sign": "温志愿", "training": ["clinic-tooling"],
     "skills": {"puncture": 3, "intake": 1}, "languages": ["mandarin"],
     "availability": {"2026-12-12": [[540, 760]]}, "shifts": 3},
    {"id": "vol-wu", "kind": "volunteer", "call_sign": "吴志愿", "training": [],
     "skills": {"puncture": 3}, "languages": ["mandarin", "cantonese"],
     "availability": {"2026-12-12": [[540, 760]]}, "shifts": 0},
    {"id": "vol-lin", "kind": "volunteer", "call_sign": "林志愿", "training": ["clinic-tooling"],
     "skills": {"puncture": 1, "intake": 2}, "languages": ["mandarin", "cantonese"],
     "availability": {"2026-12-12": [[540, 650], [660, 720]]}, "shifts": 1},
]
POLICY = {"training": "clinic-tooling", "skill_weight": 6, "language_bonus": 3, "workload_penalty": 1}
OTHER_POLICY = {**POLICY, "training": "intake-refresh"}
DEMO_SLOT = {"day": "2026-12-12", "start": 555, "end": 630, "skills": {"puncture": 2}, "language": "mandarin"}
DEMOS = [
    (DEMO_SLOT, "vol-qin"),
    ({**DEMO_SLOT, "language": "cantonese"}, "vol-qin"),
    ({**DEMO_SLOT, "start": 615, "end": 735}, "vol-wen"),
    ({**DEMO_SLOT, "skills": {"intake": 4}}, None),
]
COMMANDS = {
    "request-shift": "从当前推荐条件发起待审派班",
    "review-shift": "发布员复核并锁定时段，或退回待审派班",
    "cancel-shift": "记录取消理由，解除已派时段占用",
    "replace-availability": "更新义工某日余暇并报告受影响已派班次",
}
