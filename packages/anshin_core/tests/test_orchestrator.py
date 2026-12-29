"""A1.3: handle_turn with a scripted LLM, the in-memory store and the fake hospital mocks."""

from __future__ import annotations

from datetime import timedelta

import pytest
from anshin_core.config import Settings
from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey.states import Channel, Urgency
from anshin_core.journey.states import JourneyState as S
from anshin_core.llm import LLMError
from anshin_core.models import ToolProposal, Turn
from anshin_core.orchestrator import handle_turn, split_sentences
from anshin_core.prompts import load_holding_line
from anshin_core.prompts.builder import build_system_prompt
from anshin_core.session import ConversationState, InMemorySessionStore, trim_history
from anshin_core.tools.common import now_ist
from anshin_core.tools.registry import run_tool
from fakes import (
    RAVI_PHONE,
    FakeHospital,
    ScriptedLLM,
    call,
    classifier,
    demo_store,
    last_tool_result,
    make_ctx,
    say,
)

TOMORROW = (now_ist().date() + timedelta(days=1)).isoformat()


async def turn(ctx, text, llm, **kw):
    outs = [
        o
        async for o in handle_turn(
            ctx, Turn(journey_id="x", channel=ctx.channel, index=0, text=text), llm=llm, **kw
        )
    ]
    reply = "".join(o.text for o in outs if o.kind == "sentence")
    events = [o.event for o in outs if o.kind == "event"]
    return reply, events, outs


async def ravi_session(h, store, sessions, key="wa:ravi"):
    """What the WhatsApp endpoint does per message: restore the session or start one."""
    ctx = make_ctx(h, store)
    state = await sessions.get(key)
    if state:
        state.apply(ctx)
    else:
        apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
    return ctx


def pick_1030(messages):
    opts = last_tool_result(messages, "check_slots")["options"]
    slot = next(o for o in opts if "10:30" in o["label"])["slot_id"]
    return [call("book_slot", patient_id="pat_lakshmi", slot_id=slot)]


def confirm(messages):
    aid = last_tool_result(messages, "book_slot")["appointment_id"]
    return [call("send_confirmation", template="booking_confirmed", appointment_id=aid)]


async def test_scripted_kannada_conversation_books_a_slot():
    """The son books Amma's BP check-up over three WhatsApp messages."""
    h, store, sessions = FakeHospital(), demo_store(), InMemorySessionStore()
    llm = ScriptedLLM(
        [
            say("ನಮಸ್ಕಾರ. ಅಮ್ಮನವರ ಜನ್ಮ ದಿನಾಂಕ ಹೇಳ್ತೀರಾ?"),
            [call("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")],
            [
                call(
                    "check_slots",
                    department="General Medicine",
                    date_from=TOMORROW,
                    part_of_day="morning",
                )
            ],
            say("ನಾಳೆ ಬೆಳಿಗ್ಗೆ Dr. Rao ಅವರ ಹತ್ತಿರ 10:30 ಮತ್ತು 11 ಗಂಟೆಗೆ ಸಮಯ ಇದೆ. ಯಾವುದು ಆಗುತ್ತೆ?"),
            pick_1030,
            confirm,
            say("ಆಯ್ತು, 10:30ಕ್ಕೆ ಬುಕ್ ಮಾಡಿದ್ದೀನಿ. ವಿವರ WhatsApp ನಲ್ಲಿ ಕಳಿಸ್ತೀನಿ."),
        ]
    )
    all_events = []
    for text in (
        "ಅಮ್ಮನಿಗೆ BP check-up ಬೇಕು",
        "14 March 1962, ನಾಳೆ morning ಆದರೆ ಒಳ್ಳೆಯದು",
        "10:30 ok",
    ):
        ctx = await ravi_session(h, store, sessions)
        reply, events, _ = await turn(ctx, text, llm)
        all_events += events
        await sessions.put("wa:ravi", ConversationState.from_ctx(ctx))

    assert "ಬುಕ್ ಮಾಡಿದ್ದೀನಿ" in reply
    (appt,) = h.appointments.values()
    assert appt["patient"] == "pat_lakshmi" and appt["start"].strftime("%H:%M") == "10:30"
    # the journey was created for Lakshmi when Ravi was verified, then advanced and saved
    ((pid, snap, _),) = store.journeys.values()
    assert pid == "pat_lakshmi" and snap.state is S.REMIND_RESCHEDULE and snap.version == 5
    moves = [
        (e.payload["from"], e.payload["to"])
        for e in all_events
        if e.type == "journey.state_changed"
    ]
    assert moves == [
        ("VERIFY_CALLER", "COLLECT_DETAILS"),
        ("COLLECT_DETAILS", "OFFER_AND_BOOK"),
        ("OFFER_AND_BOOK", "CONFIRM_WHATSAPP"),
        ("CONFIRM_WHATSAPP", "REMIND_RESCHEDULE"),
    ]
    tools = [(e.payload["tool"], e.payload["ok"]) for e in all_events if e.type == "tool.result"]
    assert tools == [
        ("verify_caller", True),
        ("check_slots", True),
        ("book_slot", True),
        ("send_confirmation", True),
    ]
    # events before verification are not tied to a journey; after, they are
    first_tool = next(e for e in all_events if e.type == "tool.proposed")
    assert first_tool.journey_id is None
    assert all_events[-1].journey_id == snap.journey_id
    ((_, row),) = store.outbox.values()
    assert row.template == "booking_confirmed" and row.patient_id == "pat_ravi"
    # the model saw only allowed tools, and the caller's name only after verification
    first_prompt = llm.calls[0]["messages"][0].content
    assert "the caller is their son" in first_prompt
    assert "Lakshmi" not in first_prompt and "pat_lakshmi" not in first_prompt  # no ids either
    assert "## Language: Kannada" in first_prompt and "book_slot" not in llm.calls[0]["tools"]
    later_prompt = llm.calls[2]["messages"][0].content
    assert "Verified in this call" in later_prompt and "Lakshmi" in later_prompt
    assert "book_slot" in llm.calls[4]["tools"]
    assert not llm.rounds


