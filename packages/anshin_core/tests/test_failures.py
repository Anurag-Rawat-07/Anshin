"""Phase 4: what the caller hears when a service fails (A4.1 keypad, A4.2 LLM chaos)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from anshin_core.config import Settings
from anshin_core.journey.states import Channel, JourneyState
from anshin_core.keypad import keypad_prompt
from anshin_core.llm import LLMError
from anshin_core.models import Turn
from anshin_core.orchestrator import handle_turn
from anshin_core.resilience import chaos
from anshin_core.session import InMemorySessionStore
from anshin_core.tools.common import now_ist
from fakes import FakeHospital, ScriptedLLM, call, demo_store, make_ctx, say
from test_orchestrator import confirm, pick_1030, ravi_session

TOMORROW = (now_ist().date() + timedelta(days=1)).isoformat()
OFFERS = [
    {"slot_id": "slot_a", "label": "Friday at 11", "doctor": "Dr. Ananya Rao"},
    {"slot_id": "slot_b", "label": "Friday at 11:30", "doctor": "Dr. Ananya Rao"},
]


async def run(ctx, llm, *, text="", keypad=None, settings=None):
    t = Turn(journey_id="x", channel=ctx.channel, index=0, text=text, keypad=keypad)
    outs = [o async for o in handle_turn(ctx, t, llm=llm, settings=settings)]
    reply = "".join(o.text for o in outs if o.kind == "sentence")
    return reply, outs


def voice_ctx(**kw):
    h, store = FakeHospital(), demo_store()
    return make_ctx(h, store, channel=Channel.VOICE, lang="en", **kw), store


async def test_keypad_prompt_offers_the_last_offered_slot():
    ctx, _ = voice_ctx(offered=list(OFFERS))
    line = keypad_prompt(ctx)
    assert "Press 1 if Friday at 11, Dr. Ananya Rao works" in line and ctx.keypad_open


async def test_keypad_prompt_without_an_offer_asks_again_or_0():
    ctx, _ = voice_ctx()
    assert "press 0 for a person" in keypad_prompt(ctx)


async def test_keypad_2_moves_to_the_next_slot_then_a_callback():
    ctx, store = voice_ctx(offered=list(OFFERS))
    llm = ScriptedLLM([])  # code answers 2 itself: the LLM is never asked
    reply, _ = await run(ctx, llm, keypad="2")
    assert "Friday at 11:30" in reply
    reply, _ = await run(ctx, llm, keypad="2")
    assert reply == "The front desk will call you back within the hour."
    (ticket,) = store.callbacks.values()
    assert ticket["reason"] == "caller could not be heard" and not llm.calls


async def test_keypad_1_is_a_caller_turn_naming_the_slot():
    ctx, _ = voice_ctx(offered=list(OFFERS))
    ctx.keypad_open = True
    llm = ScriptedLLM([say("Okay.")])
    await run(ctx, llm, keypad="1")
    user = llm.calls[0]["messages"][-1].content
    assert "pressed 1" in user and "slot_id slot_a" in user and not ctx.keypad_open


async def test_check_slots_result_is_remembered_for_the_keypad():
    h, store, sessions = FakeHospital(), demo_store(), InMemorySessionStore()
    ctx = await ravi_session(h, store, sessions)
    llm = ScriptedLLM(
        [
            [call("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")],
            [call("check_slots", department="General Medicine", date_from=TOMORROW)],
            say("Tomorrow at 10 or 10:30?"),
        ]
    )
    await run(ctx, llm, text="Amma's BP check-up, born 14 March 1962")
    assert ctx.offered and ctx.offered[0]["slot_id"] and ctx.offer_index == 0


async def test_llm_chaos_holding_line_then_retry_then_callback():
    ctx, store = voice_ctx()
    await chaos.set_flag(ctx.redis, chaos.FailureFlag.LLM, True)
    s = Settings(llm_first_token_timeout_ms=10, llm_hard_timeout_ms=60)
    llm = ScriptedLLM([])  # chaos: the real model is never reached
    reply, outs = await run(ctx, llm, text="hello", settings=s)
    assert [o.text for o in outs if o.kind == "holding_line"] == ["One moment please."]
    assert reply == "The front desk will call you back within the hour."
    (ticket,) = store.callbacks.values()
    assert ticket["reason"] == "LLM unavailable" and not llm.calls


async def test_llm_chaos_on_whatsapp_also_ends_in_a_callback():
    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store, lang="en")
    await chaos.set_flag(ctx.redis, chaos.FailureFlag.LLM, True)
    s = Settings(llm_hard_timeout_ms=30)
    reply, _ = await run(ctx, ScriptedLLM([]), text="hi", settings=s)
    assert reply == "The front desk will call you back within the hour."  # WhatsApp drops holding


@pytest.mark.parametrize("sent", [False, True])  # the LLM fails before or after the confirmation
async def test_a_booked_visit_is_told_when_the_llm_fails_after_it(sent):
    """Found in a call with sound: the visit was booked, and the caller only heard that the
    front desk would call back."""
    h, store, sessions = FakeHospital(), demo_store(), InMemorySessionStore()
    ctx = await ravi_session(h, store, sessions)
    ctx.lang = "en"
    down = [LLMError("no first token")]
    rounds = [
        [call("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")],
        [call("check_slots", department="General Medicine", date_from=TOMORROW)],
        say("Tomorrow at 10 or 10:30?"),
        pick_1030,
        *([confirm] if sent else []),
        down,
        down,
    ]
    llm = ScriptedLLM(rounds)
    await run(ctx, llm, text="Amma's BP check-up, born 14 March 1962")
    reply, outs = await run(ctx, llm, text="10:30 please")
    assert "10:30" in reply and "is booked" in reply and "Dr. Ananya Rao" in reply
    assert reply.endswith("I've sent the details on WhatsApp.")
    assert not store.callbacks and len(store.outbox) == 1  # one message, no ticket
    tools = [o.event.payload["tool"] for o in outs if o.event and o.event.type == "tool.result"]
    assert tools == ["book_slot", "send_confirmation"]
    assert ctx.journey.state is JourneyState.REMIND_RESCHEDULE

    reply, _ = await run(ctx, ScriptedLLM([down, down]), text="thank you")
    assert reply == "The front desk will call you back within the hour."  # only in that turn
