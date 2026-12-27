"""FSRS 间隔重复调度（单词卡片）。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler

_scheduler = Scheduler()

RATING = {1: Rating.Again, 2: Rating.Hard, 3: Rating.Good, 4: Rating.Easy}

# 每个等级每天默认最多引入的新词数（可在设置页修改，存 meta 表）
DAILY_NEW = 10
DAILY_NEW_MIN, DAILY_NEW_MAX = 1, 50


def get_daily_new(con) -> int:
    row = con.execute("SELECT value FROM meta WHERE key='daily_new'").fetchone()
    try:
        v = int(row["value"]) if row and row["value"] else DAILY_NEW
    except (TypeError, ValueError):
        v = DAILY_NEW
    return max(DAILY_NEW_MIN, min(v, DAILY_NEW_MAX))


def set_daily_new(con, n: int) -> int:
    v = max(DAILY_NEW_MIN, min(int(n), DAILY_NEW_MAX))
    con.execute(
        "INSERT INTO meta(key, value) VALUES('daily_new', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(v),),
    )
    con.commit()
    return v


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day_bounds_utc() -> tuple[str, str]:
    """本地今天 00:00 ~ 明天 00:00，转成 UTC ISO 字符串（与存储时间格式一致）。"""
    start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).isoformat(), (start + timedelta(days=1)).astimezone(timezone.utc).isoformat()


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
        "INSERT INTO card(item_type, item_id, state, step, stability, difficulty, due, last_review, created_at) "
        "VALUES(?, ?, 1, 0, NULL, NULL, ?, NULL, ?)",
        (item_type, vocab_id, now, now),
    )
    con.commit()
    return con.execute(
        "SELECT id FROM card WHERE item_type=? AND item_id=?", (item_type, vocab_id)
    ).fetchone()["id"]


def find_card(con, vocab_id: int, item_type: str = "vocab") -> int | None:
    row = con.execute(
        "SELECT id FROM card WHERE item_type=? AND item_id=?", (item_type, vocab_id)
    ).fetchone()
    return row["id"] if row else None


def review_card(con, card_id: int, rating: int) -> dict:
    """复习一张卡片，返回更新后的卡片字段。"""
    row = con.execute("SELECT * FROM card WHERE id=?", (card_id,)).fetchone()
    if not row:
        raise ValueError(f"card {card_id} 不存在")
    was_new = row["last_review"] is None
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
    if was_new:
        _mark_studied(con, new_delta=1)
    else:
        _mark_studied(con, review_delta=1)
    con.commit()
    return {"id": card_id, **f, "rating": int(rating)}


_CARD_VOCAB = """
    SELECT c.id AS card_id, c.item_id, c.state, c.step, c.due,
           v.id AS vid, v.id AS id, v.word, v.reading, v.romaji, v.pitch, v.pos_zh,
           v.meanings_zh, v.examples, v.level
    FROM card c JOIN vocab v ON v.id = c.item_id
