#!/usr/bin/env python3
"""生成“自编小剧场”课程（原创，按 JLPT 等级），6 个角色均衡出场。

只写 data/jp.db 的 lesson 表；source = 'llm:deepseek'。
用法：
    .venv/bin/python scripts/gen_lessons.py            # 全部
    .venv/bin/python scripts/gen_lessons.py n4         # 只 N4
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
    """按轮换取 3 个角色，保证 6 个角色总体均衡。"""
    return [ORDER[index % 6], ORDER[(index + 1) % 6], ORDER[(index + 3) % 6]]


N5_LESSONS = [
    {"slug": "hello", "order": 1, "level": "N5", "topic": "打招呼与自我介绍",
     "title": "初次见面，请多关照（社恐的自我救赎）",
     "subtitle": "自我介绍 / 〜は…です / N5 第 1 课",
     "grammar": "〜は…です（名词 + は + 名词 + です）",
     "vocab": "わたし、あなた、はじめまして、せんせい、がくせい、よろしく"},
    {"slug": "what-is-this", "order": 2, "level": "N5", "topic": "这是什么",
     "title": "这到底是啥？！（这/那/那边的灵魂三问）",
     "subtitle": "これ・それ・あれ / 〜は何ですか / N5",
     "grammar": "〜は何ですか（这是什么）",
     "vocab": "これ、それ、あれ、ほん、かばん、みず、なん"},
    {"slug": "konbini", "order": 3, "level": "N5", "topic": "便利店购物",
     "title": "便利店大冒险：老板，这个多少钱！",
     "subtitle": "いくらですか / 〜をください / N5",
     "grammar": "〜をください（请给我～）",
     "vocab": "いくら、ください、みせ、りんご、みず、かう、いち、に、さん"},
    {"slug": "meshi", "order": 4, "level": "N5", "topic": "吃吃喝喝",
     "title": "干饭魂燃烧！今天吃啥？",
     "subtitle": "〜を食べる・飲む / おいしい / N5",
     "grammar": "〜を食べます・飲みます（吃/喝某物）",
     "vocab": "たべる、のむ、ごはん、みず、おいしい、パン、たまご"},
    {"slug": "family", "order": 5, "level": "N5", "topic": "家人与宠物",
     "title": "我家成员有点离谱",
     "subtitle": "います・あります / 助词 の / N5",
     "grammar": "〜がいます・あります（有～ / 存在）",
     "vocab": "かぞく、おとうさん、おかあさん、いぬ、ねこ、います、あります"},
    {"slug": "morning", "order": 6, "level": "N5", "topic": "时间与日常",
     "title": "闹钟又阵亡了：今天也要迟到吗",
     "subtitle": "何時ですか / 〜ます / N5",
     "grammar": "何時ですか（几点了）",
     "vocab": "いま、なんじ、あさ、おきる、ねる、がっこう、いきます"},
    {"slug": "lost", "order": 7, "level": "N5", "topic": "问路与位置",
     "title": "迷路了也不要慌（其实慌得要死）",
     "subtitle": "どこ・ここ・そこ・あそこ / 〜にあります / N5",
     "grammar": "〜はどこですか / 〜にあります（在～）",
     "vocab": "どこ、ここ、そこ、あそこ、えき、トイレ、あります、まえ"},
    {"slug": "adjectives", "order": 8, "level": "N5", "topic": "形容词吐槽大会",
     "title": "形容词吐槽大会：可愛い vs きれい",
     "subtitle": "い形容词・な形容词 / すき・きらい / N5",
     "grammar": "い形容词与な形容词的现在肯定",
     "vocab": "かわいい、きれい、おおきい、ちいさい、おもしろい、すき、きらい、へん"},
]

NEW_LESSONS = [
    {"slug": "n4-te-shimau", "order": 9, "level": "N4", "topic": "搞砸了与后悔",
     "title": "糟糕！全搞砸了怎么办？！",
     "subtitle": "〜てしまう / 〜ちゃう ／ N4",
     "grammar": "〜てしまう / 〜ちゃう（表示动作彻底完成，或不小心的遗憾）",
     "vocab": "わすれる、おとす、こわす、なくす、まちがえる、テスト"},
    {"slug": "n4-koto-ni-suru", "order": 10, "level": "N4", "topic": "决定与安排",
     "title": "我决定了！……才怪。",
     "subtitle": "〜ことにする・〜ことになる ／ N4",
     "grammar": "〜ことにする（决定做某事）",
     "vocab": "きめる、やめる、はじめる、しごと、りょこう、いえ"},
    {"slug": "n4-you-ni-suru", "order": 11, "level": "N4", "topic": "习惯养成",
     "title": "从明天开始早起！（明天复明天）",
     "subtitle": "〜ようにする・〜ようになる ／ N4",
     "grammar": "〜ようにする（尽量做到；注意要；养成习惯）",
     "vocab": "はやおき、うんどう、べんきょう、じょうず、なれる、まいにち"},
    {"slug": "n4-kara-node", "order": 12, "level": "N4", "topic": "借口与解释",
     "title": "迟到了？我有 108 个理由。",
     "subtitle": "〜ので・〜んです ／ N4",
     "grammar": "〜ので（因为……，所以……）",
     "vocab": "びょうき、あたま、いたい、つかれる、しんぱい、だいじょうぶ"},
    {"slug": "n3-ba-hodo", "order": 13, "level": "N3", "topic": "越…越…",
     "title": "越学越上头？还是越错越离谱？",
     "subtitle": "〜ば〜ほど ／ N3",
     "grammar": "〜ば〜ほど（越……越……）",
     "vocab": "れんしゅう、じょうず、かんがえる、むずかしい、コツ、つづける"},
    {"slug": "n3-masen-you-ni", "order": 14, "level": "N3", "topic": "愿望与习惯",
     "title": "我的愿望是……不加班！",
     "subtitle": "〜ますように・〜ことにしている ／ N3",
     "grammar": "〜ますように（希望……；愿……）",
     "vocab": "ねがい、かなう、たんじょうび、やくそく、まいにち、つづける"},
    {"slug": "n3-sei-de", "order": 15, "level": "N3", "topic": "甩锅与感谢",
     "title": "这锅我背……才怪！多亏了谁？",
     "subtitle": "〜おかげで・〜せいで ／ N3",
     "grammar": "〜せいで（因为……（导致不好的结果））",
     "vocab": "しっぱい、てんき、あめ、えいが、おもしろい、さむい"},
    {"slug": "n3-wake", "order": 16, "level": "N3", "topic": "逻辑推理",
     "title": "难怪如此！名侦探普拉娜的推理",
     "subtitle": "〜わけだ・〜わけではない ／ N3",
     "grammar": "〜わけだ（难怪；也就是说；自然就……）",
     "vocab": "りゆう、いみ、じじつ、たぶん、かならず、まちがい"},
    {"slug": "n2-kane-nai", "order": 17, "level": "N2", "topic": "危机与无奈",
     "title": "再这样下去要完！社畜的绝境求生",
     "subtitle": "〜かねない・〜ざるを得ない ／ N2",
     "grammar": "〜かねない（有可能（导致不好的结果））",
     "vocab": "きけん、しっぱい、あんしん、たいりょく、がまん、えらぶ"},
    {"slug": "n2-ni-hanshite", "order": 18, "level": "N2", "topic": "期待与现实",
     "title": "理想很丰满，现实……反着来",
     "subtitle": "〜に反して・〜ものの ／ N2",
     "grammar": "〜に反して（与……相反；违背……）",
     "vocab": "きたい、けっか、よそう、うらぎる、りそう、げんじつ"},
    {"slug": "n2-dokoroka", "order": 19, "level": "N2", "topic": "不止如此",
     "title": "不仅没瘦，反而……（减肥失败实录）",
     "subtitle": "〜どころか・〜ばかりか ／ N2",
     "grammar": "〜どころか（哪里是……，非但不是……反而……）",
     "vocab": "べんきょう、しごと、りょうり、そうじ、テスト、さいきん"},
    {"slug": "n2-dake-atte", "order": 20, "level": "N2", "topic": "不愧是…",
     "title": "不愧是前辈！但能不能别凡尔赛",
     "subtitle": "〜だけあって・〜ながらも ／ N2",
     "grammar": "〜だけあって / 〜だけに（正因为……（所以）；不愧是……）",
     "vocab": "せんぱい、じょうず、ふくざつ、りっぱ、しょうじき、きんちょう"},
    {"slug": "n1-nashi-ni", "order": 21, "level": "N1", "topic": "必要条件",
     "title": "没有你，这个项目就完了（真的）",
     "subtitle": "〜なしには・〜なくして ／ N1",
     "grammar": "〜なしに(は)（没有……（就……））",
     "vocab": "げんじょう、ふかのう、きょうりょく、しんらい、みとめる、じつげん"},
    {"slug": "n1-bekarazu", "order": 22, "level": "N1", "topic": "禁止与应当",
     "title": "禁止内卷！……但老板说べく働け",
     "subtitle": "〜べからず・〜べく ／ N1",
     "grammar": "〜べからず / 〜べからざる（不可以做；禁止做）",
     "vocab": "あなどる、ごうか、おごる、ふさわしい、たてまえ、ほんね"},
    {"slug": "n1-gatera", "order": 23, "level": "N1", "topic": "顺便与兼顾",
     "title": "散步顺便……把活干了？",
     "subtitle": "〜がてら・〜かたわら ／ N1",
     "grammar": "〜がてら（顺便……；在……的同时）",
     "vocab": "さんぽ、かいもの、しごと、べんきょう、ついで、はたらく"},
    {"slug": "n1-mamire", "order": 24, "level": "N1", "topic": "满是…与…气息",
     "title": "浑身是汗的青春，谁懂啊",
     "subtitle": "〜まみれ・〜めく・〜ならでは ／ N1",
     "grammar": "〜まみれ（沾满……；满是……）",
     "vocab": "あせ、ほこり、どろ、はる、なつ、ひかり"},
]

PROMPT = """你是擅长写搞笑情景对话的日语老师，面向中国学习者（本课等级：{level}）。
请写一个原创“二次元小剧场”日语课，**只输出严格合法的 JSON**，结构如下：
{{
  "slug": "{slug}",
  "level": "{level}",
  "title": "{title}",
  "subtitle": "{subtitle}",
  "scene": "一句场景设定（20~40字，搞笑）",
  "lines": [
    {{"speaker": "只能填本课 cast 中的 key", "ja": "日语台词（一句不超过 26 字）", "zh": "自然的中文翻译"}}
  ],
  "vocab": [
    {{"word": "日语单词（用下列给定词）", "reading": "假名读音", "meaning_zh": "纯中文简洁释义", "mnemonic": "谐音或联想记忆法（搞笑、简短）"}}
  ],
  "grammar": {{"pattern": "本课语法", "formation": "接续方式（中文说明）", "tip": "2~3句中文讲解（搞笑但准确）"}},
  "quiz": [
    {{"q": "题干（中文提问，可含日语）", "choices": ["选项1","选项2","选项3","选项4"], "answer": 0, "explain": "答案解释（中文）"}}
  ]
}}

