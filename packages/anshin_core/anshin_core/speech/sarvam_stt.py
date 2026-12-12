"""Speech-to-text with Sarvam Saaras: one REST request per utterance.

``POST {SARVAM_BASE_URL}/speech-to-text`` (multipart): ``file`` (a 16 kHz WAV), ``model``
(``SARVAM_STT_MODEL``, default ``saaras:v4``), ``mode`` (``SARVAM_STT_MODE``, default
``transcribe``) and ``language_code`` (``kn-IN`` / ``hi-IN`` / ``en-IN`` once the call's
language is locked, ``unknown`` to detect before that). Response: ``transcript``,
``language_code``, ``language_probability``.

The REST endpoint is meant for audio under 30 s, so longer audio is cut to its last 30 s.
A timeout or any HTTP error raises ``StageTimeout("stt", ...)``: the pipeline then offers
the keypad, then a callback (there is no second STT model).
"""

from __future__ import annotations

import io
import logging
import time
import wave

import httpx

from ..config import Settings, get_settings
from ..resilience.timeouts import StageTimeout
from ._sarvam import error_text, lang_code, short_lang
from .stt_base import LangHint, SpeechNotReady, Transcript

log = logging.getLogger("anshin.speech.sarvam")
MAX_AUDIO_S = 30
PARTIAL_TIMEOUT_S = 10.0  # captions are best effort; never block a turn on them


def to_wav(pcm16: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16)
    return buf.getvalue()


class SarvamSTT:
    name = "sarvam"

    def __init__(
        self, *, settings: Settings | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        s = settings or get_settings()
        self.model = s.sarvam_stt_model
        self.mode = s.sarvam_stt_mode
        self.timeout_ms = s.sarvam_stt_timeout_ms
        self._key = s.sarvam_api_key
        self._client = client or httpx.AsyncClient(base_url=s.sarvam_base_url)

    def budget_ms(self, audio_ms: int) -> int:
        return self.timeout_ms

    async def transcribe(
        self, pcm16: bytes, *, sample_rate: int = 16000, lang: LangHint = "auto", final: bool = True
    ) -> Transcript:
        if not self._key:
            raise SpeechNotReady("Key not set: SARVAM")
        pcm16 = pcm16[-MAX_AUDIO_S * sample_rate * 2 :]  # keep the last 30 s
        audio_ms = int(len(pcm16) / 2 / sample_rate * 1000)
        timeout_s = self.budget_ms(audio_ms) / 1000 if final else PARTIAL_TIMEOUT_S
        t0 = time.perf_counter()
        try:
            r = await self._client.post(
                "/speech-to-text",
                headers={"api-subscription-key": self._key},
                files={"file": ("utterance.wav", to_wav(pcm16, sample_rate), "audio/wav")},
                data={"model": self.model, "mode": self.mode, "language_code": lang_code(lang)},
                timeout=timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise StageTimeout("stt", int(timeout_s * 1000)) from exc
        except httpx.HTTPError as exc:
            log.warning("sarvam stt request failed: %r", exc)
            raise StageTimeout("stt", int(timeout_s * 1000)) from exc
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if r.status_code != 200:
            log.warning("sarvam stt %s", error_text(r))
            raise StageTimeout("stt", latency_ms)
        body = r.json()
        return Transcript(
            text=(body.get("transcript") or "").strip(),
            lang=short_lang(body.get("language_code"), lang if lang != "auto" else "kn"),
            is_final=final,
            confidence=body.get("language_probability"),
            audio_ms=audio_ms,
            latency_ms=latency_ms,
            model=self.model,
        )

    async def aclose(self) -> None:
        await self._client.aclose()