async def test_escalated_journey_pauses_booking():
    h, store = FakeHospital(), demo_store()
    store.add_journey("pat_lakshmi", state=S.ESCALATED, journey_id="jrn_lakshmi")
    ctx = make_ctx(h, store)
    apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
    slot = h.slot_id("prac_rao", now_ist().date() + timedelta(days=1), 9, 0)
    llm = ScriptedLLM(
        [[call("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")]]
    )
    reply, _, _ = await turn(ctx, "book 9 am for amma, dob 14-3-1962", llm)
    assert ctx.journey.journey_id == "jrn_lakshmi" and ctx.journey.state is S.ESCALATED
    # the open case is found, and from there the LLM is silent (C-04)
    assert reply == load_holding_line("waiting_person_1", "kn") and len(llm.calls) == 1
    # the guard refuses a booking too, whoever proposes it
    book = ToolProposal(
        tool_call_id="b", tool="book_slot", args={"patient_id": "pat_lakshmi", "slot_id": slot}
    )
    refused = await run_tool(book, ctx)
    assert not refused.ok and "paused" in refused.reason and not h.appointments


async def test_chest_pain_escalates_without_asking_the_llm():
    h, store = FakeHospital(), demo_store()
    store.add_journey("pat_lakshmi", journey_id="jrn_lakshmi")
    ctx = make_ctx(h, store, journey=store.journeys["jrn_lakshmi"][1], journey_persisted=True)
    ctx.patient_id = "pat_lakshmi"
    llm = ScriptedLLM([])  # must not be called
    reply, events, outs = await turn(ctx, "ಅಮ್ಮನಿಗೆ ಬೆಳಿಗ್ಗೆಯಿಂದ ಎದೆ ನೋವು", llm)
    assert outs[0].kind == "event" and any(o.kind == "stop_speaking" for o in outs)
    assert "ಡ್ಯೂಟಿ ನರ್ಸ್" in reply
    types = [e.type for e in events]
    assert types == ["urgency.changed", "journey.state_changed", "escalation.created"]
    assert store.journeys["jrn_lakshmi"][1].state is S.ESCALATED  # saved
    (esc,) = store.escalations.values()
    assert esc["target"] == "duty_nurse" and "ಎದೆ ನೋವು" in esc["summary"]["last_utterances"][-1]
    assert h.pages and not llm.calls


