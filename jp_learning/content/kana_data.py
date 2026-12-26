"""五十音数据定义。"""
from __future__ import annotations

VOWELS = ["a", "i", "u", "e", "o"]

# (行名, 平假名 5 个（缺位留 ""）, 罗马音 5 个)
BASIC = [
    ("あ行", ["あ", "い", "う", "え", "お"], ["a", "i", "u", "e", "o"]),
    ("か行", ["か", "き", "く", "け", "こ"], ["ka", "ki", "ku", "ke", "ko"]),
    ("さ行", ["さ", "し", "す", "せ", "そ"], ["sa", "shi", "su", "se", "so"]),
    ("た行", ["た", "ち", "つ", "て", "と"], ["ta", "chi", "tsu", "te", "to"]),
    ("な行", ["な", "に", "ぬ", "ね", "の"], ["na", "ni", "nu", "ne", "no"]),
    ("は行", ["は", "ひ", "ふ", "へ", "ほ"], ["ha", "hi", "fu", "he", "ho"]),
    ("ま行", ["ま", "み", "む", "め", "も"], ["ma", "mi", "mu", "me", "mo"]),
    ("や行", ["や", "", "ゆ", "", "よ"], ["ya", "", "yu", "", "yo"]),
    ("ら行", ["ら", "り", "る", "れ", "ろ"], ["ra", "ri", "ru", "re", "ro"]),
    ("わ行", ["わ", "", "", "", "を"], ["wa", "", "", "", "o"]),
]
SPECIAL = [("ん", "ン", "n")]

# 浊音：平假名, 片假名, 罗马音, 所属清音行
DAKUTEN = [
    ("が", "ガ", "ga", "か行"), ("ぎ", "ギ", "gi", "か行"), ("ぐ", "グ", "gu", "か行"),
    ("げ", "ゲ", "ge", "か行"), ("ご", "ゴ", "go", "か行"),
    ("ざ", "ザ", "za", "さ行"), ("じ", "ジ", "ji", "さ行"), ("ず", "ズ", "zu", "さ行"),
    ("ぜ", "ゼ", "ze", "さ行"), ("ぞ", "ゾ", "zo", "さ行"),
    ("だ", "ダ", "da", "た行"), ("ぢ", "ヂ", "ji", "た行"), ("づ", "ヅ", "zu", "た行"),
    ("で", "デ", "de", "た行"), ("ど", "ド", "do", "た行"),
    ("ば", "バ", "ba", "は行"), ("び", "ビ", "bi", "は行"), ("ぶ", "ブ", "bu", "は行"),
    ("べ", "ベ", "be", "は行"), ("ぼ", "ボ", "bo", "は行"),
]
HANDAKUTEN = [
    ("ぱ", "パ", "pa", "は行"), ("ぴ", "ピ", "pi", "は行"), ("ぷ", "プ", "pu", "は行"),
    ("ぺ", "ペ", "pe", "は行"), ("ぽ", "ポ", "po", "は行"),
]
# 拗音：平假名, 片假名, 罗马音
YOON = [
    ("きゃ", "キャ", "kya"), ("きゅ", "キュ", "kyu"), ("きょ", "キョ", "kyo"),
    ("しゃ", "シャ", "sha"), ("しゅ", "シュ", "shu"), ("しょ", "ショ", "sho"),
    ("ちゃ", "チャ", "cha"), ("ちゅ", "チュ", "chu"), ("ちょ", "チョ", "cho"),
    ("にゃ", "ニャ", "nya"), ("にゅ", "ニュ", "nyu"), ("にょ", "ニョ", "nyo"),
    ("ひゃ", "ヒャ", "hya"), ("ひゅ", "ヒュ", "hyu"), ("ひょ", "ヒョ", "hyo"),
    ("みゃ", "ミャ", "mya"), ("みゅ", "ミュ", "myu"), ("みょ", "ミョ", "myo"),
    ("りゃ", "リャ", "rya"), ("りゅ", "リュ", "ryu"), ("りょ", "リョ", "ryo"),
    ("ぎゃ", "ギャ", "gya"), ("ぎゅ", "ギュ", "gyu"), ("ぎょ", "ギョ", "gyo"),
    ("じゃ", "ジャ", "ja"), ("じゅ", "ジュ", "ju"), ("じょ", "ジョ", "jo"),
    ("びゃ", "ビャ", "bya"), ("びゅ", "ビュ", "byu"), ("びょ", "ビョ", "byo"),
    ("ぴゃ", "ピャ", "pya"), ("ぴゅ", "ピュ", "pyu"), ("ぴょ", "ピョ", "pyo"),
]
VOICED_YOON = [
    ("ぎゃ", "ギャ", "gya"), ("ぎゅ", "ギュ", "gyu"), ("ぎょ", "ギョ", "gyo"),
    ("じゃ", "ジャ", "ja"), ("じゅ", "ジュ", "ju"), ("じょ", "ジョ", "jo"),
    ("びゃ", "ビャ", "bya"), ("びゅ", "ビュ", "byu"), ("びょ", "ビョ", "byo"),
    ("ぴゃ", "ピャ", "pya"), ("ぴゅ", "ピュ", "pyu"), ("ぴょ", "ピョ", "pyo"),
]


def _kata(hira: str) -> str:
    return "".join(chr(ord(c) + 0x60) if 0x3041 <= ord(c) <= 0x3096 else c for c in hira)


def build_kana_rows() -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()

    def add(hira, kata, romaji, category, row, col, voiced_of=""):
        if not hira or hira in seen:
            return
        seen.add(hira)
        rows.append({
            "hiragana": hira, "katakana": kata, "romaji": romaji,
            "category": category, "row": row, "col": col, "voiced_of": voiced_of,
        })

    for row, chars, romajis in BASIC:
        for c, r, col in zip(chars, romajis, VOWELS):
            if c:
                add(c, _kata(c), r, "basic", row, col)
    for h, k, r in SPECIAL:
        add(h, k, r, "basic", "ん", "-")
    for h, k, r, row in DAKUTEN:
        add(h, k, r, "dakuten", row, "", voiced_of=h.replace("゙", ""))
    for h, k, r, row in HANDAKUTEN:
        add(h, k, r, "handakuten", row, "", voiced_of="")
    for h, k, r in YOON:
        add(h, k, r, "yoon", h[0] + "行", "", voiced_of=h[0])
    return rows
