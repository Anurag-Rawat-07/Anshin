"""STT client for the local speech service (faster-whisper). No API key.

Timeout rule: a final transcript may take the *measured* Whisper time for that much
audio plus ``STT_TIMEOUT_MS`` (default 800 ms). The baseline is learned from the service's
own ``duration_ms`` (exponential moving average of ms per second of audio), so slower CPUs
get a fair budget and a real stall is still detected quickly.
"""

from __future__ import annotations

import time

import httpx

from ..config import Settings, get_settings
from ..resilience.timeouts import StageTimeout
from .stt_base import LangHint, SpeechLoading, Transcript

INITIAL_MS_PER_AUDIO_S = 600.0  # conservative CPU guess until we have measurements
FIXED_OVERHEAD_MS = 150
EWMA_ALPHA = 0.3
PARTIAL_TIMEOUT_S = 10.0  # captions are best effort; never block a turn on them


class WhisperSTT:
    name = "whisper"

    def __init__(
        self,
        *,
        model: str = "primary",  # primary | fallback (WHISPER_MODEL / WHISPER_FALLBACK_MODEL)
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        s = settings or get_settings()
        self.model = model
        self.margin_ms = s.stt_timeout_ms
        self._client = client or httpx.AsyncClient(base_url=s.speech_url)
        self.ms_per_audio_s = INITIAL_MS_PER_AUDIO_S

    def budget_ms(self, audio_ms: int) -> int:
        """Measured baseline for this much audio + STT_TIMEOUT_MS."""
        baseline = FIXED_OVERHEAD_MS + self.ms_per_audio_s * (audio_ms / 1000)
        return int(baseline + self.margin_ms)

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, lang: LangHint = "auto", final: bool = True
    ) -> Transcript:
        audio_ms = int(len(pcm16) / 2 / sample_rate * 1000)
        timeout_s = self.budget_ms(audio_ms) / 1000 if final else PARTIAL_TIMEOUT_S
        t0 = time.perf_counter()
        try:
            r = await self._client.post(
                "/stt",
                files={"audio": ("utterance.pcm", pcm16, "application/octet-stream")},
                data={"language": lang, "model": self.model, "sample_rate": str(sample_rate)},
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise StageTimeout("stt", int(timeout_s * 1000)) from exc
        if r.status_code == 503:
            raise SpeechLoading(r.json().get("detail", "speech models loading"))
        r.raise_for_status()
        body = r.json()
        if body.get("audio_ms"):
            rate = body["duration_ms"] / max(body["audio_ms"] / 1000, 0.25)
            self.ms_per_audio_s = (1 - EWMA_ALPHA) * self.ms_per_audio_s + EWMA_ALPHA * rate
        return Transcript(
            text=body["text"],
            lang=body["language"],
            is_final=final,
            confidence=body.get("language_probability"),
            audio_ms=body.get("audio_ms"),
            processing_ms=body.get("duration_ms"),
            latency_ms=int((time.perf_counter() - t0) * 1000),
            model=body.get("model"),
        )

    async def aclose(self) -> None:
        await self._client.aclose()
