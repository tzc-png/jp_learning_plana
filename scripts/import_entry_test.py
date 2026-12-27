"""把 user_data/hero3046 的《入门班结课测试》.doc + 解答 转成 entry_question 表。

用法：.venv/bin/python scripts/import_entry_test.py
依赖系统 libreoffice（把 .doc 转成 txt）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402

SRC = ROOT / "user_data" / "hero3046" / "主教材《新日本语教程》+《超好笑我是日语学习书》"
QUIZ_DOC = SRC / "入门班结课测试.doc"
ANS_DOC = SRC / "入门班结课测试解答.doc"
WORK = ROOT / "tmp" / "hero_doc"

SECTION_NAMES = {
    "一": "一、词汇读音",
    "二": "二、假名选汉字",
    "三": "三、会话选择",
    "四": "四、语法填空",
    "五": "五、翻译题",
}


def to_text(doc: Path, out_dir: Path) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    txt = out_dir / (doc.stem + ".txt")
    if not txt.exists() or txt.stat().st_size < 10:
        subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "txt:Text", "--outdir", str(out_dir), str(doc)],
            capture_output=True, timeout=120,
        )
    return txt.read_text(encoding="utf-8-sig")


def parse_quiz(text: str) -> list[dict]:
    items: list[dict] = []
    cur_section = None
    cur = None
    for raw in text.splitlines():
        line = raw.rstrip()
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^([一二三四五])、\s*(.*)$", s)
        if m:
            cur_section = m.group(1)
            continue
        m = re.match(r"^(\d+)\.\s*(.*)$", s)
        if m and cur_section:
            num = int(m.group(1))
            cur = {"ord": num, "section": cur_section, "section_label": SECTION_NAMES[cur_section],
                   "prompt_lines": [m.group(2)], "options": {}, "opt": None}
            items.append(cur)
            continue
        if cur is None:
            continue
        mo = re.match(r"^([A-D])[.、．]\s*(.*)$", s)
        if mo:
            cur["opt"] = mo.group(1)
            cur["options"][mo.group(1)] = mo.group(2)
            continue
        if cur_section == "五":
            cur["prompt_lines"].append(s)
        elif cur["opt"] is None:
            cur["prompt_lines"].append(s)
        else:
            cur["options"][cur["opt"]] += s
    return items


def parse_answers(text: str) -> tuple[dict[int, tuple[str, str]], dict[int, str]]:
    choice: dict[int, tuple[str, str]] = {}
    translate: dict[int, str] = {}
    section = None
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"^([壱弐参肆伍四五六七])\.", s)
        if m:
            section = m.group(1)
            continue
        m = re.match(r"^(\d+)\.\s*(.*)$", s)
        if not m:
            if section in ("伍", "五") and translate:
                k = max(translate)
                translate[k] += " " + s
            continue
        num = int(m.group(1))
        rest = m.group(2).strip()
        if section in ("壱", "弐", "参", "四"):
            letters = re.findall(r"【\s*([A-D])\s*】", rest)
            expl = re.sub(r"^(\s*【\s*[A-D]\s*】)+", "", rest).strip()
            if letters:
                choice[num] = ("".join(letters), expl)
        elif section in ("伍", "五"):
            translate[num] = rest
    return choice, translate


def main() -> None:
    qtext = to_text(QUIZ_DOC, WORK)
    atext = to_text(ANS_DOC, WORK)
    quiz = parse_quiz(qtext)
    choice_ans, trans_ans = parse_answers(atext)
    rows = []
    missing = []
    for it in quiz:
        num = it["ord"]
        if it["section"] == "五":
            rows.append({
                "ord": num, "section": "translate", "section_label": SECTION_NAMES["五"],
                "kind": "translate",
                "prompt": " ".join(it["prompt_lines"]).strip(),
                "choices": None, "answer": None,
                "answer_text": trans_ans.get(num, ""), "explanation": "",
            })
            continue
        opts = it["options"]
        letters = [l for l in ("A", "B", "C", "D") if l in opts]
        if len(letters) < 2 or num not in choice_ans:
            missing.append(num)
            continue
        letters_ans, expl = choice_ans[num]
        ans = letters_ans[0]
        if ans not in opts:
            missing.append(num)
            continue
        choices = [opts[l] for l in letters]
        note = ""
        if len(set(letters_ans)) > 1:
            note = f"（{'/'.join(letters_ans)} 均可）"
        rows.append({
            "ord": num, "section": it["section"], "section_label": it["section_label"],
            "kind": "choice",
            "prompt": " ".join(it["prompt_lines"]).strip(),
            "choices": json.dumps(choices, ensure_ascii=False),
            "answer": letters.index(ans),
            "answer_text": None,
            "explanation": (expl + note).strip(),
        })
    init_db()
    con = connect()
    con.execute("DELETE FROM entry_question")
    con.executemany(
        "INSERT INTO entry_question(ord, section, section_label, kind, prompt, choices, answer, answer_text, explanation) "
        "VALUES(:ord, :section, :section_label, :kind, :prompt, :choices, :answer, :answer_text, :explanation)",
        rows,
    )
    con.commit()
    c_choice = sum(1 for r in rows if r["kind"] == "choice")
    c_trans = sum(1 for r in rows if r["kind"] == "translate")
    print(f"导入 {len(rows)} 题（选择 {c_choice}，翻译 {c_trans}），缺失：{missing}")
    for r in rows[:2] + rows[20:22] + rows[-2:]:
        print(r["ord"], r["section_label"], r["kind"], "|", r["prompt"][:40], "|", r["choices"] or r["answer_text"])
    con.close()


if __name__ == "__main__":
    main()
