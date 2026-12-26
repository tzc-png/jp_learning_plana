"""GPT_Sovits TTS 服务的 Unix socket 客户端。"""
from __future__ import annotations

import json
import os
import socket
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOCK = os.environ.get("TTS_SOCK", str(ROOT_DIR / "data" / "tts.sock"))


def _request(payload: dict, sock_path: str = DEFAULT_SOCK, timeout: float = 300) -> dict:
    req = json.dumps(payload, ensure_ascii=False) + "\n"
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(sock_path)
        s.sendall(req.encode("utf-8"))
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
        raise RuntimeError(f"TTS 服务返回错误：{resp}")
    return resp


def synthesize(text: str, out_wav: str, voice: str = "alona_jp", ref: int | None = None,
               speed: float = 1.0, lang: str = "ja", sock_path: str = DEFAULT_SOCK) -> str:
    payload = {"text": text, "out": str(out_wav), "voice": voice, "speed": speed, "lang": lang}
    if ref is not None:
        payload["ref"] = ref
    return _request(payload, sock_path)["out"]


def list_voices(sock_path: str = DEFAULT_SOCK) -> dict:
    return _request({"action": "voices"}, sock_path, timeout=10)["voices"]


def is_alive(sock_path: str = DEFAULT_SOCK) -> bool:
    try:
        _request({"action": "voices"}, sock_path, timeout=2)
        return True
    except OSError:
        return False
