"""From "a person will join" to that person joining, leaving, or never coming (simulated)."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from agent import staff as staff_mod
from agent.lines import LINES
from anshin_core.journey.states import JourneyState, Urgency
from anshin_core.prompts import load_holding_line
from anshin_core.store_http import StoreUnavailable

EMERGENCY = {
    "en": "I have severe chest pain",
    "kn": "ನನಗೆ ಎದೆ ನೋವು ಇದೆ",
    "hi": "मुझे सीने में दर्द है",
}


def set_journey(call, *, active: bool = True, **changes) -> None:
    """What staff do on the dashboard."""
    jid = call.p.ctx_engine.journey.journey_id
    pid, snap, _ = call.store.journeys[jid]
    call.store.journeys[jid] = (pid, replace(snap, version=snap.version + 1, **changes), active)


async def emergency(call, *, known: bool = True, text: str = EMERGENCY["en"]) -> None:
    await call.start(known=known)
    call.says(text)
    await call.until(lambda: call.p.staff.waiting)
    await call.idle()


async def test_known_caller_emergency_reaches_the_queue_with_their_words(call):
    await emergency(call)
    (case,) = call.store.escalations.values()
    assert EMERGENCY["en"] in str(case["summary"])
    assert not call.store.callbacks  # staff have the case: no duplicate ticket yet


@pytest.mark.parametrize("lang", ["en", "kn", "hi"])
async def test_unidentified_emergency_reaches_the_queue_too(call, lang):
    await emergency(call, known=False, text=EMERGENCY[lang])
    (case,) = call.store.escalations.values()
    assert case["journey_id"] is None and EMERGENCY[lang] in str(case["summary"])
    assert not call.store.callbacks  # the ladder opens it if nobody comes (B-07)
    await call.hang_up()
    (ticket,) = call.store.callbacks.values()
    assert ticket["reason"].startswith("URGENT") and EMERGENCY[lang] in ticket["details"]


async def test_no_case_could_be_saved_gives_staff_an_urgent_ticket(call, monkeypatch):
    async def down(*_a, **_k):
        raise StoreUnavailable("api down")

    monkeypatch.setattr(call.store, "create_escalation", down)
    await emergency(call, known=False)
    (ticket,) = call.store.callbacks.values()
    assert ticket["reason"].startswith("URGENT") and EMERGENCY["en"] in ticket["details"]


async def test_store_down_in_an_emergency_never_claims_staff_know(call, monkeypatch):
    async def down(*_a, **_k):
        raise StoreUnavailable("api down")

    for name in ("create_escalation", "create_callback", "open_journey", "save_journey"):
        monkeypatch.setattr(call.store, name, down)
    await emergency(call)
    await call.until(lambda: call.spoken("staff_unreachable") == 1)
    assert not call.spoken("staff_will_call") and not call.spoken("staff_stay_on_line")


async def test_store_down_on_a_bound_journey_is_not_silence(call, monkeypatch):
    """save_journey fails before the engine says anything: the caller still gets an answer."""
    await call.start()
    from anshin_core.orchestrator import bind_journey

    await bind_journey(call.p.ctx_engine, "pat_lakshmi")

    async def down(*_a, **_k):
        raise StoreUnavailable("api down")

    for name in ("create_escalation", "create_callback", "save_journey", "get_journey"):
        monkeypatch.setattr(call.store, name, down)
    call.says(EMERGENCY["en"])
    await call.until(lambda: call.spoken("staff_unreachable") == 1)


@pytest.mark.parametrize(
    ("known", "key"), [(True, "staff_will_call"), (False, "staff_stay_on_line")]
)
async def test_nobody_joins(call, known, key):
    call.p.s.staff_wait_s = 0.15
    await emergency(call, known=known)
    await call.until(lambda: call.spoken(key) == 1)
    assert len(call.store.callbacks) == 1


async def test_nurse_joins_and_anshin_is_silent(call):
    await emergency(call)
    call.room.join("staff-nurse-1")
    before = len(call.tts.lines)
    call.says("hello nurse")
    await call.idle()
    assert not call.p.staff.waiting and len(call.tts.lines) == before
    assert call.stt.texts == ["hello nurse"]  # not even transcribed


async def test_nurse_leaves_open_case_asks_again(call):
    await emergency(call)
    call.room.join("staff-nurse-1")
    call.room.leave("staff-nurse-1")
    await call.until(lambda: call.spoken("staff_left") == 1)
    assert call.p.staff.waiting and not call.p.handed_over
    assert call.p.ctx_engine.journey.state is JourneyState.ESCALATED  # only staff leave it
    assert len(call.store.callbacks) == 1


async def test_nurse_drops_and_reconnects_without_a_word(call):
    await emergency(call)
    call.room.join("staff-nurse-1")
    call.room.leave("staff-nurse-1")
    call.room.join("staff-nurse-2")
    await asyncio.sleep(0.1)
    assert call.p.handed_over and not call.spoken("staff_left")


async def test_second_nurse_joining_during_the_check_is_not_talked_over(call, monkeypatch):
    await emergency(call)
    call.room.join("staff-nurse-1")
    real = call.store.get_journey

    async def slow(jid):
        call.room.join("staff-nurse-2")
        return await real(jid)

    monkeypatch.setattr(call.store, "get_journey", slow)
    call.room.leave("staff-nurse-1")
    await asyncio.sleep(0.1)
    assert call.p.handed_over and not call.spoken("staff_left")


async def test_staff_release_the_case_and_anshin_resumes(call):
    await emergency(call)
    call.room.join("staff-nurse-1")
    set_journey(call, state=JourneyState.OFFER_AND_BOOK, urgency=Urgency.LOW)
    call.room.leave("staff-nurse-1")
    await call.until(lambda: call.spoken("anshin_back") == 1)
    assert call.p.ctx_engine.journey.state is JourneyState.OFFER_AND_BOOK
    assert not call.p.staff.waiting


async def test_staff_close_the_case(call):
    await emergency(call)
    call.room.join("staff-nurse-1")
    set_journey(call, active=False)
    call.room.leave("staff-nurse-1")
    await call.until(lambda: call.spoken("case_closed") == 1)
    assert not call.spoken("anshin_back")


async def test_store_down_when_nurse_leaves_counts_as_open(call, monkeypatch):
    await emergency(call)
    call.room.join("staff-nurse-1")

    async def down(_jid):
        raise StoreUnavailable("api down")

    monkeypatch.setattr(call.store, "get_journey", down)
    call.room.leave("staff-nurse-1")
    await call.until(lambda: call.spoken("staff_left") == 1)


async def test_front_desk_leaves_and_anshin_carries_on(call):
    await call.start()
    call.says("I want to talk to a real person")
    await call.until(lambda: call.p.staff.waiting)
    await call.idle()
    call.room.join("staff-desk-1")
    call.room.leave("staff-desk-1")
    await call.until(lambda: call.spoken("anshin_back") == 1)


async def test_asking_again_while_waiting_makes_no_second_case(call):
    await call.start()
    call.says("I want to talk to a real person")
    await call.until(lambda: call.p.staff.waiting)
    call.says("I want to talk to a real person")
    await call.until(lambda: call.spoken("staff_already_asked") == 1)
    assert len(call.store.escalations) == 1


async def test_emergency_while_waiting_for_the_front_desk_still_reaches_the_nurse(call):
    await call.start()
    call.says("I want to talk to a real person")
    await call.until(lambda: call.p.staff.waiting)
    call.says(EMERGENCY["en"])
    await call.until(lambda: len(call.store.escalations) == 2)
    assert {e["target"] for e in call.store.escalations.values()} == {"front_desk", "duty_nurse"}


def ladder(call, state: str, sender=None) -> None:
    """The api's message about who is being rung."""
    data = json.dumps({"state": state}).encode()
    call.room.fire("data_received", SimpleNamespace(topic="handoff", data=data, participant=sender))


