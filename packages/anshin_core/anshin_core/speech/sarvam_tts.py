"""Text-to-speech with Sarvam Bulbul: one REST request per sentence.

``POST {SARVAM_BASE_URL}/text-to-speech`` (JSON): ``text`` (max 2,500 characters),
``language_code``, ``model`` (``SARVAM_TTS_MODEL``, default ``bulbul:v3``), ``speaker``
(``SARVAM_TTS_SPEAKER``; must match the model), ``pace``, ``speech_sample_rate``,
``output_audio_codec=wav`` and ``enable_preprocessing`` (numbers and English words read
well). Response: ``audios``, a list of base64 WAV files.

The audio is yielded in 100 ms chunks, so a barge-in cancels playback quickly.
"""

from __future__ import annotations

import base64
import io
import logging
import wave
from collections.abc import AsyncIterator

import httpx

from ..config import Settings, get_settings
from ..resilience.timeouts import StageTimeout
from ._sarvam import LANG_CODE, error_text
from .stt_base import SpeechNotReady
from .tts_base import AudioChunk, VoiceStyle

log = logging.getLogger("anshin.speech.sarvam")
PACE = {"normal": 1.0, "calm": 0.85}  # MEDIUM urgency -> slower, calmer voice
CHUNK_MS = 100
MAX_CHARS = 2500


def _pcm(wav_bytes: bytes) -> tuple[bytes, int]:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.readframes(w.getnframes()), w.getframerate()


class SarvamTTS:
    name = "sarvam"

    def __init__(
        self, *, settings: Settings | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        s = settings or get_settings()
        self.model = s.sarvam_tts_model
        self.speaker = s.sarvam_tts_speaker
        self.sample_rate = s.sarvam_tts_sample_rate
        self.timeout_s = s.tts_timeout_ms / 1000
        self._key = s.sarvam_api_key
        self._client = client or httpx.AsyncClient(base_url=s.sarvam_base_url)

    async def audio(
        self, sentence: str, *, lang: str, style: VoiceStyle = "normal"
    ) -> tuple[bytes, int]:
        """16-bit mono PCM and its sample rate for one sentence."""
        if not self._key:
            raise SpeechNotReady("Key not set: SARVAM")
        try:
            r = await self._client.post(
                "/text-to-speech",
                headers={"api-subscription-key": self._key},
                json={
                    "text": sentence[:MAX_CHARS],
                    "language_code": LANG_CODE.get(lang, "en-IN"),
                    "model": self.model,
                    "speaker": self.speaker,
                    "pace": PACE[style],
                    "speech_sample_rate": self.sample_rate,
                    "output_audio_codec": "wav",
                    "enable_preprocessing": True,
                },
                timeout=self.timeout_s,
            )
        except httpx.HTTPError as exc:
            if not isinstance(exc, httpx.TimeoutException):
                log.warning("sarvam tts request failed: %r", exc)
            raise StageTimeout("tts", int(self.timeout_s * 1000)) from exc
        if r.status_code != 200:
            log.warning("sarvam tts %s", error_text(r))
            raise StageTimeout("tts", int(self.timeout_s * 1000))
        pcm, rate = b"", self.sample_rate
        for item in r.json().get("audios") or []:
            part, rate = _pcm(base64.b64decode(item))
            pcm += part
        return pcm, rate

    async def wav(self, sentence: str, *, lang: str, style: VoiceStyle = "normal") -> bytes:
        """One sentence as a WAV file (scripts and tests)."""
        pcm, rate = await self.audio(sentence, lang=lang, style=style)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        return buf.getvalue()

    async def synthesize(
        self, sentence: str, *, lang: str, style: VoiceStyle = "normal", sentence_index: int = 0
    ) -> AsyncIterator[AudioChunk]:
        pcm, rate = await self.audio(sentence, lang=lang, style=style)
        step = int(rate * CHUNK_MS / 1000) * 2
        for i in range(0, len(pcm), step):
            yield AudioChunk(
                pcm=pcm[i : i + step],
                sample_rate=rate,
                sentence_index=sentence_index,
                is_last=i + step >= len(pcm),
            )

    async def aclose(self) -> None:
        await self._client.aclose()
