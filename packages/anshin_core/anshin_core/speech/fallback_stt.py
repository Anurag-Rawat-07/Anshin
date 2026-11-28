"""STT fallback: the same local speech service with ``WHISPER_FALLBACK_MODEL`` (default
``tiny``) or, for Kannada, ``WHISPER_FALLBACK_MODEL_KN`` (``vasista22/whisper-kannada-tiny``).
If that also fails, the pipeline offers the keypad ("Press 1 if Friday at 11 works").
Set both to ``none`` to go straight to the keypad.
"""

from __future__ import annotations

from ..config import Settings, get_settings
from .stt_base import STTProvider
from .whisper_stt import WhisperSTT


def get_fallback_stt(settings: Settings | None = None) -> STTProvider | None:
    s = settings or get_settings()
    # The speech service routes "fallback" by language (WHISPER_FALLBACK_MODEL_KN for kn).
    if all(m in ("", "none") for m in (s.whisper_fallback_model, s.whisper_fallback_model_kn)):
        return None
    return WhisperSTT(model="fallback", settings=s)
