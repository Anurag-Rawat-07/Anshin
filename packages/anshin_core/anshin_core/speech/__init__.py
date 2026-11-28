"""Speech adapters. Both talk to the local speech service (``SPEECH_URL``); no API keys."""

from .health import speech_status
from .local_tts import LocalTTS
from .stt_base import SpeechLoading, STTProvider, Transcript
from .tts_base import AudioChunk, TTSProvider
from .whisper_stt import WhisperSTT

__all__ = [
    "AudioChunk",
    "LocalTTS",
    "STTProvider",
    "SpeechLoading",
    "TTSProvider",
    "Transcript",
    "WhisperSTT",
    "speech_status",
]
