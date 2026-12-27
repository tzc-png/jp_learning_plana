"""FSRS 间隔重复调度（单词卡片）。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler

_scheduler = Scheduler()

RATING = {1: Rating.Again, 2: Rating.Hard, 3: Rating.Good, 4: Rating.Easy}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _rows(con, sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, args)]


def _json_field(row: dict, key: str):
    try:
        return json.loads(row.get(key) or "null")
    except Exception:
        return None


def _row_to_card(row: dict) -> Card:
    return Card.from_dict({
        "card_id": row["id"],
        "state": row["state"],
        "step": row["step"],
        "stability": row["stability"],
        "difficulty": row["difficulty"],
        "due": row["due"],
        "last_review": row["last_review"],
    })


def _card_to_fields(card: Card) -> dict[str, Any]:
    d = card.to_dict()
    return {
        "state": d["state"], "step": d["step"], "stability": d["stability"],
        "difficulty": d["difficulty"], "due": d["due"], "last_review": d["last_review"],
    }


def _mark_studied(con, new_delta: int = 0, review_delta: int = 0) -> None:
    today = date.today().isoformat()
    con.execute(
        """INSERT INTO daily_log(date, new_cards, review_cards, studied)
           VALUES(?, ?, ?, 1)
           ON CONFLICT(date) DO UPDATE SET
             new_cards = new_cards + excluded.new_cards,
             review_cards = review_cards + excluded.review_cards,
             studied = 1""",
        (today, new_delta, review_delta),
    )


def get_or_create_card(con, vocab_id: int, item_type: str = "vocab") -> int:
    """懒生成卡片，返回 card.id。"""
    row = con.execute(
        "SELECT id FROM card WHERE item_type=? AND item_id=?", (item_type, vocab_id)
    ).fetchone()
    if row:
        return row["id"]
    now = _now().isoformat()
    con.execute(
        "INSERT INTO card(item_type, item_id, state, step, stability, difficulty, due, last_review) "
        "VALUES(?, ?, 1, 0, NULL, NULL, ?, NULL)",
        (item_type, vocab_id, now),
    )
    con.commit()
    return con.execute(
        "SELECT id FROM card WHERE item_type=? AND item_id=?", (item_type, vocab_id)
    ).fetchone()["id"]


def review_card(con, card_id: int, rating: int) -> dict:
    """复习一张卡片，返回更新后的卡片字段。"""
    row = con.execute("SELECT * FROM card WHERE id=?", (card_id,)).fetchone()
    if not row:
        raise ValueError(f"card {card_id} 不存在")
    card = _row_to_card(dict(row))
    new_card, _ = _scheduler.review_card(card, RATING[int(rating)], _now())
    f = _card_to_fields(new_card)
    con.execute(
        "UPDATE card SET state=?, step=?, stability=?, difficulty=?, due=?, last_review=? WHERE id=?",
        (f["state"], f["step"], f["stability"], f["difficulty"], f["due"], f["last_review"], card_id),
    )
    con.execute(
        "INSERT INTO review_log(card_id, rating, reviewed_at) VALUES(?, ?, ?)",
        (card_id, int(rating), _now().isoformat()),
    )
    _mark_studied(con, review_delta=1)
    con.commit()
    return {"id": card_id, **f, "rating": int(rating)}


def due_cards(con, level: str | None = None, limit: int = 20) -> list[dict]:
    """到期卡片（今日复习队列），返回单词 + card_id。"""
    now = _now().isoformat()
    sql = """
        SELECT c.id AS card_id, c.item_id, c.state, c.step, c.due,
               v.id AS vid, v.word, v.reading, v.romaji, v.pitch, v.pos_zh,
               v.meanings_zh, v.examples, v.level
        FROM card c JOIN vocab v ON v.id = c.item_id
        WHERE c.item_type='vocab' AND c.due IS NOT NULL AND c.due <= ?
    """
    args: list = [now]
    if level:
        sql += " AND v.level=?"
        args.append(level)
    sql += " ORDER BY c.due LIMIT ?"
    args.append(limit)
    rows = _rows(con, sql, tuple(args))
    for r in rows:
        r["examples"] = _json_field(r, "examples") or []
    return rows


def assign_new_cards(con, level: str = "N5", n: int = 10) -> list[dict]:
    """从「还没有卡片」的该等级单词里取 n 个建卡片，返回单词 + card_id。"""
    rows = _rows(
        con,
        """SELECT v.id AS vid, v.word, v.reading, v.romaji, v.pitch, v.pos_zh,
                  v.meanings_zh, v.examples, v.level
           FROM vocab v
           WHERE v.level=? AND v.meanings_zh IS NOT NULL AND length(v.meanings_zh) > 0
             AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='vocab' AND c.item_id=v.id)
           ORDER BY v.id LIMIT ?""",
        (level, n),
    )
    now = _now().isoformat()
    for r in rows:
        con.execute(
            "INSERT INTO card(item_type, item_id, state, step, stability, difficulty, due, last_review) "
            "VALUES('vocab', ?, 1, 0, NULL, NULL, ?, NULL)",
            (r["vid"], now),
        )
    result = []
    for r in rows:
        cid = con.execute(
            "SELECT id FROM card WHERE item_type='vocab' AND item_id=?", (r["vid"],)
        ).fetchone()["id"]
        item = {**r, "card_id": cid, "id": r["vid"]}
        item["examples"] = _json_field(item, "examples") or []
        result.append(item)
    if result:
        _mark_studied(con, new_delta=len(result))
    con.commit()
    return result


def _streak(con) -> int:
    streak = 0
    d = date.today()
    # 今天还没学习则从昨天开始算
    if not con.execute("SELECT 1 FROM daily_log WHERE date=?", (d.isoformat(),)).fetchone():
        d -= timedelta(days=1)
    while True:
        row = con.execute("SELECT studied FROM daily_log WHERE date=?", (d.isoformat(),)).fetchone()
        if row and row["studied"]:
            streak += 1
            d -= timedelta(days=1)
        else:
            break
    return streak


def stats(con) -> dict:
    """统计汇总。"""
    new_count = con.execute(
        "SELECT COUNT(*) FROM card WHERE state=1 AND last_review IS NULL"
    ).fetchone()[0]
    learning = con.execute(
        "SELECT COUNT(*) FROM card WHERE state=1 AND last_review IS NOT NULL"
    ).fetchone()[0]
    review = con.execute("SELECT COUNT(*) FROM card WHERE state=2").fetchone()[0]
    relearning = con.execute("SELECT COUNT(*) FROM card WHERE state=3").fetchone()[0]
    total_reviews = con.execute("SELECT COUNT(*) FROM review_log").fetchone()[0]
    total_good = con.execute("SELECT COUNT(*) FROM review_log WHERE rating >= 3").fetchone()[0]
    today = date.today().isoformat()
    dl = con.execute("SELECT * FROM daily_log WHERE date=?", (today,)).fetchone()
    today_new = dl["new_cards"] if dl else 0
    today_review = con.execute(
        "SELECT COUNT(*) FROM review_log WHERE reviewed_at >= ?", (today + "T00:00:00",)
    ).fetchone()[0]
    due_now = con.execute(
        "SELECT COUNT(*) FROM card WHERE due IS NOT NULL AND due <= ?", (_now().isoformat(),)
    ).fetchone()[0]
    return {
        "new": new_count, "learning": learning, "review": review, "relearning": relearning,
        "total_cards": new_count + learning + review + relearning,
        "total_reviews": total_reviews,
        "correct_rate": round(total_good / total_reviews * 100, 1) if total_reviews else 0,
        "streak": _streak(con),
        "today_new": today_new, "today_review": today_review,
        "due_today": due_now,
    }


def reset(con) -> None:
    """清空学习进度（卡片/复习日志/每日记录）。"""
    con.execute("DELETE FROM card")
    con.execute("DELETE FROM review_log")
    con.execute("DELETE FROM daily_log")
    con.commit()
