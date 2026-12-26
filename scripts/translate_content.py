#!/usr/bin/env python3
"""用 LLM 翻译/补全 N5/N4 语法中文讲解与缺失的词义。

结果只写入 data/jp.db（不改动原始资料）。
"""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect, init_db  # noqa: E402
from jp_learning.llm import LLMClient  # noqa: E402

LEVELS = ("N5", "N4")

GRAMMAR_PROMPT = """你是面向中国零基础学习者的日语老师。请把下面这个 JLPT 语法点整理成中文教学卡片。
只输出 JSON，字段如下：
- meaning_zh: 一句话中文含义（简洁，面向初学者）
- formation_zh: 中文接续说明（保留日文词，如“动词て形 + もいい”）
- explanation_zh: 2~4 句中文讲解，重点说清用法、注意点和语气（可参考 notes_en）
- examples_zh: 字符串数组，与输入的例句一一对应，每个元素是例句的中文翻译

语法点：
pattern: {pattern}
level: {level}
meaning_en: {meaning_en}
formation: {formation}
notes_en: {notes_en}
examples:
{examples}"""

VOCAB_PROMPT = """请为以下日语单词给出简短准确的中文释义（面向 N5/N4 初学者，包含主要词义即可）。
只输出 JSON 数组，每个元素格式：{{"word": "原词", "reading": "读音", "meaning_zh": "中文释义，多个义项用；分隔"}}
单词列表：
{items}"""


def translate_grammar_one(client: LLMClient, row: dict) -> tuple[int, dict]:
    examples = json.loads(row["examples"] or "[]")
    ex_lines = "\n".join(f"- {e.get('ja','')}  (en: {e.get('en','')})" for e in examples)
    prompt = GRAMMAR_PROMPT.format(
        pattern=row["pattern"], level=row["level"], meaning_en=row["meaning_en"] or "",
        formation=row["formation"] or "", notes_en=row["notes_en"] or "", examples=ex_lines,
    )
    res = client.chat_json([{"role": "user", "content": prompt}], temperature=0.2)
    if not isinstance(res, dict):
        raise ValueError(f"非法返回: {res}")
    zh = res.get("examples_zh") or []
    for i, e in enumerate(examples):
        if i < len(zh) and zh[i]:
            e["zh"] = zh[i]
    return row["gid"], {
        "meaning_zh": str(res.get("meaning_zh", "")).strip(),
        "formation_zh": str(res.get("formation_zh", "")).strip(),
        "explanation_zh": str(res.get("explanation_zh", "")).strip(),
        "examples": json.dumps(examples, ensure_ascii=False),
    }


def run_grammar(con, client: LLMClient, limit: int | None = None) -> None:
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM grammar WHERE (meaning_zh IS NULL OR meaning_zh='') ORDER BY level, id"
    )]
    if limit:
        rows = rows[:limit]
    print(f"待翻译语法点：{len(rows)}")
    if not rows:
        return
    done = 0

    def work(r):
        try:
            return translate_grammar_one(client, r)
        except Exception as e:
            print("  ERR", r["pattern"], repr(e)[:120])
            return None

    with ThreadPoolExecutor(max_workers=5) as ex:
        for fut in as_completed([ex.submit(work, r) for r in rows]):
            res = fut.result()
            if not res:
                continue
            gid, upd = res
            con.execute(
                "UPDATE grammar SET meaning_zh=?, formation=COALESCE(NULLIF(?, ''), formation), "
                "explanation_zh=?, examples=? WHERE gid=?",
                (upd["meaning_zh"], upd["formation_zh"], upd["explanation_zh"], upd["examples"], gid),
            )
            done += 1
            if done % 10 == 0:
                con.commit()
                print(f"  语法 {done}/{len(rows)}")
    con.commit()
    print(f"语法翻译完成：{done}/{len(rows)}")


