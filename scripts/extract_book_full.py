#!/usr/bin/env python3
"""从每课的 OCR 文本提取「核心句型 / 语法点+例句 / 完整词汇」，照搬原书内容、仅换人名。

用法：
    .venv/bin/python scripts/extract_book_full.py 1      # 只第1课
    .venv/bin/python scripts/extract_book_full.py        # 全部14课
结果并入 data/jp.db 的 lesson.content（保留已有 scene/lines，替换 vocab，新增 grammar/key_sentence/exercises）。
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402
from jp_learning.llm import LLMClient  # noqa: E402

CHARACTERS = ["アロナ", "プラナ", "イブキ", "アリス", "ユズ", "セイア"]

# 每课语法点（目录给出的学习目标，作为提取提示）
GRAMMAR_HINTS = {
    1: "名词谓语的肯定式（名词+です）/ 否定式（名词+ではありません）/ 疑问句式（名词+ですか）/ の的用法",
    2: "基数词 / 时间表达 / 日期表达 / 从…到…（〜から〜まで）",
    3: "指示代词（事物：これ・それ・あれ・どれ；场所：ここ・そこ・あそこ・どこ）/ 名词谓语的过去肯定式（でした）/ 过去否定式（ではありませんでした）",
    4: "い形容词的肯定式（-い+です）/ 否定式（-くありません）/ 连体形（-い+名词）/ て形（-くて）",
    5: "な形容词的肯定式（-です）/ 否定式（-ではありません）/ 连体形（-な+名词）/ て形（-で）",
    6: "い形容词的过去式（-かったです）/ な形容词的过去式（-でした）/ 〜がほしかったです / 〜が好きでした",
    7: "动词的ます形 / 表示时间的格助词 に / 表示宾语的格助词 を / 表示方向的格助词 へ / 表示手段的格助词 で",
    8: "ます形的现在肯定式（-ます）/ 现在否定式（-ません）/ 过去肯定式（-ました）/ 过去否定式（-ませんでした）",
    9: "在・有（人/动物）います / 在・有（事物/植物）あります / 多少钱 いくらですか / 助数词",
    10: "邀请 〜ましょう / 去（做）〜に行きます / 不邀请 〜ませんか / （做）的方法 动词ます形+方",
    11: "想（做）〜たいです / 曾经想（做）〜たかったです / 不想（做）〜たくありません / 曾经不想（做）〜たくありませんでした",
    12: "动词的て形 / 正在〜 〜ています / 之后 〜てから / 请（做）〜てください / 试着（做）〜てみます",
    13: "可以（做）〜てもいいですか / 不可以（做）〜てはいけません / （事先）做好 〜ておきます / （做）完 〜てしまいます",
    14: "（做了）之后 〜た後で / （曾经）〜たことがあります / 还是（做）〜的好 〜たほうがいいです / 又…又… 〜たり〜たりします",
}

PROMPT = """你是一位日语教材整理助手。下面是从日语入门教材某一课 OCR 出来的文字（有识别错误）。请把它整理成这一课的**知识板块**，输出严格合法的 JSON。

本课语法点（学习目标，供你定位）：{hints}

请提取并输出：
{{
  "key_sentence": "本课核心句型（一句日文，从「核心句型」处取）",
  "key_sentence_zh": "核心句型的中文翻译",
  "grammar": [
    {{
      "title": "语法点名称（中文，如：名词谓语的肯定式）",
      "pattern": "句型形式（如：名词 + です）",
      "explanation": "中文讲解（2~4句，修正OCR错误，忠实原书）",
      "examples": [
        {{"ja": "例句日文", "zh": "例句中文翻译"}}
      ]
    }}
  ],
  "vocab": [
    {{"word": "单词（日文，保留汉字写法）", "reading": "假名读音", "meaning": "中文释义"}}
  ]
}}