"""


def due_cards(con, level: str | None = None, limit: int = 20) -> list[dict]:
    """到期复习卡（只含已经学过、FSRS 排期的卡），返回单词 + card_id。"""
    now = _now().isoformat()
    sql = _CARD_VOCAB + (
        " WHERE c.item_type='vocab' AND c.last_review IS NOT NULL "
        "AND c.due IS NOT NULL AND c.due <= ?"
    )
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


def _unreviewed_new(con, level: str, limit: int) -> list[dict]:
    """已分配但还没复习过的新卡。"""
    rows = _rows(
        con,
        _CARD_VOCAB + " WHERE c.item_type='vocab' AND c.last_review IS NULL AND v.level=? "
        "ORDER BY c.id LIMIT ?",
        (level, limit),
    )
    for r in rows:
        r["examples"] = _json_field(r, "examples") or []
    return rows


def _new_assigned_today(con, level: str) -> int:
    start, end = _day_bounds_utc()
    return con.execute(
        """SELECT COUNT(*) FROM card c JOIN vocab v ON v.id = c.item_id
           WHERE c.item_type='vocab' AND v.level=?
             AND c.created_at >= ? AND c.created_at < ?""",
        (level, start, end),
    ).fetchone()[0]


def due_count(con, level: str | None = None) -> int:
    sql = (
        "SELECT COUNT(*) FROM card c WHERE c.item_type='vocab' "
        "AND c.last_review IS NOT NULL AND c.due IS NOT NULL AND c.due <= ?"
    )
    args: list = [_now().isoformat()]
    if level:
        sql += " AND c.item_id IN (SELECT id FROM vocab WHERE level=?)"
        args.append(level)
    return con.execute(sql, tuple(args)).fetchone()[0]


def assign_new_cards(con, level: str = "N5", n: int | None = None) -> list[dict]:
    """今日新词队列：先返回已分配未学的新卡；该等级今日新卡未到上限时再补新卡。"""
    daily = get_daily_new(con)
    if n is None:
        n = daily
    existing = _unreviewed_new(con, level, n)
    quota = max(0, daily - _new_assigned_today(con, level))
    take = min(n - len(existing), quota)
    if take > 0:
        rows = _rows(
            con,
            """SELECT v.id
               FROM vocab v
               WHERE v.level=? AND v.meanings_zh IS NOT NULL AND length(v.meanings_zh) > 0
                 AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='vocab' AND c.item_id=v.id)
               ORDER BY v.id LIMIT ?""",
            (level, take),
        )
        now = _now().isoformat()
        for r in rows:
            con.execute(
                "INSERT INTO card(item_type, item_id, state, step, stability, difficulty, due, last_review, created_at) "
                "VALUES('vocab', ?, 1, 0, NULL, NULL, ?, NULL, ?)",
                (r["id"], now, now),
            )
        if rows:
            con.commit()
    return _unreviewed_new(con, level, n)


def today_queue(con, level: str = "N5", limit: int = 20) -> list[dict]:
    """今日练习队列：到期复习卡 + 今日新卡（测验/听写共用）。"""
    return due_cards(con, level=level, limit=limit) + assign_new_cards(con, level=level, n=limit)


def _new_studied_today(con, level: str) -> int:
    start, end = _day_bounds_utc()
    return con.execute(
        """SELECT COUNT(*) FROM (
               SELECT MIN(rl.reviewed_at) AS first_at
               FROM review_log rl
               JOIN card c ON c.id = rl.card_id
               JOIN vocab v ON v.id = c.item_id
               WHERE c.item_type='vocab' AND v.level=?
               GROUP BY rl.card_id
               HAVING MIN(rl.reviewed_at) >= ? AND MIN(rl.reviewed_at) < ?
           )""",
        (level, start, end),
    ).fetchone()[0]


def today_summary(con, level: str) -> dict:
    """今日任务：新词已学/目标、到期复习数、该等级剩余未学新词总数。"""
    pool = con.execute(
        "SELECT COUNT(*) FROM vocab v WHERE v.level=? AND length(v.meanings_zh)>0 "
        "AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='vocab' AND c.item_id=v.id)",
        (level,),
    ).fetchone()[0]
    daily = get_daily_new(con)
    return {
        "level": level,
        "daily_new": daily,
        "new_today": _new_studied_today(con, level),
        "new_assigned": _new_assigned_today(con, level),
        "new_pool": pool,
        "review_due": due_count(con, level),
    }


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
    start, end = _day_bounds_utc()
    today_review = con.execute(
        "SELECT COUNT(*) FROM review_log WHERE reviewed_at >= ? AND reviewed_at < ?", (start, end)
    ).fetchone()[0]
    due_now = con.execute(
        "SELECT COUNT(*) FROM card WHERE last_review IS NOT NULL AND due IS NOT NULL AND due <= ?",
        (_now().isoformat(),),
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
    """清空学习进度（卡片/复习日志/每日记录/晋级考核）。"""
    con.execute("DELETE FROM card")
    con.execute("DELETE FROM review_log")
    con.execute("DELETE FROM daily_log")
    con.execute("DELETE FROM stage")
    con.commit()
