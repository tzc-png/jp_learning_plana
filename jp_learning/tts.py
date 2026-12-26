"""调用 GPT_Sovits 语音服务（自动启动 + 按文本缓存）。"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

from .config import load_config

_lock = threading.Lock()


def sock_path() -> str:
    cfg = load_config()
    return str(cfg.path(cfg.tts.sock))


def _request(payload: dict, timeout: float = 300) -> dict:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path())
        s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    finally:
        s.close()
    resp = json.loads(data.decode("utf-8").strip())
    if resp.get("status") != "ok":
        raise RuntimeError(resp.get("msg") or str(resp))
    return resp


def is_alive(timeout: float = 1.0) -> bool:
    try:
        _request({"action": "voices"}, timeout)
        return True
    except Exception:
        return False


def ensure_server(wait: float = 20.0) -> bool:
    if is_alive():
        return True
    with _lock:
        if is_alive():
            return True
        script = load_config().root / "scripts" / "start_tts.sh"
        subprocess.Popen(["bash", str(script)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + wait
        while time.time() < deadline:
            time.sleep(0.5)
            if is_alive():
                return True
    return is_alive()


def list_voices() -> dict:
    if not ensure_server():
        return {}
    return _request({"action": "voices"}, 10).get("voices", {})


SPLITS = set("，。？！,.?…~～：；:;\"'”’、")


def synthesize_cached(text: str, voice: str = "") -> Path:
    cfg = load_config()
    voice = voice or cfg.tts.default_voice
    text = " ".join(text.split()).strip()
    if not text:
        raise ValueError("empty text")
    # 与 tts_server 一致：句末补句号，短词发音更稳定
    if text[-1] not in SPLITS:
        text += "。"
    key = hashlib.sha1(f"{voice}\x00{text}".encode("utf-8")).hexdigest()
    cache_dir = cfg.path(cfg.paths.audio_cache) / "tts" / voice
    out = cache_dir / f"{key}.wav"
    if out.exists() and out.stat().st_size > 1000:
        return out
    if not ensure_server():
        raise RuntimeError("TTS 服务未启动")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.wav")
    _request({"text": text, "out": str(tmp), "voice": voice})
    os.replace(tmp, out)
    return out
