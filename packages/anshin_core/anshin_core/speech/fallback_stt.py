"""STT fallback. Sarvam has one STT path, so there is no second model: when a transcript
times out or fails, the pipeline offers the keypad ("Press 1 if Friday at 11 works"), then
a callback (failure table row 1)."""

from __future__ import annotations

from ..config import Settings
from .stt_base import STTProvider


def get_fallback_stt(settings: Settings | None = None) -> STTProvider | None:
    return None
