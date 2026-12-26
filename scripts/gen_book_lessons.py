#!/usr/bin/env python3
"""按《超好笑！我是日语学习书》各章**具体内容**做“换皮二创”生成小剧场。

- 实际日语句子来自 ai_data/processed/book_ocr/ 的 OCR 结果（由 scripts/ocr_book.py 生成）。
- 6 个角色均衡出场；名字与音色一一对应。
- zh 翻译只写对白本身，不夹舞台指示。

只写 data/jp.db 的 lesson 表；source = 'book-reskin:deepseek'；slug = book-chNN。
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

CHARACTERS = {
    "alona": {"ja": "アロナ", "zh": "阿罗娜", "persona": "元气、天然呆、爱起哄、脑回路清奇"},
    "plana": {"ja": "プラナ", "zh": "普拉娜", "persona": "冷静毒舌吐槽役，其实很靠谱"},
    "ibuki": {"ja": "イブキ", "zh": "伊吹", "persona": "活泼小孩，直球、爱撒娇、精力过剩"},
    "alice": {"ja": "アリス", "zh": "爱丽丝", "persona": "中二热血、勇者脑，一本正经地胡说八道"},
    "yuzu": {"ja": "ユズ", "zh": "柚子", "persona": "怕生的游戏宅，小声但吐槽精准"},
    "seiya": {"ja": "セイア", "zh": "圣娅", "persona": "优雅大小姐，语气平静，偶尔腹黑"},
}
ORDER = ["alona", "plana", "ibuki", "alice", "yuzu", "seiya"]


def cast_for(index: int) -> list[str]:
    return [ORDER[index % 6], ORDER[(index + 1) % 6], ORDER[(index + 3) % 6]]


# 每章：chapter/topic/title/grammar/vocab 为骨架；book_ref 由 OCR 实际句子填充（生成前用 load_ref 覆盖）。
BOOK = [
    {"chapter": 1, "topic": "职业与自我介绍",
     "title": "联谊现场大翻车：你到底是干什么的？！",
     "grammar": "名词谓语的肯定（名词+です）/ 否定（ではありません）/ 疑问（ですか）/ の 的用法",
     "vocab": "かいしゃいん、せんせい、がくせい、にほんじん、ともだち、わたし"},
    {"chapter": 2, "topic": "时间与课程",
     "title": "跳伞跳到一半：现在几点？该午休了吧！",
     "grammar": "时间表达 / 从…到…（〜から〜まで）/ 基数词",
     "vocab": "いま、なんじ、じゅぎょう、やすみ、あさ、ひる"},
    {"chapter": 3, "topic": "指示代词与场所",
     "title": "这里是哪儿？谁来解释一下这本笔记本！",
     "grammar": "指示代词（これ・それ・あれ・どれ / ここ・そこ・あそこ・どこ）/ 名词谓语过去式（でした / ではありませんでした）",
     "vocab": "ここ、どこ、これ、それ、ノート、きのう"},
    {"chapter": 4, "topic": "い形容词",
     "title": "哪家店又便宜又好吃？街头美食侦探出动",
     "grammar": "い形容词肯定（〜いです）/ 否定（〜くありません）/ 连体形 / て形（〜くて）",
     "vocab": "みせ、おいしい、やすい、てんき、いい、たかい"},
    {"chapter": 5, "topic": "な形容词",
     "title": "泳池边的凡尔赛：你喜欢运动还是旅行？",
     "grammar": "な形容词肯定（〜です）/ 否定（〜ではありません）/ 连体形（〜な）/ て形（〜で）",
     "vocab": "スポーツ、すき、きれい、ゆうめい、りょこう、ところ"},
    {"chapter": 6, "topic": "形容词过去式",
     "title": "请问你小时候是什么样的孩子？",
     "grammar": "い形容词过去（〜かったです）/ な形容词过去（〜でした）/ 〜が好きでした / 〜がほしかったです",
     "vocab": "げんき、いぬ、すき、かわいい、にんぎょう、ほしい"},
    {"chapter": 7, "topic": "动词ます形与助词",
     "title": "恐龙巴士出发！下班后你打算干什么？",
     "grammar": "动词ます形 / 助词 に・を・へ・で",
     "vocab": "いえ、かえる、じてんしゃ、あした、いきます、なに"},
    {"chapter": 8, "topic": "ます形四种时态",
     "title": "周末你干什么了？",
     "grammar": "ます形现在肯定/否定/过去肯定/过去否定",
     "vocab": "やすむ、しごと、どようび、ともだち、あう、しゅうまつ"},
    {"chapter": 9, "topic": "います・あります与数量",
     "title": "百货商店扫货：这个多少钱？",
     "grammar": "います（人/动物）/ あります（事物）/ いくらですか / 助数词",
     "vocab": "デパート、いくら、えん、にほん、ちゅうごく、あります"},
    {"chapter": 10, "topic": "邀请与动词方",
     "title": "来月球吃晚饭吗？",
     "grammar": "〜ましょう / 〜ませんか / 动词ます形+方（方法）",
     "vocab": "ばんごはん、たべる、いっしょに、さそう、せつめい、かた"},
    {"chapter": 11, "topic": "愿望表达（〜たい）",
     "title": "困在荒岛才想起去旅行",
     "grammar": "〜たいです / 〜たかったです / 〜たくありません / 〜たくありませんでした",
     "vocab": "りょこう、にほん、いく、おかね、きのう、どこ"},
    {"chapter": 12, "topic": "て形与指路",
     "title": "别动！我就在2号出口站着",
     "grammar": "て形+います / 〜てから / 〜てください / 〜てみます",
     "vocab": "みち、わたる、まっすぐ、あるく、たつ、でぐち"},
    {"chapter": 13, "topic": "许可与禁止",
     "title": "这里不能停车！快挪车！",
     "grammar": "〜てもいいですか / 〜てはいけません / 〜ておきます / 〜てしまいます",
     "vocab": "くるま、とめる、どうろ、うごく、しまる、まえ"},
    {"chapter": 14, "topic": "〜た後で・〜たことがある",
     "title": "吃完正餐来块蛋糕吗？",
     "grammar": "〜た後で / 〜たことがあります / 〜たほうがいいです / 〜たり〜たりします",
     "vocab": "ごはん、ケーキ、たべる、あとで、ダイエット、いい"},
]


def load_ref() -> dict[int, str]:
    """从 OCR 结果里为每章抽取实际句子（供 prompt 参考）。

    优先读 ai_data/processed/book_chapters.json（人工整理后的每章参考句子）。
    若不存在，则直接拼接整本书 OCR 文本，让模型自行找对应章节的句子。
    """
    ref_file = ROOT / "ai_data" / "processed" / "book_chapters.json"
    if ref_file.exists():
        data = json.loads(ref_file.read_text(encoding="utf-8"))
        return {int(k): v for k, v in data.items()}

    full = ROOT / "ai_data" / "processed" / "book_ocr_full.txt"
    text = full.read_text(encoding="utf-8") if full.exists() else ""
    # 整本书太长，截取前 N 字符给模型参考（模型会按主题自行匹配）
    return {ch["chapter"]: text[:40000] for ch in BOOK}


PROMPT = """你是擅长写搞笑情景对话的日语老师，面向中国零基础学习者（JLPT N5 水平）。
我们正在做一套“二次元小剧场”日语课：参考下面这本日语入门教材某一章的**真实日语句子**，做“换皮二创”：
- 保留该章的**生活情景、语法点和核心句型**（下面的「参考句子」是该章实际出现的句子，尽量把它们的意思融入对话，但可以换个说法、展开成多轮）；
- 把原书里的路人角色换成我们指定的二次元角色，用角色性格重新演绎成一个搞笑小品；
- 对话必须是**你原创**的，不要照抄原书整段对话或原书人物名字，也不要提及书名。

