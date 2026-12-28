"""学习进度（XP、连续打卡、小剧场通关、错题本）——服务端持久化。"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _kv(con) -> dict[str, str]:
    return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM user_state")}


def _i(kv: dict, k: str, d: int = 0) -> int:
    try:
        return int(kv.get(k, d))
    except (TypeError, ValueError):
        return d


def get_progress(con) -> dict:
    kv = _kv(con)
    lessons = {r["slug"]: True for r in con.execute("SELECT slug FROM lesson_progress ORDER BY done_at")}
    mistakes = [
        {"key": r["key"], "title": r["title"] or "", "detail": r["detail"] or ""}
        for r in con.execute("SELECT key, title, detail FROM mistake ORDER BY created_at DESC")
    ]
    return {
        "xp": _i(kv, "xp"),
        "streak": _i(kv, "streak"),
        "lastDate": kv.get("last_date", ""),
        "dailyDate": kv.get("daily_date", ""),
        "dailyDone": kv.get("daily_done") == "1",
        "answered": _i(kv, "answered"),
        "correct": _i(kv, "correct"),
        "lessons": lessons,
        "mistakes": mistakes,
    }


def _set(con, **pairs) -> None:
    for k, v in pairs.items():
        con.execute(
            "INSERT INTO user_state(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (k, str(v)),
        )


def add_xp(con, delta: int) -> int:
    kv = _kv(con)
    xp = max(0, _i(kv, "xp") + int(delta))
    _set(con, xp=xp)
    con.commit()
    return xp


def touch_streak(con, today: str | None = None) -> int:
    today = today or date.today().isoformat()
    kv = _kv(con)
    last = kv.get("last_date", "")
    streak = _i(kv, "streak")
    if last == today:
        return streak
    yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    streak = streak + 1 if last == yesterday else 1
    _set(con, streak=streak, last_date=today)
    con.commit()
    return streak


def add_mistake(con, key: str, title: str = "", detail: str = "") -> None:
    if not key:
        return
    con.execute(
        "INSERT INTO mistake(key, title, detail, created_at) VALUES(?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET title=excluded.title, detail=excluded.detail, created_at=excluded.created_at",
        (key, title or "", detail or "", _now()),
    )
    con.execute(
        "DELETE FROM mistake WHERE key NOT IN ("
        "SELECT key FROM mistake ORDER BY created_at DESC LIMIT 60)"
    )
    con.commit()


def remove_mistake(con, key: str) -> None:
    con.execute("DELETE FROM mistake WHERE key=?", (key,))
    con.commit()


def clear_mistakes(con) -> None:
    con.execute("DELETE FROM mistake")
    con.commit()


def record_answer(con, ok: bool, mistake: dict | None = None) -> dict:
    kv = _kv(con)
    answered = _i(kv, "answered") + 1
    correct = _i(kv, "correct") + (1 if ok else 0)
    _set(con, answered=answered, correct=correct)
    if not ok and mistake and mistake.get("key"):
        add_mistake(con, str(mistake.get("key")), str(mistake.get("title") or ""), str(mistake.get("detail") or ""))
    streak = touch_streak(con)
    con.commit()
    return {"answered": answered, "correct": correct, "streak": streak,
            "lastDate": _kv(con).get("last_date", "")}


def mark_lesson(con, slug: str) -> dict:
    existed = con.execute("SELECT 1 FROM lesson_progress WHERE slug=?", (slug,)).fetchone()
    if not existed:
        con.execute("INSERT INTO lesson_progress(slug, done_at) VALUES(?, ?)", (slug, _now()))
    touch_streak(con)
    con.commit()
    return {"slug": slug, "first": not existed, "xp": _i(_kv(con), "xp")}


def set_daily_done(con, done: bool = True) -> dict:
    today = date.today().isoformat()
    _set(con, daily_date=today, daily_done="1" if done else "0")
    con.commit()
    return {"dailyDate": today, "dailyDone": bool(done)}


def reset(con) -> None:
    con.execute("DELETE FROM lesson_progress")
    con.execute("DELETE FROM mistake")
    con.execute("DELETE FROM user_state")
    con.execute("DELETE FROM daily_task")
    con.commit()


TASKS = [
    ("vocab_card", "单词卡 · 今日学习"),
    ("vocab_review", "单词卡 · 今日复习"),
    ("vocab_quiz", "单词测验 · 今日学习"),
    ("grammar_card", "语法卡 · 今日学习"),
    ("grammar_review", "语法卡 · 今日复习"),
    ("grammar_quiz", "语法测验 · 今日学习"),
    ("dictation", "听写 · 今日学习"),
]
TASK_LABELS = dict(TASKS)


def mark_task_progress(con, task: str, cur: int, total: int) -> dict:
    """记录今日日常的进行中进度（已完成的任务不覆盖）。

    会话进度存在浏览器里（刷新后接着同一个会话），所以这里按前端上报的当前题号更新；
    重新开始一轮就是从 0 开始。
    """
    today = date.today().isoformat()
    cur = max(0, int(cur))
    total = max(0, int(total))
    con.execute(
        "INSERT INTO daily_task(date, task, done_at, progress_cur, progress_total) VALUES(?,?, '', ?, ?) "
        "ON CONFLICT(date, task) DO UPDATE SET "
        "progress_cur=excluded.progress_cur, progress_total=excluded.progress_total "
        "WHERE daily_task.done_at = ''",
        (today, task, cur, total),
    )
    con.commit()
    return {"date": today, "task": task, "cur": cur, "total": total}


def mark_task_done(con, task: str, cur: int | None = None, total: int | None = None) -> dict:
    today = date.today().isoformat()
    row = con.execute("SELECT progress_cur, progress_total FROM daily_task WHERE date=? AND task=?", (today, task)).fetchone()
    if cur is None or total is None:
        if row and row["progress_cur"] is not None:
            cur, total = row["progress_cur"], row["progress_total"]
        else:
            cur, total = None, None
    con.execute(
        "INSERT INTO daily_task(date, task, done_at, progress_cur, progress_total) VALUES(?,?,?,?,?) "
        "ON CONFLICT(date, task) DO UPDATE SET "
        "done_at=CASE WHEN daily_task.done_at = '' THEN excluded.done_at ELSE daily_task.done_at END, "
        "progress_cur=COALESCE(excluded.progress_cur, daily_task.progress_cur), "
        "progress_total=COALESCE(excluded.progress_total, daily_task.progress_total)",
        (today, task, _now(), cur, total),
    )
    con.commit()
    return {"date": today, "task": task}


def today_tasks(con) -> list[dict]:
    today = date.today().isoformat()
    rows = {r["task"]: r for r in con.execute("SELECT task, done_at, progress_cur, progress_total FROM daily_task WHERE date=?", (today,))}
    out = []
    for k, v in TASKS:
        r = rows.get(k)
        done = bool(r and r["done_at"])
        prog = None
        if r and r["progress_cur"] is not None and r["progress_total"] is not None:
            prog = {"cur": r["progress_cur"], "total": r["progress_total"]}
        out.append({"task": k, "label": v, "done": done, "progress": prog})
    return out


def is_empty(p: dict) -> bool:
    return not (p.get("xp") or p.get("answered") or p.get("lessons") or p.get("mistakes"))


def import_progress(con, data: dict) -> dict:
    """把浏览器 localStorage 里的旧进度导入（仅在服务端还没有进度时生效）。"""
    cur = get_progress(con)
    if not is_empty(cur) or not isinstance(data, dict):
        return cur
    try:
        _set(
            con,
            xp=max(0, int(data.get("xp") or 0)),
            streak=max(0, int(data.get("streak") or 0)),
            last_date=str(data.get("lastDate") or ""),
            daily_date=str(data.get("dailyDate") or ""),
            daily_done="1" if data.get("dailyDone") else "0",
            answered=max(0, int(data.get("answered") or 0)),
            correct=max(0, int(data.get("correct") or 0)),
        )
    except (TypeError, ValueError):
        return cur
    lessons = data.get("lessons")
    if isinstance(lessons, dict):
        for slug, v in lessons.items():
            if v:
                con.execute(
                    "INSERT OR IGNORE INTO lesson_progress(slug, done_at) VALUES(?, ?)",
                    (str(slug), _now()),
                )
    mistakes = data.get("mistakes")
    if isinstance(mistakes, list):
        for m in mistakes[:60]:
            if isinstance(m, dict) and m.get("key"):
                con.execute(
                    "INSERT OR IGNORE INTO mistake(key, title, detail, created_at) VALUES(?,?,?,?)",
                    (str(m.get("key")), str(m.get("title") or ""), str(m.get("detail") or ""), _now()),
                )
    con.commit()
    return get_progress(con)
