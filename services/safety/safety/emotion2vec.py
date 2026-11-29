"""emotion2vec voice-distress on 3-second windows. Behind ENABLE_EMOTION2VEC (default off).

Not bundled in this build: emotion2vec needs torch + FunASR (several GB). With the flag on,
/distress still answers ``unavailable`` and the engine relies on keywords + the text
classifier. Plan when added: distress-like emotions (fearful/sad/angry, high arousal) ->
MEDIUM, sustained over 2 windows -> HIGH.
"""

from __future__ import annotations

import logging
import os

from .schemas import ClassifyResponse

log = logging.getLogger("anshin.safety.emotion2vec")
ENABLED = os.getenv("ENABLE_EMOTION2VEC", "false").lower() == "true"
WINDOW_S = 3


class VoiceDistress:
    def __init__(self) -> None:
        self.enabled = ENABLED
        self.loaded = False

    def load(self) -> None:
        if self.enabled:
            log.warning("ENABLE_EMOTION2VEC=true, but emotion2vec is not bundled in this build")

    def score(self, pcm16: bytes, sample_rate: int = 16000) -> ClassifyResponse:
        return ClassifyResponse(status="unavailable", model="emotion2vec")
