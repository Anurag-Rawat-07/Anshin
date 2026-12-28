"""Hang-ups, silence and failed audio (simulated)."""

from __future__ import annotations

import asyncio

from agent import pipeline as pl

PAIN = "I have severe chest pain"


async def test_hang_up_during_the_greeting_ends_the_call(call):
    call.tts.delay = 0.5
    call.room.join("caller-1")
    call.task = asyncio.create_task(call.p.run())
    await call.until(lambda: call.p.speaker.speaking)
    await call.hang_up()
    assert call.outcome == "abandoned"


async def test_caller_gone_before_the_agent_is_ready(call):
    caller = call.room.join("caller-1")
    call.room.remote_participants.clear()

    async def gone():
        return caller

    call.p.ctx.wait_for_participant = gone
    call.task = asyncio.create_task(call.p.run())
    await asyncio.wait_for(call.task, 3)
    assert call.outcome == "abandoned"


async def test_hang_up_while_an_emergency_is_being_transcribed(call):
    await call.start()
    call.stt.delay = 0.1
    call.says(PAIN)
    await asyncio.sleep(0.02)
    await call.hang_up()
    assert len(call.store.escalations) == 1 and call.outcome == "escalated"
    (ticket,) = call.store.callbacks.values()  # nobody can join any more: call back
    assert "hung up" in ticket["reason"]


async def test_hang_up_in_the_middle_of_an_emergency_sentence(call):
    await call.start()
    call.stt.texts.append(PAIN)
    call.p._in_speech, call.p._buffer = True, bytearray(32000)
    await call.hang_up()
    assert len(call.store.escalations) == 1


async def test_hang_up_after_ordinary_speech_starts_no_reply(call, monkeypatch):
    await call.start()
    started = []
    monkeypatch.setattr(call.p, "_reply_sentences", lambda *a: started.append(a))
    call.stt.delay = 0.05
    call.says("I want to book an appointment")
    await asyncio.sleep(0.01)
    await call.hang_up()
    assert not started and not call.store.callbacks


async def test_unheard_speech_is_asked_again_twice_at_most(call):
    await call.start()
    for _ in range(4):
        call.says("")
    await call.idle()
    assert call.spoken("not_heard") == pl.MAX_REPROMPTS


async def test_short_noise_is_ignored(call):
    await call.start()
    call.says("", seconds=0.3)
    await call.idle()
    assert not call.spoken("not_heard")


async def test_silent_caller_is_asked_but_not_forever(call, monkeypatch):
    monkeypatch.setattr(pl, "SILENCE_PROMPT_S", 0.05)
    await call.start()
    await asyncio.sleep(4.5)
    assert call.spoken("still_there") == pl.MAX_REPROMPTS


async def test_nurse_line_is_retried_when_audio_fails(call):
    await call.start()
    await call.idle()
    await asyncio.sleep(0.05)
    call.p.speaker._cache.clear()
    call.tts.fail = 2  # both attempts of the line itself
    before = len(call.tts.lines)
    call.says(PAIN)
    await call.until(lambda: len(call.tts.lines) > before)
    from anshin_core.prompts import load_holding_line

    assert load_holding_line("nurse_transfer", "en").strip() in call.tts.lines[before:]
    assert any(t == "captions" and d["speaker"] == "agent" for t, d in call.room.data)


async def test_one_failed_tts_request_is_not_noticed(call):
    await call.start()
    call.tts.fail = 1
    spoken = await call.p._say(["Hello there."])
    assert spoken.text == "Hello there." and not spoken.failed


async def test_no_voice_is_shown_not_silence(call):
    """A refused Sarvam key: every request fails, and the browser must say so."""
    await call.start()
    call.p.speaker._cache.clear()
    call.tts.fail = 10_000
    await call.p.say_line("Please hold.")
    status = [d for t, d in call.room.data if t == "agent_status"][-1]
    assert status["voice"] == "down" and status["message"] == pl.NO_VOICE
    shown = [d["text"] for t, d in call.room.data if t == "captions"]
    assert "Please hold." in shown
    call.tts.fail = 0
    await call.p.say_line("Hello again.")
    assert [d for t, d in call.room.data if t == "agent_status"][-1]["voice"] == "ready"


async def test_classifier_is_woken_before_the_first_words(call):
    from anshin_core.safety.classifier_client import ClassifierResult

    asked = []

    async def slow_start(text, lang, **_kw):
        asked.append(text)
        return ClassifierResult(status="timeout" if len(asked) < 4 else "ok")

    call.p.ctx_engine.classify = slow_start
    await call.start()
    await call.until(lambda: len(asked) == 4)
    await asyncio.sleep(0.05)
    assert len(asked) == 4
