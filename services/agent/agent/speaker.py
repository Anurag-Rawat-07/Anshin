"""Speak sentences through local TTS into the LiveKit room, one sentence at a time.

The next sentence is synthesised while the current one plays, so the first audio goes out
as soon as sentence 1 is ready. ``stop()`` cancels playback mid-sentence (barge-in).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterable, Callable

import numpy as np
from anshin_core.speech import LocalTTS
from anshin_core.speech.tts_base import AudioChunk, VoiceStyle
from livekit import rtc

from .barge_in import SpokenText

log = logging.getLogger("anshin.speaker")
OUT_SR = 16000  # MMS-TTS native rate; other engines are resampled to this


def _to_frame(chunk: AudioChunk) -> rtc.AudioFrame:
    pcm = np.frombuffer(chunk.pcm, dtype=np.int16)
    if chunk.sample_rate != OUT_SR and len(pcm):
        n = int(len(pcm) * OUT_SR / chunk.sample_rate)
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm).astype(np.int16)
    return rtc.AudioFrame(pcm.tobytes(), OUT_SR, 1, len(pcm))


class Speaker:
    def __init__(self, room: rtc.Room, tts: LocalTTS) -> None:
        self.room = room
        self.tts = tts
        self.source = rtc.AudioSource(OUT_SR, 1)
        self._task: asyncio.Task | None = None
        self.current: SpokenText | None = None

    async def publish(self) -> None:
        track = rtc.LocalAudioTrack.create_audio_track("anshin-voice", self.source)
        opts = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self.room.local_participant.publish_track(track, opts)

    @property
    def speaking(self) -> bool:
        return self._task is not None and not self._task.done()

    async def say(
        self,
        sentences: AsyncIterable[str] | list[str],
        *,
        lang: str,
        style: VoiceStyle = "normal",
        on_first_audio: Callable[[], None] | None = None,
    ) -> SpokenText:
        """Speak and wait until done or interrupted. Returns what was actually spoken."""
        spoken = SpokenText()
        self.current = spoken
        self._task = asyncio.create_task(self._play(sentences, lang, style, spoken, on_first_audio))
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        return spoken

    def stop(self) -> None:
        """Barge-in / safety HIGH: stop now, drop everything not yet played."""
        if self.speaking:
            assert self._task is not None
            self._task.cancel()
            self.source.clear_queue()
            if self.current:
                self.current.interrupt()

    async def _play(self, sentences, lang, style, spoken: SpokenText, on_first_audio) -> None:
        queue: asyncio.Queue[tuple[str, list[AudioChunk]] | None] = asyncio.Queue(maxsize=2)

        async def produce() -> None:
            items = sentences if isinstance(sentences, list) else None
            source = _aiter(items) if items is not None else sentences
            async for i, sentence in _enumerate(source):
                chunks = [
                    c
                    async for c in self.tts.synthesize(
                        sentence, lang=lang, style=style, sentence_index=i
                    )
                ]
                await queue.put((sentence, chunks))
            await queue.put(None)

        producer = asyncio.create_task(produce())
        first = True
        try:
            while (item := await queue.get()) is not None:
                sentence, chunks = item
                for n, chunk in enumerate(chunks, start=1):
                    await self.source.capture_frame(_to_frame(chunk))
                    if first and on_first_audio:
                        on_first_audio()
                    first = False
                    spoken.progress(sentence, n / len(chunks))
                spoken.sentence_done(sentence)
            await self.source.wait_for_playout()
        finally:
            producer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await producer


async def _aiter(items: list[str]):
    for x in items:
        yield x


async def _enumerate(it: AsyncIterable[str]):
    i = 0
    async for x in it:
        yield i, x
        i += 1
