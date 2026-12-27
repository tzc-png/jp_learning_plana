"""把 ai_data/raw/jlpt_exam/*.json 导入 exam_question 表。

数据来源：github.com/thuandaohong/jlpt-practice 的 data/exams（JLPT 真题/练习题，跳过听力）。
试题版权归 JEES / 日本国际交流基金会所有，仅作个人本地学习使用，不提交 git、不对外发布。
"""
from __future__ import annotations

import glob
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from jp_learning.db import connect, init_db  # noqa: E402

SRC = os.path.join(ROOT, "ai_data", "raw", "jlpt_exam")
SECTIONS = ("vocabulary", "grammar", "reading")
COMPLEX = re.compile(r"<(img|table|tr|td|th|svg|figure)\b", re.I)
TAG = re.compile(r"<[^>]+>")


def clean(text) -> str:
    if text is None:
        return ""
    s = str(text)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</div\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<div[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<u\s*>", "「", s, flags=re.I)
    s = re.sub(r"</u\s*>", "」", s, flags=re.I)
    s = TAG.sub("", s)
    s = html.unescape(s)
    s = s.replace(" ", " ")
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def is_complex(*values) -> bool:
    return any(COMPLEX.search(str(v)) for v in values if v)


def parse_paper(path: str):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    level = d.get("level")
    paper = d.get("id") or os.path.splitext(os.path.basename(path))[0]
    if level not in ("N5", "N4", "N3", "N2", "N1"):
        return []
    rows = []
    seen = set()
    for part in d.get("parts", []):
        for q in part.get("questions", []):
            section = q.get("category")
            if section not in SECTIONS:
                continue  # 跳过听力
            raw_prompt, raw_passage = q.get("prompt"), q.get("passage")
            raw_choices, raw_instr = q.get("choices"), q.get("instruction")
            if is_complex(raw_prompt, raw_passage, raw_instr, raw_choices):
                continue
            choices = [clean(c) for c in (raw_choices or [])]
            if len(choices) < 2 or any(not c for c in choices):
                continue
            try:
                ans = int(q.get("answer"))
            except (TypeError, ValueError):
                continue
            if not (1 <= ans <= len(choices)):
                continue
            prompt = clean(raw_prompt)
            passage = clean(raw_passage)
            if not prompt:
                continue
            if section == "reading" and not passage:
                continue  # 图片型阅读题，跳过
            key = (section, prompt, passage, tuple(choices))
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "level": level,
                "paper": paper,
                "section": section,
                "prompt": prompt,
                "passage": passage or None,
                "instruction": clean(raw_instr) or None,
                "choices": json.dumps(choices, ensure_ascii=False),
                "answer": ans - 1,
                "explanation": clean(q.get("explanation")) or None,
            })
    return rows


def main() -> None:
    files = sorted(glob.glob(os.path.join(SRC, "*.json")))
    if not files:
        print(f"没找到试卷数据：{SRC}（先运行 scripts/fetch_jlpt_exams.py）")
        return
    init_db()
    con = connect()
    rows = []
    for f in files:
        try:
            rows.extend(parse_paper(f))
        except Exception as e:  # 单个文件坏掉不影响整体
            print(f"跳过 {os.path.basename(f)}: {e}")
    con.execute("DELETE FROM exam_question")
    con.executemany(
        "INSERT INTO exam_question(level, paper, section, prompt, passage, instruction, choices, answer, explanation) "
        "VALUES(:level, :paper, :section, :prompt, :passage, :instruction, :choices, :answer, :explanation)",
        rows,
    )
    con.commit()
    print("files:", len(files), "questions:", len(rows))
    for lv in ("N5", "N4", "N3", "N2", "N1"):
        counts = {
            r["section"]: r["c"]
            for r in con.execute(
                "SELECT section, COUNT(*) AS c FROM exam_question WHERE level=? GROUP BY section", (lv,)
            )
        }
        print(lv, counts)
    con.close()


if __name__ == "__main__":
    main()
