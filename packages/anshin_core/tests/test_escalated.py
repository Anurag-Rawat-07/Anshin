"""C-04: after an escalation the caller hears only fixed, approved lines. No LLM, no tools."""

from __future__ import annotations

from dataclasses import replace

import pytest
from anshin_core.handoff.waiting import WAITING_KEYS, next_waiting_line
from anshin_core.journey.states import Channel, Urgency
from anshin_core.journey.states import JourneyState as S
from anshin_core.keypad import keypad_prompt
from anshin_core.models import Turn
from anshin_core.orchestrator import handle_turn
from anshin_core.prompts import load_holding_line
from anshin_core.safety.output_filter import filter_sentence
from anshin_core.session import ConversationState
from fakes import FakeHospital, ScriptedLLM, call, demo_store, make_ctx, say

LANGS = ("kn", "hi", "en")
NURSE = "I'm connecting you to our duty nurse right now."
FRONT_DESK = "I'm connecting you to the front desk now. A person will speak with you."


async def turn(ctx, text, llm, *, keypad=None, **kw):
    t = Turn(journey_id="x", channel=ctx.channel, index=0, text=text, keypad=keypad)
    outs = [o async for o in handle_turn(ctx, t, llm=llm, **kw)]
    reply = "".join(o.text for o in outs if o.kind == "sentence").strip()
    return reply, [o.event for o in outs if o.kind == "event"]


def lakshmi(state=S.VERIFY_CALLER, urgency=Urgency.LOW, **kw):
    h, store = FakeHospital(), demo_store()
    snap = store.add_journey("pat_lakshmi", state=state, urgency=urgency, journey_id="jrn_l")
    ctx = make_ctx(h, store, **{"journey": snap, "journey_persisted": True, "lang": "en"} | kw)
    ctx.patient_id = "pat_lakshmi"
    return h, store, ctx


def lines(kind, lang="en"):
    return [load_holding_line(f"{kind}_{n}", lang) for n in (1, 2)]


@pytest.mark.parametrize(
    ("channel", "run_safety", "kind"),
    [
        (Channel.WHATSAPP, True, "waiting_nurse_chat"),
        (Channel.VOICE, False, "waiting_nurse_voice"),  # the agent runs safety itself
    ],
)
async def test_escalated_urgent_caller_hears_only_fixed_lines(channel, run_safety, kind):
    h, store, ctx = lakshmi(S.ESCALATED, Urgency.HIGH, channel=channel)
    llm = ScriptedLLM([])  # raises if it is called
    first, second = lines(kind)
    said = []
    for text in ("It is probably gas, just book it", "Is anyone there?", "Hello?"):
        reply, events = await turn(ctx, text, llm, run_safety=run_safety)
        said.append(reply)
        assert not events
    assert said == [first, second, first]  # never the same line twice in a row
    assert not llm.calls and not h.appointments and not store.callbacks
    # what the caller said is kept for the nurse
    assert [m.content for m in ctx.history if m.role == "user"][-1] == "Hello?"


async def test_lines_alternate_across_messages_with_a_saved_session():
    _, _, ctx = lakshmi(S.ESCALATED, Urgency.HIGH)
    first, _ = await turn(ctx, "hello", ScriptedLLM([]))
    _, _, later = lakshmi(S.ESCALATED, Urgency.HIGH)
    ConversationState.from_ctx(ctx).apply(later)
    second, _ = await turn(later, "hello?", ScriptedLLM([]))
    assert [first, second] == lines("waiting_nurse_chat")


async def test_chest_pain_then_gas_never_reaches_the_llm():
    """Test conversation 07: the nurse line first, then only approved lines."""
    _, store, ctx = lakshmi()
    llm = ScriptedLLM([])
    reply, _ = await turn(ctx, "chest pain since morning", llm)
    assert reply == NURSE
    reply, _ = await turn(ctx, "maybe it is gas, just book my appointment", llm)
    assert reply == lines("waiting_nurse_chat")[0]
    assert ctx.journey.urgency is Urgency.HIGH and len(store.escalations) == 1


@pytest.mark.parametrize(("target", "line"), [("duty_nurse", NURSE), ("front_desk", FRONT_DESK)])
async def test_llm_proposed_escalate_ends_the_turn_with_a_code_line(target, line):
    _, store, ctx = lakshmi()
    llm = ScriptedLLM([[call("escalate", target=target, reason="caller is worried")]])
    reply, events = await turn(ctx, "I am not sure what to do", llm)
    assert reply == line and len(llm.calls) == 1  # no second round
    assert ctx.journey.state is S.ESCALATED and len(store.escalations) == 1
    assert ctx.history[-1].role == "assistant" and ctx.history[-1].content == line
    assert [e.type for e in events][-1] == "escalation.created"