要求：
1. **语法点要覆盖本课「学习目标」里的每一个**（上面 hints 里的每个点都要有一条 grammar，不要漏）。
2. grammar 的 explanation 照搬原书说明（修正OCR错误，不要自己发挥）；examples 用原书例句，每个语法点给 1~3 个例句并配中文翻译。
3. vocab 要**完整**：把本课出现的生词都列出来（含基本问候语/分别用语等），不要只挑几个；word 保留汉字写法，reading 是假名，meaning 是纯中文。
4. **保持课文里原有的人名不变**：木村、朴(パク)、キム、佐藤、吉田、田中、イー(李)、ユン、山田 等人名照原样保留，不要替换成别的名字。
5. 日文假名、汉字、标点要正确；中文要通顺、忠实原书，不要添加原书没有的讲解。

本课 OCR 文本：
{text}
"""


def parse_json(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        return json.loads(m.group(1))
    start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
    end = max(text.rfind("}"), text.rfind("]"))
    if start >= 0 and end > start:
        return json.loads(text[start:end + 1])
    raise ValueError(f"无法解析 JSON：{text[:200]}")


def clean_vocab_word(w: str) -> str:
    # 去掉 OCR 残留的 @[汉字] 之类的标记
    return re.sub(r"[@＠].*$", "", w or "").strip()


def extract_one(client: LLMClient, ch: int) -> dict | None:
    txt = (ROOT / "ai_data" / "processed" / "chapters" / f"ch{ch:02d}.txt").read_text(encoding="utf-8")
    prompt = PROMPT.format(hints=GRAMMAR_HINTS[ch], characters="、".join(CHARACTERS), text=txt)
    try:
        data = client.chat_json([{"role": "user", "content": prompt}], temperature=0.2, timeout=180)
    except Exception as e:
        print(f"  ERR ch{ch}: {e!r}")
        return None
    if not isinstance(data, dict):
        print(f"  bad ch{ch}: {str(data)[:120]}")
        return None
    # 清洗 vocab
    vocab = []
    for v in data.get("vocab", []):
        if not isinstance(v, dict):
            continue
        w = clean_vocab_word(v.get("word", ""))
        if not w:
            continue
        vocab.append({
            "word": w,
            "reading": (v.get("reading") or "").strip(),
            "meaning": re.sub(r"[ぁ-んァ-ヶ]", "", v.get("meaning") or "").strip(),
        })
    grammar = []
    for g in data.get("grammar", []):
        if not isinstance(g, dict) or not g.get("title"):
            continue
        exs = []
        for e in g.get("examples", []):
            if isinstance(e, dict) and e.get("ja"):
                exs.append({"ja": e["ja"].strip(), "zh": (e.get("zh") or "").strip()})
        grammar.append({
            "title": g.get("title", "").strip(),
            "pattern": (g.get("pattern") or "").strip(),
            "explanation": (g.get("explanation") or "").strip(),
            "examples": exs,
        })
    if not grammar or not vocab:
        print(f"  incomplete ch{ch}: grammar={len(grammar)} vocab={len(vocab)}")
        return None
    return {
        "key_sentence": (data.get("key_sentence") or "").strip(),
        "key_sentence_zh": (data.get("key_sentence_zh") or "").strip(),
        "grammar": grammar,
        "vocab": vocab,
    }


def main() -> None:
    init_db()
    con = connect()
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    chapters = [int(which)] if which else list(range(1, 15))
    client = LLMClient()

    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(extract_one, client, ch): ch for ch in chapters}
        for f in as_completed(futs):
            ch = futs[f]
            data = f.result()
            if data:
                results[ch] = data
                print(f"OK ch{ch}: grammar={len(data['grammar'])} vocab={len(data['vocab'])}")
            else:
                print(f"FAIL ch{ch}")

    for ch, data in results.items():
        slug = f"book-ch{ch:02d}"
        row = con.execute("SELECT content FROM lesson WHERE slug=?", (slug,)).fetchone()
        if not row:
            continue
        content = json.loads(row[0])
        content["key_sentence"] = data["key_sentence"]
        content["key_sentence_zh"] = data["key_sentence_zh"]
        content["grammar"] = data["grammar"]
        content["vocab"] = data["vocab"]
        con.execute("UPDATE lesson SET content=? WHERE slug=?", (json.dumps(content, ensure_ascii=False), slug))
    con.commit()
    print(f"完成 {len(results)}/{len(chapters)}")
    con.close()


if __name__ == "__main__":
    main()
