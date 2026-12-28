"""Tells the caller from the people behind them.

The speech detector (Silero) hears speech, not who speaks. In a waiting room it hears speech all
the time: every reply of Anshin is then cut off, a turn never ends, and an emergency is never
heard. So speech only counts while the sound is clearly louder than the background of this call.

The background is measured all the time: the quiet moments (the lowest tenth) of the last eight
seconds. It is a comparison and not a fixed level, so a soft voice in a quiet room still counts.
Speech recognition always gets the real sound, never a filtered one.

The numbers were chosen on the call lab's noise (evals/call_lab/mixer.py: a hall with eight
people talking, 5 to 15 dB below the caller) and checked with other random seeds. A single
person next to the phone who is nearly as loud as the caller is still heard as the caller.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import numpy as np
from livekit import rtc
from livekit.agents import vad as lk_vad

SR = 16000
BLOCK = SR // 100  # the level is measured every 10 ms
SMOOTH_BLOCKS = 10
BACKGROUND_S = 8.0
QUIET_PART = 0.10
FLOOR_DB = -60.0  # below this, everything counts as silence
LOUDER_DB = 9.0  # this much above the background: somebody near the phone
KEEP_DB = 7.0  # and this much is enough while they go on
LEARN_S = 0.5  # no speech before the background is known; Anshin is greeting then

SPEECH = 0.5  # the detector's probability
STILL_SPEECH = 0.35
MIN_SPEECH_S = 0.05
BEFORE_S = 0.5  # sound from before the start that goes to speech recognition
KEEP_SOUND_S = 60  # of speech that does not end (the pipeline cuts it much earlier)


def _db(power: float) -> float:
    return 10 * math.log10(power + 1e-12)


class Background:
    """The level of the sound, and of the background behind it, for each 10 ms."""

    def __init__(self) -> None:
        self._recent: deque[float] = deque(maxlen=SMOOTH_BLOCKS)
        self._levels: deque[float] = deque(maxlen=int(BACKGROUND_S * 50))  # one per 20 ms
        self._half: float | None = None
        self._count = 0
        self.background = FLOOR_DB

    def louder_by(self, block: np.ndarray) -> float:
        """How many dB this 10 ms (with the 90 ms before it) is above the background."""
        x = block.astype(np.float64) / 32768
        power = float(np.mean(x * x))
        self._recent.append(power)
        self._count += 1
        if self._half is None:
            self._half = power
        else:
            self._levels.append(_db((self._half + power) / 2))
            self._half = None
        if self._count % SMOOTH_BLOCKS == 0:
            self.background = max(float(np.quantile(self._levels, QUIET_PART)), FLOOR_DB)
        if self._count < LEARN_S * 100:
            return -math.inf
        return _db(sum(self._recent) / len(self._recent)) - self.background


class NearStream:
    """The same events as the detector's own stream: a start, and an end with the sound."""

    def __init__(self, stream: Any, min_silence_s: float) -> None:
        self._stream, self._min_silence_s = stream, min_silence_s
        self._background = Background()
        self._rest = np.zeros(0, dtype=np.int16)  # less than 10 ms
        self._raw = bytearray()  # the real sound, from sample ``_raw_from`` on
        self._raw_from = 0
        self._louder: deque[float] = deque()  # one per 10 ms, from block ``_louder_from`` on
        self._louder_from = 0

    def push_frame(self, frame: rtc.AudioFrame) -> None:
        data = bytes(frame.data)
        self._raw += data
        sound = np.concatenate([self._rest, np.frombuffer(data, dtype=np.int16)])
        whole = len(sound) // BLOCK * BLOCK
        for i in range(0, whole, BLOCK):
            self._louder.append(self._background.louder_by(sound[i : i + BLOCK]))
        self._rest = sound[whole:]
        self._stream.push_frame(frame)

    def _loudest(self, begin: int, end: int) -> float:
        """Between two samples. Older blocks are forgotten."""
        while self._louder_from < begin // BLOCK and self._louder:
            self._louder.popleft()
            self._louder_from += 1
        count = max(1, end // BLOCK - self._louder_from)
        return max(list(self._louder)[:count], default=-math.inf)

    def _forget(self, before: int) -> None:
        drop = max(0, min(before - self._raw_from, len(self._raw) // 2))
        del self._raw[: drop * 2]
        self._raw_from += drop

    async def __aiter__(self) -> AsyncIterator[Any]:
        speaking, begin, at = False, 0, 0
        talk = silence = 0.0
        async for ev in self._stream:
            if ev.type != lk_vad.VADEventType.INFERENCE_DONE:
                continue
            last, at = at, ev.samples_index
            step = (at - last) / SR
            near = self._loudest(last, at) > (KEEP_DB if speaking else LOUDER_DB)
            if near and ev.probability > (STILL_SPEECH if speaking else SPEECH):
                silence = 0.0
                talk += step
                if not speaking and talk >= MIN_SPEECH_S:
                    speaking = True
                    begin = max(0, at - int((talk + BEFORE_S) * SR))
                    yield SimpleNamespace(type=lk_vad.VADEventType.START_OF_SPEECH)
                if speaking and at - begin > KEEP_SOUND_S * SR:
                    begin = at - KEEP_SOUND_S * SR
                    self._forget(begin)
                continue
            silence += step
            if not speaking:
                talk = 0.0
                self._forget(at - int(2 * BEFORE_S * SR))
            elif silence >= self._min_silence_s:
                speaking, talk = False, 0.0
                sound = bytes(self._raw[(begin - self._raw_from) * 2 : (at - self._raw_from) * 2])
                yield SimpleNamespace(
                    type=lk_vad.VADEventType.END_OF_SPEECH,
                    frames=[SimpleNamespace(data=sound)],
                    silence_duration=silence,
                )


class NearVAD:
    """Wraps the speech detector. One for all calls of a worker; one stream per call."""

    def __init__(self, vad: Any, min_silence_s: float) -> None:
        self._vad, self._min_silence_s = vad, min_silence_s

    def stream(self) -> NearStream:
        return NearStream(self._vad.stream(), self._min_silence_s)
