#!/usr/bin/env python3
"""GPT-SoVITS 多角色推理服务（Unix socket，独立于 plana_chat）。

运行环境：conda jp_learning（torch 2.6 + cu124，本项目独立环境）。
模型：GPT_Sovits/models/<voice>/{gpt.ckpt,sovits.pth,refs.json,character.json}

请求（一行 JSON）：
    {"text": "こんにちは", "out": "/tmp/a.wav", "voice": "alona_jp", "ref": 0}
    {"action": "voices"}
响应：
    {"status": "ok", "out": "...", "voice": "...", "duration": 1.23}
    {"status": "error", "msg": "..."}
"""
from __future__ import annotations

import importlib
import json
import os
import re
import socket
import sys
import threading
import time
import traceback
from io import BytesIO
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import torchaudio

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
ENGINE_DIR = Path(os.environ.get("TTS_ENGINE_DIR", BASE_DIR / "engine"))
MODELS_DIR = Path(os.environ.get("TTS_MODELS_DIR", BASE_DIR / "models"))
SOCK_PATH = os.environ.get("TTS_SOCK", str(ROOT_DIR / "data" / "tts.sock"))
PRELOAD = os.environ.get("TTS_PRELOAD", "")

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")

HEAD2VERSION = {
    b"00": "v1",
    b"01": "v2",
    b"02": "v3",
    b"03": "v3",
    b"04": "v4",
    b"05": "v2Pro",
    b"06": "v2ProPlus",
}
SUPPORTED = {"v1", "v2", "v2Pro", "v2ProPlus"}


def log(msg: str) -> None:
    print(f"[TTS] {msg}", file=sys.stderr, flush=True)


class DictToAttrRecursive(dict):
    def __init__(self, d):
        super().__init__(d)
        for k, v in d.items():
            setattr(self, k, DictToAttrRecursive(v) if isinstance(v, dict) else v)

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)

    def __setattr__(self, k, v):
        v = DictToAttrRecursive(v) if isinstance(v, dict) else v
        super().__setitem__(k, v)
        super().__setattr__(k, v)


