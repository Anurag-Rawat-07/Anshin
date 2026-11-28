"""Text-to-speech interface. Sentences are spoken as soon as each one is ready."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal, Protocol

from pydantic import BaseModel


class AudioChunk(BaseModel):
    pcm: bytes  # 16-bit mono PCM
    sample_rate: int = 16000
    sentence_index: int = 0
    is_last: bool = False


VoiceStyle = Literal["normal", "calm"]  # MEDIUM urgency -> slower, calmer voice


class TTSProvider(Protocol):
    name: str

    def synthesize(
        self, sentence: str, *, lang: str, style: VoiceStyle = "normal", sentence_index: int = 0
    ) -> AsyncIterator[AudioChunk]:
        """Stream audio for one sentence. Must be cancellable mid-stream (barge-in)."""
        ...