本课出场角色（cast，speaker 只能从这几个里选，三个角色都要出场、交替发言，不要只让一两个说话）：
{cast_desc}

要求：
1. lines 共 10~12 句，三个角色都要有台词、交替出现（同一角色最多连说 2 句），像演小品：有冲突、吐槽、反转、包袱，自然落到本课语法和重点词。台词中互相称呼用日语名。
2. **日语台词要符合 {level} 难度、自然准确**，围绕本课语法点造句。
3. **zh 只写台词本身自然、准确的中文翻译，绝对不要附加舞台指示、吐槽、说明、点评等任何多余内容**；确需语气提示时用全角括号（）括起来且不超过 6 个字。
4. vocab 共 6 个（从给定词里选），reading 假名正确，meaning_zh 纯中文，mnemonic 好笑好记不低俗。
5. quiz 出 3 道选择题（语法/词汇），answer 为正确选项下标 0~3（0-based），choices 只有一个正确答案，答案位置不要都在同一处。

本课信息：
- 等级：{level}
- 主题：{topic}
- 标题：{title}
- 核心语法：{grammar}
- 语法参考：{grammar_ref}
- 给定词汇：{vocab}
"""


def grammar_ref(con, level: str, grammar: str) -> str:
    rows = con.execute(
        "SELECT pattern, formation, explanation_zh, meaning_zh FROM grammar WHERE level=?", (level,)
    ).fetchall()
    key = grammar.split("（")[0].split(" / ")[0].strip().lstrip("〜").strip()
    for r in rows:
        pat = (r["pattern"] or "").lstrip("〜")
        if key and (key in pat or pat.split("（")[0].strip() in key or pat.split(" ")[0].strip() == key):
            parts = [f"pattern: {r['pattern']}"]
            if r["formation"]:
                parts.append(f"接续: {r['formation']}")
            if r["meaning_zh"]:
                parts.append(f"释义: {r['meaning_zh']}")
            if r["explanation_zh"]:
                parts.append(f"讲解: {r['explanation_zh'][:220]}")
            return "；".join(parts)
    return grammar


def gen_one(client: LLMClient, item: dict, ref: str, cast: list[str]) -> dict | None:
    cast_desc = "\n".join(
        f"- {k} = {CHARACTERS[k]['zh']}（{CHARACTERS[k]['ja']}）：{CHARACTERS[k]['persona']}" for k in cast
    )
    prompt = PROMPT.format(grammar_ref=ref, cast_desc=cast_desc, **item)
    try:
        data = client.chat_json([{"role": "user", "content": prompt}], temperature=0.85)
    except Exception as e:
        print("  ERR", item["slug"], repr(e)[:150])
        return None
    if not isinstance(data, dict) or not data.get("lines"):
        print("  bad", item["slug"], str(data)[:120])
        return None
    lines = []
    used = set()
    for ln in data.get("lines", []):
        if not isinstance(ln, dict) or not ln.get("ja"):
            continue
        spk = ln.get("speaker")
        if spk not in cast:
            # 找还没用满的角色
            for k in cast:
                if k not in used:
                    spk = k
                    break
            else:
                spk = cast[0]
        used.add(spk)
        zh = (ln.get("zh") or "").strip()
        lines.append({"speaker": spk, "ja": ln["ja"].strip(), "zh": zh})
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
        print("  incomplete", item["slug"], len(lines), len(vocab), len(quiz))
        return None
    if len(used) < 3:
        print("  cast-underused", item["slug"], sorted(used))
    data["lines"] = lines
    data["vocab"] = vocab
    data["quiz"] = quiz
    data["slug"] = item["slug"]
    data["level"] = item["level"]
    data["title"] = item["title"]
    data["subtitle"] = item["subtitle"]
    data["topic"] = item["topic"]
    data["cast"] = sorted(used)
    return data


def main() -> None:
    init_db()
    con = connect()
    cols = [r[1] for r in con.execute("PRAGMA table_info(lesson)")]
    if "level" not in cols:
        con.execute("ALTER TABLE lesson ADD COLUMN level TEXT")
    con.execute("UPDATE lesson SET level='N5' WHERE level IS NULL OR level=''")
    con.commit()

    which = sys.argv[1].upper() if len(sys.argv) > 1 else ""
    all_lessons = N5_LESSONS + NEW_LESSONS
    todo = [x for x in all_lessons if not which or x["level"] == which]
    client = LLMClient()
    t0 = time.time()
    refs = {x["slug"]: grammar_ref(con, x["level"], x["grammar"]) for x in todo}
    results = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for i, item in enumerate(todo):
            cast = cast_for(all_lessons.index(item))
            futs[ex.submit(gen_one, client, item, refs[item["slug"]], cast)] = item
        for f in as_completed(futs):
            item = futs[f]
            data = f.result()
            if data:
                results[item["slug"]] = (item, data)
                print("OK", item["level"], item["slug"], "cast", data["cast"], "lines", len(data["lines"]))
            else:
                print("FAIL", item["slug"])
    for slug, (item, data) in results.items():
        con.execute(
            """INSERT INTO lesson(slug, title, subtitle, topic, level, mascot, content, order_no, source)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(slug) DO UPDATE SET
                 title=excluded.title, subtitle=excluded.subtitle, topic=excluded.topic,
                 level=excluded.level, mascot=excluded.mascot, content=excluded.content,
                 order_no=excluded.order_no, source=excluded.source""",
            (slug, item["title"], item["subtitle"], item["topic"], item["level"], "plana",
             json.dumps(data, ensure_ascii=False), item["order"], "llm:deepseek"),
        )
    con.commit()
    print(f"完成 {len(results)}/{len(todo)}，耗时 {time.time() - t0:.1f}s")
    print("课程数：", [tuple(r) for r in con.execute("SELECT level, COUNT(*) FROM lesson GROUP BY level").fetchall()])
    con.close()


if __name__ == "__main__":
    main()
