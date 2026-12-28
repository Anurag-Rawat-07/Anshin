"""Sarvam Bulbul over HTTP streaming: a sentence starts playing before all of it is made.
OWNER: Role A.

``POST {SARVAM_BASE_URL}/text-to-speech/stream`` returns the audio in chunks (docs read on
2026-12-26). Still one request per sentence, *after* the output filter, so nothing about
what may be said changes. If no audio has arrived when the stream fails, the normal request
(``anshin_core.speech.SarvamTTS``) makes the sentence instead.

Measured on 2026-12-27 with real requests (``eval/tts_eval.py``): first audio after 252 ms
instead of 933 ms (p50), and every word is there. ``linear16`` came without a WAV header; the
docs do not promise that, so both are accepted. ``STREAM_TTS = False`` goes back.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import httpx
from anshin_core.config import Settings
from anshin_core.speech import AudioChunk, SarvamTTS, SpeechNotReady, TTSProvider, get_tts
from anshin_core.speech.sarvam_tts import PACE
from anshin_core.speech.tts_base import VoiceStyle

log = logging.getLogger("anshin.tts")
STREAM_TTS = True
STREAM_RATES = (8000, 16000, 22050, 24000)  # others are refused by the stream endpoint
CHUNK_MS = 100
MAX_CHARS = 2500
_LANG = {"kn": "kn-IN", "hi": "hi-IN", "en": "en-IN"}


class StreamFailed(RuntimeError):
    pass


async def pcm_only(parts: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Whole 16-bit samples from a byte stream, without a WAV header if there is one."""
    held, in_header = b"", True
    async for part in parts:
        held += part
        if in_header:
            if len(held) < 4:
                continue
            if held.startswith(b"RIFF"):
                at = held.find(b"data")
                if at < 0 or len(held) < at + 8:
                    if len(held) > 4096:
                        raise StreamFailed("WAV header without data")
                    continue
                held = held[at + 8 :]
            in_header = False
        whole = len(held) // 2 * 2
        if whole:
            yield held[:whole]
            held = held[whole:]


class StreamingTTS:
    name = "sarvam-stream"
    #: the speaker plays chunks as they arrive instead of collecting the sentence
    streaming = True

    def __init__(
        self,
        normal: TTSProvider,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.normal = normal
        self.s = settings
        self._client = client or httpx.AsyncClient(base_url=settings.sarvam_base_url)

    async def synthesize(
        self, sentence: str, *, lang: str, style: VoiceStyle = "normal", sentence_index: int = 0
    ) -> AsyncIterator[AudioChunk]:
        if not self.s.sarvam_api_key:
            raise SpeechNotReady("Key not set: SARVAM")
        started = False
        try:
            async for pcm in self._stream(sentence, lang, style):
                started = True
                yield AudioChunk(
                    pcm=pcm,
                    sample_rate=self.s.sarvam_tts_sample_rate,
                    sentence_index=sentence_index,
                )
        except (httpx.HTTPError, StreamFailed) as exc:
            if started:  # part of it is already playing: starting again would repeat words
                raise
            log.warning("tts stream failed before any audio (%r); normal request", exc)
        if not started:
            async for chunk in self.normal.synthesize(
                sentence, lang=lang, style=style, sentence_index=sentence_index
            ):
                yield chunk

    async def _stream(self, sentence: str, lang: str, style: VoiceStyle) -> AsyncIterator[bytes]:
        rate = self.s.sarvam_tts_sample_rate
        async with self._client.stream(
            "POST",
            "/text-to-speech/stream",
            headers={"api-subscription-key": self.s.sarvam_api_key},
            json={
                "text": sentence[:MAX_CHARS],
                "language_code": _LANG.get(lang, "en-IN"),
                "model": self.s.sarvam_tts_model,
                "speaker": self.s.sarvam_tts_speaker,
                "pace": PACE[style],
                "speech_sample_rate": rate,
                "output_audio_codec": "linear16",
                "enable_preprocessing": True,
            },
            timeout=self.s.tts_timeout_ms / 1000,
        ) as r:
            if r.status_code != 200:
                raise StreamFailed(f"HTTP {r.status_code}")
            async for pcm in pcm_only(r.aiter_bytes(rate * CHUNK_MS // 1000 * 2)):
                yield pcm


def get_agent_tts(settings: Settings) -> TTSProvider:
    normal = get_tts(settings)
    streams = STREAM_TTS and isinstance(normal, SarvamTTS)
    if streams and settings.sarvam_tts_sample_rate in STREAM_RATES:
        return StreamingTTS(normal, settings)
    return normal
