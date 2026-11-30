"""The demo script (llm/scripted.py): with no LLM key, replies still come and every
proposal still goes through the guards, so a scripted booking is a real booking."""

from __future__ import annotations

from datetime import date, timedelta

from anshin_core.config import Settings
from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey.states import Channel
from anshin_core.journey.states import JourneyState as S
from anshin_core.llm.scripted import choose, find_dob, intent_of, line
from anshin_core.models import Turn
from anshin_core.orchestrator import handle_turn
from anshin_core.session import ConversationState, InMemorySessionStore
from anshin_core.tools.common import IST, now_ist
from fakes import RAVI_PHONE, FakeHospital, demo_store, make_ctx

NO_KEY = Settings(_env_file=None, gemini_api_key="", demo_script=True)
TOMORROW = now_ist().date() + timedelta(days=1)


def test_finds_a_date_of_birth_in_every_language():
    want = date(1962, 3, 14)
    for said in (
        "14 March 1962",
        "her date of birth is 14th of March, 1962",
        "fourteenth of march nineteen sixty two",
        "14/03/1962",
        "1962-03-14",
        "೧೪ ಮಾರ್ಚ್ ೧೯೬೨",
        "14 ಮಾರ್ಚ್ 1962, ನಾಳೆ morning ಆದರೆ ಒಳ್ಳೆಯದು",
        "१४ मार्च १९६२",
    ):
        assert find_dob(said, date(2026, 11, 30)) == want, said
    assert find_dob("two seven nineteen eighty eight", date(2026, 11, 30)) == date(1988, 7, 2)
    assert find_dob("tomorrow at 10:30", date(2026, 11, 30)) is None
    assert find_dob("2 December 2026", date(2026, 11, 30)) is None  # not in the past


def test_reads_the_request_in_every_language():
    assert intent_of("I want to book a BP check-up for my mother") == "book"
    assert intent_of("ಅಮ್ಮನಿಗೆ BP check-up ಬೇಕು") == "book"
    assert intent_of("मुझे अपना अपॉइंटमेंट बदलना है") == "reschedule"
    assert intent_of("ನನ್ನ ಟೋಕನ್ ಯಾವಾಗ ಬರುತ್ತೆ?") == "token"
    assert intent_of("Is the OPD open on Sunday?") == "info"
    assert intent_of("hmm") is None


def test_picks_the_offered_slot():
    def opt(hh: int, mm: int) -> dict:
        start = now_ist().replace(hour=hh, minute=mm) + timedelta(days=1)
        return {"slot_id": f"s{hh}{mm}", "start": start.astimezone(IST).isoformat()}

    opts = [opt(9, 0), opt(10, 30), opt(11, 0)]
    assert choose("10:30 ok", opts)["slot_id"] == "s1030"
    assert choose("2", opts)["slot_id"] == "s1030"
    assert choose("the second one", opts)["slot_id"] == "s1030"
    assert choose("ಎರಡನೇದು", opts)["slot_id"] == "s1030"
    assert choose("11 baje", opts)["slot_id"] == "s110"
    assert choose("yes please", opts)["slot_id"] == "s90"
    assert choose("something else", opts) is None


async def _chat(texts: list[str], lang: str, channel: Channel = Channel.WHATSAPP):
    """What the WhatsApp endpoint does per message, with no LLM key."""
    h, store, sessions = FakeHospital(), demo_store(), InMemorySessionStore()
    replies, events = [], []
    for text in texts:
        ctx = make_ctx(h, store, lang=lang, channel=channel)
        if state := await sessions.get("wa:ravi"):
            state.apply(ctx)
        else:
            caller = await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE)
            apply_caller(ctx, caller)
        outs = [
            o
            async for o in handle_turn(
                ctx, Turn(journey_id="x", channel=channel, index=0, text=text), settings=NO_KEY
            )
        ]
        replies.append("".join(o.text for o in outs if o.kind == "sentence").strip())
        events += [o.event for o in outs if o.kind == "event"]
        await sessions.put("wa:ravi", ConversationState.from_ctx(ctx))
    return h, store, replies, events


async def test_son_books_his_mother_in_kannada_with_no_key():
    h, store, replies, events = await _chat(
        ["ಅಮ್ಮನಿಗೆ BP check-up ಬೇಕು, ನಾಳೆ ಬೆಳಿಗ್ಗೆ", "14 ಮಾರ್ಚ್ 1962", "2"], "kn"
    )
    assert replies[0] == line("ask_dob_book", "kn")
    assert "Lakshmi" in replies[1] and "1." in replies[1] and "Dr. Ananya Rao" in replies[1]
    assert "ಬುಕ್ ಆಗಿದೆ" in replies[2]
    (appt,) = h.appointments.values()
    assert appt["patient"] == "pat_lakshmi"
    assert appt["start"].date() == TOMORROW and appt["start"].strftime("%H:%M") == "10:30"
    tools = [(e.payload["tool"], e.payload["ok"]) for e in events if e.type == "tool.result"]
    assert tools == [
        ("verify_caller", True),
        ("check_slots", True),
        ("book_slot", True),
        ("send_confirmation", True),
    ]
    ((_, snap, _),) = store.journeys.values()
    assert snap.state is S.REMIND_RESCHEDULE
    ((_, row),) = store.outbox.values()
    assert row.template == "booking_confirmed"


async def test_wrong_date_of_birth_is_refused_by_the_guard():
    h, _, replies, events = await _chat(["I need an appointment", "1 January 1970"], "en")
    assert replies[1] == line("dob_mismatch", "en")
    assert [e.payload["ok"] for e in events if e.type == "tool.result"] == [False]
    assert not h.appointments


async def test_voice_offers_two_times_in_one_sentence():
    _, _, replies, _ = await _chat(
        ["Book General Medicine tomorrow morning", "2 July 1988"], "en", Channel.VOICE
    )
    assert "Thank you, I have Ravi's record." in replies[1]
    assert "Dr. Ananya Rao is free tomorrow" in replies[1] and "\n" not in replies[1]


async def test_booking_system_down_never_confirms():
    h = FakeHospital()
    h.booking_down = True
    store, sessions = demo_store(), InMemorySessionStore()
    replies = []
    for text in ("Book a check-up tomorrow morning", "2 July 1988", "1"):
        ctx = make_ctx(h, store, lang="en")
        if state := await sessions.get("wa:ravi"):
            state.apply(ctx)
        else:
            apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
        outs = [
            o
            async for o in handle_turn(
                ctx, Turn(journey_id="x", channel=ctx.channel, index=0, text=text), settings=NO_KEY
            )
        ]
        replies.append("".join(o.text for o in outs if o.kind == "sentence").strip())
        await sessions.put("wa:ravi", ConversationState.from_ctx(ctx))
    assert line("booking_failed_callback", "en") in replies[2]
    assert not replies[2].startswith("Done") and not h.appointments
    assert any("failed twice" in t["reason"] for t in store.callbacks.values())


async def test_chest_pain_goes_to_the_nurse_before_the_script():
    _, _, replies, events = await _chat(["I have chest pain since morning"], "en")
    assert any(e.type == "escalation.created" for e in events)
    assert "nurse" in replies[0]