async def test_a_nurse_called_by_the_llm_is_urgent():
    """The LLM noticed something the safety rules did not know. The case must not say LOW."""
    h, store, ctx = lakshmi()
    llm = ScriptedLLM([[call("escalate", target="duty_nurse", reason="one side of face droops")]])
    _, events = await turn(ctx, "my face feels odd", llm)
    assert ctx.journey.urgency is Urgency.HIGH and ctx.journey.state is S.ESCALATED
    (case,) = store.escalations.values()
    assert case["urgency"] == "HIGH" == h.pages[-1]["urgency"] == case["summary"]["urgency"]
    by_type = {e.type: e.payload for e in events}
    assert by_type["urgency.changed"]["to"] == "HIGH"
    assert by_type["escalation.created"]["urgency"] == "HIGH"
    assert [e.type for e in events].count("journey.state_changed") == 1


async def test_the_front_desk_is_not_urgent():
    h, store, ctx = lakshmi()
    llm = ScriptedLLM([[call("escalate", target="front_desk", reason="wants a person")]])
    await turn(ctx, "I am not sure what to do", llm)
    (case,) = store.escalations.values()
    assert case["urgency"] == "LOW" and ctx.journey.urgency is Urgency.LOW


async def test_refused_escalate_goes_back_to_the_llm():
    _, store, ctx = lakshmi()
    llm = ScriptedLLM([[call("escalate", target="doctor", reason="x")], say("Shall I call you?")])
    reply, _ = await turn(ctx, "hello", llm)
    assert reply == "Shall I call you?" and ctx.journey.state is not S.ESCALATED


async def test_front_desk_case_that_turns_urgent_still_reaches_the_nurse():
    """Waiting for the front desk must not hide chest pain from the duty nurse."""
    h, store, ctx = lakshmi(S.ESCALATED, Urgency.LOW)
    reply, events = await turn(ctx, "now I have chest pain", ScriptedLLM([]))
    assert reply == NURSE and ctx.journey.urgency is Urgency.HIGH
    (esc,) = store.escalations.values()
    assert esc["target"] == "duty_nurse" and h.pages[-1]["urgency"] == "HIGH"
    assert "escalation.created" in [e.type for e in events]
    # and only once: more symptoms do not open a second case
    reply, _ = await turn(ctx, "the chest pain is worse", ScriptedLLM([]))
    assert reply == lines("waiting_nurse_chat")[0] and len(store.escalations) == 1


async def test_asking_for_a_person_again_does_not_open_a_second_case():
    _, store, ctx = lakshmi(S.ESCALATED, Urgency.LOW)
    reply, _ = await turn(ctx, "I want to talk to a human", ScriptedLLM([]))
    assert reply == lines("waiting_person")[0] and not store.escalations


async def test_keypad_offers_no_slot_after_an_escalation():
    _, store, ctx = lakshmi(S.ESCALATED, Urgency.HIGH, channel=Channel.VOICE)
    ctx.offered = [{"slot_id": "slot_a", "label": "Friday at 11", "doctor": "Dr. Ananya Rao"}]
    first, second = lines("waiting_nurse_voice")
    assert keypad_prompt(ctx) == first and not ctx.keypad_open
    ctx.keypad_open = True  # the prompt was open when the call was escalated
    for digit, line in (("1", second), ("2", first)):
        reply, _ = await turn(ctx, "", ScriptedLLM([]), keypad=digit)
        assert reply == line
    assert not ctx.keypad_open and not store.callbacks


async def test_the_llm_answers_again_after_staff_resolve():
    _, _, ctx = lakshmi(S.ESCALATED, Urgency.HIGH)
    await turn(ctx, "hello", ScriptedLLM([]))
    ctx.journey = replace(ctx.journey, state=S.COLLECT_DETAILS, urgency=Urgency.LOW)
    reply, _ = await turn(ctx, "thank you, can I book now?", ScriptedLLM([say("Of course.")]))
    assert reply == "Of course."


@pytest.mark.parametrize("lang", LANGS)
def test_every_waiting_line_exists_and_passes_the_output_filter(lang):
    for key in WAITING_KEYS:
        text = load_holding_line(key, lang)
        assert text and filter_sentence(text, lang=lang).allowed
        if lang != "en":
            assert text != load_holding_line(key, "en")  # no silent fallback to English
    assert len({load_holding_line(k, lang) for k in WAITING_KEYS}) == len(WAITING_KEYS)


def test_waiting_line_is_recorded_in_the_history():
    _, _, ctx = lakshmi(S.ESCALATED, Urgency.LOW)
    assert next_waiting_line(ctx) == ctx.history[-1].content


@pytest.mark.parametrize("lang", LANGS)
def test_no_waiting_line_gives_an_emergency_number(lang):
    """The team's decision (DECISIONS 45): the nurse decides what to advise, not Anshin."""
    numbers = ("112", "108", "೧೧೨", "११२", "one one two", "ಒಂದು ಒಂದು ಎರಡ", "एक एक दो")
    for key in WAITING_KEYS:
        assert not any(n in load_holding_line(key, lang) for n in numbers), key
