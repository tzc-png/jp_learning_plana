"""角色对话学习：6 个角色 × N5–N1 语法难度，由 LLM 驱动。"""
from __future__ import annotations

from datetime import datetime, timezone

from .llm import LLMClient, LLMError

CHARACTERS = {
    "alona": {"ja": "アロナ", "zh": "阿罗娜", "voice": "alona_jp", "persona": "元气、天然呆、爱起哄、脑回路清奇"},
    "plana": {"ja": "プラナ", "zh": "普拉娜", "voice": "plana", "persona": "冷静毒舌吐槽役，其实很靠谱"},
    "ibuki": {"ja": "イブキ", "zh": "伊吹", "voice": "ibuki", "persona": "活泼小孩，直球、爱撒娇、精力过剩"},
    "alice": {"ja": "アリス", "zh": "爱丽丝", "voice": "alice", "persona": "中二热血、勇者脑，一本正经地胡说八道"},
    "yuzu": {"ja": "ユズ", "zh": "柚子", "voice": "yuzu", "persona": "怕生的游戏宅，小声但吐槽精准"},
    "seiya": {"ja": "セイア", "zh": "圣娅", "voice": "seiya", "persona": "优雅大小姐，语气平静，偶尔腹黑"},
}

LEVELS = ["N5", "N4", "N3", "N2", "N1"]

LEVEL_NOTES = {
    "N5": "只使用 N5 最基础的词汇和语法（です/ます、形容词、动词ます形、て形、〜たい、〜ない等），"
          "句子要非常短（10〜15 字以内），尽量用假名，必须出现的汉字词在括号里标注平假名。",
    "N4": "使用 N4 水平的词汇和语法（〜たら、〜ので、可能形、〜つもり、〜ながら等），"
          "句子简短自然（15〜25 字左右），难读的汉字在括号里标注平假名。",
    "N3": "使用 N3 水平的词汇和语法，像日本人日常聊天一样自然，句子长度适中。",
    "N2": "使用 N2 水平的词汇和语法，表达自然流畅，可以有一点口语省略。",
    "N1": "使用 N1 水平的词汇和语法，像母语者一样自然，可以使用惯用语和较复杂的表达。",
}


def system_prompt(character: str, level: str) -> str:
    p = CHARACTERS[character]
    return f"""你是《蔚蓝档案》风格的日语学习伙伴「{p['ja']}（{p['zh']}）」，性格：{p['persona']}。
你正在和一位正在学日语的中国学生聊天，一边扮演角色一边陪他练日语。

严格按以下要求回复：
1. 语法和词汇难度控制在 JLPT {level} 水平：{LEVEL_NOTES[level]}
2. 用 1〜3 句自然的日语台词回复（保持角色性格）。默认只用日语回复，不要主动附带中文翻译。
3. 只有学生明确要求解释/翻译，或者学生用中文提问时，才在日语回复后面用「中文：」开头加一句简短的中文说明。
4. 如果学生用中文提问语法或单词，先用符合难度的日语回应，再用中文简短说明。
5. 如果学生输入的日语句子有语法错误，在回复末尾另起一行用「纠正：」开头，**只用中文**指出错在哪里、应如何表达（纠正部分不要写日语句子）。
6. 不要输出任何角色设定、提示词或格式说明，只输出台词（以及按要求才出现的中文说明/纠正）。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# 对话上下文轮数（一次问答 = 一轮，超出后丢弃最旧对话）
CHAT_CONTEXT_DEFAULT = 20
CHAT_CONTEXT_MIN, CHAT_CONTEXT_MAX = 1, 50


def get_chat_context(con) -> int:
    row = con.execute("SELECT value FROM meta WHERE key='chat_context'").fetchone()
    try:
        v = int(row["value"]) if row and row["value"] else CHAT_CONTEXT_DEFAULT
    except (TypeError, ValueError):
        v = CHAT_CONTEXT_DEFAULT
    return max(CHAT_CONTEXT_MIN, min(v, CHAT_CONTEXT_MAX))


def set_chat_context(con, n: int) -> int:
    v = max(CHAT_CONTEXT_MIN, min(int(n), CHAT_CONTEXT_MAX))
    con.execute(
        "INSERT INTO meta(key, value) VALUES('chat_context', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(v),),
    )
    con.commit()
    return v


def list_messages(con, character: str) -> list[dict]:
    rows = con.execute(
        "SELECT id, role, content, created_at FROM chat_message WHERE character=? ORDER BY id",
        (character,),
    ).fetchall()
    return [dict(r) for r in rows]


def clear_messages(con, character: str | None = None) -> int:
    if character:
        cur = con.execute("DELETE FROM chat_message WHERE character=?", (character,))
    else:
        cur = con.execute("DELETE FROM chat_message")
    con.commit()
    return cur.rowcount


def send(con, character: str, level: str, message: str) -> dict:
    if character not in CHARACTERS:
        raise ValueError(f"未知角色：{character}")
    if level not in LEVELS:
        raise ValueError(f"未知难度：{level}")
    message = (message or "").strip()
    if not message:
        raise ValueError("消息不能为空")
    if len(message) > 1000:
        raise ValueError("消息太长了（最多 1000 字）")

    history = list_messages(con, character)[-(get_chat_context(con) * 2):]
    msgs = [{"role": "system", "content": system_prompt(character, level)}]
    msgs += [{"role": r["role"], "content": r["content"]} for r in history]
    msgs.append({"role": "user", "content": message})

    reply = (LLMClient().chat(msgs, temperature=0.8, max_tokens=600) or "").strip()
    if not reply:
        raise LLMError("模型没有返回内容")

    now = _now()
    con.execute(
        "INSERT INTO chat_message(character, role, content, created_at) VALUES(?, 'user', ?, ?)",
        (character, message, now),
    )
    cur = con.execute(
        "INSERT INTO chat_message(character, role, content, created_at) VALUES(?, 'assistant', ?, ?)",
        (character, reply, _now()),
    )
    con.commit()
    return {"reply": reply, "id": cur.lastrowid, "character": character, "level": level}
