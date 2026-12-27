"""把《新日本语教程》OCR 文本整理成 textbook_lesson 表。

步骤：
1. --structure：按 OCR 页面识别每课起始页，切分出每课原文（存 ai_data/processed/textbook_lessons/<book>.json）
2. --extract：把每课 OCR 文本交给 LLM 整理为结构化 JSON（标题 / 基本句型 / 词汇 / 语法 / 会话）写入 DB

用法：
  .venv/bin/python scripts/import_textbook.py --book chu1 --structure
  .venv/bin/python scripts/import_textbook.py --book chu1 --extract [--lessons 1-5]
  .venv/bin/python scripts/import_textbook.py --all
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402
from jp_learning.llm import LLMClient  # noqa: E402

OCR_ROOT = ROOT / "ai_data" / "processed" / "textbook_ocr"
STAGE_ROOT = ROOT / "ai_data" / "processed" / "textbook_lessons"

BOOKS = {
    "chu1": {"title": "新日本语教程 初级1", "level": "N5", "lessons": 20},
    "chu2": {"title": "新日本语教程 初级2", "level": "N4", "lessons": 20},
    "zhong1": {"title": "新日本语教程 中级1", "level": "N3", "lessons": 18},
    "zhong2": {"title": "新日本语教程 中级2", "level": "N2", "lessons": 18},
    "gao1": {"title": "新日本语教程 高级1", "level": "N1", "lessons": 12},
    "gao2": {"title": "新日本语教程 高级2", "level": "N1", "lessons": 12},
}

MARKERS = ("基本句型", "必修単語")
TOC_RE = re.compile(r"第\s*[0-9０-９]{1,2}\s*[課课]")


def page_texts(book: str) -> dict[int, str]:
    out = {}
    for f in glob.glob(str(OCR_ROOT / book / "p*.txt")):
        m = re.search(r"p(\d+)\.txt$", f)
        if not m:
            continue
        txt = Path(f).read_text(encoding="utf-8")
        jp = txt.split("[JP]", 1)[-1].split("[ZH]")[0]
        out[int(m.group(1))] = jp.strip()
    return out


def detect_starts(book: str, pages: dict[int, str]) -> list[int]:
    starts = []
    for p in sorted(pages):
        text = pages[p]
        if not text:
            continue
        if "目次" in text[:300] or "目録" in text[:300] or "CONTENTS" in text[:300].upper():
            continue
        if len(TOC_RE.findall(text[:600])) >= 3:
            continue
        head = "".join(l.strip() for l in text.splitlines() if l.strip())[:160]
        if book in ("chu1", "chu2"):
            is_start = any(mk in head for mk in MARKERS)
            if not is_start and book == "chu1" and ("発音" in head or "はつおん" in head or "仮名と" in head):
                is_start = True
        else:
            # 中/高级：课首页开头是「第N課 ...」（OCR 常把「第」或「課」识别成别的字，
            # 常见形式：第課… / 第12課… / 11課… / 第10働く… / 翁9課… / 常り課…）
            h = head[:12]
            m = re.match(r"^.{0,1}第.{0,4}?(?:[0-9０-９]{1,2}\s*)?[課课]", h)
            idx = min([i for i in (head[:6].find("課"), head[:6].find("课")) if i >= 0], default=-1)
            by_ke = idx >= 0 and (head[idx + 1: idx + 2] not in "長内外国金税")
            by_num = bool(re.match(r"^.{0,2}?[0-9０-９]{1,2}\s*[課课]", h))
            by_num2 = bool(re.match(
                r"^.{0,1}第\s*[0-9０-９]{1,2}(?![名位回次人万円組号番目])", h))
            is_start = bool(m) or by_ke or by_num or by_num2
        if is_start:
            starts.append(p)
    # 去重相邻过近（同一课跨页误判）——要求间隔 >= 4 页
    filtered: list[int] = []
    for p in starts:
        if not filtered or p - filtered[-1] >= 4:
            filtered.append(p)
    # 附录/译文/索引里也常出现「基本句例」等字样，按教材实际课数截断
    expected = BOOKS.get(book, {}).get("lessons")
    if expected and len(filtered) > expected:
        filtered = filtered[:expected]
    return filtered


def build_structure(book: str) -> dict:
    pages = page_texts(book)
    if not pages:
        print(f"[{book}] 无 OCR 页面")
        return {}
    starts = detect_starts(book, pages)
    maxp = max(pages)
    expected = BOOKS[book]["lessons"]
    print(f"[{book}] pages={len(pages)} max={maxp} detected lessons={len(starts)} (expected {expected}) starts={starts}")
    lessons = {}
    for i, sp in enumerate(starts):
        no = i + 1
        ep = (starts[i + 1] - 1) if i + 1 < len(starts) else maxp
        texts = [pages[p] for p in range(sp, ep + 1) if p in pages]
        lessons[no] = {"start_page": sp, "end_page": ep, "text": "\n".join(texts)}
    STAGE_ROOT.mkdir(parents=True, exist_ok=True)
    (STAGE_ROOT / f"{book}.json").write_text(json.dumps(lessons, ensure_ascii=False), encoding="utf-8")
    init_db()
    con = connect()
    meta = BOOKS[book]
    for no, info in lessons.items():
        con.execute(
            """INSERT INTO textbook_lesson(book, book_title, level, lesson_no, start_page, end_page, content)
               VALUES(?,?,?,?,?,?,COALESCE((SELECT content FROM textbook_lesson WHERE book=? AND lesson_no=?), '{}'))
               ON CONFLICT(book, lesson_no) DO UPDATE SET
                 start_page=excluded.start_page, end_page=excluded.end_page,
                 book_title=excluded.book_title, level=excluded.level""",
            (book, meta["title"], meta["level"], no, info["start_page"], info["end_page"],
             book, no),
        )
    con.execute("DELETE FROM textbook_lesson WHERE book=? AND lesson_no > ?", (book, len(lessons)))
    con.commit()
    con.close()
    return lessons


PROMPT = """下面是《{book_title}》第 {no} 课（{level} 水平）的扫描 OCR 文本（有识别错误，中文部分可能乱码）。
请整理并只输出一个 JSON 对象，结构如下：
{{
  "title": "课标题（日文）",
  "title_zh": "课标题中文",
  "key_sentences": [{{"ja": "基本句型例句", "zh": "中文翻译"}}],
  "grammar": [{{"pattern": "语法形式，如 〜は…です", "explanation": "中文讲解（根据 OCR 内容整理，可精简）", "examples": [{{"ja": "例句", "zh": "中文翻译"}}]}}],
  "vocab": [{{"word": "日文单词", "reading": "假名", "meaning": "中文释义", "pos": "词性（可空）"}}],
  "dialogue": [{{"speaker": "说话人", "ja": "台词", "zh": "中文翻译（可空）"}}]
}}
要求：
- 尽量修正 OCR 的日文假名/汉字识别错误；不要编造原文没有的内容；识别不出的条目可以省略。
- key_sentences 是本课「基本句型」的例句；grammar 是本课「句型・语法指导」里的语法点；
- vocab 是本课生词表（新出单词）里的单词，可能较多，尽量完整；
- dialogue 是「基础会话」/「应用会话」，没有就留空数组。
- 输出必须是合法 JSON，不要输出解释文字。"""


def extract_one(book: str, no: int, text: str) -> dict:
    cfg = BOOKS[book]
    prompt = PROMPT.format(book_title=cfg["title"], no=no, level=cfg["level"])
    msgs = [{"role": "user", "content": prompt + "\n\n【OCR 文本】\n" + text[:14000]}]
    data = LLMClient().chat_json(msgs, temperature=0.2, max_tokens=8000)
    if not isinstance(data, dict):
        raise ValueError(f"bad json type: {type(data)}")
    return data


def extract_lessons(book: str, only: list[int] | None, workers: int) -> None:
    stage_file = STAGE_ROOT / f"{book}.json"
    if not stage_file.exists():
        build_structure(book)
    lessons = json.loads(stage_file.read_text(encoding="utf-8"))
    if only:
        lessons = {str(k): v for k, v in lessons.items() if int(k) in only}
    print(f"[{book}] extracting {len(lessons)} lessons")
    init_db()
    con = connect()
    cfg = BOOKS[book]

    def job(item):
        no, info = item
        text = info["text"]
        if len(text.strip()) < 50:
            return no, None, "empty"
        for attempt in range(2):
            try:
                data = extract_one(book, int(no), text)
                return int(no), data, "ok"
            except Exception as e:
                err = str(e)[:120]
        return int(no), None, err

    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(job, sorted(lessons.items(), key=lambda kv: int(kv[0]))):
            no, data, status = r
            print(f"   lesson {no}: {status}", flush=True)
            if data is not None:
                results.append((no, data))
    for no, data in results:
        con.execute(
            "UPDATE textbook_lesson SET title=?, content=? WHERE book=? AND lesson_no=?",
            (data.get("title") or "", json.dumps(data, ensure_ascii=False), book, no),
        )
    con.commit()
    con.close()
    print(f"[{book}] extracted ok: {len(results)}/{len(lessons)}")


def parse_only(s: str) -> list[int] | None:
    if not s:
        return None
    out = []
    for part in s.split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", choices=list(BOOKS))
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--structure", action="store_true")
    ap.add_argument("--extract", action="store_true")
    ap.add_argument("--lessons", default="")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    books = list(BOOKS) if args.all else ([args.book] if args.book else [])
    if not books:
        ap.print_help()
        return
    do_structure = args.structure or not args.extract
    do_extract = args.extract
    only = parse_only(args.lessons)
    for b in books:
        if not (OCR_ROOT / b).exists():
            continue
        if do_structure:
            build_structure(b)
        if do_extract:
            extract_lessons(b, only, args.workers)


if __name__ == "__main__":
    main()
