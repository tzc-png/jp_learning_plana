#!/usr/bin/env python3
"""用书里每课「实战会话」原文，只换人名、不改内容，重新生成小剧场对话。

来源：ai_data/processed/book_chapters.json（已整理的实战会话原文）
写回 data/jp.db 的 lesson.content.lines（保留其余字段）。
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

PROMPT = """你是日语教材整理助手。下面是一本日语教材某一课的「实战会话」原文。请把它整理成结构化对话（用于二次元学习小剧场）。

**最重要**：对话内容必须**一字不差地照搬**下面的原句，只做一件事——把原句里的人名换成角色名，其余一个字都不许改。不要添加任何新句子、不要删减、不要改编、不要加入任何场景梗（跳伞、恐龙、月球、荒岛、勇者、魔王、剑、游戏等一律不要出现）。

人名替换规则：木村→アロナ、朴/パク→プラナ、キム→イブキ、佐藤→アリス、吉田→ユズ、田中→セイア、イー/李→アリス、ユン→セイア、山田→イブキ。（只有这些具体人名替换；「わたし」「あなた」「私」等人称代词和其余内容一律不动。）

输出严格 JSON：
{{"lines": [{{"speaker": "说话人的角色key（alona/plana/ibuki/alice/yuzu/seiya）", "ja": "替换人名后的日语句子（与原句完全一致，只改人名）", "zh": "这句的自然中文翻译"}}]}}

说明：speaker 按对话里实际说话的人判定（谁说的话就填谁的 key）；同一角色连续说多句是正常的，照实填。

实战会话原文：
{text}
"""


def regen_one(client: LLMClient, ch: int) -> list[dict] | None:
    ref = json.loads((ROOT / "ai_data" / "processed" / "book_chapters.json").read_text(encoding="utf-8"))
    text = ref.get(str(ch), "")
    m = re.search(r"实战会话[^：:]*[：:]\s*\n?(.*)", text, re.S)
    convo = (m.group(1) if m else text).strip()
    if not convo:
        print(f"  no convo ch{ch}")
        return None
    try:
        data = client.chat_json([{"role": "user", "content": PROMPT.format(text=convo)}], temperature=0.1, timeout=180)
    except Exception as e:
        print(f"  ERR ch{ch}: {e!r}")
        return None
    lines = []
    for ln in data.get("lines", []):
        if isinstance(ln, dict) and ln.get("ja") and ln.get("speaker"):
            lines.append({"speaker": ln["speaker"], "ja": ln["ja"].strip(), "zh": (ln.get("zh") or "").strip()})
    if len(lines) < 4:
        print(f"  too few ch{ch}: {len(lines)}")
        return None
    return lines


def main() -> None:
    init_db()
    con = connect()
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    chapters = [int(which)] if which else list(range(1, 15))
    client = LLMClient()
    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(regen_one, client, ch): ch for ch in chapters}
        for f in as_completed(futs):
            ch = futs[f]
            lines = f.result()
            if lines:
                results[ch] = lines
                print(f"OK ch{ch}: {len(lines)} 句, speakers={sorted({l['speaker'] for l in lines})}")
            else:
                print(f"FAIL ch{ch}")
    for ch, lines in results.items():
        slug = f"book-ch{ch:02d}"
        row = con.execute("SELECT content FROM lesson WHERE slug=?", (slug,)).fetchone()
        if not row:
            continue
        content = json.loads(row[0])
        content["lines"] = lines
        con.execute("UPDATE lesson SET content=? WHERE slug=?", (json.dumps(content, ensure_ascii=False), slug))
    con.commit()
    print(f"完成 {len(results)}/{len(chapters)}")
    con.close()


if __name__ == "__main__":
    main()