def still_here(call) -> int:
    lines = [load_holding_line(f"waiting_nurse_voice_{n}", "en") for n in (1, 2)]
    return sum(call.heard.count(line) for line in lines)


async def test_a_quiet_caller_is_not_left_in_silence_while_people_are_rung(call, monkeypatch):
    monkeypatch.setattr(staff_mod, "STILL_TRYING_S", 0.1)
    await emergency(call)
    ladder(call, "ringing_nurse")
    await call.until(lambda: still_here(call) >= 2)
    assert load_holding_line("waiting_nurse_voice_2", "en") in call.heard  # they take turns
    call.room.join("staff-nurse-1")
    await call.idle()
    before = still_here(call)
    await asyncio.sleep(0.3)
    assert still_here(call) == before


async def test_only_the_api_can_say_who_is_being_rung(call, monkeypatch):
    monkeypatch.setattr(staff_mod, "STILL_TRYING_S", 0.05)
    await emergency(call)
    ladder(call, "ringing_nurse", sender=SimpleNamespace(identity="caller-1"))
    await asyncio.sleep(0.2)
    assert not call.p.staff.ringing and not still_here(call)


async def test_staff_close_the_case_of_an_unidentified_caller(call):
    await emergency(call, known=False)
    ladder(call, "closed")  # a stray message: the case is still open
    await call.idle()
    assert call.p.staff.waiting
    (case,) = call.store.escalations.values()
    case["status"] = "closed"
    ladder(call, "closed")
    await call.until(lambda: call.spoken("anshin_back") == 1)
    assert not call.p.staff.waiting
    assert call.p.ctx_engine.journey.state is JourneyState.VERIFY_CALLER
    await call.hang_up()
    assert not call.store.callbacks


def test_every_line_exists_in_three_languages():
    for key, texts in LINES.items():
        assert set(texts) == {"en", "kn", "hi"} and all(texts.values()), key
