"""Only speech that is louder than the background of the call counts. The detector is a fake
that hears speech in every sound, like the real one does in a waiting room."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np
import pytest
from agent.near import SR, NearVAD
from livekit import rtc
from livekit.agents.vad import VADEventType as Kind

WINDOW = 512


class HearsSpeechInEverySound:
    def __init__(self) -> None:
        self.sound = np.zeros(0, dtype=np.int16)

    def push_frame(self, frame) -> None:
        self.sound = np.concatenate([self.sound, np.frombuffer(bytes(frame.data), dtype=np.int16)])

    async def __aiter__(self):
        for i in range(0, len(self.sound) - WINDOW, WINDOW):
            loud = np.abs(self.sound[i : i + WINDOW]).max() > 20
            yield SimpleNamespace(
                type=Kind.INFERENCE_DONE, samples_index=i + WINDOW, probability=float(loud)
            )


def noise(seconds: float, level: float, seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).normal(scale=level, size=int(seconds * SR))


async def events(sound: np.ndarray, size: int = 160) -> list[tuple[str, bytes]]:
    stream = NearVAD(SimpleNamespace(stream=HearsSpeechInEverySound), 0.55).stream()
    data = np.clip(sound, -32768, 32767).astype(np.int16)
    for i in range(0, len(data) - size + 1, size):
        stream.push_frame(rtc.AudioFrame(data[i : i + size].tobytes(), SR, 1, size))
    out = []
    async for ev in stream:
        sound = b"".join(bytes(f.data) for f in getattr(ev, "frames", []))
        out.append((ev.type, sound))
    return out


def call(background: float, caller: float) -> np.ndarray:
    """Three seconds of background, two of the caller in it, three of background."""
    return noise(8, background) + np.concatenate(
        [np.zeros(3 * SR), noise(2, caller, seed=2), np.zeros(3 * SR)]
    )


@pytest.mark.parametrize("size", [160, 480, 441])  # frames of 10 ms, 30 ms and an odd size
async def test_the_caller_is_heard_in_a_loud_room(size):
    got = await events(call(background=900, caller=4000), size)
    assert [kind for kind, _ in got] == [Kind.START_OF_SPEECH, Kind.END_OF_SPEECH]
    seconds = len(got[1][1]) / 2 / SR
    assert 2.4 < seconds < 3.4  # half a second before, two of speech, the silence after


async def test_the_background_alone_is_nobody():
    assert await events(noise(10, 900)) == []


async def test_a_soft_voice_in_a_quiet_room_is_heard():
    got = await events(call(background=8, caller=250))  # -42 dB: a weak voice
    assert [kind for kind, _ in got] == [Kind.START_OF_SPEECH, Kind.END_OF_SPEECH]


async def test_speech_recognition_gets_the_real_sound():
    sound = call(background=900, caller=4000)
    (_, (_, heard)) = await events(sound)
    whole = np.clip(sound, -32768, 32767).astype(np.int16).tobytes()
    assert heard in whole  # not cut, not made quieter


async def test_a_long_story_does_not_become_the_background():
    """Speech has short gaps, and those are what the background is measured from."""
    talk = noise(25, 4000)
    for i in range(0, len(talk), SR):  # 150 ms between the words, once a second
        talk[i : i + int(0.15 * SR)] = 0
    got = await events(noise(28, 300, seed=3) + np.concatenate([np.zeros(3 * SR), talk]))
    assert [kind for kind, _ in got] == [Kind.START_OF_SPEECH]  # one turn, still going on


async def test_the_detector_still_decides_what_is_speech():
    class NoSpeech(HearsSpeechInEverySound):
        async def __aiter__(self):
            async for ev in super().__aiter__():
                ev.probability = 0.1  # an engine, a horn
                yield ev

    stream = NearVAD(SimpleNamespace(stream=NoSpeech), 0.55).stream()
    for block in np.split(call(900, 4000).astype(np.int16), 800):
        stream.push_frame(rtc.AudioFrame(block.tobytes(), SR, 1, len(block)))
    assert [ev async for ev in stream] == []
    await asyncio.sleep(0)
