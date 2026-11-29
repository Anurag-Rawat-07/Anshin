"""The journey after the booking (A5.1): REMIND_RESCHEDULE -> QUEUE_VISIT_DAY -> FOLLOW_UP.

Code runs these steps (rule 2), never the LLM: the api's scheduler at fixed IST times, or
the /dev "run now" buttons. Each step checks the journey state, moves it only through the
state machine (``journey.machine.transition``) and sends WhatsApp updates only through
the outbox, once per idempotency key, so running a step twice sends nothing new.

* night before (19:00): reminder + preparation instructions from the approved document;
* visit day (08:00): REMIND_RESCHEDULE -> QUEUE_VISIT_DAY and a token update (a new one
  each time the queue moves);
* visit notes (saved by staff): -> FOLLOW_UP and a summary of the doctor's notes;
* medicine reminders (08:00 / 13:00 / 20:00): one per medicine due at that time, for the
  days the doctor wrote. Names and instructions are the doctor's words, copied as typed.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .journey.machine import transition
from .journey.states import Actor, JourneyState
from .models import Event, MedicineTime, VisitNotes
from .orchestrator import save_journey
from .tools.common import ToolError, store_of
from .tools.context import CallContext
from .tools.send_confirmation import queue_message

S = JourneyState
NIGHT_BEFORE_HOUR = 19
VISIT_DAY_HOUR = 8
TIME_HOURS: dict[str, int] = {"morning": 8, "afternoon": 13, "night": 20}
#: "{time} medicine" in each language (kn/hi need the "of" form)
TIME_WORDS: dict[str, dict[str, str]] = {
    "en": {"morning": "Morning", "afternoon": "Afternoon", "night": "Night"},
    "kn": {"morning": "ಬೆಳಿಗ್ಗೆಯ", "afternoon": "ಮಧ್ಯಾಹ್ನದ", "night": "ರಾತ್ರಿಯ"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "night": "रात"},
}
#: the time words in the notes summary list
LIST_WORDS: dict[str, dict[str, str]] = {
    "en": {"morning": "morning", "afternoon": "afternoon", "night": "night"},
    "kn": {"morning": "ಬೆಳಿಗ್ಗೆ", "afternoon": "ಮಧ್ಯಾಹ್ನ", "night": "ರಾತ್ರಿ"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "night": "रात"},
}
DAYS_WORD = {"en": "days", "kn": "ದಿನ", "hi": "दिन"}

Step = tuple[list[Event], list[dict[str, Any]]]  # events to publish, queued messages


class NotNow(Exception):
    """The journey is not in a state where this step applies (the reason says why)."""


def _event(ctx: CallContext, type_: str, payload: dict[str, Any], actor: Actor) -> Event:
    return Event(
        type=type_,
        hospital_id=ctx.hospital_id,
        journey_id=ctx.journey.journey_id,
        channel=ctx.channel,
        actor=actor.value,
        payload=payload,
    )


async def _move(ctx: CallContext, dst: JourneyState, reason: str, actor: Actor) -> Event:
    ctx.journey, changed = transition(ctx.journey, dst, actor=actor, reason=reason)
    await save_journey(ctx)
    return _event(ctx, "journey.state_changed", changed, Actor.SYSTEM)


def _require(ctx: CallContext, *states: JourneyState) -> None:
    if ctx.journey.state not in states:
        names = " or ".join(s.value for s in states)
        raise NotNow(f"journey is {ctx.journey.state.value}, this step needs {names}")


async def remind_night_before(ctx: CallContext, appointment_id: str) -> Step:
    """Reminder + preparation instructions (approved document) for tomorrow's visit."""
    _require(ctx, S.REMIND_RESCHEDULE)
    messages = [await queue_message(ctx, "visit_reminder", appointment_id)]
    try:
        messages.append(await queue_message(ctx, "prep_instructions", appointment_id))
    except ToolError:  # no approved prep document in this language: the reminder alone
        pass
    return [], messages


async def start_visit_day(ctx: CallContext, appointment_id: str) -> Step:
    """Visit day: QUEUE_VISIT_DAY and the current token (sent again when the queue moves)."""
    events = []
    if ctx.journey.state is S.REMIND_RESCHEDULE:
        events.append(await _move(ctx, S.QUEUE_VISIT_DAY, "visit day", Actor.SYSTEM))
    _require(ctx, S.QUEUE_VISIT_DAY)
    return events, [await queue_message(ctx, "token_update", appointment_id)]


async def _first_name(ctx: CallContext) -> str:
    p = await store_of(ctx).patient(ctx.patient_id or "")
    return p.first_name if p else ""


async def save_visit_notes(ctx: CallContext, notes: VisitNotes, today: date) -> Step:
    """The doctor's notes after the visit: FOLLOW_UP, the notes on the journey log, and a
    summary on WhatsApp. Reminders then follow at each time (``send_medicine_reminders``)."""
    events = []
    reason = f"visit notes from {notes.doctor}"
    if ctx.journey.state is S.REMIND_RESCHEDULE:  # the visit day step did not run
        events.append(await _move(ctx, S.QUEUE_VISIT_DAY, "visit day", Actor.STAFF))
    if ctx.journey.state is S.QUEUE_VISIT_DAY:
        events.append(await _move(ctx, S.FOLLOW_UP, reason, Actor.STAFF))
    _require(ctx, S.FOLLOW_UP)
    notes = notes.model_copy(update={"start": notes.start or today})
    events.append(_event(ctx, "visit.notes", notes.model_dump(mode="json"), Actor.STAFF))
    lang = ctx.lang if ctx.lang in LIST_WORDS else "en"
    lines = [
        f"• {m.name}: {', '.join(LIST_WORDS[lang][t] for t in m.times)}, "
        f"{m.days} {DAYS_WORD[lang]}" + (f". {m.instructions}" if m.instructions else "")
        for m in notes.medicines
    ]
    fields = {
        "doctor": notes.doctor,
        "patient": await _first_name(ctx),
        "medicines": "\n".join(lines),
    }
    message = await queue_message(
        ctx, "visit_notes", fields=fields, key_parts={"notes": notes.model_dump(mode="json")}
    )
    return events, [message]


def due_time(now: datetime) -> MedicineTime | None:
    """The latest reminder time that has passed today (IST), if any."""
    due = [t for t, h in TIME_HOURS.items() if now.hour >= h]
    return due[-1] if due else None  # type: ignore[return-value]


async def send_medicine_reminders(
    ctx: CallContext, notes: VisitNotes, day: date, time: MedicineTime
) -> Step:
    """One reminder per medicine taken at ``time`` on ``day``, while its days last."""
    _require(ctx, S.FOLLOW_UP)
    start = notes.start or day
    lang = ctx.lang if ctx.lang in TIME_WORDS else "en"
    patient = await _first_name(ctx)
    messages = []
    for m in notes.medicines:
        if time not in m.times or not start <= day < start + timedelta(days=m.days):
            continue
        fields = {
            "patient": patient,
            "time": TIME_WORDS[lang][time],
            "medicine": m.name,
            "instructions": m.instructions,
            "doctor": notes.doctor,
        }
        parts = {"medicine": m.name, "day": day.isoformat(), "time": time}
        messages.append(
            await queue_message(ctx, "medicine_reminder", fields=fields, key_parts=parts)
        )
    return [], messages
