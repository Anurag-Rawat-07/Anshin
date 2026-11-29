"""A5.1: the journey after the booking (reminder, visit day, follow-up reminders)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from anshin_core.followups import (
    NotNow,
    due_time,
    remind_night_before,
    save_visit_notes,
    send_medicine_reminders,
    start_visit_day,
)
from anshin_core.journey.states import JourneyState as S
from anshin_core.models import Medicine, VisitNotes
from anshin_core.tools.common import IST
from fakes import FakeHospital, demo_store, make_ctx

TODAY = date(2026, 12, 2)
NOTES = VisitNotes(
    doctor="Dr. Ananya Rao",
    medicines=[
        Medicine(
            name="Amlodipine 5 mg", instructions="After breakfast", times=["morning"], days=30
        ),
        Medicine(name="Metformin 500 mg", times=["morning", "night"], days=2),
    ],
)


def lakshmi(state=S.REMIND_RESCHEDULE):
    h, store = FakeHospital(), demo_store()
    snap = store.add_journey("pat_lakshmi", state=state, journey_id="jrn_lakshmi")
    ctx = make_ctx(h, store, journey=snap, journey_persisted=True)
    ctx.patient_id = "pat_lakshmi"
    sid = next(iter(h.slots))
    h.slots[sid]["status"] = "busy"
    h.appointments["appt_1"] = {
        "id": "appt_1",
        "status": "booked",
        "start": h.slots[sid]["start"],
        "slot": sid,
        "patient": "pat_lakshmi",
        "prac": h.slots[sid]["prac"],
        "key": "",
    }
    return ctx, store


def bodies(store):
    return [row.body for _, row in store.outbox.values()]


async def test_night_before_sends_reminder_and_prep_once_in_kannada():
    ctx, store = lakshmi()
    _, msgs = await remind_night_before(ctx, "appt_1")
    assert [m["queued"] for m in msgs] == [True, True]
    reminder, prep = bodies(store)
    assert reminder.startswith("⏰ ನೆನಪು: Lakshmi") and prep.startswith("📋")
    _, again = await remind_night_before(ctx, "appt_1")  # the scheduler runs every minute
    assert [m["queued"] for m in again] == [False, False] and len(store.outbox) == 2


async def test_visit_day_moves_to_queue_and_sends_the_token():
    ctx, store = lakshmi()
    events, msgs = await start_visit_day(ctx, "appt_1")
    assert ctx.journey.state is S.QUEUE_VISIT_DAY
    assert store.journeys["jrn_lakshmi"][1].state is S.QUEUE_VISIT_DAY  # saved
    assert events[0].payload["to"] == "QUEUE_VISIT_DAY"
    assert "ಟೋಕನ್ 14" in msgs[0]["body"]
    _, again = await start_visit_day(ctx, "appt_1")  # same queue position: nothing new
    assert not again[0]["queued"]


async def test_escalated_journey_gets_no_follow_up():
    ctx, store = lakshmi(S.ESCALATED)
    for step in (remind_night_before(ctx, "appt_1"), start_visit_day(ctx, "appt_1")):
        with pytest.raises(NotNow):
            await step
    with pytest.raises(NotNow):
        await save_visit_notes(ctx, NOTES, TODAY)
    assert not store.outbox and ctx.journey.state is S.ESCALATED


async def test_visit_notes_move_to_follow_up_and_summarise_in_kannada():
    ctx, store = lakshmi(S.QUEUE_VISIT_DAY)
    events, msgs = await save_visit_notes(ctx, NOTES, TODAY)
    assert ctx.journey.state is S.FOLLOW_UP
    notes_event = events[-1]
    assert notes_event.type == "visit.notes" and notes_event.payload["start"] == "2026-12-02"
    body = msgs[0]["body"]
    assert "Dr. Ananya Rao ಅವರ ಸೂಚನೆಗಳು" in body
    assert "• Metformin 500 mg: ಬೆಳಿಗ್ಗೆ, ರಾತ್ರಿ, 2 ದಿನ" in body


async def test_medicine_reminders_follow_the_doctors_times_and_days():
    ctx, store = lakshmi(S.QUEUE_VISIT_DAY)
    await save_visit_notes(ctx, NOTES, TODAY)
    notes = NOTES.model_copy(update={"start": TODAY})
    _, morning = await send_medicine_reminders(ctx, notes, TODAY, "morning")
    assert len(morning) == 2 and morning[0]["body"].startswith("💊 Lakshmi, ಬೆಳಿಗ್ಗೆಯ ಔಷಧಿ")
    assert "After breakfast" in morning[0]["body"]
    _, night = await send_medicine_reminders(ctx, notes, TODAY, "night")
    assert [m["body"].split(": ")[1].split(".")[0] for m in night] == ["Metformin 500 mg"]
    _, day3 = await send_medicine_reminders(ctx, notes, TODAY + timedelta(days=2), "morning")
    assert len(day3) == 1  # Metformin was for 2 days only
    _, repeat = await send_medicine_reminders(ctx, notes, TODAY, "morning")
    assert not any(m["queued"] for m in repeat)


def test_due_time():
    at = lambda h: datetime(2026, 12, 2, h, 5, tzinfo=IST)  # noqa: E731
    assert [due_time(at(h)) for h in (7, 8, 12, 13, 19, 21)] == [
        None,
        "morning",
        "morning",
        "afternoon",
        "afternoon",
        "night",
    ]
