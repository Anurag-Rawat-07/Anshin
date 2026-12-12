"""Speech adapters: Sarvam Saaras (STT) and Bulbul (TTS) behind ``STTProvider`` /
``TTSProvider``. ``SPEECH_PROVIDER`` picks the provider; ``sarvam`` is the only one."""

from __future__ import annotations

import logging

from ..config import Settings, get_settings
from .health import speech_status
from .sarvam_stt import SarvamSTT
from .sarvam_tts import SarvamTTS
from .stt_base import SpeechNotReady, STTProvider, Transcript
from .tts_base import AudioChunk, TTSProvider

log = logging.getLogger("anshin.speech")


def _provider(s: Settings) -> str:
    if s.speech_provider != "sarvam":
        log.warning("SPEECH_PROVIDER=%r is not known; using sarvam", s.speech_provider)
    return "sarvam"


def get_stt(settings: Settings | None = None) -> STTProvider:
    s = settings or get_settings()
    _provider(s)
    return SarvamSTT(settings=s)


def get_tts(settings: Settings | None = None) -> TTSProvider:
    s = settings or get_settings()
    _provider(s)
    return SarvamTTS(settings=s)


__all__ = [
    "AudioChunk",
    "STTProvider",
    "SarvamSTT",
    "SarvamTTS",
    "SpeechNotReady",
    "TTSProvider",
    "Transcript",
    "get_stt",
    "get_tts",
    "speech_status",
]
