"""学习阶段与晋级考核（N5 → N1 五个阶段）。"""
from __future__ import annotations

from datetime import datetime, timezone

STAGES = [
    {"level": "N5", "title": "第一阶段 · N5 入门", "desc": "假名熟练 + 基础词汇，能听说简单日常句", "words": 150},
    {"level": "N4", "title": "第二阶段 · N4 进阶", "desc": "日常会话基础，能读懂简单短文", "words": 150},
    {"level": "N3", "title": "第三阶段 · N3 提升", "desc": "读懂一般文章，能表达自己的想法", "words": 200},
    {"level": "N2", "title": "第四阶段 · N2 精进", "desc": "接近母语者的日常表达", "words": 250},
    {"level": "N1", "title": "第五阶段 · N1 大师", "desc": "高级语法、惯用语与正式表达", "words": 300},
]

# 晋级考核综合题型：文字・語彙 / 文法 / 読解
EXAM_PLAN = [("vocabulary", 10), ("grammar", 8), ("reading", 4)]
SECTION_LABELS = {"vocabulary": "文字・語彙", "grammar": "文法", "reading": "読解"}
EXAM_COUNT = sum(w for _, w in EXAM_PLAN)  # 22
PASS_RATIO = 0.8


def _learned(con, level: str) -> int:
    return con.execute(
        "SELECT COUNT(*) FROM card c JOIN vocab v ON v.id = c.item_id "
        "WHERE c.item_type='vocab' AND v.level=? AND c.last_review IS NOT NULL",
        (level,),
    ).fetchone()[0]


def _passed_map(con) -> dict[str, dict]:
    return {
        r["level"]: {"passed": bool(r["passed"]), "score": r["score"], "passed_at": r["passed_at"]}
        for r in con.execute("SELECT level, passed, score, passed_at FROM stage")
    }


def list_stages(con) -> list[dict]:
    passed_map = _passed_map(con)
    out = []
    prev_passed = True
    for i, st in enumerate(STAGES):
        rec = passed_map.get(st["level"], {"passed": False, "score": None, "passed_at": None})
        learned = _learned(con, st["level"])
        unlocked = i == 0 or prev_passed
        out.append({
            **st,
            "index": i + 1,
            "words_learned": learned,
            "passed": rec["passed"],
            "score": rec["score"],
            "passed_at": rec["passed_at"],
            "unlocked": unlocked,
            "exam_ready": unlocked and learned >= st["words"],
            "exam_count": EXAM_COUNT,
            "pass_ratio": PASS_RATIO,
        })
        prev_passed = rec["passed"]
    return out


def get_stage(con, level: str) -> dict | None:
    return next((s for s in list_stages(con) if s["level"] == level), None)


def submit_exam(con, level: str, correct: int, total: int) -> dict:
    cur = get_stage(con, level)
    if not cur:
        raise ValueError(f"未知阶段：{level}")
    if not cur["unlocked"]:
        raise ValueError("上一阶段还没有通过，暂不能参加本阶段考核")
    if cur["words_learned"] < cur["words"]:
        raise ValueError(f"先学满 {cur['words']} 个 {level} 单词再来参加晋级考核")
    if total < EXAM_COUNT:
        raise ValueError("题量不足，请重新开始考核")
    correct = max(0, min(int(correct), int(total)))
    ratio = correct / total
    score = round(ratio * 100, 1)
    passed = ratio >= PASS_RATIO
    if passed:
        now = datetime.now(timezone.utc).isoformat()
        best = max(score, cur["score"] or 0)
        con.execute(
            "INSERT INTO stage(level, passed, score, passed_at) VALUES(?, 1, ?, ?) "
            "ON CONFLICT(level) DO UPDATE SET passed=1, score=excluded.score, "
            "passed_at=COALESCE(stage.passed_at, excluded.passed_at)",
            (level, best, now),
        )
        con.commit()
    return {"level": level, "correct": correct, "total": total, "score": score, "passed": passed,
            "pass_score": round(PASS_RATIO * 100)}
