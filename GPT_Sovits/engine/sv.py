"""ERes2NetV2 说话人向量提取（v2Pro / v2ProPlus 模型需要）。"""
import sys
from pathlib import Path

import torch

_ENGINE_DIR = Path(__file__).resolve().parent
_ERES_DIR = _ENGINE_DIR / "eres2net"
if str(_ERES_DIR) not in sys.path:
    sys.path.insert(0, str(_ERES_DIR))

from ERes2NetV2 import ERes2NetV2  # noqa: E402
import kaldi as Kaldi  # noqa: E402

SV_MODEL_PATH = _ENGINE_DIR / "sv" / "pretrained_eres2netv2w24s4ep4.ckpt"


class SV:
    def __init__(self, device, is_half=False):
        state = torch.load(SV_MODEL_PATH, map_location="cpu", weights_only=False)
        model = ERes2NetV2(baseWidth=24, scale=4, expansion=4)
        model.load_state_dict(state)
        model.eval()
        self.embedding_model = model.half().to(device) if is_half else model.to(device)
        self.is_half = is_half

    def compute_embedding3(self, wav):
        with torch.no_grad():
            if self.is_half:
                wav = wav.half()
            feat = torch.stack(
                [Kaldi.fbank(w0.unsqueeze(0), num_mel_bins=80, sample_frequency=16000, dither=0) for w0 in wav]
            )
            return self.embedding_model.forward3(feat)
