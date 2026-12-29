"""Typing is heard while Anshin waits for an answer, and it stops when there is one."""

from __future__ import annotations

import asyncio

from agent import speaker as sp
from agent.typing_sound import typing_sound
from conftest import FakeRoom, FakeTTS


class Source:
    """Counts what is played. ``typing`` frames are told apart by their content."""

    def __init__(self) -> None:
        self.typed = self.spoken = self.typed_after_speech = self.cleared = 0
        self.queued_duration = 0.0

    async def capture_frame(self, frame) -> None:
        if any(bytes(frame.data)):
            self.typed += 1
            self.typed_after_speech += self.spoken > 0
            self.queued_duration = 0.2 if self.typed % 2 else 0.0
        else:
            self.spoken += 1
        await asyncio.sleep(0)

    async def wait_for_playout(self) -> None: ...

    def clear_queue(self) -> None:
        self.cleared += 1


async def make(monkeypatch) -> tuple[sp.Speaker, Source]:
    monkeypatch.setattr(sp, "TYPING_AFTER_S", 0.02)
    speaker = sp.Speaker(FakeRoom(), FakeTTS())
    await speaker.publish()
    speaker.source = Source()
    assert speaker._typing  # the recording is in the package
    loud = [f for f in speaker._typing if any(bytes(f.data))]
    speaker._typing = loud
    return speaker, speaker.source


async def answer(after_s: float):
    await asyncio.sleep(after_s)
    yield "Monday is free."


async def test_typing_until_the_answer(monkeypatch):
    speaker, source = await make(monkeypatch)
    spoken = await speaker.say(answer(0.3), lang="en")
    assert source.typed and source.cleared == 1 and not source.typed_after_speech
    assert spoken.text.strip() == "Monday is free."


async def test_no_typing_for_a_quick_answer_or_a_fixed_line(monkeypatch):
    speaker, source = await make(monkeypatch)
    await speaker.say(answer(0), lang="en")
    speaker.tts.delay = 0.1
    await speaker.say(["I'm connecting you to the nurse."], lang="en")
    assert not source.typed and source.spoken


async def test_a_caller_who_speaks_stops_the_typing(monkeypatch):
    speaker, source = await make(monkeypatch)
    said = asyncio.create_task(speaker.say(answer(5), lang="en"))
    await asyncio.sleep(0.1)
    speaker.stop()
    assert (await said).interrupted
    typed = source.typed
    await asyncio.sleep(0.05)
    assert typed and source.typed == typed


async def test_the_sound_is_made_once():
    assert await typing_sound(16000) is await typing_sound(16000)
