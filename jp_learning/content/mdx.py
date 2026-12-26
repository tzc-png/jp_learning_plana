"""MDX 词典读取与解析辅助。"""
from __future__ import annotations

import html as _html
import re
from pathlib import Path

from readmdict import MDX

LINK_RE = re.compile(r"^@@@LINK=(.+?)\s*$", re.S)
CIRCLED = "⓪①②③④⑤⑥⑦⑧⑨"
CIRCLED_MAP = {c: str(i) for i, c in enumerate(CIRCLED)}
CIRCLED_MAP["◎"] = "0"


def load_mdx(path: str | Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in MDX(str(path)).items():
        out[k.decode("utf-8", "ignore")] = v.decode("utf-8", "ignore").strip()
    return out


def resolve_link(d: dict[str, str], key: str, depth: int = 4) -> tuple[str | None, str]:
    """解析 @@@LINK 重定向，返回 (最终内容, 最终键)。"""
    cur = key
    for _ in range(depth):
        v = d.get(cur)
        if v is None:
            return None, cur
        m = LINK_RE.match(v)
        if not m:
            return v, cur
        cur = m.group(1)
    return None, cur


def html_to_text(s: str) -> str:
    s = re.sub(r"(?i)<br\s*/?>", "\n", s or "")
    s = re.sub(r"(?i)</(p|div|li|tr|h\d|dd|dt)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = _html.unescape(s)
    s = re.sub(r"[ \t　]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def parse_pitch(tail: str) -> str:
    """把音调标记（①②◎ 或数字）转成数字串，如 '①' -> '1'，'◎' -> '0'。"""
    if not tail:
        return ""
    out = []
    for ch in tail:
        if ch in CIRCLED_MAP:
            out.append(CIRCLED_MAP[ch])
        elif ch.isdigit():
            out.append(ch)
    return "".join(out)


MOJI_KEY_RE = re.compile(r"^(.+?)【(.+?)】$")
PITCH_TAIL_RE = re.compile(r"[⓪①②③④⑤⑥⑦⑧⑨◎0-9]+$")


def parse_moji_key(key: str) -> tuple[str, str, str]:
    """MOJi 词条键 -> (词头, 读音, 音调)。如 '会う【あう①】' -> ('会う','あう','1')。"""
    m = MOJI_KEY_RE.match(key)
    if not m:
        return key, "", ""
    word, inner = m.group(1), m.group(2)
    tail = PITCH_TAIL_RE.search(inner)
    if tail:
        reading = inner[: tail.start()]
        pitch = parse_pitch(tail.group(0))
    else:
        reading, pitch = inner, ""
    return word, reading, pitch


class MojiParser:
    """把 MOJi 词条 HTML 解析成结构化字段。"""

    ENTRY_RE = re.compile(r'<h3 class="entry_name">(.*?)</h3>', re.S)
    POS_RE = re.compile(r'<div class="cixing_title">(.*?)</div>', re.S)
    EXPL_RE = re.compile(r'<div class="explanation">(.*?)</div>', re.S)
    SENT_RE = re.compile(
        r'<div class="sentence">\s*<div class="sentence_o">(.*?)</div>\s*<div class="sentence_t">(.*?)</div>',
        re.S,
    )

    @classmethod
    def parse(cls, html: str) -> dict:
        def clean(x: str) -> str:
            return html_to_text(x).strip()

        pos = [clean(p) for p in cls.POS_RE.findall(html)]
        explanations = [clean(e) for e in cls.EXPL_RE.findall(html)]
        sentences = [{"ja": clean(a), "zh": clean(b)} for a, b in cls.SENT_RE.findall(html)]
        # 去掉例句里重复的同一个中文翻译
        seen = set()
        expl = []
        for e in explanations:
            if e and e not in seen:
                seen.add(e)
                expl.append(e)
        return {"pos": pos, "explanations": expl, "sentences": sentences}