def run_vocab(con, client: LLMClient, limit: int | None = None) -> None:
    rows = [dict(r) for r in con.execute(
        "SELECT id, word, reading, meanings_en FROM vocab WHERE level IN ('N5','N4') "
        "AND (meanings_zh IS NULL OR meanings_zh='') ORDER BY level, id"
    )]
    if limit:
        rows = rows[:limit]
    print(f"待补词义：{len(rows)}")
    if not rows:
        return
    done = 0
    for i in range(0, len(rows), 25):
        batch = rows[i:i + 25]
        items = "\n".join(f"- {r['word']}（{r['reading']}）en: {r['meanings_en']}" for r in batch)
        try:
            res = client.chat_json([{"role": "user", "content": VOCAB_PROMPT.format(items=items)}], temperature=0.2)
        except Exception as e:
            print("  batch ERR", repr(e)[:150])
            continue
        if isinstance(res, dict):
            res = res.get("items") or res.get("words") or []
        for item in res:
            if not isinstance(item, dict):
                continue
            w, r = item.get("word", ""), item.get("reading", "")
            zh = (item.get("meaning_zh") or "").strip()
            if not w or not zh:
                continue
            con.execute(
                "UPDATE vocab SET meanings_zh=? WHERE word=? AND reading=? AND level IN ('N5','N4') AND (meanings_zh IS NULL OR meanings_zh='')",
                (zh, w, r),
            )
            done += 1
        con.commit()
        print(f"  词义 {min(i + 25, len(rows))}/{len(rows)}")
    print(f"词义补全完成：{done}/{len(rows)}")


CONDENSE_PROMPT = """下面是一些日语单词的词典释义（含日文解释、较冗长）。请为每个单词改写成面向 N5/N4 学习者的简洁中文释义：
- 不超过 40 个汉字，保留最常用的 1~3 个义项，多个义项用“；”分隔
- 不要保留日文原文解释和例句
只输出 JSON 数组，每个元素格式：{{"word": "原词", "reading": "读音", "meaning_zh": "简洁中文"}}
单词列表：
{items}"""


def run_condense(con, client: LLMClient) -> None:
    rows = [dict(r) for r in con.execute(
        "SELECT id, word, reading, meanings_zh FROM vocab WHERE level IN ('N5','N4') "
        "AND length(meanings_zh) > 80 ORDER BY level, id"
    )]
    print(f"待精简释义：{len(rows)}")
    done = 0
    for i in range(0, len(rows), 12):
        batch = rows[i:i + 12]
        items = "\n".join(f"- {r['word']}（{r['reading']}）：{r['meanings_zh'][:400]}" for r in batch)
        try:
            res = client.chat_json([{"role": "user", "content": CONDENSE_PROMPT.format(items=items)}], temperature=0.1)
        except Exception as e:
            print("  batch ERR", repr(e)[:150])
            continue
        if isinstance(res, dict):
            res = res.get("items") or res.get("words") or []
        for item in res:
            if not isinstance(item, dict):
                continue
            w, r = item.get("word", ""), item.get("reading", "")
            zh = (item.get("meaning_zh") or "").strip()
            if not w or not zh:
                continue
            cur = con.execute(
                "UPDATE vocab SET meanings_zh=? WHERE word=? AND reading=? AND level IN ('N5','N4')",
                (zh, w, r),
            )
            done += cur.rowcount
        con.commit()
        print(f"  精简 {min(i + 12, len(rows))}/{len(rows)}")
    print(f"释义精简完成：{done}/{len(rows)}")


def main() -> None:
    init_db()
    con = connect()
    client = LLMClient()
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    t0 = time.time()
    if which in ("all", "grammar"):
        run_grammar(con, client, limit)
    if which in ("all", "vocab"):
        run_vocab(con, client, limit)
    if which in ("all", "condense"):
        run_condense(con, client)
    print(f"耗时 {time.time() - t0:.1f}s")
    con.close()


if __name__ == "__main__":
    main()
