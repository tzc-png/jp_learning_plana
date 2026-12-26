#!/usr/bin/env python3
"""导入核心词典到 data/jp.db 的 dict_entry / dict_fts。

词典（只读 user_data）：
- MOJi辞書（中文释义 + 例句，含音调）
- 新時代日漢辭典
- 日汉双解词典
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.config import load_config  # noqa: E402
from jp_learning.content.mdx import (  # noqa: E402
    MojiParser, html_to_text, load_mdx, parse_moji_key, resolve_link,
)
from jp_learning.db import connect, init_db, set_meta  # noqa: E402

DICT_DIR = ROOT / "user_data" / "data" / "词典"


def import_moji(con) -> int:
    path = DICT_DIR / "04【JP】MOJi辞書.mdx"
    raw = load_mdx(path)
    n = 0
    for key, val in raw.items():
        if val.startswith("@@@LINK="):
            continue
        word, reading, pitch = parse_moji_key(key)
        if not word.strip():
            continue
        parsed = MojiParser.parse(val)
        text_lines = [word + (f"【{reading}】" if reading else "")]
        if parsed["pos"]:
            text_lines.append(" / ".join(parsed["pos"]))
        text_lines.extend(parsed["explanations"])
        for s in parsed["sentences"]:
            text_lines.append(f"例：{s['ja']}｜{s['zh']}")
        content_text = "\n".join(x for x in text_lines if x)
        con.execute(
            """INSERT INTO dict_entry(source, headword, reading, pitch, content_html, content_text)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(source, headword, reading) DO UPDATE SET
                 pitch=excluded.pitch, content_html=excluded.content_html, content_text=excluded.content_text""",
            ("moji", word, reading, pitch, val, content_text),
        )
        n += 1
        if n % 20000 == 0:
            con.commit()
            print(f"  moji {n} ...")
    con.commit()
    return n


def import_generic(con, source: str, filename: str) -> int:
    raw = load_mdx(DICT_DIR / filename)
    n = 0
    for key, val in raw.items():
        if val.startswith("@@@LINK="):
            final, final_key = resolve_link(raw, key)
            if not final:
                continue
            html, hl_key = final, final_key
        else:
            html, hl_key = val, key
        headword = key.strip()
        content_text = html_to_text(html)
        if not content_text:
            continue
        con.execute(
            """INSERT INTO dict_entry(source, headword, reading, pitch, content_html, content_text)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(source, headword, reading) DO UPDATE SET
                 content_html=excluded.content_html, content_text=excluded.content_text""",
            (source, headword, headword, "", html, content_text),
        )
        # 重定向键也单独存一份（内容是解析后的），便于按汉字直接查
        if hl_key != key:
            con.execute(
                """INSERT OR IGNORE INTO dict_entry(source, headword, reading, pitch, content_html, content_text)
                   VALUES(?,?,?,?,?,?)""",
                (source, headword, "", "", html, content_text),
            )
        n += 1
    con.commit()
    return n


def main() -> None:
    init_db()
    con = connect()
    t0 = time.time()
    steps = sys.argv[1:] or ["moji", "shindai", "rihankan"]
    if "moji" in steps:
        n = import_moji(con)
        print(f"MOJi: {n} 条 ({time.time() - t0:.1f}s)")
    if "shindai" in steps:
        t = time.time()
        n = import_generic(con, "shindai", "09【JP】新時代日漢辭典.mdx")
        print(f"新時代日漢辭典: {n} 条 ({time.time() - t:.1f}s)")
    if "rihankan" in steps:
        t = time.time()
        n = import_generic(con, "rihankan", "10【JP】日汉双解词典.mdx")
        print(f"日汉双解词典: {n} 条 ({time.time() - t:.1f}s)")
    set_meta(con, "dict_imported_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    con.commit()
    con.close()


if __name__ == "__main__":
    main()
