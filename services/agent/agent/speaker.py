"""Speak sentences through TTS (Sarvam Bulbul) into the LiveKit room, one at a time.

The next sentence is synthesised while the current one plays, so the first audio goes out
as soon as sentence 1 is ready. ``stop()`` cancels playback mid-sentence (barge-in).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterable, Callable

import numpy as np
from anshin_core.speech import SpeechNotReady
from anshin_core.speech.tts_base import AudioChunk, TTSProvider, VoiceStyle
from livekit import rtc

from .barge_in import SpokenText
from .line_cache import LineCache, fixed_lines
from .typing_sound import typing_sound

log = logging.getLogger("anshin.speaker")
OUT_SR = 16000  # SARVAM_TTS_SAMPLE_RATE default; other rates are resampled to this
RETRY_WITHIN_S = 3.0  # a request that failed later than this is not tried again

TYPING_AFTER_S = 0.4  # nothing to say for this long -> a soft typing sound until there is
TYPING_AHEAD_S = 0.12  # of it in the playout queue, so that it stops at once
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
    def __init__(self, room: rtc.Room, tts: TTSProvider, lines: LineCache | None = None) -> None:
        self.room = room
        self.tts = tts
        self.source = rtc.AudioSource(OUT_SR, 1)
        self._task: asyncio.Task | None = None
        self.current: SpokenText | None = None
        #: (lang, style, text) -> synthesised audio of fixed lines (see warm)
        self._cache: dict[tuple[str, str, str], list[AudioChunk]] = {}
        self._lines = lines  # the same, kept between calls
        self._one_voice = asyncio.Lock()  # never two sentences at the same time
        self._stops = 0
        self._typing: list[rtc.AudioFrame] = []
        self._typed = 0  # it goes on where it stopped

    async def warm(self, lines, lang: str) -> None:
        """Synthesise fixed lines ``(key, style)`` (nurse handoff, holding lines) ahead
        of time, one by one in the background."""
        from anshin_core.prompts import load_holding_line

        await self.warm_texts([(load_holding_line(key, lang), style) for key, style in lines], lang)

    async def warm_texts(self, lines: list[tuple[str, VoiceStyle]], lang: str) -> None:
        for text, style in lines:
            text = text.strip()
            if await self.ready_made(text, lang, style):
                continue
            try:
                chunks = [c async for c in self.tts.synthesize(text, lang=lang, style=style)]
            except Exception as exc:  # noqa: BLE001 - only an optimisation
                log.warning("could not pre-synthesise a fixed line: %s", exc)
                continue  # the others may work, and the safety lines matter most
            self._cache[(lang, style, text)] = chunks
            await self._keep(text, lang, style, chunks)

    async def ready_made(self, text: str, lang: str, style: str) -> list[AudioChunk] | None:
        """Audio of a fixed line that needs no request."""
        key = (lang, style, text.strip())
        if key not in self._cache and self._lines is not None and key[2] in fixed_lines():
            if chunks := await asyncio.to_thread(self._lines.load, key[2], lang, style):
                self._cache[key] = chunks
        return self._cache.get(key)

    async def _keep(self, text: str, lang: str, style: str, chunks: list[AudioChunk]) -> None:
        if self._lines is not None and text.strip() in fixed_lines():
            await asyncio.to_thread(self._lines.save, text.strip(), lang, style, list(chunks))

    async def publish(self) -> None:
        track = rtc.LocalAudioTrack.create_audio_track("anshin-voice", self.source)
        opts = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self.room.local_participant.publish_track(track, opts)
        if sound := await typing_sound(OUT_SR):
            self._typing = _frames(AudioChunk(pcm=sound, sample_rate=OUT_SR))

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
        """Speak and wait until done or interrupted. Returns what was actually spoken.

        One at a time: a second ``say`` waits for the first, and ``stop`` drops it as well."""
        spoken = SpokenText()
        stops = self._stops
        async with self._one_voice:
            if stops != self._stops:
                spoken.interrupt()
                return spoken
            self.current = spoken
            self._task = asyncio.create_task(
                self._play(sentences, lang, style, spoken, on_first_audio)
            )
            try:
                await self._task
            except asyncio.CancelledError:
                if not spoken.interrupted:  # not stop(): whoever waits for us is cancelled
                    raise
        return spoken

    def stop(self) -> None:
        """Barge-in / safety HIGH: stop now, drop everything not yet played."""
        self._stops += 1
        if self.speaking:
            assert self._task is not None
            self._task.cancel()
            self.source.clear_queue()
            if self.current:
                self.current.interrupt()

    async def _produce(self, sentence: str, lang, style, i: int, queue, spoken) -> None:
        """Make one sentence's audio (tried twice) and queue it: as soon as the first chunk
        is there if the provider streams, otherwise when the sentence is complete."""
        if cached := await self.ready_made(sentence, lang, style):
            await queue.put(_Line(sentence, cached, complete=True))
            return
        if spoken.tts_down:
            spoken.failed.append(sentence.strip())
            return
        started = time.monotonic()
        streams = getattr(self.tts, "streaming", False)
        for attempt in (1, 2):
            line = _Line(sentence, [])
            queued = False
            try:
                async for c in self.tts.synthesize(
                    sentence, lang=lang, style=style, sentence_index=i
                ):
                    line.add(c)
                    if streams and not queued:
                        queued = True
                        await queue.put(line)
            except SpeechNotReady as exc:  # no key: asking again cannot help
                log.warning("tts not ready: %s", exc)
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("tts failed, sentence %d, attempt %d: %r", i, attempt, exc)
                if not queued:
                    if time.monotonic() - started < RETRY_WITHIN_S:
                        continue
                    spoken.tts_down = True  # it timed out: the caller has waited enough
                    break
                line.cut = True  # already playing: never repeat half a sentence
            if line.chunks:
                line.finish()
                if not queued:
                    await queue.put(line)
                if not line.cut:
                    await self._keep(sentence, lang, style, line.chunks)
                    return
                break
        spoken.failed.append(sentence.strip())  # skip it, never hang the call

    async def _play(self, sentences, lang, style, spoken: SpokenText, on_first_audio) -> None:
        queue: asyncio.Queue[_Line | None] = asyncio.Queue(maxsize=2)

        async def produce() -> None:
            items = sentences if isinstance(sentences, list) else None
            source = _aiter(items) if items is not None else sentences
            try:
                async for i, sentence in _enumerate(source):
                    await self._produce(sentence, lang, style, i, queue, spoken)
            except Exception as exc:  # noqa: BLE001 - the reply stream broke
                log.warning("reply stream failed: %r", exc)
            # always end the queue (a cancel is a BaseException and skips this on purpose)
            await queue.put(None)

        producer = asyncio.create_task(produce())
        first = True
        # Only in a reply: before the greeting and before an emergency line there is none.
        typing = not isinstance(sentences, list)
        try:
            while (line := await self._next(queue, typing)) is not None:
                sent = 0
                async for chunk in line:
                    for frame in _frames(chunk):
                        await self.source.capture_frame(frame)
                        if first and on_first_audio:
                            on_first_audio()
                        first = False
                        sent += frame.samples_per_channel
                        # heard = sent minus what is still waiting in the playout queue
                        heard = sent - self.source.queued_duration * OUT_SR
                        spoken.progress(line.sentence, heard / line.total_samples(sent))
                await self.source.wait_for_playout()
                if not line.cut:
                    spoken.sentence_done(line.sentence)
        finally:
            producer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await producer

    async def _next(self, queue: asyncio.Queue, typing: bool) -> _Line | None:
        """The next sentence. In a longer wait for it the caller hears somebody typing."""
        if not (typing and self._typing):
            return await queue.get()
        coming = asyncio.ensure_future(queue.get())
        try:
            await asyncio.wait({coming}, timeout=TYPING_AFTER_S)
            started = not coming.done()
            while not coming.done():
                if self.source.queued_duration > TYPING_AHEAD_S:
                    await asyncio.wait({coming}, timeout=FRAME_MS / 1000)
                    continue
                await self.source.capture_frame(self._typing[self._typed % len(self._typing)])
                self._typed += 1
            if started:
                self.source.clear_queue()
            return coming.result()
        finally:
            coming.cancel()


class _Line:
    """One sentence's audio, which may still be arriving while it plays."""

    CHARS_PER_S = 13  # rough speaking rate, only until the real length is known

    def __init__(self, sentence: str, chunks: list[AudioChunk], *, complete=False) -> None:
        self.sentence = sentence
        self.chunks = chunks
        self.complete = complete
        self.cut = False  # the audio broke off in the middle
        self._more = asyncio.Event()

    def add(self, chunk: AudioChunk) -> None:
        self.chunks.append(chunk)
        self._more.set()

    def finish(self) -> None:
        self.complete = True
        self._more.set()

    def total_samples(self, sent: int) -> int:
        """Of the whole sentence. An estimate while it arrives or if it broke off, rather too long,
        so words are never recorded as heard before they were."""
        have = sum(len(c.pcm) // 2 * OUT_SR // c.sample_rate for c in self.chunks)
        if self.cut or not self.complete:
            have = max(have, int(len(self.sentence) / self.CHARS_PER_S * OUT_SR))
        return max(have, sent, 1)

    async def __aiter__(self):
        i = 0
        while True:
            while i < len(self.chunks):
                yield self.chunks[i]
                i += 1
            if self.complete:
                return
            self._more.clear()
            await self._more.wait()


async def _aiter(items: list[str]):
    for x in items:
        yield x


async def _enumerate(it: AsyncIterable[str]):
    i = 0
    async for x in it:
        yield i, x
        i += 1