def spectrogram_torch(y, n_fft, sampling_rate, hop_size, win_size, center=False):
    hann = torch.hann_window(win_size).to(y)
    y = torch.nn.functional.pad(
        y.unsqueeze(1),
        ((n_fft - hop_size) // 2, (n_fft - hop_size) // 2),
        mode="reflect",
    ).squeeze(1)
    spec = torch.stft(
        y, n_fft, hop_length=hop_size, win_length=win_size,
        window=hann, center=center, normalized=False, onesided=True, return_complex=False,
    )
    return torch.sqrt(spec.pow(2).sum(-1) + 1e-6)


# ── 模型状态 ──────────────────────────────────────────────────────────────────

_model: dict = {}
_voice: tuple[str, int] | None = None
_sv = None
_lock = threading.Lock()


def list_voices() -> dict:
    out = {}
    if not MODELS_DIR.exists():
        return out
    for d in sorted(MODELS_DIR.iterdir()):
        if not (d / "gpt.ckpt").exists() or not (d / "sovits.pth").exists():
            continue
        meta = {}
        if (d / "character.json").exists():
            meta = json.loads((d / "character.json").read_text(encoding="utf-8"))
        refs = []
        if (d / "refs.json").exists():
            refs = json.loads((d / "refs.json").read_text(encoding="utf-8"))
        out[d.name] = {
            "version": meta.get("version", "v2"),
            "default_ref": meta.get("default_ref", 0),
            "refs": [{"text": r["text"], "duration": r.get("duration")} for r in refs],
        }
    return out


def _load_sovits_file(path: Path):
    with open(path, "rb") as f:
        meta = f.read(2)
        rest = f.read()
        if meta == b"PK":
            f.seek(0)
            return torch.load(f, map_location="cpu", weights_only=False), None
        return torch.load(BytesIO(b"PK" + rest), map_location="cpu", weights_only=False), HEAD2VERSION.get(meta)


def _get_sv():
    global _sv
    if _sv is None:
        from sv import SV
        log("加载说话人向量模型 ERes2NetV2 ...")
        _sv = SV(DEVICE, is_half=False)
    return _sv


def unload() -> None:
    global _model, _voice
    _model = {}
    _voice = None
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def load_voice(voice: str, ref_idx: int | None = None) -> None:
    global _model, _voice
    d = MODELS_DIR / voice
    if not d.is_dir():
        raise ValueError(f"未知音色: {voice}")
    meta = json.loads((d / "character.json").read_text(encoding="utf-8")) if (d / "character.json").exists() else {}
    refs = json.loads((d / "refs.json").read_text(encoding="utf-8"))
    if ref_idx is None:
        ref_idx = int(meta.get("default_ref", 0))
    if not (0 <= ref_idx < len(refs)):
        raise ValueError(f"{voice}: 参考音频序号越界 {ref_idx}")
    if _voice == (voice, ref_idx) and _model:
        return
    unload()
    t0 = time.time()
    ref = refs[ref_idx]

    log(f"加载 {voice}（{meta.get('version', '?')}）...")
    cnhubert_path = str(ENGINE_DIR / "pretrained_models" / "chinese-hubert-base")
    from feature_extractor import cnhubert as _cnhubert_mod
    _cnhubert_mod.cnhubert_base_path = cnhubert_path
    ssl_model = _cnhubert_mod.get_model().to(DEVICE).eval()

    dict_s2, header_version = _load_sovits_file(d / "sovits.pth")
    hps = dict_s2["config"]
    if not isinstance(hps, (dict, DictToAttrRecursive)):
        # HParams 对象：转成普通属性访问代理
        hps = DictToAttrRecursive(dict(hps.items()))
    else:
        hps = DictToAttrRecursive(dict(hps))

    version = header_version
    if version is None:
        cfg_ver = getattr(hps.model, "version", None)
        version = cfg_ver if cfg_ver in SUPPORTED else None
    if version is None:
        text_emb = dict_s2["weight"].get("enc_p.text_embedding.weight")
        version = "v1" if text_emb is not None and text_emb.shape[0] == 322 else "v2"
    if version not in SUPPORTED:
        raise ValueError(f"{voice}: 不支持的模型版本 {version}")
    hps.model.version = version
    hps.model.semantic_frame_rate = "25hz"
    base_version = "v1" if version == "v1" else "v2"

    from module.models import SynthesizerTrn
    vq_model = SynthesizerTrn(
        hps.data.filter_length // 2 + 1,
        hps.train.segment_size // hps.data.hop_length,
        n_speakers=hps.data.n_speakers,
        **hps.model,
    ).to(DEVICE).eval()
    vq_model.load_state_dict(dict_s2["weight"], strict=False)

    from AR.models.t2s_lightning_module import Text2SemanticLightningModule
    dict_s1 = torch.load(d / "gpt.ckpt", map_location="cpu", weights_only=False)
    cfg = dict_s1["config"]
    t2s = Text2SemanticLightningModule(cfg, "ojbk", is_train=False)
    t2s.load_state_dict(dict_s1["weight"])
    t2s = t2s.to(DEVICE).eval()

    # 参考音频：统一单声道、float32
    ref_wav_path = d / ref["file"]
    wav, sr = torchaudio.load(str(ref_wav_path))
    if wav.shape[0] > 1:
        wav = wav.mean(0, keepdim=True)
    wav = wav.float()

    is_v2pro = version in {"v2Pro", "v2ProPlus"}
    wav16k = torchaudio.functional.resample(wav, sr, 16000).to(DEVICE)
    with torch.no_grad():
        ssl_content = ssl_model.model(wav16k.half())["last_hidden_state"].transpose(1, 2).float()
    wav_sr = torchaudio.functional.resample(wav, sr, hps.data.sampling_rate).to(DEVICE)
    refer = spectrogram_torch(
        wav_sr, hps.data.filter_length, hps.data.sampling_rate,
        hps.data.hop_length, hps.data.win_length, center=False,
    )
    sv_emb = None
    if is_v2pro:
        sv_emb = _get_sv().compute_embedding3(wav16k.float())

    ref_ids, ref_bert = _text_to_phones_and_bert(ref["text"], version, base_version)

    _model = {
        "ssl": ssl_model,
        "vits": vq_model,
        "gpt": t2s.model,
        "gpt_cfg": cfg,
        "hps": hps,
        "version": version,
        "base_version": base_version,
        "is_v2pro": is_v2pro,
        "ssl_content": ssl_content,
        "refer": refer,
        "sv_emb": sv_emb,
        "ref_seq": torch.LongTensor([ref_ids]).to(DEVICE),
        "ref_bert": ref_bert.to(DEVICE),
        "ref_text": ref["text"],
    }
    _voice = (voice, ref_idx)
    log(f"{voice} 加载完成（{version}，ref={ref_idx}，{time.time() - t0:.1f}s）")


# ── 文本处理 ──────────────────────────────────────────────────────────────────

def _text_to_phones_and_bert(text: str, version: str, base_version: str | None = None):
    from text import cleaned_text_to_sequence
    from text.japanese import g2p as ja_g2p

    base_version = base_version or ("v1" if version == "v1" else "v2")
    phones = ja_g2p(text)
    sym_mod = "text.symbols2" if base_version == "v2" else "text.symbols"
    valid = set(importlib.import_module(sym_mod).symbols)
    phones = [p for p in phones if p in valid]
    ids = cleaned_text_to_sequence(phones, version=base_version)
    bert = torch.zeros(len(ids), 1024)
    return ids, bert


def _split_text(text: str, max_chars: int = 60) -> list[str]:
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    parts = re.split(r"(?<=[。！？!?])", text)
    chunks, cur = [], ""
    for p in parts:
        if not p.strip():
            continue
        if cur and len(cur) + len(p) > max_chars:
            chunks.append(cur)
            cur = p
        else:
            cur += p
    if cur:
        chunks.append(cur)
    return chunks or [text]


def _expected_min_sec(text: str) -> float:
    chars = len(re.sub(r"[\s、。！？!?「」『』…・,. ]", "", text))
    return max(0.35, 0.13 * chars)


@torch.no_grad()
def _infer_once(text: str, speed: float = 1.0) -> np.ndarray:
    """合成为一段音频；若时长明显过短（提前预测 EOS），重试取最长的一次。"""
    sr = _model["hps"].data.sampling_rate
    need = _expected_min_sec(text) / max(speed, 0.1)
    best = None
    for _ in range(3):
        audio = _generate(text, speed)
        if best is None or len(audio) > len(best):
            best = audio
        if len(best) / sr >= need:
            break
    mx = float(np.abs(best).max()) if best.size else 0.0
    if mx > 1.0:
        best = best / mx
    return best


@torch.no_grad()
def _generate(text: str, speed: float = 1.0) -> np.ndarray:
    hps = _model["hps"]
    gpt = _model["gpt"]
    vq = _model["vits"]
    cfg = _model["gpt_cfg"]

    text_ids, text_bert = _text_to_phones_and_bert(text, _model["version"], _model["base_version"])
    if not text_ids:
        return np.zeros(int(hps.data.sampling_rate * 0.1), dtype=np.float32)
    text_seq = torch.LongTensor([text_ids]).to(DEVICE)
    text_bert = text_bert.to(DEVICE)

    all_phoneme_ids = torch.cat([_model["ref_seq"], text_seq], dim=1)
    bert = torch.cat(
        [_model["ref_bert"].T.unsqueeze(0), text_bert.T.unsqueeze(0)], dim=2
    )
    prompt_semantic = vq.extract_latent(_model["ssl_content"])[0, 0].unsqueeze(0)

    top_k = cfg["inference"].get("top_k", 5)
    top_p = float(os.environ.get("TTS_TOP_P", "1.0"))
    temperature = float(os.environ.get("TTS_TEMPERATURE", "1.0"))
    max_sec = cfg["data"].get("max_sec", 30)
    pred_semantic, _ = gpt.infer_panel(
        all_phoneme_ids,
        all_phoneme_ids.shape[-1],
        prompt_semantic,
        bert,
        top_k=top_k,
        top_p=top_p,
        temperature=temperature,
        early_stop_num=50 * max_sec,
    )
    pred_semantic = pred_semantic[:, prompt_semantic.shape[1]:].unsqueeze(0)

    if _model["is_v2pro"]:
        audio = vq.decode(pred_semantic, text_seq, _model["refer"], speed=speed, sv_emb=_model["sv_emb"])
    else:
        audio = vq.decode(pred_semantic, text_seq, _model["refer"], speed=speed)
    return audio[0].squeeze().float().cpu().numpy()


SPLITS = set("，。？！,.?…~～：；:;\"'”’、")


def synthesize(text: str, out_wav: str, voice: str = "alona_jp", ref: int | None = None,
               speed: float = 1.0, lang: str = "ja") -> float:
    if lang not in ("ja", "all_ja", ""):
        raise ValueError(f"仅支持日语合成，收到 lang={lang!r}")
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        raise ValueError("空文本")
    # 与官方推理一致：句末补齐句号，短文本（单词/假名）才不会读偏
    if text[-1] not in SPLITS:
        text += "。"
    with _lock:
        load_voice(voice, ref_idx=ref)
        sr = _model["hps"].data.sampling_rate
        parts = []
        for i, chunk in enumerate(_split_text(text)):
            if i:
                parts.append(np.zeros(int(sr * 0.18), dtype=np.float32))
            parts.append(_infer_once(chunk, speed=speed))
        audio = np.concatenate(parts) if len(parts) > 1 else parts[0]
        out = Path(out_wav)
        out.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(out), audio, sr)
        return len(audio) / sr


