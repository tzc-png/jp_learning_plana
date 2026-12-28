"""SQLite 数据库连接与 schema。"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .config import load_config

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS kana (
    id INTEGER PRIMARY KEY,
    hiragana TEXT NOT NULL,
    katakana TEXT NOT NULL,
    romaji TEXT NOT NULL,
    category TEXT NOT NULL,      -- basic / dakuten / handakuten / yoon
    row TEXT,
    col TEXT,
    voiced_of TEXT
);

CREATE TABLE IF NOT EXISTS vocab (
    id INTEGER PRIMARY KEY,
    level TEXT NOT NULL,
    word TEXT NOT NULL,
    reading TEXT,
    romaji TEXT,
    pitch TEXT,
    pos TEXT,                    -- JSON array
    meanings_en TEXT,            -- JSON array
    meanings_zh TEXT,
    examples TEXT,               -- JSON [{ja, furigana, en, zh?}]
    jmdict_id TEXT,
    source TEXT,
    UNIQUE(level, word, reading)
);
CREATE INDEX IF NOT EXISTS idx_vocab_word ON vocab(word);
CREATE INDEX IF NOT EXISTS idx_vocab_reading ON vocab(reading);

CREATE TABLE IF NOT EXISTS kanji (
    character TEXT PRIMARY KEY,
    level TEXT,
    strokes INTEGER,
    grade INTEGER,
    freq INTEGER,
    radical TEXT,
    onyomi TEXT,
    kunyomi TEXT,
    meanings_en TEXT,
    words TEXT
);
CREATE INDEX IF NOT EXISTS idx_kanji_level ON kanji(level);

CREATE TABLE IF NOT EXISTS grammar (
    id INTEGER PRIMARY KEY,
    gid TEXT UNIQUE,
    level TEXT,
    pattern TEXT,
    reading TEXT,
    romaji TEXT,
    meaning_en TEXT,
    meaning_zh TEXT,
    formation TEXT,
    explanation_zh TEXT,
    examples TEXT,               -- JSON [{ja, furigana, en, zh?}]
    tags TEXT,
    notes_en TEXT,
    source TEXT
);
CREATE INDEX IF NOT EXISTS idx_grammar_level ON grammar(level);

CREATE TABLE IF NOT EXISTS dict_entry (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    headword TEXT NOT NULL,
    reading TEXT,
    pitch TEXT,
    content_html TEXT,
    content_text TEXT,
    UNIQUE(source, headword, reading)
);
CREATE INDEX IF NOT EXISTS idx_dict_headword ON dict_entry(headword);
CREATE INDEX IF NOT EXISTS idx_dict_reading ON dict_entry(reading);
CREATE VIRTUAL TABLE IF NOT EXISTS dict_fts USING fts5(
    headword, reading, content_text,
    content='dict_entry', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS dict_ai AFTER INSERT ON dict_entry BEGIN
    INSERT INTO dict_fts(rowid, headword, reading, content_text)
    VALUES (new.id, new.headword, new.reading, new.content_text);
END;
CREATE TRIGGER IF NOT EXISTS dict_ad AFTER DELETE ON dict_entry BEGIN
    INSERT INTO dict_fts(dict_fts, rowid, headword, reading, content_text)
    VALUES ('delete', old.id, old.headword, old.reading, old.content_text);
END;
CREATE TRIGGER IF NOT EXISTS dict_au AFTER UPDATE ON dict_entry BEGIN
    INSERT INTO dict_fts(dict_fts, rowid, headword, reading, content_text)
    VALUES ('delete', old.id, old.headword, old.reading, old.content_text);
    INSERT INTO dict_fts(rowid, headword, reading, content_text)
    VALUES (new.id, new.headword, new.reading, new.content_text);
END;

CREATE TABLE IF NOT EXISTS phrase (
    id INTEGER PRIMARY KEY,
    ja TEXT NOT NULL,
    zh TEXT,
    category TEXT,
    source TEXT,
    UNIQUE(ja, zh)
);
CREATE INDEX IF NOT EXISTS idx_phrase_ja ON phrase(ja);

CREATE TABLE IF NOT EXISTS doc_note (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT,
    source TEXT,
    UNIQUE(title, source)
);

CREATE TABLE IF NOT EXISTS lesson (
    id INTEGER PRIMARY KEY,
    slug TEXT UNIQUE,
    title TEXT,
    subtitle TEXT,
    topic TEXT,
    level TEXT,
    mascot TEXT,
    content TEXT,               -- JSON: scene/lines/vocab/grammar/quiz
    order_no INTEGER,
    source TEXT
);

CREATE TABLE IF NOT EXISTS card (
    id INTEGER PRIMARY KEY,
    item_type TEXT NOT NULL DEFAULT 'vocab',
    item_id INTEGER NOT NULL,
    state INTEGER NOT NULL DEFAULT 1,   -- FSRS State: 1=Learning 2=Review 3=Relearning
    step INTEGER NOT NULL DEFAULT 0,
    stability REAL,
    difficulty REAL,
    due TEXT,
    last_review TEXT,
    created_at TEXT,
    UNIQUE(item_type, item_id)
);
CREATE INDEX IF NOT EXISTS idx_card_due ON card(due);

CREATE TABLE IF NOT EXISTS review_log (
    id INTEGER PRIMARY KEY,
    card_id INTEGER NOT NULL,
    rating INTEGER NOT NULL,            -- 1=Again 2=Hard 3=Good 4=Easy
    reviewed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_review_card ON review_log(card_id);

CREATE TABLE IF NOT EXISTS daily_log (
    date TEXT PRIMARY KEY,              -- YYYY-MM-DD
    new_cards INTEGER NOT NULL DEFAULT 0,
    review_cards INTEGER NOT NULL DEFAULT 0,
    studied INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS stage (
    level TEXT PRIMARY KEY,             -- N5..N1
    passed INTEGER NOT NULL DEFAULT 0,
    score REAL,
    passed_at TEXT
);

CREATE TABLE IF NOT EXISTS chat_message (
    id INTEGER PRIMARY KEY,
    character TEXT NOT NULL,            -- alona / plana / ibuki / alice / yuzu / seiya
    role TEXT NOT NULL,                 -- user / assistant
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_char ON chat_message(character, id);

CREATE TABLE IF NOT EXISTS exam_question (
    id INTEGER PRIMARY KEY,
    level TEXT NOT NULL,                -- N5..N1
    paper TEXT NOT NULL,                -- 试卷来源 id，如 n5-practice-1
    section TEXT NOT NULL,              -- vocabulary / grammar / reading
    prompt TEXT NOT NULL,
    passage TEXT,                       -- 読解文章（其他题型为空）
    instruction TEXT,                   -- 大题说明
    choices TEXT NOT NULL,              -- JSON 数组
    answer INTEGER NOT NULL,            -- 正确选项下标（0-based）
    explanation TEXT
);
CREATE INDEX IF NOT EXISTS idx_exam_level ON exam_question(level, section);

CREATE TABLE IF NOT EXISTS textbook_lesson (
    id INTEGER PRIMARY KEY,
    book TEXT NOT NULL,                 -- chu1 / chu2 / zhong1 / zhong2 / gao1 / gao2
    book_title TEXT NOT NULL,
    level TEXT NOT NULL,
    lesson_no INTEGER NOT NULL,
    title TEXT,
    start_page INTEGER,
    end_page INTEGER,
    content TEXT,                       -- JSON: key_sentences / vocab / grammar / dialogue
    UNIQUE(book, lesson_no)
);

CREATE TABLE IF NOT EXISTS entry_question (
    id INTEGER PRIMARY KEY,
    ord INTEGER NOT NULL,
    section TEXT NOT NULL,
    section_label TEXT NOT NULL,
    kind TEXT NOT NULL,                 -- choice / translate
    prompt TEXT NOT NULL,
    choices TEXT,                       -- JSON 数组（choice 题）
    answer INTEGER,                     -- 正确选项下标（choice 题）
    answer_text TEXT,                   -- 参考答案（translate 题）
    explanation TEXT
);

CREATE TABLE IF NOT EXISTS user_state (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS daily_task (
    date TEXT NOT NULL,
    task TEXT NOT NULL,
    done_at TEXT NOT NULL DEFAULT '',
    progress_cur INTEGER,
    progress_total INTEGER,
    PRIMARY KEY (date, task)
);

CREATE TABLE IF NOT EXISTS lesson_progress (
    slug TEXT PRIMARY KEY,
    done_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mistake (
    key TEXT PRIMARY KEY,
    title TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS study_session (
    name TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    payload TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    if db_path is None:
        # JP_DB_PATH 可临时指向一份数据库副本（测试/演练用，避免动到真数据）
        db_path = os.environ.get("JP_DB_PATH") or load_config().path(load_config().paths.db)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(card)")}
        if cols and "created_at" not in cols:
            con.execute("ALTER TABLE card ADD COLUMN created_at TEXT")
            con.commit()
        has_stage = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='stage'"
        ).fetchone()
        has_exam = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exam_question'"
        ).fetchone()
        has_progress = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lesson_progress'"
        ).fetchone()
        has_entry = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entry_question'"
        ).fetchone()
        has_task = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_task'"
        ).fetchone()
        has_textbook = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='textbook_lesson'"
        ).fetchone()
        has_session = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='study_session'"
        ).fetchone()
        if not has_stage or not has_exam or not has_progress or not has_entry or not has_task or not has_textbook or not has_session:
            con.executescript(SCHEMA)
            con.commit()
        tcols = {r[1] for r in con.execute("PRAGMA table_info(daily_task)")}
        if tcols and "progress_cur" not in tcols:
            con.execute("ALTER TABLE daily_task ADD COLUMN progress_cur INTEGER")
            con.execute("ALTER TABLE daily_task ADD COLUMN progress_total INTEGER")
            con.commit()
    except sqlite3.Error:
        pass
    return con


def init_db(db_path: str | Path | None = None) -> None:
    con = connect(db_path)
    try:
        con.executescript(SCHEMA)
        con.commit()
    finally:
        con.close()


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
