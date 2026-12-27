"""把 user_data/hero3046/文法精讲 的图片按文件名匹配到 grammar 条目，复制到 web/assets/grammar_notes/。

生成 data/grammar_notes.json：{gid: [{file, title}, ...]}（均为本地个人学习用，不入 git）。
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jp_learning.db import connect  # noqa: E402

SRC = ROOT / "user_data" / "hero3046" / "文法精讲"
OUT_IMG = ROOT / "web" / "assets" / "grammar_notes"
OUT_MAP = ROOT / "data" / "grammar_notes.json"
IMG_EXT = {".jpg", ".jpeg", ".png"}

SPLIT = re.compile(r"[、,，/／+＋・\s]+")
LEAD = re.compile(r"^[\s【\[(（]*\d*(?:\.\d+)?[\s】\])）]*")
TRAIL = re.compile(r"[\s\d１２３４５６７８９]+$")


def norm(s: str) -> str:
    s = str(s or "").strip()
    s = s.replace("〜", "").replace("～", "").replace("~", "")
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = re.sub(r"\s+", "", s)
    return s


def main() -> None:
    con = connect()
    gm = {}
    for r in con.execute("SELECT gid, pattern FROM grammar"):
        parts = re.split(r"[/／]", r["pattern"] or "")
        for p in parts:
            k = norm(p)
            if k:
                gm.setdefault(k, r["gid"])
    con.close()

    OUT_IMG.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, list[dict]] = {}
    idx = 0
    unmatched = []
    for f in sorted(SRC.iterdir()):
        if f.suffix.lower() not in IMG_EXT:
            continue
        title = f.stem
        stem = TRAIL.sub("", LEAD.sub("", title))
        tokens = [norm(t) for t in SPLIT.split(stem) if norm(t)]
        hit_gids = []
        for t in tokens:
            if t in gm:
                hit_gids.append(gm[t])
                continue
            # 允许包含匹配（如图片标题含说明文字）
            for k, gid in gm.items():
                if len(k) >= 2 and (k in t or t in k):
                    hit_gids.append(gid)
                    break
        hit_gids = list(dict.fromkeys(hit_gids))
        if not hit_gids:
            unmatched.append(title)
            continue
        idx += 1
        new_name = f"n{idx:03d}{f.suffix.lower()}"
        shutil.copy2(f, OUT_IMG / new_name)
        for gid in hit_gids:
            mapping.setdefault(gid, []).append({"file": new_name, "title": title})
    OUT_MAP.write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    print("images matched:", idx, "gids:", len(mapping), "unmatched:", len(unmatched))
    print("unmatched samples:", unmatched[:20])


if __name__ == "__main__":
    main()
