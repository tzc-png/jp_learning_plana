#!/usr/bin/env python3
"""导入本地文本资料：日常对话 PDF、文法笔记 docx。"""
from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402

DATA = ROOT / "user_data" / "data"
KANA_RE = re.compile(r"[぀-ヿ]")
CJK_RE = re.compile(r"[一-鿿]")


def clean_ja(s: str) -> str:
    s = re.sub(r"\(([ぁ-んァ-ヶ]+)\)", "", s)
    return s.strip()


def parse_daily_pdf() -> list[tuple[str, str, str]]:
    pdf = DATA / "日语日常经典对话（推荐）.pdf"
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    blocks = re.split(r"\n\s*\n", text)
    rows = []
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        ja = [ln for ln in lines if KANA_RE.search(ln)]
        zh = [ln for ln in lines if not KANA_RE.search(ln) and CJK_RE.search(ln)]
        if not ja or not zh:
            continue
        ja_s = clean_ja("".join(ja))
        zh_s = "".join(zh).strip()
        if ja_s and zh_s:
            rows.append((ja_s, zh_s, "日常口语"))
    return rows


def import_phrases(con) -> int:
    rows = parse_daily_pdf()
    for ja, zh, cat in rows:
        con.execute(
            "INSERT OR IGNORE INTO phrase(ja, zh, category, source) VALUES(?,?,?,?)",
            (ja, zh, cat, "日语日常经典对话（推荐）.pdf"),
        )
    con.commit()
    print(f"phrase: {len(rows)} 条")
    return len(rows)


def import_docx_notes(con) -> int:
    docx = DATA / "名、动、形、助词文法.docx"
    with zipfile.ZipFile(docx) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    xml = xml.replace("</w:p>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    con.execute(
        "INSERT INTO doc_note(title, content, source) VALUES(?,?,?) "
        "ON CONFLICT(title, source) DO UPDATE SET content=excluded.content",
        ("名、动、形、助词文法", text, docx.name),
    )
    con.commit()
    print(f"doc_note: 1 份，{len(text)} 字")
    return 1


def main() -> None:
    init_db()
    con = connect()
    import_phrases(con)
    import_docx_notes(con)
    con.close()


if __name__ == "__main__":
    main()
