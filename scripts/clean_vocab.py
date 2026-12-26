#!/usr/bin/env python3
"""清洗 N5/N4 词汇释义（纯中文、简短）并给例句补中文翻译。

只写 data/jp.db。使用项目 .env 中的测试 key。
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

LEVELS = ("N5", "N4", "N3", "N2", "N1")

POS_MAP = [
    (("v1", "v5", "vk", "vs", "vi", "vt", "vz", "v-unspec"), "动词"),
    (("adj-i",), "い形容词"), (("adj-na",), "な形容词"),
    (("adj-f", "adj-no"), "连体词"), (("n",), "名词"),
    (("adv", "adv-to"), "副词"), (("prt",), "助词"), (("pron",), "代词"),
    (("conj",), "连词"), (("int",), "感叹词"), (("num",), "数词"),
    (("pref",), "前缀"), (("suf",), "后缀"), (("exp",), "固定表达"),
    (("ctr", "mw"), "量词"), (("aux",), "助动词"), (("cop",), "系动词"),
]


def pos_zh(pos_codes: list[str]) -> str:
    labels: list[str] = []
    for code in pos_codes:
        for prefixes, label in POS_MAP:
            if any(code == p or code.startswith(p + "-") or (p == "v5" and code.startswith("v5")) for p in prefixes):
                if label not in labels:
                    labels.append(label)
                break
    return "·".join(labels)


MEANING_PROMPT = """你是面向中国零基础学习者的日语老师。请为下面每个 JLPT N5/N4 单词写**纯中文**的简洁释义：
- 只用中文，不要出现日文假名、日文原文解释、英文、例句；可有必要的汉字（日文汉字词直接给出对应中文即可）
- 只保留最常用的 1~3 个义项，用“；”分隔，总长不超过 30 个字
- 动词直接写中文（如“吃；生活”），形容词写“……的”
只输出 JSON 数组，每个元素：{{"word":"原词","reading":"读音","meaning_zh":"纯中文简洁释义","pos_zh":"词性中文，如 名词/动词/い形容词/な形容词/副词/助词/代词/连词/感叹词/数词/量词/连体词/固定表达"}}
单词列表：
{items}"""

EXAMPLE_PROMPT = """请把下面的日语例句翻译成自然、口语化的简体中文（面向初学者，忠实原意，不要解释）。
只输出 JSON 数组，每个元素：{{"key":"编号","zh":"中文翻译"}}
句子列表：
{items}"""


def clean_meanings(con, client: LLMClient) -> None:
    con.execute("ALTER TABLE vocab ADD COLUMN pos_zh TEXT") if "pos_zh" not in [
        r[1] for r in con.execute("PRAGMA table_info(vocab)")] else None
    rows = [dict(r) for r in con.execute(
        "SELECT id, word, reading, meanings_en, meanings_zh FROM vocab WHERE level IN ('N5','N4','N3','N2','N1') ORDER BY level, id"
    )]
    print(f"清洗释义：{len(rows)} 词")

    def work(batch):
        items = "\n".join(
            f"- {r['word']}（{r['reading']}）en:{(r['meanings_en'] or '[]')[:120]} 现:{r['meanings_zh'][:60] if r['meanings_zh'] else ''}"
            for r in batch
        )
        try:
            res = client.chat_json([{"role": "user", "content": MEANING_PROMPT.format(items=items)}], temperature=0.15)
            if isinstance(res, dict):
                res = res.get("items") or res.get("words") or res.get("data") or []
            return res
        except Exception as e:
            print("  batch ERR", repr(e)[:100])
            return []

    batches = [rows[i:i + 12] for i in range(0, len(rows), 12)]
    done = 0
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(work, b) for b in batches]
        for f in as_completed(futs):
            for item in f.result() or []:
                if not isinstance(item, dict):
                    continue
                w, rd = item.get("word", ""), item.get("reading", "")
                zh = re.sub(r"[ぁ-んァ-ヶ]", "", item.get("meaning_zh", "")).strip("；; ")
                pz = item.get("pos_zh", "").strip()
                if not w or not zh:
                    continue
                cur = con.execute(
                    "UPDATE vocab SET meanings_zh=?, pos_zh=COALESCE(NULLIF(?, ''), pos_zh) "
                    "WHERE word=? AND reading=? AND level IN ('N5','N4','N3','N2','N1')",
                    (zh, pz, w, rd),
                )
                done += cur.rowcount
            con.commit()
            if done % 120 < 13:
                print(f"  {done}/{len(rows)}")
    # 兜底：填 pos_zh
    for r in con.execute("SELECT id, pos, pos_zh FROM vocab WHERE level IN ('N5','N4','N3','N2','N1') AND (pos_zh IS NULL OR pos_zh='')"):
        con.execute("UPDATE vocab SET pos_zh=? WHERE id=?", (pos_zh(json.loads(r["pos"] or "[]")), r["id"]))
    con.commit()
    print(f"释义清洗完成：{done}/{len(rows)}")


def translate_examples(con, client: LLMClient) -> None:
    rows = [dict(r) for r in con.execute(
        "SELECT id, examples FROM vocab WHERE level IN ('N5','N4','N3','N2','N1') ORDER BY level, id"
    )]
    jobs = []
    parsed = {}
    for r in rows:
        ex = json.loads(r["examples"] or "[]")
        parsed[r["id"]] = ex
        for i, e in enumerate(ex):
            if e.get("ja") and not e.get("zh"):
                jobs.append((r["id"], i, e["ja"]))
    print(f"待翻译例句：{len(jobs)}")
    if not jobs:
        return

    def work(batch):
        items = "\n".join(f"[{k}] {ja}" for k, (_, _, ja) in enumerate(batch))
        try:
            res = client.chat_json([{"role": "user", "content": EXAMPLE_PROMPT.format(items=items)}], temperature=0.15)
            if isinstance(res, dict):
                res = res.get("items") or res.get("data") or []
            return batch, res
        except Exception as e:
            print("  batch ERR", repr(e)[:100])
            return batch, []

    batches = [jobs[i:i + 16] for i in range(0, len(jobs), 16)]
    done = 0
    touched = set()
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(work, b) for b in batches]
        for f in as_completed(futs):
            batch, res = f.result()
            for item in res or []:
                if not isinstance(item, dict):
                    continue
                try:
                    k = int(item.get("key"))
                except Exception:
                    continue
                zh = (item.get("zh") or "").strip()
                if 0 <= k < len(batch) and zh:
                    vid, idx, _ = batch[k]
                    parsed[vid][idx]["zh"] = zh
                    touched.add(vid)
                    done += 1
            # 每批落一次相关行
            for vid in {b[0] for b in batch if b[0] in touched}:
                pass
    for vid in touched:
        con.execute("UPDATE vocab SET examples=? WHERE id=?", (json.dumps(parsed[vid], ensure_ascii=False), vid))
    con.commit()
    print(f"例句翻译完成：{done}/{len(jobs)}")


def main() -> None:
    init_db()
    con = connect()
    client = LLMClient()
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    t0 = time.time()
    if which in ("all", "meanings"):
        clean_meanings(con, client)
    if which in ("all", "examples"):
        translate_examples(con, client)
    print(f"耗时 {time.time() - t0:.1f}s")
    con.close()


if __name__ == "__main__":
    main()
