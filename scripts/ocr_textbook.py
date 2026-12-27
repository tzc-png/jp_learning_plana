#!/usr/bin/env python3
"""OCR《新日本语教程》6 册扫描版（EasyOCR 日文模型，conda jp_learning 环境，优先用 GPU）。

输出：ai_data/processed/textbook_ocr/<book>/pNNN.txt（每页一个文件，可断点续跑）
      ai_data/processed/textbook_ocr/<book>_full.txt（合并）
book: chu1 / chu2 / zhong1 / zhong2 / gao1 / gao2

用法：
  /home/tzc/miniconda3/envs/jp_learning/bin/python scripts/ocr_textbook.py --book chu1
  /home/tzc/miniconda3/envs/jp_learning/bin/python scripts/ocr_textbook.py --all --workers 2
"""
from __future__ import annotations

import argparse
import concurrent.futures
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "6")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "user_data" / "hero3046" / "主教材《新日本语教程》+《超好笑我是日语学习书》"
OUT_ROOT = ROOT / "ai_data" / "processed" / "textbook_ocr"
WORK_ROOT = ROOT / "tmp" / "textbook_pages"
DPI = 150

BOOKS = {
    "chu1": ("《新日本语教程》初1.pdf", "新日本语教程 初级1", "N5"),
    "chu2": ("《新日本语教程》初级2.pdf", "新日本语教程 初级2", "N4"),
    "zhong1": ("新日本语教程（中级1）.pdf", "新日本语教程 中级1", "N3"),
    "zhong2": ("新日本语教程（中级2）.pdf", "新日本语教程 中级2", "N2"),
    "gao1": ("新日本语教程高级1.pdf", "新日本语教程 高级1", "N1"),
    "gao2": ("新日本语教程高级2.pdf", "新日本语教程 高级2", "N1"),
}

_readers = None


def _init_workers():
    global _readers
    import easyocr
    import torch
    use_gpu = torch.cuda.is_available()
    if use_gpu:
        # 限制每个进程的显存，避免多 worker + TTS 时 CUDA OOM
        torch.cuda.set_per_process_memory_fraction(float(os.environ.get("OCR_GPU_FRAC", "0.24")))
    ja = easyocr.Reader(["ja"], gpu=use_gpu, verbose=False)
    _readers = (ja,)


def _page_count(pdf: Path) -> int:
    out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if line.startswith("Pages:"):
            return int(line.split()[1])
    raise RuntimeError(f"无法读取页数: {pdf}")


def _render(pdf: Path, page: int, out_png: Path) -> bool:
    if out_png.exists() and out_png.stat().st_size > 0:
        return True
    out_png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(DPI), "-png", str(pdf), str(out_png.with_suffix(""))],
        capture_output=True,
    )
    gen = out_png.with_name(f"{out_png.stem}-{page:03d}.png")
    if gen.exists():
        gen.rename(out_png)
    elif out_png.with_name(f"{out_png.stem}-{page}.png").exists():
        out_png.with_name(f"{out_png.stem}-{page}.png").rename(out_png)
    return out_png.exists()


def _ocr_page(task: tuple[str, int]) -> str:
    book, page = task
    pdf_name, _, _ = BOOKS[book]
    pdf = SRC_DIR / pdf_name
    out_dir = OUT_ROOT / book
    out_file = out_dir / f"p{page:03d}.txt"
    if out_file.exists() and out_file.stat().st_size > 0:
        return "skip"
    img = WORK_ROOT / book / f"p{page:03d}.png"
    if not _render(pdf, page, img):
        return "fail"
    ja = _readers[0]
    try:
        ja_lines = ja.readtext(str(img), detail=0, paragraph=False)
    except Exception as e:  # 例如 CUDA OOM：跳过该页，之后可断点续跑补上
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass
        print(f"[{book}] page {page} 失败: {str(e)[:100]}", flush=True)
        try:
            img.unlink()
        except OSError:
            pass
        return "fail"
    block = f"\n===== 第 {page} 页 =====\n[JP]\n" + "\n".join(ja_lines) + "\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file.write_text(block, encoding="utf-8")
    try:
        img.unlink()  # 释放磁盘
    except OSError:
        pass
    return "ok"


def merge(book: str) -> None:
    out_dir = OUT_ROOT / book
    files = sorted(out_dir.glob("p*.txt"))
    if not files:
        return
    (OUT_ROOT / f"{book}_full.txt").write_text(
        "".join(f.read_text(encoding="utf-8") for f in files), encoding="utf-8"
    )
    print(f"{book}: merged {len(files)} pages", flush=True)


def run_book(book: str, workers: int) -> None:
    pdf_name, title, level = BOOKS[book]
    pdf = SRC_DIR / pdf_name
    total = _page_count(pdf)
    tasks = [(book, p) for p in range(1, total + 1)]
    print(f"[{book}] {title} ({level}) {total} pages, workers={workers}", flush=True)
    t0 = time.time()
    done = ok = fail = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers, initializer=_init_workers) as ex:
        for r in ex.map(_ocr_page, tasks, chunksize=4):
            done += 1
            if r == "ok":
                ok += 1
            elif r == "fail":
                fail += 1
            if done % 20 == 0 or done == total:
                print(f"[{book}] {done}/{total} ok={ok} skip={done-ok-fail} fail={fail} {time.time()-t0:.0f}s", flush=True)
    merge(book)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", choices=list(BOOKS))
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    books = list(BOOKS) if args.all else ([args.book] if args.book else None)
    if not books:
        ap.print_help()
        return
    # 按 N5→N1 顺序：chu1, chu2, zhong1, zhong2, gao1, gao2
    for b in books:
        run_book(b, args.workers)


if __name__ == "__main__":
    main()