async def test_voice_llm_fails_twice_holding_line_then_callback():
    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store, channel=Channel.VOICE, lang="en")
    llm = ScriptedLLM([[LLMError("boom")], [LLMError("boom again")]])
    reply, _, outs = await turn(ctx, "hello", llm)
    holding = [o.text for o in outs if o.kind == "holding_line"]
    assert holding == ["One moment please."]
    assert reply == "The front desk will call you back within the hour."  # also on WhatsApp
    (ticket,) = store.callbacks.values()
    assert ticket["reason"] == "LLM unavailable"


async def test_output_filter_blocks_doses_and_opens_ticket():
    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store, lang="en")
    llm = ScriptedLLM([say("Sure. Take 500 mg paracetamol twice a day. Anything else?")])
    reply, _, _ = await turn(ctx, "what should amma take for fever", llm)
    assert "Sure." in reply and "500 mg" not in reply and "A person from the hospital" in reply
    assert "Anything else" not in reply
    assert any("output filter" in t["reason"] for t in store.callbacks.values())


async def test_no_llm_key_says_so_and_does_not_crash():
    """DEMO_SCRIPT off: no stand-in, one clear sentence (the demo script is tested in
    test_demo_script.py)."""
    ctx = make_ctx(FakeHospital())
    outs = [
        o
        async for o in handle_turn(
            ctx,
            Turn(journey_id="x", channel=Channel.WHATSAPP, index=0, text="hi"),
            settings=Settings(_env_file=None, gemini_api_key="", demo_script=False),
        )
    ]
    assert [o.text for o in outs] == ["Key not set: GEMINI_API_KEY. Anshin can't reply yet."]


def test_split_sentences_keeps_titles_times_and_danda():
    done, rest = split_sentences("Dr. Rao has 10.30 free. ಸರಿ. कल आइए। Then")
    assert done == ["Dr. Rao has 10.30 free. ", "ಸರಿ. ", "कल आइए। "] and rest == "Then"
    done, rest = split_sentences("देख रही हूँ।पहले तारीख बताइए। ")
    assert done == ["देख रही हूँ। ", "पहले तारीख बताइए। "] and rest == ""
    done, rest = split_sentences("Options:\n9:00\n10:30")
    assert done == ["Options:\n", "9:00\n"] and rest == "10:30"


async def test_session_round_trip_and_history_trim():
    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store)
    apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
    await turn(ctx, "hi", ScriptedLLM([say("ನಮಸ್ಕಾರ.")]))
    state = ConversationState.from_ctx(ctx)
    fresh = make_ctx(h, store)
    ConversationState.model_validate_json(state.model_dump_json()).apply(fresh)
    assert fresh.can_book_for == ctx.can_book_for and fresh.relations == ctx.relations
    assert [m.content for m in fresh.history] == ["hi", "ನಮಸ್ಕಾರ."]
    from anshin_core.llm import LLMMessage

    msgs = [LLMMessage(role="user", content="u")] + [
        LLMMessage(role="tool", content="t", tool_call_id="x") for _ in range(40)
    ]
    assert trim_history(msgs) == []  # never starts with an orphan tool result


@pytest.mark.parametrize("visit", ["cancelled", "over", "booked"])
async def test_a_patient_without_a_booked_visit_can_book_again(visit):
    """Found in the first real WhatsApp call: after a cancelled visit the journey stayed at
    REMIND_RESCHEDULE, where book_slot is refused and there is nothing to reschedule."""
    h, store = FakeHospital(), demo_store()
    old = store.add_journey("pat_lakshmi", state=S.REMIND_RESCHEDULE)
    slot = next(iter(h.slots.values()))
    h.appointments["appt_1"] = {
        "id": "appt_1",
        "status": "cancelled" if visit == "cancelled" else "booked",
        "start": slot["start"] - timedelta(days=30 if visit == "over" else 0),
        "slot": slot["id"],
        "patient": "pat_lakshmi",
        "prac": slot["prac"],
        "key": "",
    }
    verify = call("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")
    ctx = await ravi_session(h, store, InMemorySessionStore())
    llm = ScriptedLLM([[verify], say("Which day suits you?")])
    _, events, _ = await turn(ctx, "I want an appointment for my mother, 14 March 1962", llm)
    assert ctx.journey.journey_id == old.journey_id
    moves = [e.payload["to"] for e in events if e.type == "journey.state_changed"]
    if visit == "booked":
        assert ctx.journey.state is S.REMIND_RESCHEDULE and moves == []
        assert "reschedule" in llm.calls[1]["tools"] and "book_slot" not in llm.calls[1]["tools"]
    else:
        assert ctx.journey.state is S.OFFER_AND_BOOK and moves == ["OFFER_AND_BOOK"]
        assert "book_slot" in llm.calls[1]["tools"]
        assert (await store.get_journey(old.journey_id)).state is S.OFFER_AND_BOOK  # saved


