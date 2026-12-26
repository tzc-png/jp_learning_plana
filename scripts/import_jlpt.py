#!/usr/bin/env python3
"""导入 OpenJLPT（词汇/汉字/语法）并用 MOJi 词典补中文释义与音调。

来源：ai_data/raw/OpenJLPT-main/data/openjlpt.sqlite（CC BY-SA 4.0）
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402

SRC = ROOT / "ai_data" / "raw" / "OpenJLPT-main" / "data" / "openjlpt.sqlite"


def load_moji(con) -> tuple[dict[tuple[str, str], tuple[str, str]], dict[str, tuple[str, str]]]:
    by_pair: dict[tuple[str, str], tuple[str, str]] = {}
    by_word: dict[str, tuple[str, str]] = {}
    for r in con.execute("SELECT headword, reading, pitch, content_text FROM dict_entry WHERE source='moji'"):
        by_pair.setdefault((r["headword"], r["reading"]), (r["pitch"], r["content_text"]))
        by_word.setdefault(r["headword"], (r["pitch"], r["content_text"]))
    return by_pair, by_word


def zh_from_moji(content_text: str) -> tuple[str, list[dict]]:
    """从 MOJi content_text 提取中文释义与例句。"""
    lines = [x.strip() for x in content_text.splitlines() if x.strip()]
    zh_lines, examples = [], []
    for ln in lines[1:]:
        if ln.startswith("例："):
            body = ln[2:]
            parts = re.split(r"[｜|]", body, maxsplit=1)
            if len(parts) == 2 and parts[0].strip():
                examples.append({"ja": parts[0].strip(), "zh": parts[1].strip()})
        elif "例：" not in ln and not re.fullmatch(r"[^一-鿿（）()]*", ln):
            zh_lines.append(ln)
    return "；".join(zh_lines)[:600], examples


def import_vocab(con, src) -> int:
    by_pair, by_word = load_moji(con)
    n, zh_hit, pitch_hit = 0, 0, 0
    for r in src.execute("SELECT * FROM vocab"):
        row = dict(r)
        meaning_zh, moji_ex = "", []
        pitch = ""
        k = (row["word"], row["reading"] or "")
        hit = by_pair.get(k)
        if not hit:
            hit = by_pair.get((row["word"], "")) or by_word.get(row["word"])
        if hit:
            pitch, text = hit
            meaning_zh, moji_ex = zh_from_moji(text)
        if meaning_zh:
            zh_hit += 1
        if pitch:
            pitch_hit += 1
        examples = json.loads(row["examples"] or "[]")
        # 给没有中文翻译的例句按日文匹配 MOJi 例句；并补充 MOJi 例句
        zh_map = {e["ja"]: e["zh"] for e in moji_ex}
        for ex in examples:
            if ex.get("ja") in zh_map:
                ex["zh"] = zh_map[ex["ja"]]
        con.execute(
            """INSERT INTO vocab(level, word, reading, romaji, pitch, pos, meanings_en, meanings_zh,
                                 examples, jmdict_id, source)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(level, word, reading) DO UPDATE SET
                 romaji=excluded.romaji, pitch=excluded.pitch, pos=excluded.pos,
                 meanings_en=excluded.meanings_en, meanings_zh=excluded.meanings_zh,
                 examples=excluded.examples, jmdict_id=excluded.jmdict_id, source=excluded.source""",
            (
                row["level"], row["word"], row["reading"] or "", row["romaji"] or "", pitch,
                row["pos"] or "[]", row["meanings"] or "[]", meaning_zh,
                json.dumps(examples, ensure_ascii=False), row["jmdict_id"] or "", "openjlpt",
            ),
        )
        n += 1
    con.commit()
    print(f"vocab: {n} 条，中文释义覆盖 {zh_hit}，音调覆盖 {pitch_hit}")
    return n


def import_kanji(con, src) -> int:
    n = 0
    for r in src.execute("SELECT * FROM kanji"):
        row = dict(r)
        con.execute(
            """INSERT INTO kanji(character, level, strokes, grade, freq, radical, onyomi, kunyomi,
                                meanings_en, words)
               VALUES(?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(character) DO UPDATE SET
                 level=excluded.level, strokes=excluded.strokes, grade=excluded.grade, freq=excluded.freq,
                 radical=excluded.radical, onyomi=excluded.onyomi, kunyomi=excluded.kunyomi,
                 meanings_en=excluded.meanings_en, words=excluded.words""",
            (
                row["character"], row["level"], row["strokes"], row["grade"], row["freq"],
                row["radical"], row["onyomi"], row["kunyomi"], row["meanings"], row["words"],
            ),
        )
        n += 1
    con.commit()
    print(f"kanji: {n} 条")
    return n


def import_grammar(con, src) -> int:
    n = 0
    for r in src.execute("SELECT * FROM grammar"):
        row = dict(r)
        con.execute(
            """INSERT INTO grammar(gid, level, pattern, reading, romaji, meaning_en, formation,
                                  examples, tags, notes_en, source)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(gid) DO UPDATE SET
                 level=excluded.level, pattern=excluded.pattern, reading=excluded.reading,
                 romaji=excluded.romaji, meaning_en=excluded.meaning_en, formation=excluded.formation,
                 examples=excluded.examples, tags=excluded.tags, notes_en=excluded.notes_en,
                 source=excluded.source""",
            (
                row["id"], row["level"], row["pattern"], row["reading"] or "", row["romaji"] or "",
                row["meaning"] or "", row["formation"] or "", row["examples"] or "[]",
                row["tags"] or "[]", row["notes"] or "", "openjlpt",
            ),
        )
        n += 1
    con.commit()
    print(f"grammar: {n} 条")
    return n


def main() -> None:
    init_db()
    con = connect()
    src = connect(SRC)
    import_vocab(con, src)
    import_kanji(con, src)
    import_grammar(con, src)
    src.close()
    con.close()


if __name__ == "__main__":
    main()