我们的角色（speaker 必须用下面 cast 里的英文 key，名字与音色一一对应，不可混用）：
{cast_desc}

请为下面这一课生成内容，**只输出严格合法的 JSON**，结构如下：
{{
  "slug": "{slug}",
  "level": "N5",
  "book_chapter": {chapter},
  "title": "{title}",
  "subtitle": "{subtitle}",
  "topic": "{topic}",
  "scene": "一句场景设定（25~50字，搞笑，提到本课出场角色）",
  "lines": [
    {{"speaker": "只能填本课 cast 中的 key", "ja": "简单的 N5 日语台词（一句不超过 24 字）", "zh": "自然的中文翻译"}}
  ],
  "vocab": [
    {{"word": "日语单词（从给定词汇里选 6 个）", "reading": "假名读音", "meaning_zh": "纯中文简洁释义", "mnemonic": "谐音或联想记忆法（搞笑、简短）"}}
  ],
  "grammar": {{"pattern": "本课核心语法", "formation": "接续方式（中文说明）", "tip": "3~4句中文讲解（搞笑但准确）"}},
  "quiz": [
    {{"q": "题干（中文提问，可含日语）", "choices": ["选项1","选项2","选项3","选项4"], "answer": 0, "explain": "答案解释（中文）"}}
  ]
}}

要求：
1. lines 共 10~14 句，只能使用本课 cast 里的角色，三个角色都要出场、交替发言（同一角色最多连说 2 句），像演小品：有冲突、吐槽、反转、包袱，最后自然落到本课语法与参考句子。台词中称呼对方用日语名（アロナ、プラナ、イブキ、アリス、ユズ、セイア）。
2. 日语台词简单、准确、自然，符合 N5 难度，围绕本课语法；尽量自然地用到参考句子里的表达。
3. **zh 只写台词本身自然、准确的中文翻译，绝对不要附加舞台指示、吐槽、说明、点评等任何多余内容**；确需语气提示时用全角括号（）括起来且不超过 6 个字。
4. vocab 共 6 个（从给定词汇里选），reading 假名正确，meaning_zh 纯中文，mnemonic 好笑好记不低俗。
5. quiz 出 3 道选择题（语法/词汇/情景理解），answer 为正确选项下标 0~3（0-based），choices 只有一个正确答案，答案位置不要都在同一处。

