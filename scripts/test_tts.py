#!/usr/bin/env python3
"""逐个音色合成测试句并检查波形基本指标。

用法：/home/tzc/miniconda3/envs/jp_learning/bin/python scripts/test_tts.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "GPT_Sovits"))
from client import list_voices, synthesize  # noqa: E402

TEXT = "おはようございます。今日も一緒に日本語を勉強しましょう。"
OUT = ROOT / "data" / "tts_samples"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    voices = list_voices()
    ok = 0
    for name in voices:
        out = OUT / f"{name}.wav"
        synthesize(TEXT, str(out), voice=name)
        audio, sr = sf.read(str(out))
        peak = float(np.abs(audio).max())
        rms = float(np.sqrt((audio ** 2).mean()))
        dur = len(audio) / sr
        bad = (not np.isfinite(audio).all()) or peak < 0.05 or dur < 1.0
        print(f"{'FAIL' if bad else 'OK  '} {name:10s} {dur:5.2f}s  sr={sr}  peak={peak:.2f}  rms={rms:.3f}")
        ok += 0 if bad else 1
    print(f"{ok}/{len(voices)} 通过，样本在 {OUT}")


if __name__ == "__main__":
    main()