async def test_prompt_languages_and_unknown_caller():
    ctx = make_ctx(FakeHospital(), lang="hi")
    prompt = await build_system_prompt(ctx)
    assert "## Language: Hindi" in prompt and "not on record" in prompt
    assert "Anshin Demo Hospital" in prompt and "{hospital_name}" not in prompt
    assert "Journey state: VERIFY_CALLER" in prompt and "verify_caller" in prompt


async def test_verified_prompt_lists_upcoming_appointments():
    """A new session can reschedule without guessing an appointment id."""
    h = FakeHospital()
    slot = next(iter(h.slots.values()))
    h.appointments["appt_1"] = {
        "id": "appt_1",
        "status": "booked",
        "start": slot["start"],
        "slot": slot["id"],
        "patient": "pat_lakshmi",
        "prac": slot["prac"],
        "key": "",
    }
    ctx = make_ctx(h, caller_verified=True, patient_id="pat_lakshmi", caller_known=True)
    prompt = await build_system_prompt(ctx)
    assert "Upcoming appointments (appointment_id for tools only): `appt_1`" in prompt
    ctx.patient_id = "pat_ravi"
    assert "Upcoming appointments: none booked." in await build_system_prompt(ctx)


async def test_prompt_carries_other_channel_history_and_doctors():
    """A2.2: WhatsApp continues what the call started; doctors map to departments."""
    from datetime import UTC, datetime

    from anshin_core.llm import LLMMessage
    from anshin_core.store import HistoryLine

    store = demo_store()
    snap = store.add_journey("pat_lakshmi")
    now = datetime.now(UTC)
    store.history[snap.journey_id] = [
        HistoryLine(now, "voice", "caller", "Amma needs the heart doctor", "call_1"),
        HistoryLine(now, "voice", "agent", "Tomorrow 10:30 or 11 with Dr. Patil?", "call_1"),
        HistoryLine(now, "whatsapp", "caller", "already in this chat", None),
    ]
    ctx = make_ctx(FakeHospital(), store, caller_verified=True, patient_id="pat_lakshmi")
    ctx.journey, ctx.journey_persisted = snap, True
    ctx.history.append(LLMMessage(role="user", content="already in this chat"))
    prompt = await build_system_prompt(ctx)
    assert "[voice," in prompt and "caller: Amma needs the heart doctor" in prompt
    assert "already in this chat" not in prompt.split("Earlier on this journey")[1]
    assert "Doctors (practitioner_id for tools):" in prompt

    ctx.call_id = "call_1"  # the same call: its own lines are already in the history
    assert "Amma needs the heart doctor" not in await build_system_prompt(ctx)


