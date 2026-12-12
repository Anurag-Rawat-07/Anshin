"""Speech-to-text interface. Implementation: Sarvam Saaras (``sarvam_stt.SarvamSTT``).

Utterance-based: LiveKit VAD cuts the caller's speech into turns, and each turn (or a
growing partial buffer for live captions) is transcribed in one request.
"""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel

LangHint = Literal["kn", "hi", "en", "auto"]


class Transcript(BaseModel):
    text: str
    lang: str  # kn | hi | en | ... (detected only while the call's language is not locked)
    is_final: bool
    confidence: float | None = None  # language probability, when the provider detected it
    audio_ms: int | None = None  # length of the audio that was transcribed
    processing_ms: int | None = None  # time the provider spent on it, if it reports one
    latency_ms: int | None = None  # request round trip as seen by the caller of the provider
    model: str | None = None


class SpeechNotReady(RuntimeError):
    """Speech cannot be used yet (Sarvam: ``SARVAM_API_KEY`` is not set). The pipeline
    stays in the room and waits until ``speech_status()`` says ``ready``."""


class STTProvider(Protocol):
    name: str

    def budget_ms(self, audio_ms: int) -> int:
        """How long a final transcript of this much audio may take before it counts as a
        timeout (the ``/dev`` STT failure toggle waits this long too)."""
        ...

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, lang: LangHint = "auto", final: bool = True
    ) -> Transcript:
        """Transcribe one utterance of 16-bit mono PCM.

        On a timeout or any provider error raise ``resilience.timeouts.StageTimeout`` so the
        pipeline goes to the keypad, then a callback. Raise ``SpeechNotReady`` when the
        provider cannot be used at all (no key).
        """
        ...