本课信息：
- 单元：第 {chapter} 课 · {topic}
- 标题：{title}
- 本课语法：{grammar}
- 给定词汇：{vocab}
- 参考句子（原书该章实际出现的句子）：{book_ref}
"""


def gen_one(client: LLMClient, item: dict, ref: str, cast: list[str]) -> dict | None:
    slug = f"book-ch{item['chapter']:02d}"
    subtitle = f"改编自《超好笑！我是日语学习书》第{item['chapter']}章 · {item['topic']}"
    cast_desc = "\n".join(
        f"- {k} = {CHARACTERS[k]['zh']}（{CHARACTERS[k]['ja']}）：{CHARACTERS[k]['persona']}" for k in cast
    )
    prompt = PROMPT.format(slug=slug, subtitle=subtitle, book_ref=ref[:6000], cast_desc=cast_desc, **item)
    try:
        data = client.chat_json([{"role": "user", "content": prompt}], temperature=0.85)
    except Exception as e:
        print("  ERR", slug, repr(e)[:150])
        return None
    if not isinstance(data, dict) or not data.get("lines"):
        print("  bad", slug, str(data)[:120])
        return None
    lines = []
    used = set()
    for ln in data.get("lines", []):
        if not isinstance(ln, dict) or not ln.get("ja"):
            continue
        spk = ln.get("speaker")
        if spk not in cast:
            for k in cast:
                if k not in used:
                    spk = k
                    break
            else:
                spk = cast[0]
        used.add(spk)
        lines.append({"speaker": spk, "ja": ln["ja"].strip(), "zh": (ln.get("zh") or "").strip()})
    vocab = [v for v in data.get("vocab", []) if isinstance(v, dict) and v.get("word")]
    quiz = []
    for q in data.get("quiz", []):
        if not isinstance(q, dict):
            continue
        choices = q.get("choices") or []
        ans = q.get("answer")
        if len(choices) == 4 and isinstance(ans, int) and 0 <= ans < 4 and q.get("q"):
            quiz.append({"q": q["q"], "choices": choices, "answer": ans, "explain": q.get("explain", "")})
    if len(lines) < 8 or len(vocab) < 4 or len(quiz) < 2:
        print("  incomplete", slug, len(lines), len(vocab), len(quiz))
        return None
    if len(used) < 3:
        print("  cast-underused", slug, sorted(used))
    data["lines"] = lines
    data["vocab"] = vocab
    data["quiz"] = quiz
    data["slug"] = slug
    data["level"] = "N5"
    data["book_chapter"] = item["chapter"]
    data["title"] = item["title"]
    data["subtitle"] = subtitle
    data["topic"] = item["topic"]
    data["source_book"] = "超好笑！我是日语学习书"
    data["cast"] = sorted(used)
    return data


def main() -> None:
    init_db()
    con = connect()
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    todo = [x for x in BOOK if not which or str(x["chapter"]) == which]
    refs = load_ref()
    client = LLMClient()
    t0 = time.time()
    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for i, item in enumerate(todo):
            cast = cast_for(item["chapter"] - 1)
            futs[ex.submit(gen_one, client, item, refs.get(item["chapter"], ""), cast)] = item
        for f in as_completed(futs):
            item = futs[f]
            data = f.result()
            if data:
                results[f"book-ch{item['chapter']:02d}"] = (item, data)
                print("OK", data["slug"], "cast", data["cast"], "lines", len(data["lines"]))
            else:
                print("FAIL", f"book-ch{item['chapter']:02d}")
    for slug, (item, data) in results.items():
        con.execute(
            """INSERT INTO lesson(slug, title, subtitle, topic, level, mascot, content, order_no, source)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(slug) DO UPDATE SET
                 title=excluded.title, subtitle=excluded.subtitle, topic=excluded.topic,
                 level=excluded.level, mascot=excluded.mascot, content=excluded.content,
                 order_no=excluded.order_no, source=excluded.source""",
            (slug, item["title"], data["subtitle"], item["topic"], "N5", "plana",
             json.dumps(data, ensure_ascii=False), 100 + item["chapter"], "book-reskin:deepseek"),
        )
    con.commit()
    print(f"完成 {len(results)}/{len(todo)}，耗时 {time.time() - t0:.1f}s")
    print("课程数：", [tuple(r) for r in con.execute("SELECT level, COUNT(*) FROM lesson GROUP BY level").fetchall()])
    con.close()


if __name__ == "__main__":
    main()
