"""Speech-to-text interface. Implementation: Sarvam from task A-01 (local Whisper was removed).

Whisper is utterance-based: LiveKit VAD cuts the caller's speech into turns, and each turn
(or a growing partial buffer for live captions) is transcribed in one request.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel

LangHint = Literal["kn", "hi", "en", "auto"]


class Transcript(BaseModel):
    text: str
    lang: str  # detected by Whisper: kn | hi | en | ...
    is_final: bool
    confidence: float | None = None  # Whisper language probability
    audio_ms: int | None = None  # length of the audio that was transcribed
    processing_ms: int | None = None  # time the speech service spent on it
    latency_ms: int | None = None  # request round trip as seen by the caller of the provider
    model: str | None = None


class SpeechLoading(RuntimeError):
    """The speech service is up but its models are still downloading/loading."""


class STTProvider(Protocol):
    name: str

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, lang: LangHint = "auto", final: bool = True
    ) -> Transcript:
        """Transcribe one utterance of 16-bit mono PCM.

        Final transcripts are bounded by the measured Whisper baseline + ``STT_TIMEOUT_MS``
        (800 ms); on timeout raise ``resilience.timeouts.StageTimeout`` so the pipeline can
        switch to the fallback model, then the keypad. Raise ``SpeechLoading`` while the
        service is still loading models.
        """
        ...
