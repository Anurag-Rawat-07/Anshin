"""emotion2vec voice-distress on 3-second windows. Behind ENABLE_EMOTION2VEC (default off).

TODO(anurag): load emotion2vec (e.g. via FunASR) when enabled; map distress-like
emotions (fearful/sad/angry with high arousal) to MEDIUM, sustained over 2 windows to HIGH.
"""

from __future__ import annotations

import os

from .schemas import ClassifyResponse

ENABLED = os.getenv("ENABLE_EMOTION2VEC", "false").lower() == "true"
WINDOW_S = 3


class VoiceDistress:
    def __init__(self) -> None:
        self.enabled = ENABLED
        self.loaded = False

    def load(self) -> None:
        if not self.enabled:
            return
        # TODO(anurag): load model; keep loaded=False on any failure (never crash).

    def score(self, pcm16: bytes, sample_rate: int = 16000) -> ClassifyResponse:
        if not (self.enabled and self.loaded):
            return ClassifyResponse(status="unavailable", model="emotion2vec")
        raise NotImplementedError("TODO(anurag): emotion2vec scoring")
