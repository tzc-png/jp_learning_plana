#!/usr/bin/env python3
"""导入五十音表。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.content.kana_data import build_kana_rows  # noqa: E402
from jp_learning.db import connect, init_db  # noqa: E402


def main() -> None:
    init_db()
    con = connect()
    rows = build_kana_rows()
    con.execute("DELETE FROM kana")
    con.executemany(
        "INSERT INTO kana(hiragana, katakana, romaji, category, row, col, voiced_of) VALUES(?,?,?,?,?,?,?)",
        [(r["hiragana"], r["katakana"], r["romaji"], r["category"], r["row"], r["col"], r["voiced_of"]) for r in rows],
    )
    con.commit()
    print(f"kana: {len(rows)} 条")
    con.close()


if __name__ == "__main__":
    main()
