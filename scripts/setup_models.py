#!/usr/bin/env python3
"""把 tmp/model 与 plana_chat 的模型整理进 GPT_Sovits/models/，并挑选参考音频。

只读取 tmp/model 与 plana_chat（绝不写入），所有产物写入 GPT_Sovits/models/。
用法：/home/tzc/miniconda3/envs/jp_learning/bin/python scripts/setup_models.py
"""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import soundfile as sf
import yaml

ROOT = Path(__file__).resolve().parent.parent
TMP = ROOT / "tmp" / "model"
PLANA_CHAT = Path("/home/tzc/developer/plana_chat")
OUT = ROOT / "GPT_Sovits" / "models"

JP_OK = re.compile(r"^[぀-ヿ一-鿿々ー、。！？…「」『』・]+$")


def pick_latest(paths: list[Path], key) -> Path:
    return max(paths, key=key)


def epoch_of(p: Path) -> tuple[int, int]:
    m = re.search(r"e(\d+)", p.name)
    e = int(m.group(1)) if m else 0
    m2 = re.search(r"_s(\d+)", p.name)
    return (e, int(m2.group(1)) if m2 else 0)


def copy_weights(char_dir: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    gpts = list(char_dir.rglob("GPT_weights*/*.ckpt"))
    vits = list(char_dir.rglob("SoVITS_weights*/*.pth"))
    if not gpts or not vits:
        raise FileNotFoundError(f"{char_dir} 缺少权重")
    g = pick_latest(gpts, epoch_of)
    s = pick_latest(vits, epoch_of)
    shutil.copy2(g, dst / "gpt.ckpt")
    shutil.copy2(s, dst / "sovits.pth")
    print(f"[权重] {dst.name}: GPT={g.name} SoVITS={s.name}")


def parse_all_txt(path: Path) -> dict[str, str]:
    mp: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 4:
            mp[Path(parts[0]).name] = parts[-1]
    return mp


def score_text(text: str, dur: float) -> float:
    if not (3.5 <= dur <= 7.5):
        return -1
    if not (6 <= len(text) <= 28):
        return -1
    if not JP_OK.match(text):
        return -1
    if not text.endswith(("。", "！", "？")):
        return -1
    # 偏中性的示范句更稳：过长/激烈台词降权
    s = 1.0 - abs(dur - 5.0) / 5.0
    if any(k in text for k in ("！", "！", "戦闘", "倒", "逃")):
        s -= 0.3
    return s


def pick_refs_zip(zip_path: Path, all_txt: Path, dst: Path, topn: int = 3) -> list[dict]:
    texts = parse_all_txt(all_txt)
    cands = []
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if not name.lower().endswith(".wav"):
                continue
            base = Path(name).name
            text = texts.get(base)
            if not text:
                continue
            data = zf.read(name)
            try:
                info = sf.info(io.BytesIO(data))
                dur = info.frames / info.samplerate
            except Exception:
                continue
            sc = score_text(text, dur)
            if sc > 0:
                cands.append((sc, base, text, data, dur))
    cands.sort(key=lambda x: -x[0])
    refs = []
    refdir = dst / "refs"
    refdir.mkdir(parents=True, exist_ok=True)
    for i, (sc, base, text, data, dur) in enumerate(cands[:topn], 1):
        out = refdir / f"ref_{i}.wav"
        out.write_bytes(data)
        refs.append({"file": f"refs/ref_{i}.wav", "text": text, "duration": round(dur, 2), "source": base})
        print(f"  ref_{i}: {dur:.1f}s {text}")
    return refs


def pick_refs_dir(wav_dir: Path, all_txt: Path, dst: Path, topn: int = 3) -> list[dict]:
    texts = parse_all_txt(all_txt)
    cands = []
    for w in sorted(wav_dir.glob("*.wav")):
        text = texts.get(w.name)
        if not text:
            continue
        try:
            info = sf.info(w)
        except Exception:
            continue
        dur = info.frames / info.samplerate
        sc = score_text(text, dur)
        if sc > 0:
            cands.append((sc, w, text, dur))
    cands.sort(key=lambda x: -x[0])
    refs = []
    refdir = dst / "refs"
    refdir.mkdir(parents=True, exist_ok=True)
    for i, (sc, w, text, dur) in enumerate(cands[:topn], 1):
        shutil.copy2(w, refdir / f"ref_{i}.wav")
        refs.append({"file": f"refs/ref_{i}.wav", "text": text, "duration": round(dur, 2), "source": w.name})
        print(f"  ref_{i}: {dur:.1f}s {text}")
    return refs


def write_meta(dst: Path, refs: list[dict], version: str) -> None:
    (dst / "refs.json").write_text(json.dumps(refs, ensure_ascii=False, indent=2), encoding="utf-8")
    (dst / "character.json").write_text(
        json.dumps({"version": version, "default_ref": 0}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    # 1) tmp/model 里的 5 个角色
    specs = [
        ("alona_jp", TMP / "阿罗娜" / "日配数据集制", "v2", "dir"),
        ("ibuki", TMP / "伊吹", "v2", "zip"),
        ("alice", TMP / "爱丽丝", "v2ProPlus", "zip"),
        ("yuzu", TMP / "柚子", "v2ProPlus", "zip"),
        ("seiya", TMP / "圣娅", "v2ProPlus", "zip"),
    ]
    for name, src, ver, mode in specs:
        dst = OUT / name
        copy_weights(src, dst)
        all_txt = src / "all.txt"
        if mode == "zip":
            refs = pick_refs_zip(src / "all.zip", all_txt, dst)
        else:
            refs = pick_refs_dir(src / "参考音频", all_txt, dst)
        write_meta(dst, refs, ver)

    # 2) plana_chat 的普拉娜（只读取，拷贝）
    cfg = yaml.safe_load((PLANA_CHAT / "config.yaml").read_text(encoding="utf-8"))
    tts = cfg["tts"]
    pdst = OUT / "plana"
    (pdst / "refs").mkdir(parents=True, exist_ok=True)
    shutil.copy2(tts["gpt_path"], pdst / "gpt.ckpt")
    shutil.copy2(tts["vits_path"], pdst / "sovits.pth")
    shutil.copy2(tts["ref_wav"], pdst / "refs" / "ref_1.wav")
    info = sf.info(pdst / "refs" / "ref_1.wav")
    refs = [{"file": "refs/ref_1.wav", "text": tts["ref_txt"],
             "duration": round(info.frames / info.samplerate, 2), "source": "plana_chat"}]
    write_meta(pdst, refs, "v2")
    print(f"[权重] plana: {Path(tts['gpt_path']).name} {Path(tts['vits_path']).name}")

    print("完成")


if __name__ == "__main__":
    main()