async def test_slow_tool_plays_holding_line_on_voice():
    """A2.3: a tool slower than SLOW_TOOL_HOLDING_LINE_MS -> holding line, recorded."""
    import asyncio

    import httpx

    h = FakeHospital()

    async def slow(req: httpx.Request) -> httpx.Response:
        if "/Slot" in req.url.path:
            await asyncio.sleep(0.2)
        return h.handler(req)

    ctx = make_ctx(h, http=httpx.AsyncClient(transport=httpx.MockTransport(slow)))
    ctx.channel = Channel.VOICE
    ctx.lang = "en"
    s = Settings(slow_tool_holding_line_ms=50, llm_first_token_timeout_ms=3000)
    llm = ScriptedLLM(
        [
            [call("check_slots", department="General Medicine", date_from=TOMORROW)],
            say("Tomorrow at 10:30 or 11."),
        ]
    )
    # check_slots is allowed only after verification: put the journey in that state
    from dataclasses import replace

    ctx.journey = replace(ctx.journey, state=S.COLLECT_DETAILS)
    ctx.caller_verified, ctx.patient_id = True, "pat_lakshmi"
    _, events, outs = await turn(ctx, "tomorrow please", llm, settings=s)
    held = [o.text for o in outs if o.kind == "holding_line"]
    assert held and "timings" in held[0].lower()
    result = next(e for e in events if e.type == "tool.result")
    assert result.payload["ok"] and result.payload["holding_line_played"] is True


def _persisted_lakshmi(h, store, **kw):
    snap = store.add_journey("pat_lakshmi", journey_id="jrn_lakshmi")
    ctx = make_ctx(h, store, journey=snap, journey_persisted=True, **kw)
    ctx.patient_id = "pat_lakshmi"
    return ctx


async def test_medium_keyword_stays_with_anshin_and_never_goes_down():
    """A3.3: MEDIUM -> calmer prompt + offer of a person, no handoff; urgency only rises."""
    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en")
    llm = ScriptedLLM([say("I'm sorry you feel dizzy. Would you like to speak to a person?")])
    reply, events, _ = await turn(ctx, "I feel dizzy since morning", llm)
    assert [e.type for e in events] == ["urgency.changed"]
    assert ctx.journey.urgency is Urgency.MEDIUM and ctx.journey.state is S.VERIFY_CALLER
    assert "speak slowly and calmly, offer a person" in llm.calls[0]["messages"][0].content
    llm2 = ScriptedLLM([say("Sure.")])
    await turn(ctx, "ok thanks", llm2)
    assert ctx.journey.urgency is Urgency.MEDIUM  # never goes down
    assert not store.escalations


async def test_classifier_down_lowers_the_bar():
    """A3.3/A4.4 rule: classifier unavailable -> a MEDIUM keyword counts as HIGH."""
    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en", classify=classifier("unavailable", None))
    reply, events, outs = await turn(ctx, "I feel dizzy since morning", ScriptedLLM([]))
    assert ctx.journey.state is S.ESCALATED and any(o.kind == "stop_speaking" for o in outs)
    changed = next(e for e in events if e.type == "urgency.changed")
    assert changed.payload["rules_only"] is True and changed.payload["to"] == "HIGH"


async def test_classifier_high_without_keyword_escalates():
    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en", classify=classifier("ok", "HIGH"))
    _, events, _ = await turn(ctx, "she is not answering me properly", ScriptedLLM([]))
    sig = next(e for e in events if e.type == "urgency.changed").payload["signals"]
    assert sig[0]["source"] == "classifier" and ctx.journey.state is S.ESCALATED
    (esc,) = store.escalations.values()
    assert esc["target"] == "duty_nurse"


async def test_asking_for_a_person_hands_to_front_desk():
    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en")
    llm = ScriptedLLM([])  # code decides, not the LLM
    reply, events, _ = await turn(ctx, "I want to talk to a human", llm)
    assert "front desk" in reply and not llm.calls
    (esc,) = store.escalations.values()
    assert esc["target"] == "front_desk"
    assert ctx.journey.state is not S.ESCALATED  # bookings not paused for this


async def test_escalated_booking_reason_says_paused():
    from anshin_core.journey.machine import tool_denial_reason

    assert tool_denial_reason(S.ESCALATED, "book_slot").startswith("paused: escalated")


async def test_unverified_known_caller_high_still_reaches_the_nurse_queue():
    from anshin_core.identity.resolver import apply_caller, resolve_caller

    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store)  # provisional journey, not verified
    apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
    await turn(ctx, "ಎದೆ ನೋವು ಇದೆ", ScriptedLLM([]))
    assert ctx.journey_persisted and not ctx.caller_verified
    (esc,) = store.escalations.values()
    assert "not verified" in esc["summary"]["reason"]
    assert store.journeys[ctx.journey.journey_id][1].state is S.ESCALATED


