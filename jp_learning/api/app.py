"""FastAPI 后端：内容查询 + 语音朗读（Web 与后续 Telegram bot 共用）。"""
from __future__ import annotations

import json
import random
import re
import sqlite3
from pathlib import Path

from datetime import date, datetime, timezone

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import chat, progress as user_progress, srs, stages, tts
from ..config import load_config
from ..db import connect
from ..llm import LLMClient, LLMError

ROOT = Path(__file__).resolve().parent.parent.parent
WEB_DIR = ROOT / "web"

app = FastAPI(title="日语学习", version="0.1.0")

LOGIN_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>日语学习 · 访问验证</title>
<style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#fbf4fb;font-family:system-ui,sans-serif;color:#3a2d4d}
.box{background:#fff;border:1px solid #eadff2;border-radius:18px;padding:28px 32px;box-shadow:0 10px 28px rgba(140,90,170,.12);text-align:center}
h1{font-size:18px;margin:0 0 6px}
p{color:#8a7f9e;font-size:13px;margin:0 0 16px}
input{font-size:16px;padding:9px 12px;border:1px solid #eadff2;border-radius:10px;outline:none;text-align:center;letter-spacing:2px}
button{margin-left:8px;font-size:14px;padding:9px 18px;border:0;border-radius:10px;background:linear-gradient(135deg,#ff6f9f,#8b7cf6);color:#fff;cursor:pointer}
</style>
</head>
<body>
<div class="box">
<h1>普拉娜の日语小课堂</h1>
<p>请输入访问密码</p>
<form method="get">
<input name="key" type="password" placeholder="密码" autofocus>
<button type="submit">进入</button>
</form>
</div>
</body>
</html>"""


@app.middleware("http")
async def access_control(request: Request, call_next):
    host = request.client.host if request.client else ""
    local = host in ("127.0.0.1", "::1", "localhost")
    access_key = load_config().get_env("ACCESS_KEY", "")

    # 本机访问直接放行（跳过验证）
    if local or not access_key:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache, no-store"
        return response

    param = request.query_params.get("key", "")
    cookie = request.cookies.get("access_key", "")

    # 通过 URL 传 key：验证后种 cookie 并去掉 URL 里的 key
    if param and param == access_key:
        response = RedirectResponse("/", status_code=302)
        response.set_cookie("access_key", access_key, max_age=365 * 24 * 3600, httponly=True)
        response.headers["Cache-Control"] = "no-cache, no-store"
        return response

    # 通过 cookie 验证
    if cookie and cookie == access_key:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache, no-store"
        return response

    # 未通过：登录页
    return HTMLResponse(LOGIN_HTML, status_code=401)


def _db() -> sqlite3.Connection:
    return connect()


def _rows(con, sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, args)]


def _json_field(row: dict, key: str):
    try:
        return json.loads(row.get(key) or "null")
    except Exception:
        return None


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/stats")
def stats():
    con = _db()
    try:
        out = {}
        for t in ("kana", "vocab", "kanji", "grammar", "dict_entry", "phrase"):
            out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        out["by_level"] = {
            lv: {
                "vocab": con.execute("SELECT COUNT(*) FROM vocab WHERE level=?", (lv,)).fetchone()[0],
                "grammar": con.execute("SELECT COUNT(*) FROM grammar WHERE level=?", (lv,)).fetchone()[0],
            }
            for lv in ("N5", "N4", "N3", "N2", "N1")
        }
        return out
    finally:
        con.close()


@app.get("/api/kana")
def kana():
    con = _db()
    try:
        return _rows(con, "SELECT * FROM kana ORDER BY id")
    finally:
        con.close()


@app.get("/api/vocab")
def vocab(level: str = "N5", q: str = "", limit: int = 200, offset: int = 0):
    con = _db()
    try:
        where, args = ["level = ?"], [level]
        if q:
            like = f"%{q}%"
            where.append("(word LIKE ? OR reading LIKE ? OR meanings_zh LIKE ? OR meanings_en LIKE ?)")
            args += [like, like, like, like]
        wsql = " AND ".join(where)
        total = con.execute(f"SELECT COUNT(*) FROM vocab WHERE {wsql}", tuple(args)).fetchone()[0]
        rows = _rows(
            con,
            f"SELECT * FROM vocab WHERE {wsql} ORDER BY length(word), word LIMIT ? OFFSET ?",
            tuple(args + [limit, offset]),
        )
        for r in rows:
            r["pos"] = _json_field(r, "pos") or []
            r["meanings_en"] = _json_field(r, "meanings_en") or []
            r["examples"] = _json_field(r, "examples") or []
        return {"total": total, "items": rows}
    finally:
        con.close()


@app.get("/api/vocab/{vid}")
def vocab_detail(vid: int):
    con = _db()
    try:
        rows = _rows(con, "SELECT * FROM vocab WHERE id=?", (vid,))
        if not rows:
            raise HTTPException(404)
        r = rows[0]
        for k in ("pos", "meanings_en", "examples"):
            r[k] = _json_field(r, k) or []
        return r
    finally:
        con.close()


def _grammar_notes() -> dict:
    try:
        return json.loads((ROOT / "data" / "grammar_notes.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


@app.get("/api/grammar")
def grammar(level: str = "N5", q: str = "", limit: int = 300, offset: int = 0):
    con = _db()
    try:
        where, args = ["level = ?"], [level]
        if q:
            like = f"%{q}%"
            where.append("(pattern LIKE ? OR meaning_zh LIKE ? OR explanation_zh LIKE ?)")
            args += [like, like, like]
        wsql = " AND ".join(where)
        total = con.execute(f"SELECT COUNT(*) FROM grammar WHERE {wsql}", tuple(args)).fetchone()[0]
        rows = _rows(
            con,
            f"SELECT * FROM grammar WHERE {wsql} ORDER BY gid LIMIT ? OFFSET ?",
            tuple(args + [limit, offset]),
        )
        notes = _grammar_notes()
        for r in rows:
            r["examples"] = _json_field(r, "examples") or []
            r["tags"] = _json_field(r, "tags") or []
            r["notes"] = notes.get(r["gid"], [])
        return {"total": total, "items": rows}
    finally:
        con.close()


def _grammar_pool(con, level: str) -> list[dict]:
    rows = _rows(con, "SELECT * FROM grammar WHERE level=? AND length(meaning_zh)>0", (level,))
    for r in rows:
        r["examples"] = _json_field(r, "examples") or []
    return rows


def _similar_text(a: str, b: str) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    return a == b or a in b or b in a


def _build_grammar_questions(targets: list[dict], pool: list[dict], count: int,
                             rng: random.Random) -> list[dict]:
    """从语法库生成「含义题 / 接续题」。"""
    items = []
    used = set()
    for g in targets:
        if len(items) >= count:
            break
        if g["id"] in used:
            continue
        qtype = rng.choice(["g2m", "g2f"])
        if qtype == "g2m":
            answer = g.get("meaning_zh") or ""
            if not answer:
                continue
            opts = [answer]
            for o in pool:
                if len(opts) >= 4:
                    break
                m = o.get("meaning_zh") or ""
                if m and not _similar_text(m, answer) and not any(_similar_text(m, x) for x in opts):
                    opts.append(m)
            if len(opts) < 4:
                continue
            q = f"「{g['pattern']}」的意思是？"
        else:
            answer = g.get("formation") or ""
            if not answer:
                continue
            opts = [answer]
            for o in pool:
                if len(opts) >= 4:
                    break
                f = o.get("formation") or ""
                if f and not _similar_text(f, answer) and not any(_similar_text(f, x) for x in opts):
                    opts.append(f)
            if len(opts) < 4:
                continue
            q = f"「{g['pattern']}」的接续是？"
        rest = opts[1:]
        rng.shuffle(rest)
        choices = [answer] + rest
        rng.shuffle(choices)
        items.append({
            "q": q, "choices": choices, "answer": choices.index(answer),
            "audio": "", "passage": "",
            "explanation": f"{g['pattern']}：{g.get('meaning_zh') or ''}（接续：{g.get('formation') or '—'}）",
            "word": "", "reading": "", "meaning_zh": g.get("meaning_zh") or "",
            "pattern": g["pattern"],
            "section": "grammar", "section_label": "语法", "mode": qtype,
            "card_id": g.get("card_id"), "_gid": g["id"],
        })
        used.add(g["id"])
    return items


@app.get("/api/grammar/practice")
def grammar_practice(level: str = "N5", count: int = 20):
    """语法卡自由练习：随机语法点。"""
    con = _db()
    try:
        rows = _rows(
            con,
            "SELECT * FROM grammar WHERE level=? AND length(meaning_zh)>0 ORDER BY RANDOM() LIMIT ?",
            (level, count),
        )
        for r in rows:
            r["examples"] = _json_field(r, "examples") or []
            r["tags"] = _json_field(r, "tags") or []
        return {"level": level, "items": rows}
    finally:
        con.close()


@app.get("/api/grammar/quiz")
def grammar_quiz(level: str = "N5", count: int = 8, mode: str = "random"):
    """语法选择题：今日练习（今日语法队列）/ 随机练习（语法库生成 + 真题文法题 + 助词填空）。"""
    con = _db()
    try:
        rng = random.Random()
        pool = _grammar_pool(con, level)
        if len(pool) < 4:
            return {"level": level, "mode": mode, "items": []}
        if mode == "today":
            targets = srs.today_grammar_queue(con, level=level, limit=max(count * 2, 20))
            if not targets:
                return {"level": level, "mode": mode, "items": []}
            items = _build_grammar_questions(targets, pool, count, rng)
            for it in items:
                gid = it.pop("_gid", None)
                if not it.get("card_id") and gid:
                    it["card_id"] = srs.find_card(con, gid, "grammar")
            return {"level": level, "mode": mode, "items": items}

        # 随机练习：一半语法库生成、其余真题文法题 + 助词填空
        gen_n = max(1, count // 2)
        targets = _rows(
            con,
            "SELECT * FROM grammar WHERE level=? AND length(meaning_zh)>0 ORDER BY RANDOM() LIMIT ?",
            (level, gen_n * 3),
        )
        items = _build_grammar_questions(targets, pool, gen_n, rng)
        for it in items:
            gid = it.pop("_gid", None)
            if gid and not it.get("card_id"):
                it["card_id"] = srs.find_card(con, gid, "grammar")
        remain = count - len(items)

        particle_n = 0
        if level in ("N5", "N4") and remain > 0:
            particle_n = max(1, min(remain, count // 4 or 1))
            try:
                pdata = particles(level=level, count=particle_n)
                for p in pdata.get("items", []):
                    choices = p.get("choices") or []
                    if p.get("answer") not in choices:
                        continue
                    items.append({
                        "q": p["sentence"], "choices": choices,
                        "answer": choices.index(p["answer"]),
                        "explanation": f"{p.get('full', '')} — {p.get('zh', '')}",
                        "passage": "", "audio": "",
                        "word": "", "reading": "", "meaning_zh": "",
                        "section": "particle", "section_label": "助词",
                        "mode": "particle", "card_id": None,
                    })
            except Exception:
                pass

        remain = count - len(items)
        if remain > 0:
            rows = _rows(
                con,
                "SELECT * FROM exam_question WHERE level=? AND section='grammar' ORDER BY RANDOM() LIMIT ?",
                (level, remain),
            )
            for r in rows:
                try:
                    choices = json.loads(r["choices"])
                except Exception:
                    continue
                items.append({
                    "q": r["prompt"], "choices": choices, "answer": r["answer"],
                    "explanation": r.get("explanation") or "",
                    "passage": r.get("passage") or "", "audio": "",
                    "word": "", "reading": "", "meaning_zh": "",
                    "section": "grammar", "section_label": "文法",
                    "mode": "exam_grammar", "card_id": None,
                })
        rng.shuffle(items)
        return {"level": level, "mode": mode, "items": items[:count]}
    finally:
        con.close()


# ── 课本（《新日本语教程》） ────────────────────────────────────────────────

TEXTBOOK_META = {
    "chu1": ("新日本语教程 初级1", "N5"),
    "chu2": ("新日本语教程 初级2", "N4"),
    "zhong1": ("新日本语教程 中级1", "N3"),
    "zhong2": ("新日本语教程 中级2", "N2"),
    "gao1": ("新日本语教程 高级1", "N1"),
    "gao2": ("新日本语教程 高级2", "N1"),
}


@app.get("/api/textbook/books")
def textbook_books():
    con = _db()
    try:
        rows = _rows(
            con,
            "SELECT book, book_title, level, lesson_no, title, content FROM textbook_lesson ORDER BY book, lesson_no",
        )
    finally:
        con.close()
    books: dict[str, dict] = {}
    for b, (title, level) in TEXTBOOK_META.items():
        books[b] = {"book": b, "title": title, "level": level, "lessons": []}
    for r in rows:
        b = books.get(r["book"])
        if not b:
            continue
        has_content = bool(r["content"]) and r["content"] != "{}"
        b["lessons"].append({
            "lesson_no": r["lesson_no"],
            "title": r["title"] or "",
            "has_content": has_content,
        })
    return {"books": [b for b in books.values() if b["lessons"]]}


@app.get("/api/textbook/lesson")
def textbook_lesson(book: str, no: int):
    con = _db()
    try:
        row = con.execute(
            "SELECT book, book_title, level, lesson_no, title, content FROM textbook_lesson WHERE book=? AND lesson_no=?",
            (book, no),
        ).fetchone()
        if not row:
            raise HTTPException(404, "没有这一课")
        content = _json_field(dict(row), "content") or {}
        return {
            "book": row["book"], "book_title": row["book_title"], "level": row["level"],
            "lesson_no": row["lesson_no"], "title": row["title"] or content.get("title") or "",
            "content": content,
        }
    finally:
        con.close()


@app.get("/api/grammar/{gid}")
def grammar_detail(gid: str):
    con = _db()
    try:
        rows = _rows(con, "SELECT * FROM grammar WHERE gid=?", (gid,))
        if not rows:
            raise HTTPException(404)
        r = rows[0]
        for k in ("examples", "tags"):
            r[k] = _json_field(r, k) or []
        r["notes"] = _grammar_notes().get(r["gid"], [])
        return r
    finally:
        con.close()


@app.get("/api/dict")
def dict_search(q: str = Query(..., min_length=1), limit: int = 20):
    q = q.strip()
    con = _db()
    try:
        rows = _rows(
            con,
            """SELECT source, headword, reading, pitch, content_text FROM dict_entry
               WHERE headword = ?
               ORDER BY CASE source WHEN 'moji' THEN 0 WHEN 'shindai' THEN 1 ELSE 2 END
               LIMIT ?""",
            (q, limit),
        )
        if not rows:
            rows = _rows(
                con,
                """SELECT source, headword, reading, pitch, content_text FROM dict_entry
                   WHERE headword LIKE ? OR reading LIKE ?
                   ORDER BY CASE source WHEN 'moji' THEN 0 WHEN 'shindai' THEN 1 ELSE 2 END,
                            length(headword)
                   LIMIT ?""",
                (q + "%", q + "%", limit),
            )
        if not rows:
            try:
                rows = _rows(
                    con,
                    """SELECT d.source, d.headword, d.reading, d.pitch, d.content_text
                       FROM dict_fts f JOIN dict_entry d ON d.id = f.rowid
                       WHERE dict_fts MATCH ? LIMIT ?""",
                    (q, limit),
                )
            except sqlite3.OperationalError:
                rows = []
        return {"q": q, "items": rows}
    finally:
        con.close()


@app.get("/api/phrases")
def phrases(q: str = "", limit: int = 200):
    con = _db()
    try:
        if q:
            like = f"%{q}%"
            return _rows(con, "SELECT * FROM phrase WHERE ja LIKE ? OR zh LIKE ? ORDER BY id LIMIT ?", (like, like, limit))
        return _rows(con, "SELECT * FROM phrase ORDER BY id LIMIT ?", (limit,))
    finally:
        con.close()


@app.get("/api/notes")
def notes():
    con = _db()
    try:
        rows = _rows(con, "SELECT id, title, source, length(content) AS length FROM doc_note ORDER BY id")
        return rows
    finally:
        con.close()


@app.get("/api/notes/{nid}")
def note_detail(nid: int):
    con = _db()
    try:
        rows = _rows(con, "SELECT * FROM doc_note WHERE id=?", (nid,))
        if not rows:
            raise HTTPException(404)
        return rows[0]
    finally:
        con.close()


@app.get("/api/voices")
def voices():
    return tts.list_voices()


# ── 音频缓存管理（只清理本程序生成的 TTS 缓存） ─────────────────────────────

def _cache_dir() -> Path:
    cfg = load_config()
    return cfg.path(cfg.paths.audio_cache) / "tts"


@app.get("/api/cache")
def cache_stats():
    d = _cache_dir()
    files = [p for p in d.rglob("*") if p.is_file()] if d.exists() else []
    total = sum(p.stat().st_size for p in files)
    by_voice = {}
    if d.exists():
        for sub in d.iterdir():
            if sub.is_dir():
                fs = [p for p in sub.iterdir() if p.is_file()]
                if fs:
                    by_voice[sub.name] = {"files": len(fs), "bytes": sum(p.stat().st_size for p in fs)}
    return {"dir": str(d), "files": len(files), "bytes": total, "by_voice": by_voice}


@app.post("/api/cache/clear")
def cache_clear():
    d = _cache_dir().resolve()
    removed, freed = 0, 0
    if d.exists() and d.is_dir():
        for p in list(d.rglob("*")):
            if p.is_file() and p.suffix in (".wav", ".tmp"):
                try:
                    freed += p.stat().st_size
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
    return {"removed": removed, "freed": freed}


# ── 小游戏 / 小剧场 ─────────────────────────────────────────────────────────

PARTICLES = ["は", "が", "を", "に", "で", "と", "も", "へ", "の"]


# ── 角色 ↔ 音色映射（名字与音色对应） ───────────────────────────────────────
CHARACTERS = {
    "alona": {"voice": "alona_jp", "name_zh": "阿罗娜", "name_ja": "アロナ"},
    "plana": {"voice": "plana", "name_zh": "普拉娜", "name_ja": "プラナ"},
    "ibuki": {"voice": "ibuki", "name_zh": "伊吹", "name_ja": "イブキ"},
    "alice": {"voice": "alice", "name_zh": "爱丽丝", "name_ja": "アリス"},
    "yuzu": {"voice": "yuzu", "name_zh": "柚子", "name_ja": "ユズ"},
    "seiya": {"voice": "seiya", "name_zh": "圣娅", "name_ja": "セイア"},
}


@app.get("/api/characters")
def characters():
    return CHARACTERS


@app.get("/api/lessons")
def lessons(level: str = ""):
    con = _db()
    try:
        if level:
            return _rows(
                con,
                "SELECT id, slug, title, subtitle, topic, level, order_no, source FROM lesson "
                "WHERE level=? ORDER BY order_no, id",
                (level,),
            )
        return _rows(
            con,
            "SELECT id, slug, title, subtitle, topic, level, order_no, source FROM lesson ORDER BY order_no, id",
        )
    finally:
        con.close()


@app.get("/api/lessons/{slug}")
def lesson_detail(slug: str):
    con = _db()
    try:
        rows = _rows(con, "SELECT * FROM lesson WHERE slug=?", (slug,))
        if not rows:
            raise HTTPException(404)
        r = rows[0]
        content = json.loads(r["content"] or "{}")
        for ln in content.get("lines", []):
            key = ln.get("speaker") if ln.get("speaker") in CHARACTERS else "plana"
            info = CHARACTERS[key]
            ln["speaker_key"] = key
            ln["voice"] = info["voice"]
            ln["name_zh"] = info["name_zh"]
            ln["name_ja"] = info["name_ja"]
        r["content"] = content
        return r
    finally:
        con.close()


def _vocab_pool(con, level: str) -> list[dict]:
    return _rows(
        con,
        "SELECT id, word, reading, romaji, pitch, pos_zh, meanings_zh, examples FROM vocab "
        "WHERE level=? AND length(meanings_zh)>0 AND reading IS NOT NULL AND reading!=''",
        (level,),
    )


def _meaning_parts(s: str) -> frozenset[str]:
    return frozenset(p.strip() for p in re.split(r"[；;，,、/]", s or "") if p.strip())


def _similar_meaning(a: str, b: str) -> bool:
    """释义相近：整串互为子串，或任一释义片段相同（词序/标点不同也算，如「那边；那里」和「那里；那边」）。"""
    a, b = (a or "").strip("；; "), (b or "").strip("；; ")
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    return bool(_meaning_parts(a) & _meaning_parts(b))


def _has_kanji(s: str) -> bool:
    return bool(re.search(r"[一-鿿]", s or ""))


def _build_quiz_questions(targets: list[dict], pool: list[dict], count: int, rng: random.Random) -> list[dict]:
    """从 targets 里取词生成选择题，干扰项从 pool 里挑。"""
    questions = []
    used_words = set()
    for r in targets:
        if len(questions) >= count:
            break
        if r["word"] in used_words:
            continue
        can_reading = _has_kanji(r["word"]) and r["word"] != r["reading"]
        modes = ["w2m", "m2w"] + (["w2r"] if can_reading else [])
        rng.shuffle(modes)
        for qmode in modes:
            if qmode == "w2m":
                opts = [r["meanings_zh"]]
                for o in pool:
                    if len(opts) >= 4:
                        break
                    if not _similar_meaning(o["meanings_zh"], r["meanings_zh"]) and \
                            not any(_similar_meaning(o["meanings_zh"], x) for x in opts):
                        opts.append(o["meanings_zh"])
                if len(opts) < 4:
                    continue
                # 假名词不重复显示读音
                if r["word"] == r["reading"]:
                    q = f"「{r['word']}」的意思是？"
                else:
                    q = f"「{r['word']}」（{r['reading']}）的意思是？"
                audio = r["word"]
            elif qmode == "m2w":
                opts = [r["word"]]
                for o in pool:
                    if len(opts) >= 4:
                        break
                    if o["word"] != r["word"] and o["word"] not in opts and \
                            not _similar_meaning(o["meanings_zh"], r["meanings_zh"]):
                        opts.append(o["word"])
                if len(opts) < 4:
                    continue
                q = f"「{r['meanings_zh']}」对应的日语是？"
                audio = ""
            else:  # w2r：词→读音（只考含汉字的词；同音词不影响）
                opts = [r["reading"]]
                for o in pool:
                    if len(opts) >= 4:
                        break
                    rd = o["reading"]
                    if rd != r["reading"] and rd not in opts:
                        opts.append(rd)
                if len(opts) < 4:
                    continue
                q = f"「{r['word']}」的读音是？"
                audio = ""  # 不能播发音，否则直接泄露答案
            answer = opts[0]
            rest = opts[1:]
            rng.shuffle(rest)
            choices = [answer] + rest
            rng.shuffle(choices)
            questions.append({
                "q": q, "choices": choices, "answer": choices.index(answer),
                "audio": audio, "word": r["word"], "reading": r["reading"],
                "meaning_zh": r["meanings_zh"], "pos_zh": r.get("pos_zh") or "",
                "mode": qmode, "card_id": r.get("card_id"),
            })
            used_words.add(r["word"])
            break
    return questions


@app.get("/api/quiz")
def quiz(level: str = "N5", count: int = 8, mode: str = "random"):
    """选择题：词→义 / 义→词 / 词→读音（仅含汉字词）混合。

    mode=today：只考今日学习队列里的词（到期复习 + 今日新词）；
    mode=random：该等级随机出题。
    """
    con = _db()
    try:
        pool = _vocab_pool(con, level)
        if mode == "today":
            targets = srs.today_queue(con, level=level, limit=max(count * 2, 20))
        else:
            targets = pool
            for r in targets:
                r["card_id"] = srs.find_card(con, r["id"])
    finally:
        con.close()
    if len(pool) < 8:
        raise HTTPException(400, "词库不足")
    if mode == "today" and not targets:
        return {"level": level, "mode": mode, "items": []}
    rng = random.Random()
    rng.shuffle(targets)
    targets = [r for r in targets if r["word"] and r["reading"]]
    questions = _build_quiz_questions(targets, pool, count, rng)
    return {"level": level, "mode": mode, "items": questions}


@app.get("/api/flashcards")
def flashcards(level: str = "N5", count: int = 20):
    """随机闪卡。"""
    con = _db()
    try:
        rows = _rows(
            con,
            "SELECT id, word, reading, romaji, pitch, pos_zh, meanings_zh, examples FROM vocab "
            "WHERE level=? AND length(meanings_zh)>0 ORDER BY RANDOM() LIMIT ?",
            (level, count),
        )
    finally:
        con.close()
    for r in rows:
        r["examples"] = _json_field(r, "examples") or []
    return {"level": level, "items": rows}


@app.get("/api/dictation")
def dictation(level: str = "N5", count: int = 8, mode: str = "random"):
    """听写：给出读音音频文本与检查用的读音/罗马音。

    mode=today：只考今日学习队列里的词；mode=random：随机。
    """
    con = _db()
    try:
        if mode == "today":
            queue = srs.today_queue(con, level=level, limit=max(count * 3, 30))
            rows = []
            seen = set()
            for r in queue:
                reading = r.get("reading") or ""
                if not (3 <= len(reading) <= 8) or not re.search(r"[ぁ-ん]", reading):
                    continue
                if reading in seen:
                    continue
                seen.add(reading)
                rows.append({
                    "word": r["word"], "reading": reading, "romaji": r.get("romaji"),
                    "meanings_zh": r["meanings_zh"], "card_id": r["card_id"],
                })
            rng = random.Random()
            rng.shuffle(rows)
            rows = rows[:count]
        else:
            rows = _rows(
                con,
                """SELECT v.id, v.word, v.reading, v.romaji, v.meanings_zh
                   FROM vocab v
                   WHERE v.level=? AND length(v.meanings_zh)>0 AND length(v.reading) BETWEEN 3 AND 8
                     AND v.reading GLOB '*[ぁ-ん]*'
                     AND v.id = (SELECT MIN(v2.id) FROM vocab v2 WHERE v2.reading=v.reading AND v2.level=?)
                   ORDER BY RANDOM() LIMIT ?""",
                (level, level, count),
            )
            for r in rows:
                r["card_id"] = srs.find_card(con, r["id"])
                r.pop("id", None)
    finally:
        con.close()
    return {"level": level, "mode": mode, "items": rows}


@app.get("/api/particles")
def particles(level: str = "N5", count: int = 8):
    """助词填空：从例句里挖掉一个助词。"""
    con = _db()
    try:
        rows = _rows(
            con,
            "SELECT word, examples FROM vocab WHERE level = ? AND examples IS NOT NULL",
            (level,),
        )
    finally:
        con.close()
    rng = random.Random()
    rng.shuffle(rows)
    pat = re.compile(r"([一-鿿぀-ヿー])(は|が|を|に|で|と|も|へ|の)(?=[一-鿿぀-ヿー])")
    items = []
    seen = set()
    for r in rows:
        if len(items) >= count:
            break
        try:
            exs = json.loads(r["examples"] or "[]")
        except Exception:
            continue
        for ex in exs:
            ja = (ex.get("ja") or "").strip()
            zh = (ex.get("zh") or "").strip()
            if not (4 <= len(ja) <= 18):
                continue
            if ja in seen:
                continue
            matches = [
                m for m in pat.finditer(ja)
                # 跳过相邻助词（では・には・のは・のに・でも 等），避免挖空歧义
                if not (m.start(2) > 0 and ja[m.start(2) - 1] in PARTICLES)
                and not (m.end(2) < len(ja) and ja[m.end(2)] in PARTICLES)
                # 跳过 この/その/あの/どの 这类指示词里的「の」
                and not (m.group(2) == "の" and m.start(2) > 0 and ja[m.start(2) - 1] in "こそあど")
            ]
            if not matches:
                continue
            # 优先选语义不易两可的助词（を・に・で・と・へ・の・も），没有再选 は/が
            core = [m for m in matches if m.group(2) not in "はが"]
            m = rng.choice(core or matches)
            particle = m.group(2)
            blanked = ja[: m.start(2)] + "（　）" + ja[m.end(2):]
            wrong = rng.sample([p for p in PARTICLES if p != particle], 3)
            choices = [particle] + wrong
            rng.shuffle(choices)
            items.append({
                "sentence": blanked, "answer": particle, "choices": choices,
                "zh": zh, "full": ja, "word": r["word"],
            })
            seen.add(ja)
            break
    return {"items": items}


@app.get("/api/audio")
def audio(text: str, voice: str = ""):
    if not text.strip():
        raise HTTPException(400, "empty text")
    if len(text) > 300:
        raise HTTPException(400, "text too long")
    try:
        path = tts.synthesize_cached(text, voice)
    except Exception as e:
        raise HTTPException(503, f"语音合成失败：{e}")
    return FileResponse(path, media_type="audio/wav")


# ── 学习引擎（SRS） ────────────────────────────────────────────────────────

class ReviewReq(BaseModel):
    card_id: int
    rating: int  # 1=Again 2=Hard 3=Good 4=Easy


@app.get("/api/study/today")
def study_today(level: str = "N5"):
    con = _db()
    try:
        return srs.today_summary(con, level)
    finally:
        con.close()


@app.get("/api/study/cards")
def study_cards(mode: str = "review", level: str = "N5", limit: int = 20, type: str = "vocab"):
    item_type = "grammar" if type == "grammar" else "vocab"
    con = _db()
    try:
        if mode == "new":
            items = srs.assign_new_cards(con, level=level, n=limit, item_type=item_type)
        else:
            items = srs.due_cards(con, level=level, limit=limit, item_type=item_type)
        for it in items:
            it["kind"] = "new" if mode == "new" else "review"
        return {"mode": mode, "type": item_type, "level": level, "items": items}
    finally:
        con.close()


@app.post("/api/study/review")
def study_review(req: ReviewReq):
    con = _db()
    try:
        return srs.review_card(con, req.card_id, req.rating)
    finally:
        con.close()


@app.get("/api/today/items")
def today_items(level: str = "N5", type: str = "vocab", limit: int = 300):
    """回顾：今天学过的内容（今日新引入 + 今日复习过），只读。"""
    item_type = "grammar" if type == "grammar" else "vocab"
    con = _db()
    try:
        items = srs.today_studied(con, level=level, item_type=item_type, limit=limit)
        return {"level": level, "type": item_type, "items": items}
    finally:
        con.close()


@app.post("/api/study/reset")
def study_reset():
    con = _db()
    try:
        srs.reset(con)
        user_progress.reset(con)
        return {"ok": True}
    finally:
        con.close()


@app.get("/api/progress/stats")
def progress_stats():
    con = _db()
    try:
        return srs.stats(con)
    finally:
        con.close()


# ── 学习进度（XP / 连续打卡 / 小剧场通关 / 错题本） ─────────────────────────

class XpReq(BaseModel):
    delta: int


class AnswerReq(BaseModel):
    ok: bool
    mistake: dict | None = None


class LessonReq(BaseModel):
    slug: str


class MistakeReq(BaseModel):
    key: str
    title: str = ""
    detail: str = ""


class DailyReq(BaseModel):
    done: bool = True


class ImportReq(BaseModel):
    data: dict


@app.get("/api/progress")
def progress_get():
    con = _db()
    try:
        return user_progress.get_progress(con)
    finally:
        con.close()


@app.post("/api/progress/xp")
def progress_add_xp(req: XpReq):
    con = _db()
    try:
        return {"xp": user_progress.add_xp(con, req.delta)}
    finally:
        con.close()


@app.post("/api/progress/answer")
def progress_answer(req: AnswerReq):
    con = _db()
    try:
        return user_progress.record_answer(con, req.ok, req.mistake)
    finally:
        con.close()


@app.post("/api/progress/lesson")
def progress_lesson(req: LessonReq):
    con = _db()
    try:
        return user_progress.mark_lesson(con, req.slug)
    finally:
        con.close()


@app.post("/api/progress/mistake")
def progress_add_mistake(req: MistakeReq):
    con = _db()
    try:
        user_progress.add_mistake(con, req.key, req.title, req.detail)
        return user_progress.get_progress(con)
    finally:
        con.close()


@app.delete("/api/progress/mistake")
def progress_remove_mistake(key: str):
    con = _db()
    try:
        user_progress.remove_mistake(con, key)
        return user_progress.get_progress(con)
    finally:
        con.close()


@app.post("/api/progress/mistakes/clear")
def progress_clear_mistakes():
    con = _db()
    try:
        user_progress.clear_mistakes(con)
        return {"ok": True}
    finally:
        con.close()


@app.post("/api/progress/daily")
def progress_daily(req: DailyReq):
    con = _db()
    try:
        return user_progress.set_daily_done(con, req.done)
    finally:
        con.close()


@app.post("/api/progress/import")
def progress_import(req: ImportReq):
    con = _db()
    try:
        return user_progress.import_progress(con, req.data)
    finally:
        con.close()


# ── 每日日常清单（首页勾选） ────────────────────────────────────────────────

class DailyTaskReq(BaseModel):
    task: str
    cur: int | None = None
    total: int | None = None


def _daily_defaults(con, level: str) -> dict[str, dict]:
    """没有本地进度记录时，按当前等级和 SRS 状态估算各日常今日的计划数量（只读，不建卡）。"""
    daily_v = srs.get_daily_new(con, "vocab")
    daily_g = srs.get_daily_new(con, "grammar")

    def new_queue(item_type: str, daily: int, n_cap: int) -> int:
        table = "grammar" if item_type == "grammar" else "vocab"
        start, end = srs._day_bounds_utc()
        today_new = con.execute(
            f"SELECT COUNT(*) FROM card c JOIN {table} t ON t.id=c.item_id "
            "WHERE c.item_type=? AND c.created_at >= ? AND c.created_at < ? AND t.level=?",
            (item_type, start, end, level),
        ).fetchone()[0]
        if item_type == "grammar":
            pool = con.execute(
                "SELECT COUNT(*) FROM grammar g WHERE g.level=? AND length(g.meaning_zh)>0 "
                "AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='grammar' AND c.item_id=g.id)",
                (level,),
            ).fetchone()[0]
        else:
            pool = con.execute(
                "SELECT COUNT(*) FROM vocab v WHERE v.level=? AND length(v.meanings_zh)>0 "
                "AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='vocab' AND c.item_id=v.id)",
                (level,),
            ).fetchone()[0]
        quota = max(0, daily - srs._new_assigned_today(con, level, item_type))
        return min(n_cap, min(today_new, n_cap) + min(quota, pool))

    v_due = srs.due_count(con, level, "vocab")
    g_due = srs.due_count(con, level, "grammar")
    v_newq = new_queue("vocab", daily_v, daily_v)
    g_newq = new_queue("grammar", daily_g, daily_g)
    dq = srs.get_daily_count(con, "quiz")
    dgq = srs.get_daily_count(con, "grammar_quiz")
    dd = srs.get_daily_count(con, "dictation")
    # 今日练习（单词测验/语法测验/听写）的队列上限分别是 20 / 20 / 30
    v_quiz_new = new_queue("vocab", daily_v, 20)
    g_quiz_new = new_queue("grammar", daily_g, 20)
    v_targets = min(v_due, 20) + v_quiz_new
    g_targets = min(g_due, 20) + g_quiz_new

    due_rows = srs.due_cards(con, level=level, limit=30)
    unrev_rows = srs._unreviewed_new(con, level, 30, "vocab")
    quota_v = max(0, daily_v - srs._new_assigned_today(con, level, "vocab"))
    take = max(0, min(30 - len(unrev_rows), quota_v))
    pool_rows = _rows(
        con,
        "SELECT reading FROM vocab v WHERE v.level=? AND length(v.meanings_zh)>0 "
        "AND NOT EXISTS (SELECT 1 FROM card c WHERE c.item_type='vocab' AND c.item_id=v.id) "
        "ORDER BY v.id LIMIT ?",
        (level, take),
    ) if take > 0 else []
    readings = set()
    for r in list(due_rows) + list(unrev_rows) + list(pool_rows):
        rd = r.get("reading") or ""
        if 3 <= len(rd) <= 8 and re.search(r"[ぁ-ん]", rd):
            readings.add(rd)
    dict_total = min(dd, len(readings))

    return {
        "vocab_card": {"total": v_newq, "done_if_zero": True},
        "vocab_review": {"total": min(v_due, 20), "done_if_zero": True},
        "vocab_quiz": {"total": min(dq, v_targets), "done_if_zero": True},
        "grammar_card": {"total": g_newq, "done_if_zero": True},
        "grammar_review": {"total": min(g_due, 20), "done_if_zero": True},
        "grammar_quiz": {"total": min(dgq, g_targets), "done_if_zero": True},
        "dictation": {"total": dict_total, "done_if_zero": True},
    }


@app.get("/api/daily/today")
def daily_today(level: str = "N5"):
    con = _db()
    try:
        tasks = user_progress.today_tasks(con)
        defaults = _daily_defaults(con, level)
        for t in tasks:
            d = defaults.get(t["task"], {})
            total = d.get("total", 0)
            if t["done"]:
                if t["progress"] is None and total <= 0:
                    t["progress"] = {"cur": 0, "total": 0}
                continue
            prog = t["progress"]
            if prog and prog.get("total", 0) <= 0:
                prog = None
                t["progress"] = None
            if prog is None:
                if d.get("done_if_zero") and total <= 0:
                    t["done"] = True
                    t["progress"] = {"cur": 0, "total": 0}
                elif total > 0:
                    t["progress"] = {"cur": 0, "total": total}
        return {"tasks": tasks}
    finally:
        con.close()


@app.post("/api/daily/done")
def daily_done(req: DailyTaskReq):
    if req.task not in user_progress.TASK_LABELS:
        raise HTTPException(400, "未知日常任务")
    con = _db()
    try:
        return user_progress.mark_task_done(con, req.task, req.cur, req.total)
    finally:
        con.close()


@app.post("/api/daily/progress")
def daily_progress(req: DailyTaskReq):
    if req.task not in user_progress.TASK_LABELS:
        raise HTTPException(400, "未知日常任务")
    if req.cur is None or req.total is None:
        raise HTTPException(400, "缺少进度")
    con = _db()
    try:
        return user_progress.mark_task_progress(con, req.task, req.cur, req.total)
    finally:
        con.close()


# ── 今日学习会话存档（服务端副本：清站点数据 / 换浏览器后也能恢复当天会话） ──

class SessionPutReq(BaseModel):
    name: str
    session: dict


@app.get("/api/sessions")
def sessions_list():
    con = _db()
    try:
        today = date.today().isoformat()
        rows = con.execute("SELECT name, payload FROM study_session WHERE day=?", (today,)).fetchall()
        # 顺手清掉 7 天前的旧会话
        old = date.fromordinal(date.today().toordinal() - 7).isoformat()
        con.execute("DELETE FROM study_session WHERE day < ?", (old,))
        con.commit()
        out = {}
        for r in rows:
            try:
                out[r["name"]] = json.loads(r["payload"])
            except Exception:
                pass
        return {"sessions": out}
    finally:
        con.close()


@app.put("/api/session")
def session_put(req: SessionPutReq):
    day = str(req.session.get("d") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(400, "缺少日期")
    name = req.name[:120]
    con = _db()
    try:
        con.execute(
            "INSERT INTO study_session(name, day, payload, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET day=excluded.day, payload=excluded.payload, updated_at=excluded.updated_at",
            (name, day, json.dumps(req.session, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
        )
        con.commit()
        return {"ok": True}
    finally:
        con.close()


@app.delete("/api/session")
def session_delete(name: str):
    # 不直接删行，而是留下“已清除”标记（payload=null）：其它浏览器刷新时会同步清掉本地缓存
    con = _db()
    try:
        today = date.today().isoformat()
        con.execute(
            "INSERT INTO study_session(name, day, payload, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET day=excluded.day, payload=excluded.payload, updated_at=excluded.updated_at",
            (name[:120], today, "null", datetime.now(timezone.utc).isoformat()),
        )
        con.commit()
        return {"ok": True}
    finally:
        con.close()


# ── 设置（服务端配置） ──────────────────────────────────────────────────────

class SettingsReq(BaseModel):
    daily_new: int | None = None
    daily_new_grammar: int | None = None
    daily_quiz: int | None = None
    daily_grammar_quiz: int | None = None
    daily_dictation: int | None = None
    chat_context: int | None = None


@app.get("/api/settings")
def get_settings():
    con = _db()
    try:
        return {
            "daily_new": srs.get_daily_new(con),
            "daily_new_grammar": srs.get_daily_new(con, "grammar"),
            "daily_quiz": srs.get_daily_count(con, "quiz"),
            "daily_grammar_quiz": srs.get_daily_count(con, "grammar_quiz"),
            "daily_dictation": srs.get_daily_count(con, "dictation"),
            "chat_context": chat.get_chat_context(con),
        }
    finally:
        con.close()


@app.post("/api/settings")
def set_settings(req: SettingsReq):
    con = _db()
    try:
        if req.daily_new is not None:
            srs.set_daily_new(con, req.daily_new)
        if req.daily_new_grammar is not None:
            srs.set_daily_new(con, req.daily_new_grammar, "grammar")
        if req.daily_quiz is not None:
            srs.set_daily_count(con, "quiz", req.daily_quiz)
        if req.daily_grammar_quiz is not None:
            srs.set_daily_count(con, "grammar_quiz", req.daily_grammar_quiz)
        if req.daily_dictation is not None:
            srs.set_daily_count(con, "dictation", req.daily_dictation)
        if req.chat_context is not None:
            chat.set_chat_context(con, req.chat_context)
        return {
            "daily_new": srs.get_daily_new(con),
            "daily_new_grammar": srs.get_daily_new(con, "grammar"),
            "daily_quiz": srs.get_daily_count(con, "quiz"),
            "daily_grammar_quiz": srs.get_daily_count(con, "grammar_quiz"),
            "daily_dictation": srs.get_daily_count(con, "dictation"),
            "chat_context": chat.get_chat_context(con),
        }
    finally:
        con.close()


# ── 学习阶段与晋级考核 ──────────────────────────────────────────────────────

class ExamReq(BaseModel):
    level: str
    correct: int
    total: int


@app.get("/api/entry-test")
def entry_test():
    """入门班结课测试（40 选择题 + 10 翻译题）。"""
    con = _db()
    try:
        rows = _rows(con, "SELECT * FROM entry_question ORDER BY ord")
        items = []
        for r in rows:
            items.append({
                "ord": r["ord"], "section": r["section"], "section_label": r["section_label"],
                "kind": r["kind"], "q": r["prompt"],
                "choices": json.loads(r["choices"]) if r["choices"] else [],
                "answer": r["answer"], "answer_text": r["answer_text"] or "",
                "explanation": r["explanation"] or "",
            })
        return {"items": items}
    finally:
        con.close()


@app.get("/api/stages")
def stages_list():
    con = _db()
    try:
        return {"stages": stages.list_stages(con)}
    finally:
        con.close()


def _sample_exam_section(con, level: str, section: str, want: int) -> list[dict]:
    rows = _rows(
        con,
        "SELECT * FROM exam_question WHERE level=? AND section=? ORDER BY RANDOM() LIMIT ?",
        (level, section, max(want * 5, 25)),
    )
    picked, seen_passages = [], set()
    for r in rows:
        if len(picked) >= want:
            break
        if section == "reading":
            p = r.get("passage") or ""
            if not p or p in seen_passages:
                continue
            seen_passages.add(p)
        picked.append(r)
    return picked


def _build_stage_exam(con, level: str) -> list[dict]:
    """综合晋级考核：优先用真题题库（文字・語彙 / 文法 / 読解），不足时退回词库生成。"""
    bank = con.execute("SELECT COUNT(*) FROM exam_question WHERE level=?", (level,)).fetchone()[0]
    if bank >= 12:
        chosen: list[tuple[str, dict]] = []
        for section, want in stages.EXAM_PLAN:
            chosen += [(section, r) for r in _sample_exam_section(con, level, section, want)]
        used_ids = {r["id"] for _, r in chosen}
        short = stages.EXAM_COUNT - len(chosen)
        if short > 0:
            extras = _rows(
                con,
                "SELECT * FROM exam_question WHERE level=? AND section IN ('vocabulary','grammar') "
                "ORDER BY RANDOM() LIMIT ?",
                (level, short * 4),
            )
            for r in extras:
                if short <= 0:
                    break
                if r["id"] in used_ids:
                    continue
                used_ids.add(r["id"])
                chosen.append((r["section"], r))
                short -= 1
        order = {"vocabulary": 0, "grammar": 1, "reading": 2}
        chosen.sort(key=lambda x: order.get(x[0], 9))
        items = []
        for section, r in chosen:
            try:
                choices = json.loads(r["choices"])
            except Exception:
                continue
            items.append({
                "section": section,
                "section_label": stages.SECTION_LABELS.get(section, section),
                "q": r["prompt"],
                "passage": r["passage"] or "",
                "choices": choices,
                "answer": r["answer"],
                "explanation": r.get("explanation") or "",
                "audio": "",
                "word": "",
                "reading": "",
                "meaning_zh": "",
                "card_id": None,
            })
        return items

    # 没有题库时：用词库自动生成选择题
    pool = _vocab_pool(con, level)
    rng = random.Random()
    targets = pool[:]
    rng.shuffle(targets)
    questions = _build_quiz_questions(targets, pool, stages.EXAM_COUNT, rng)
    for q in questions:
        q["card_id"] = None  # 考核不影响 SRS 进度
        q["section"] = "vocabulary"
        q["section_label"] = stages.SECTION_LABELS["vocabulary"]
        q["passage"] = ""
        q["explanation"] = ""
    return questions


@app.get("/api/stages/exam")
def stage_exam(level: str = "N5"):
    con = _db()
    try:
        cur = stages.get_stage(con, level)
        if not cur:
            raise HTTPException(400, f"未知等级：{level}")
        if not cur["exam_ready"]:
            raise HTTPException(400, "该阶段还不能参加晋级考核")
        items = _build_stage_exam(con, level)
    finally:
        con.close()
    if not items:
        raise HTTPException(400, "题库不足，无法生成考核")
    return {"level": level, "count": len(items), "items": items}


@app.post("/api/stages/submit")
def stages_submit(req: ExamReq):
    con = _db()
    try:
        try:
            return stages.submit_exam(con, req.level, req.correct, req.total)
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        con.close()


# ── 角色对话学习 ────────────────────────────────────────────────────────────

class ChatReq(BaseModel):
    character: str = "plana"
    level: str = "N5"
    message: str


@app.get("/api/chat")
def chat_history(character: str = "plana"):
    if character not in chat.CHARACTERS:
        raise HTTPException(400, f"未知角色：{character}")
    con = _db()
    try:
        return {
            "character": character,
            "characters": [{"id": k, **v} for k, v in chat.CHARACTERS.items()],
            "levels": chat.LEVELS,
            "messages": chat.list_messages(con, character),
        }
    finally:
        con.close()


def _context_overflow_msg(e: LLMError) -> str | None:
    """识别「上下文超长」类错误，给出可操作的提示。"""
    msg = str(e).lower()
    if any(k in msg for k in ("context", "maximum", "too long", "token")):
        return "上下文过长，请在设置里调低相关轮数/数量，或删除部分记录后再试"
    return None


@app.post("/api/chat")
def chat_send(req: ChatReq):
    con = _db()
    try:
        try:
            return chat.send(con, req.character, req.level, req.message)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except LLMError as e:
            hint = _context_overflow_msg(e)
            if hint:
                raise HTTPException(400, "对话上下文过长，请到设置里调低「对话上下文」轮数，或删除部分聊天记录后再试")
            raise HTTPException(503, f"对话服务暂时不可用：{e}")
    finally:
        con.close()


@app.delete("/api/chat")
def chat_clear(character: str = ""):
    con = _db()
    try:
        return {"deleted": chat.clear_messages(con, character or None)}
    finally:
        con.close()


# ── 全局提问 ────────────────────────────────────────────────────────────────

class AskReq(BaseModel):
    context: str = ""
    question: str = ""
    ref: str = ""


_ASK_SYSTEM = (
    "你是一名耐心的日语学习助教。学生正在看某个学习内容，会就「这里为什么是这样」"
    "提出具体问题。请：\n"
    "1. 只用中文回答（除非学生要求日语），直接、清楚地解释原因、用法、区别，必要时举简单例句。\n"
    "2. 结合学生提供的「正在看的内容」来回答，不要泛泛而谈。\n"
    "3. 例句可以给日语，但讲解部分必须用中文。\n"
    "4. 只回答学生的问题，不要输出任何格式说明、不要复述「正在看的内容」。"
)


def _lesson_ask_context(content: dict, title: str = "", level: str = "") -> str:
    """把小剧场课程内容整理成给 LLM 看的文本。"""
    parts = []
    head = f"小剧场《{title}》" + (f"（等级 {level}）" if level else "")
    parts.append(head)
    if content.get("scene"):
        parts.append(f"场景：{content['scene']}")
    if content.get("key_sentence"):
        ks = str(content["key_sentence"])
        if content.get("key_sentence_zh"):
            ks += f"（{content['key_sentence_zh']}）"
        parts.append(f"核心句型：{ks}")
    lines = content.get("lines") or []
    if lines:
        parts.append("台词：")
        for ln in lines:
            if not isinstance(ln, dict):
                continue
            name = ln.get("name_zh") or ln.get("name_ja") or ln.get("speaker") or ""
            ja = str(ln.get("ja") or "")
            zh = str(ln.get("zh") or "")
            parts.append(f"  {name}：{ja}" + (f"（{zh}）" if zh else ""))
    vocab = content.get("vocab") or []
    if vocab:
        parts.append("词汇：")
        for v in vocab:
            if not isinstance(v, dict):
                continue
            w = str(v.get("word") or "")
            rd = str(v.get("reading") or "")
            m = str(v.get("meaning") or v.get("meaning_zh") or "")
            parts.append(f"  {w}" + (f"（{rd}）" if rd else "") + (f" ＝ {m}" if m else ""))
    grammar = content.get("grammar")
    grams = grammar if isinstance(grammar, list) else ([grammar] if isinstance(grammar, dict) else [])
    if grams:
        parts.append("语法：")
        for g in grams:
            if not isinstance(g, dict):
                continue
            title_g = g.get("title") or g.get("pattern") or ""
            pattern = g.get("pattern") or ""
            expl = g.get("explanation") or "；".join(str(x) for x in [g.get("formation"), g.get("tip")] if x) or ""
            parts.append(f"  {title_g}" + (f"（{pattern}）" if pattern else ""))
            if expl:
                parts.append(f"    讲解：{expl}")
            for e in (g.get("examples") or [])[:3]:
                if not isinstance(e, dict):
                    continue
                ja = str(e.get("ja") or "")
                zh = str(e.get("zh") or "")
                parts.append(f"    例：{ja}" + (f"（{zh}）" if zh else ""))
    return "\n".join(parts)


def _textbook_ask_context(content: dict, title: str = "", level: str = "") -> str:
    """把课本一课内容整理成给 LLM 看的文本。"""
    parts = [f"课本《{title}》" + (f"（{level}）" if level else "")]
    ks = content.get("key_sentences") or []
    if ks:
        parts.append("基本句型：")
        for x in ks:
            if not isinstance(x, dict):
                continue
            ja = str(x.get("ja") or "")
            zh = str(x.get("zh") or "")
            parts.append(f"  {ja}" + (f"（{zh}）" if zh else ""))
    grammar = content.get("grammar") or []
    if grammar:
        parts.append("语法：")
        for g in grammar:
            if not isinstance(g, dict):
                continue
            pattern = g.get("pattern") or ""
            expl = g.get("explanation") or ""
            parts.append(f"  {pattern}")
            if expl:
                parts.append(f"    讲解：{expl}")
            for e in (g.get("examples") or [])[:3]:
                if not isinstance(e, dict):
                    continue
                ja = str(e.get("ja") or "")
                zh = str(e.get("zh") or "")
                parts.append(f"    例：{ja}" + (f"（{zh}）" if zh else ""))
    vocab = content.get("vocab") or []
    if vocab:
        parts.append("词汇：")
        for v in vocab:
            if not isinstance(v, dict):
                continue
            w = str(v.get("word") or "")
            rd = str(v.get("reading") or "")
            m = str(v.get("meaning") or "")
            parts.append(f"  {w}" + (f"（{rd}）" if rd else "") + (f" ＝ {m}" if m else ""))
    dialogue = content.get("dialogue") or []
    if dialogue:
        parts.append("会话：")
        for x in dialogue:
            if not isinstance(x, dict):
                continue
            sp = str(x.get("speaker") or "")
            ja = str(x.get("ja") or "")
            zh = str(x.get("zh") or "")
            parts.append(f"  {sp}：{ja}" + (f"（{zh}）" if zh else ""))
    return "\n".join(parts)


def _ask_ref_context(con, ref: str) -> str:
    """按引用补全提问上下文（lesson:<slug> / textbook:<book>:<no> 等）。"""
    if not ref or ":" not in ref:
        return ""
    kind, _, key = ref.partition(":")
    if kind == "lesson":
        row = con.execute("SELECT title, level, content FROM lesson WHERE slug=?", (key,)).fetchone()
        if not row:
            return ""
        try:
            content = json.loads(row["content"] or "{}")
        except Exception:
            content = {}
        if not isinstance(content, dict):
            content = {}
        return _lesson_ask_context(content, row["title"] or "", row["level"] or "")
    if kind == "textbook":
        parts = key.split(":")
        if len(parts) != 2:
            return ""
        book, no_str = parts
        try:
            no = int(no_str)
        except ValueError:
            return ""
        row = con.execute(
            "SELECT title, level, content FROM textbook_lesson WHERE book=? AND lesson_no=?",
            (book, no),
        ).fetchone()
        if not row:
            return ""
        try:
            content = json.loads(row["content"] or "{}")
        except Exception:
            content = {}
        if not isinstance(content, dict):
            content = {}
        return _textbook_ask_context(content, row["title"] or "", row["level"] or "")
    return ""


@app.post("/api/ask")
def ask_question(req: AskReq):
    question = (req.question or "").strip()
    if not question:
        raise HTTPException(400, "问题不能为空")
    if len(question) > 2000:
        raise HTTPException(400, "问题太长了")
    context = (req.context or "").strip()
    ref_context = ""
    if req.ref:
        con = _db()
        try:
            ref_context = _ask_ref_context(con, req.ref)
        finally:
            con.close()
    full = "\n\n".join(x for x in [context, ref_context] if x)
    msgs = [{"role": "system", "content": _ASK_SYSTEM}]
    if full:
        msgs.append({"role": "user", "content": f"我正在看的内容：\n{full}\n\n我的问题：{question}"})
    else:
        msgs.append({"role": "user", "content": question})
    try:
        answer = (LLMClient().chat(msgs, temperature=0.4, max_tokens=900) or "").strip()
    except LLMError as e:
        hint = _context_overflow_msg(e)
        if hint:
            raise HTTPException(400, "提问内容过长，请换个更短的问题或选择更小的上下文范围")
        raise HTTPException(503, f"提问服务暂时不可用：{e}")
    if not answer:
        raise HTTPException(502, "模型没有返回内容")
    return {"answer": answer}


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


def main() -> None:
    import uvicorn

    cfg = load_config()
    uvicorn.run(app, host=cfg.app.host, port=cfg.app.port, log_level="info")


if __name__ == "__main__":
    main()