# ── Socket 服务 ───────────────────────────────────────────────────────────────

def handle_client(conn: socket.socket) -> None:
    try:
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        if not data.strip():
            return
        req = json.loads(data.decode("utf-8").strip())
        action = req.get("action")
        if action == "voices":
            resp = {"status": "ok", "voices": list_voices(), "loaded": _voice[0] if _voice else None}
        elif action == "unload":
            with _lock:
                unload()
            resp = {"status": "ok"}
        else:
            text = req.get("text", "")
            out = req.get("out", "/tmp/jp_tts_out.wav")
            voice = req.get("voice") or PRELOAD or "alona_jp"
            dur = synthesize(text, out, voice=voice, ref=req.get("ref"),
                             speed=float(req.get("speed", 1.0)), lang=req.get("lang", "ja"))
            resp = {"status": "ok", "out": out, "voice": voice, "duration": round(dur, 3)}
        conn.sendall(json.dumps(resp, ensure_ascii=False).encode("utf-8") + b"\n")
    except Exception as e:
        log(f"请求失败: {e}\n{traceback.format_exc()}")
        try:
            conn.sendall(json.dumps({"status": "error", "msg": str(e)}, ensure_ascii=False).encode("utf-8") + b"\n")
        except Exception:
            pass
    finally:
        conn.close()


def main() -> None:
    import signal

    def _stop(signum, frame):
        try:
            if os.path.exists(SOCK_PATH):
                os.remove(SOCK_PATH)
        finally:
            sys.exit(0)

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    Path(SOCK_PATH).parent.mkdir(parents=True, exist_ok=True)
    if PRELOAD:
        load_voice(PRELOAD)

    if os.path.exists(SOCK_PATH):
        os.remove(SOCK_PATH)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCK_PATH)
    os.chmod(SOCK_PATH, 0o600)
    server.listen(8)
    log(f"设备 {DEVICE}，监听 {SOCK_PATH}")
    while True:
        conn, _ = server.accept()
        threading.Thread(target=handle_client, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