async def test_voice_slow_llm_says_one_moment_then_answers():
    """DECISIONS #27: a slow first token is not a failure on voice."""
    import asyncio

    from anshin_core.llm.base import LLMChunk

    class SlowLLM(ScriptedLLM):
        async def stream(self, messages, tools=(), **kw):
            await asyncio.sleep(0.08)
            async for c in super().stream(messages, tools, **kw):
                yield c

    h, store = FakeHospital(), demo_store()
    ctx = make_ctx(h, store, channel=Channel.VOICE, lang="en")
    s = Settings(llm_first_token_timeout_ms=20, llm_hard_timeout_ms=2000)
    llm = SlowLLM([[LLMChunk(kind="text", text="Hello, how can I help?")]])
    reply, _, outs = await turn(ctx, "hello", llm, settings=s)
    assert [o.text for o in outs if o.kind == "holding_line"] == ["One moment please."]
    assert reply.strip() == "Hello, how can I help?" and not store.callbacks


async def test_nurse_summary_says_what_anshin_was_doing_before_escalation():
    h, store = FakeHospital(), demo_store()
    snap = store.add_journey("pat_lakshmi", state=S.OFFER_AND_BOOK, journey_id="jrn_x")
    ctx = make_ctx(h, store, journey=snap, journey_persisted=True)
    ctx.patient_id = "pat_lakshmi"
    await turn(ctx, "ಅಮ್ಮನಿಗೆ ಎದೆ ನೋವು", ScriptedLLM([]))
    (esc,) = store.escalations.values()
    assert esc["summary"]["what_was_happening"] == "offering and booking a slot"


async def test_unsure_classifier_high_is_medium_not_a_handoff():
    """Garbled speech can score P(HIGH)=0.21: calm voice + offer a person, no nurse."""
    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="kn", classify=classifier("ok", "HIGH", 0.21))
    llm = ScriptedLLM([say("ಸರಿ.")])
    _, events, outs = await turn(ctx, "ನಾಯೇ ಮಾನಿನ್ ಆದರೆ ಕೊಳ್ಳೆಯದು", llm)
    assert ctx.journey.urgency is Urgency.MEDIUM and ctx.journey.state is not S.ESCALATED
    assert not store.escalations and not any(o.kind == "stop_speaking" for o in outs)
    sig = next(e for e in events if e.type == "urgency.changed").payload["signals"][0]
    assert sig["detail"] == "classifier unsure, HIGH 0.21"


async def test_one_moment_is_said_once_per_turn_across_tool_rounds():
    import asyncio

    class SlowLLM(ScriptedLLM):
        async def stream(self, messages, tools=(), **kw):
            await asyncio.sleep(0.05)
            async for c in super().stream(messages, tools, **kw):
                yield c

    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en", channel=Channel.VOICE)
    s = Settings(llm_first_token_timeout_ms=10, llm_hard_timeout_ms=2000)
    llm = SlowLLM([[call("hospital_info", question="Sunday?")], say("Sorry, I don't know that.")])
    _, _, outs = await turn(ctx, "Are you open on Sunday?", llm, settings=s)
    assert [o.text for o in outs if o.kind == "holding_line"] == ["One moment please."]


async def test_model_saying_one_moment_is_not_repeated():
    import asyncio

    class SlowLLM(ScriptedLLM):
        async def stream(self, messages, tools=(), **kw):
            await asyncio.sleep(0.05)
            async for c in super().stream(messages, tools, **kw):
                yield c

    h, store = FakeHospital(), demo_store()
    ctx = _persisted_lakshmi(h, store, lang="en", channel=Channel.VOICE)
    s = Settings(llm_first_token_timeout_ms=10, llm_hard_timeout_ms=2000)
    llm = SlowLLM(
        [
            say("One moment please. ") + [call("hospital_info", question="open?")],
            say("We are open Monday to Saturday."),
        ]
    )
    reply, _, outs = await turn(ctx, "When are you open?", llm, settings=s)
    spoken = [o.text.strip() for o in outs if o.kind in ("holding_line", "sentence")]
    assert spoken.count("One moment please.") == 1
