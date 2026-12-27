#!/usr/bin/env bash
# 启动 GPT_Sovits TTS 服务（conda jp_learning 环境（本项目独立环境））
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${TTS_PYTHON:-/home/tzc/miniconda3/envs/jp_learning/bin/python}"
SOCK="${TTS_SOCK:-$ROOT/data/tts.sock}"

mkdir -p "$ROOT/data"
cd "$ROOT"
if [ -S "$SOCK" ] && "$PY" -c "import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('$SOCK')" 2>/dev/null; then
  echo "TTS 服务已在运行：$SOCK"
  exit 0
fi
TTS_SOCK="$SOCK" nohup "$PY" "$ROOT/GPT_Sovits/tts_server.py" > "$ROOT/data/tts_server.log" 2>&1 &
echo $! > "$ROOT/data/tts_server.pid"
for _ in $(seq 1 40); do
  if "$PY" -c "import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect('$SOCK'); s.close()" 2>/dev/null; then
    echo "TTS 服务已启动 (pid $(cat "$ROOT/data/tts_server.pid"))"
    exit 0
  fi
  sleep 0.5
done
echo "启动失败，见 $ROOT/data/tts_server.log" >&2
exit 1
