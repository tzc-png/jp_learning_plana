"""学习阶段与晋级考核（N5 → N1 五个阶段）。

阶段要求 = 对应《新日本语教程》分册的**全覆盖**（单词 + 语法）：
  初1 → N5、初2 → N4、中1 → N3、中2 → N2、高1+高2 → N1。
课本内容整理完成前，先用该等级词库/语法库总量作临时门槛。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

STAGES = [
    {"level": "N5", "title": "第一阶段 · N5 入门", "desc": "假名熟练 + 基础词汇，能听说简单日常句"},
    {"level": "N4", "title": "第二阶段 · N4 进阶", "desc": "日常会话基础，能读懂简单短文"},
    {"level": "N3", "title": "第三阶段 · N3 提升", "desc": "读懂一般文章，能表达自己的想法"},
    {"level": "N2", "title": "第四阶段 · N2 精进", "desc": "接近母语者的日常表达"},
    {"level": "N1", "title": "第五阶段 · N1 大师", "desc": "高级语法、惯用语与正式表达"},
]

STAGE_BOOKS = {
    "N5": ("chu1",),
    "N4": ("chu2",),
    "N3": ("zhong1",),
    "N2": ("zhong2",),
    "N1": ("gao1", "gao2"),
}
BOOK_LABELS = {
    "chu1": "《新日本语教程》初级1",
    "chu2": "《新日本语教程》初级2",
    "zhong1": "《新日本语教程》中级1",
    "zhong2": "《新日本语教程》中级2",
    "gao1": "《新日本语教程》高级1",
    "gao2": "《新日本语教程》高级2",
}
EXPECTED_LESSONS = {"chu1": 20, "chu2": 20, "zhong1": 18, "zhong2": 18, "gao1": 12, "gao2": 12}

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


def _grammar_learned(con, level: str) -> int:
    return con.execute(
        "SELECT COUNT(*) FROM card c JOIN grammar g ON g.id = c.item_id "
        "WHERE c.item_type='grammar' AND g.level=? AND c.last_review IS NOT NULL",
        (level,),
    ).fetchone()[0]


def _passed_map(con) -> dict[str, dict]:
    return {
        r["level"]: {"passed": bool(r["passed"]), "score": r["score"], "passed_at": r["passed_at"]}
        for r in con.execute("SELECT level, passed, score, passed_at FROM stage")
    }


def _level_totals(con, level: str) -> tuple[int, int]:
    w = con.execute(
        "SELECT COUNT(*) FROM vocab WHERE level=? AND length(meanings_zh)>0", (level,)
    ).fetchone()[0]
    g = con.execute(
        "SELECT COUNT(*) FROM grammar WHERE level=? AND length(meaning_zh)>0", (level,)
    ).fetchone()[0]
    return w, g


def _textbook_counts(con, level: str) -> tuple[int, int] | None:
    """对应分册全部课整理完成时，返回（不重复单词数, 不重复语法点数）；否则 None。"""
    books = STAGE_BOOKS.get(level, ())
    if not books:
        return None
    ph = ",".join("?" for _ in books)
    rows = con.execute(
        f"SELECT book, content FROM textbook_lesson WHERE book IN ({ph}) AND title IS NOT NULL AND title != ''",
        tuple(books),
    ).fetchall()
    per_book: dict[str, int] = {}
    for r in rows:
        per_book[r["book"]] = per_book.get(r["book"], 0) + 1
    if any(per_book.get(b, 0) < EXPECTED_LESSONS.get(b, 1) for b in books):
        return None
    words, grams = set(), set()
    for r in rows:
        try:
            c = json.loads(r["content"] or "{}")
        except Exception:
            continue
        for v in c.get("vocab") or []:
            w = re.sub(r"\s+", "", str(v.get("word") or ""))
            if w:
                words.add(w)
        for g in c.get("grammar") or []:
            p = re.sub(r"\s+", "", str(g.get("pattern") or ""))
            if p:
                grams.add(p)
    if not words and not grams:
        return None
    return len(words), len(grams)


def stage_requirements(con, level: str) -> tuple[int, int, str]:
    """返回（单词数, 语法数, 来源说明）。"""
    lw, lg = _level_totals(con, level)
    tb = _textbook_counts(con, level)
    if tb:
        tw, tg = tb
        label = "、".join(BOOK_LABELS.get(b, b) for b in STAGE_BOOKS.get(level, ()))
        return min(tw, lw), min(tg, lg), f"{label} 全覆盖"
    return lw, lg, "该等级全部内容（课本整理中，暂按全等级计）"


def list_stages(con) -> list[dict]:
    passed_map = _passed_map(con)
    out = []
    prev_passed = True
    for i, st in enumerate(STAGES):
        rec = passed_map.get(st["level"], {"passed": False, "score": None, "passed_at": None})
        learned = _learned(con, st["level"])
        g_learned = _grammar_learned(con, st["level"])
        w_req, g_req, src = stage_requirements(con, st["level"])
        unlocked = i == 0 or prev_passed
        out.append({
            **st,
            "words": w_req,
            "grammar": g_req,
            "requirement_source": src,
            "index": i + 1,
            "words_learned": learned,
            "grammar_learned": g_learned,
            "passed": rec["passed"],
            "score": rec["score"],
            "passed_at": rec["passed_at"],
            "unlocked": unlocked,
            "exam_ready": unlocked and learned >= w_req and g_learned >= g_req,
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
    if cur["grammar_learned"] < cur["grammar"]:
        raise ValueError(f"先学满 {cur['grammar']} 个 {level} 语法点再来参加晋级考核")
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
