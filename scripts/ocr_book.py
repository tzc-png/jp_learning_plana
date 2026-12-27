#!/usr/bin/env python3
"""把《超好笑！我是日语学习书》扫描版 OCR 成文本（日文 + 中文双通道）。

用 EasyOCR（conda jp_learning 环境，.venv-ocr 已废弃），输出 ai_data/processed/book_ocr/ 每页一个 txt，
以及合并文件 ai_data/processed/book_ocr_full.txt。

用法：/home/tzc/miniconda3/envs/jp_learning/bin/python scripts/ocr_book.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import easyocr

ROOT = Path(__file__).resolve().parent.parent
BOOK = ROOT / "user_data" / "data" / "超好笑我是日语学习书 (（韩）朴智炫著；崔英兰，朴海燕译, (韩)朴智炫著 , 崔英兰, 朴海燕译, 朴海燕 etc.) (z-library.sk, 1lib.sk, z-lib.sk).pdf"
WORK = Path("/tmp/book_pages")
OUT = ROOT / "ai_data" / "processed" / "book_ocr"

START = int(sys.argv[1]) if len(sys.argv) > 1 else 1
END = int(sys.argv[2]) if len(sys.argv) > 2 else 211
DPI = int(sys.argv[3]) if len(sys.argv) > 3 else 150
LANGS = sys.argv[4] if len(sys.argv) > 4 else "ja"   # ja | ja+zh


def render(start: int, end: int) -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    for p in range(start, end + 1):
        out = WORK / f"p{p:03d}.png"
        if out.exists() and out.stat().st_size > 0:
            continue
        subprocess.run(
            ["pdftoppm", "-f", str(p), "-l", str(p), "-r", str(DPI), "-png", str(BOOK), str(WORK / f"p{p:03d}")],
            check=True, capture_output=True,
        )
        # pdftoppm 命名是 p001-001.png
        gen = WORK / f"p{p:03d}-{p:03d}.png"
        if gen.exists():
            gen.rename(out)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    print("加载模型...", flush=True)
    ja = easyocr.Reader(["ja"], gpu=False, verbose=False)
    zh = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False) if "zh" in LANGS else None

    full_parts = []
    t0 = time.time()
    for p in range(START, END + 1):
        img = WORK / f"p{p:03d}.png"
        if not img.exists():
            render(p, p)
        if not img.exists():
            continue
        ja_lines = ja.readtext(str(img), detail=0, paragraph=False)
        if zh:
            zh_lines = zh.readtext(str(img), detail=0, paragraph=False)
            block = f"\n===== 第 {p} 页 =====\n[JP]\n" + "\n".join(ja_lines) + "\n[ZH]\n" + "\n".join(zh_lines) + "\n"
        else:
            block = f"\n===== 第 {p} 页 =====\n" + "\n".join(ja_lines) + "\n"
        (OUT / f"p{p:03d}.txt").write_text(block, encoding="utf-8")
        full_parts.append(block)
        if p % 10 == 0:
            print(f"... {p}/{END} ({time.time()-t0:.0f}s)", flush=True)
    (ROOT / "ai_data" / "processed" / "book_ocr_full.txt").write_text("".join(full_parts), encoding="utf-8")
    print(f"完成 {START}-{END}，耗时 {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
