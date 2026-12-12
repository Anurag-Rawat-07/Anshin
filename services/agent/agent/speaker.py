"""Speak sentences through TTS (Sarvam Bulbul) into the LiveKit room, one at a time.

The next sentence is synthesised while the current one plays, so the first audio goes out
as soon as sentence 1 is ready. ``stop()`` cancels playback mid-sentence (barge-in).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterable, Callable

import numpy as np
from anshin_core.speech.tts_base import AudioChunk, TTSProvider, VoiceStyle
from livekit import rtc

from .barge_in import SpokenText

log = logging.getLogger("anshin.speaker")
OUT_SR = 16000  # SARVAM_TTS_SAMPLE_RATE default; other rates are resampled to this


FRAME_MS = 40  # small frames: barge-in stops within one frame, and "heard" is accurate


def _frames(chunk: AudioChunk) -> list[rtc.AudioFrame]:
    pcm = np.frombuffer(chunk.pcm, dtype=np.int16)
    if chunk.sample_rate != OUT_SR and len(pcm):
        n = int(len(pcm) * OUT_SR / chunk.sample_rate)
        pcm = np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm).astype(np.int16)
    step = OUT_SR * FRAME_MS // 1000
    return [
        rtc.AudioFrame(pcm[i : i + step].tobytes(), OUT_SR, 1, len(pcm[i : i + step]))
        for i in range(0, len(pcm), step)
    ]


class Speaker:
    def __init__(self, room: rtc.Room, tts: TTSProvider) -> None:
        self.room = room
        self.tts = tts
        self.source = rtc.AudioSource(OUT_SR, 1)
        self._task: asyncio.Task | None = None
        self.current: SpokenText | None = None
        #: (lang, style, text) -> synthesised audio of fixed lines (see warm)
        self._cache: dict[tuple[str, str, str], list[AudioChunk]] = {}

    async def warm(self, lines, lang: str) -> None:
        """Synthesise fixed lines ``(key, style)`` (nurse handoff, holding lines) ahead
        of time, one by one in the background."""
        from anshin_core.prompts import load_holding_line

        for key, style in lines:
            text = load_holding_line(key, lang)
            if (lang, style, text) in self._cache:
                continue
            try:
                chunks = [c async for c in self.tts.synthesize(text, lang=lang, style=style)]
            except Exception as exc:  # noqa: BLE001 - only an optimisation
                log.warning("could not pre-synthesise %s: %s", key, exc)
                return
            self._cache[(lang, style, text)] = chunks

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
            try:
                async for i, sentence in _enumerate(source):
                    try:
                        chunks = self._cache.get((lang, style, sentence.strip())) or [
                            c
                            async for c in self.tts.synthesize(
                                sentence, lang=lang, style=style, sentence_index=i
                            )
                        ]
                    except Exception as exc:  # noqa: BLE001 - skip it, never hang the call
                        log.warning("tts failed, sentence %d not spoken: %r", i, exc)
                        continue
                    await queue.put((sentence, chunks))
            except Exception as exc:  # noqa: BLE001 - the reply stream broke
                log.warning("reply stream failed: %r", exc)
            # always end the queue (a cancel is a BaseException and skips this on purpose)
            await queue.put(None)

        producer = asyncio.create_task(produce())
        first = True
        try:
            while (item := await queue.get()) is not None:
                sentence, chunks = item
                frames = [f for c in chunks for f in _frames(c)]
                total = sum(f.samples_per_channel for f in frames) or 1
                sent = 0
                for frame in frames:
                    await self.source.capture_frame(frame)
                    if first and on_first_audio:
                        on_first_audio()
                    first = False
                    sent += frame.samples_per_channel
                    # heard = sent minus what is still waiting in the playout queue
                    heard = sent - self.source.queued_duration * OUT_SR
                    spoken.progress(sentence, heard / total)
                await self.source.wait_for_playout()
                spoken.sentence_done(sentence)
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
