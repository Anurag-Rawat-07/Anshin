"""TTS client for the local speech service (SYSPIN female voices by default, MMS-TTS or
Indic Parler-TTS behind ``TTS_ENGINE``). No API key.
"""

from __future__ import annotations

import io
import wave
from collections.abc import AsyncIterator

import httpx

from ..config import Settings, get_settings
from ..resilience.timeouts import StageTimeout
from .stt_base import SpeechLoading
from .tts_base import AudioChunk, VoiceStyle

SPEAKING_RATE = {"normal": 1.0, "calm": 0.85}
CHUNK_MS = 100  # yield small chunks so playback can be cancelled quickly on barge-in


class LocalTTS:
    name = "local-tts"

    def __init__(
        self, *, settings: Settings | None = None, client: httpx.AsyncClient | None = None
    ) -> None:
        s = settings or get_settings()
        self.timeout_s = s.tts_timeout_ms / 1000
        self._client = client or httpx.AsyncClient(base_url=s.speech_url)

    async def wav(self, sentence: str, *, lang: str, style: VoiceStyle = "normal") -> bytes:
        try:
            r = await self._client.post(
                "/tts",
                json={"text": sentence, "language": lang, "speaking_rate": SPEAKING_RATE[style]},
                timeout=self.timeout_s,
            )
        except httpx.TimeoutException as exc:
            raise StageTimeout("tts", int(self.timeout_s * 1000)) from exc
        if r.status_code == 503:
            raise SpeechLoading(r.json().get("detail", "speech models loading"))
        r.raise_for_status()
        return r.content

    async def synthesize(
        self, sentence: str, *, lang: str, style: VoiceStyle = "normal", sentence_index: int = 0
    ) -> AsyncIterator[AudioChunk]:
        data = await self.wav(sentence, lang=lang, style=style)
        with wave.open(io.BytesIO(data)) as w:
            sr = w.getframerate()
            pcm = w.readframes(w.getnframes())
        step = int(sr * CHUNK_MS / 1000) * 2
        for i in range(0, len(pcm), step):
            yield AudioChunk(
                pcm=pcm[i : i + step],
                sample_rate=sr,
                sentence_index=sentence_index,
                is_last=i + step >= len(pcm),
            )

    async def aclose(self) -> None:
        await self._client.aclose()
