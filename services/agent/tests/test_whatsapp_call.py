"""A caller who comes in through LiveKit's WhatsApp connector (simulated participant)."""

from __future__ import annotations

import asyncio

from anshin_core.journey.states import Channel
from anshin_core.prompts import load_holding_line


async def test_agent_publishes_before_the_caller_is_there(call):
    """The connector picks up only once the agent is publishing: no waiting for each other."""

    async def picked_up():
        await call.until(lambda: call.room.published)
        return call.room.join("caller-wa-1", '{"channel": "whatsapp", "lang": "en"}')

    call.p.ctx.wait_for_participant = picked_up
    call.task = asyncio.create_task(call.p.run())
    await call.until(lambda: any(e.type == "call.started" for e in call.events))


async def test_no_keypad_menu_and_still_a_voice_call(call):
    await call.start(channel="whatsapp")
    menu = {load_holding_line("language_menu", lang).strip() for lang in ("en", "hi", "kn")}
    assert not menu & set(call.tts.lines)
    assert call.p.ctx_engine.channel is Channel.VOICE  # voice prompts and holding lines


async def test_browser_call_still_gets_the_menu(call):
    call.room.join("caller-1", '{"lang": "en"}')
    call.task = asyncio.create_task(call.p.run())
    await call.until(lambda: load_holding_line("language_menu", "kn").strip() in call.tts.lines)


async def test_speech_recognition_down_ends_in_a_callback_not_a_keypad_prompt(call):
    await call.start(channel="whatsapp")

    async def down(*_a, **_k):
        raise RuntimeError("stt down")

    call.stt.transcribe = down
    for _ in range(2):
        call.p._turns.put_nowait((b"\0\0" * 16000, 0.0))
    await call.until(lambda: call.spoken("cannot_hear") == 1)
    assert call.spoken("not_heard") == 1 and len(call.store.callbacks) == 1
    assert not call.p.ctx_engine.keypad_open


async def test_unknown_number_is_not_promised_a_call_back(call):
    await call.start(known=False, channel="whatsapp")

    async def down(*_a, **_k):
        raise RuntimeError("stt down")

    call.stt.transcribe = down
    for _ in range(2):
        call.p._turns.put_nowait((b"\0\0" * 16000, 0.0))
    await call.until(lambda: call.spoken("call_again") == 1)
    assert not call.spoken("cannot_hear")
