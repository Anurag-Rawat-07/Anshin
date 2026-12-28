"""From "a person will join" to that person joining, leaving, or never coming (simulated)."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from agent.lines import LINES
from anshin_core.journey.states import JourneyState, Urgency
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
async def test_unidentified_emergency_gives_staff_an_urgent_ticket(call, lang):
    await emergency(call, known=False, text=EMERGENCY[lang])
    (ticket,) = call.store.callbacks.values()
    assert ticket["reason"].startswith("URGENT") and EMERGENCY[lang] in ticket["details"]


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


def test_every_line_exists_in_three_languages():
    for key, texts in LINES.items():
        assert set(texts) == {"en", "kn", "hi"} and all(texts.values()), key
