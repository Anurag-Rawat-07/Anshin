"""Runs the journey's later steps (A5.1) from the clock, from /dev, and from visit notes.

The rules live in ``anshin_core.followups`` (state checks, transitions, outbox messages).
This module finds which journeys are due and builds their engine context:

* every ``JOURNEY_SCHEDULER_INTERVAL_S`` (60 s), in IST:
  - from 19:00: tomorrow's visits get the reminder + preparation instructions;
  - from 08:00: today's visits move to QUEUE_VISIT_DAY and get the token (again whenever
    the queue has moved);
  - at 08:00 / 13:00 / 20:00: FOLLOW_UP journeys get their medicine reminders.
  Each message is queued once per idempotency key, so a step that runs every minute
  sends nothing twice; the outbox dispatcher delivers (SMS if WhatsApp fails).
* ``/api/dev/journey-step``: the same steps for one patient now, whatever the time.
* ``/api/dashboard/journeys/{id}/visit-notes``: the doctor's notes -> FOLLOW_UP.

``JOURNEY_SCHEDULER_ENABLED=false`` turns the clock off (the buttons still work).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Any, Literal

from anshin_core.followups import (
    NIGHT_BEFORE_HOUR,
    VISIT_DAY_HOUR,
    NotNow,
    due_time,
    remind_night_before,
    save_visit_notes,
    send_medicine_reminders,
    start_visit_day,
)
from anshin_core.journey.states import Channel, JourneyState
from anshin_core.models import Event, MedicineTime, VisitNotes
from anshin_core.tools.common import ToolError
from anshin_core.tools.context import CallContext
from anshin_core.tools.idempotency import RedisIdempotencyStore
from sqlalchemy import select

from .db.models import Journey, JourneyEvent, MockAppointment, Patient
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, IST, get_redis, settings
from .engine_store import SqlEngineStore
from .ws.hub import hub

log = logging.getLogger("anshin.journey_jobs")

Step = Literal["night_before", "visit_day", "medicine_reminders"]
S = JourneyState


async def _context(journey: Journey, patient: Patient, channel: Channel) -> CallContext:
    """The journey's own context: the patient is the recipient, in their language."""
    store = SqlEngineStore()
    snap = await store.get_journey(journey.id)
    if snap is None:
        raise NotNow("journey not found")
    redis = get_redis()
    ctx = CallContext(
        hospital_id=HOSPITAL_ID,
        journey=snap,
        channel=channel,
        lang=patient.preferred_lang or "kn",
        store=store,
        redis=redis,
        idempotency=RedisIdempotencyStore(redis),
    )
    ctx.patient_id = patient.id
    ctx.journey_persisted, ctx.journey_db_version = True, snap.version
    return ctx


async def _publish(events: list[Event]) -> None:
    for e in events:
        await hub.publish(e)


async def _next_appointment(db, patient_id: str, now: datetime) -> MockAppointment | None:
    today = now.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    return await db.scalar(
        select(MockAppointment)
        .where(
            MockAppointment.patient_id == patient_id,
            MockAppointment.status == "booked",
            MockAppointment.start >= today,
        )
        .order_by(MockAppointment.start)
        .limit(1)
    )


async def latest_notes(db, journey_id: str) -> VisitNotes | None:
    row = await db.scalar(
        select(JourneyEvent)
        .where(JourneyEvent.journey_id == journey_id, JourneyEvent.type == "visit.notes")
        .order_by(JourneyEvent.seq.desc())
        .limit(1)
    )
    return VisitNotes.model_validate(row.payload) if row else None


async def _active(db, states: tuple[JourneyState, ...], patient_id: str | None = None):
    q = (
        select(Journey, Patient)
        .join(Patient, Patient.id == Journey.patient_id)
        .where(
            Journey.hospital_id == HOSPITAL_ID,
            Journey.is_active,
            Journey.state.in_([s.value for s in states]),
        )
    )
    if patient_id:
        q = q.where(Journey.patient_id == patient_id)
    return (await db.execute(q)).all()


async def run_step(
    step: Step,
    now: datetime,
    *,
    patient_id: str | None = None,
    force: bool = False,
    time: MedicineTime | None = None,
) -> list[dict[str, Any]]:
    """Run one step for every due journey (or one patient's). ``force`` (dev buttons)
    skips the clock: the next appointment counts whatever its day. Returns per-journey
    results; a journey in the wrong state is reported, not changed."""
    now = now.astimezone(IST)
    states = {
        "night_before": (S.REMIND_RESCHEDULE,),
        "visit_day": (S.REMIND_RESCHEDULE, S.QUEUE_VISIT_DAY),
        "medicine_reminders": (S.FOLLOW_UP,),
    }[step]
    if force and patient_id:  # report why a patient's journey is not ready
        states = tuple(JourneyState)
    out = []
    async with SessionLocal() as db:
        rows = await _active(db, states, patient_id)
        for journey, patient in rows:
            result: dict[str, Any] = {"patient_id": patient.id, "journey_id": journey.id}
            try:
                ctx = await _context(journey, patient, Channel.WHATSAPP)
                if step == "medicine_reminders":
                    notes = await latest_notes(db, journey.id)
                    when = time or due_time(now) or ("morning" if force else None)
                    if notes is None or when is None:
                        if force:
                            out.append(result | {"error": "no visit notes yet"})
                        continue
                    events, msgs = await send_medicine_reminders(ctx, notes, now.date(), when)
                else:
                    appt = await _next_appointment(db, patient.id, now)
                    if appt is None:
                        if force:
                            out.append(result | {"error": "no upcoming appointment"})
                        continue
                    day = appt.start.astimezone(IST).date()
                    due = now.date() + timedelta(days=1 if step == "night_before" else 0)
                    if day != due and not force:
                        continue
                    run = remind_night_before if step == "night_before" else start_visit_day
                    events, msgs = await run(ctx, appt.id)
            except (NotNow, ToolError) as exc:
                reason = exc.reason if isinstance(exc, ToolError) else str(exc)
                if force:
                    out.append(result | {"error": reason})
                continue
            await _publish(events)
            sent = [m for m in msgs if m.get("queued")]
            if sent or force:
                out.append(result | {"state": ctx.journey.state.value, "messages": msgs})
    return out


async def visit_notes(journey_id: str, notes: VisitNotes, today: date) -> dict[str, Any]:
    """Staff saved the visit notes: FOLLOW_UP, the summary on WhatsApp, and the patient
    app's medicine list replaced by what the doctor wrote."""
    async with SessionLocal() as db:
        journey = await db.get(Journey, journey_id)
        if journey is None or journey.hospital_id != HOSPITAL_ID or not journey.is_active:
            raise NotNow("no active journey with that id")
        patient = await db.get(Patient, journey.patient_id)
        ctx = await _context(journey, patient, Channel.DASHBOARD)
        events, msgs = await save_visit_notes(ctx, notes, today)
        patient.medicines = [
            {"name": m.name, "instructions": m.instructions, "times": list(m.times)}
            for m in notes.medicines
        ]
        await db.commit()
    await _publish(events)
    return {"journey_id": journey_id, "state": ctx.journey.state.value, "messages": msgs}


async def tick(now: datetime) -> None:
    now = now.astimezone(IST)
    if now.hour >= NIGHT_BEFORE_HOUR:
        await run_step("night_before", now)
    if now.hour >= VISIT_DAY_HOUR:
        await run_step("visit_day", now)
    if due_time(now):
        await run_step("medicine_reminders", now)


async def run_forever() -> None:
    if not settings.journey_scheduler_enabled:
        log.info("journey scheduler off (JOURNEY_SCHEDULER_ENABLED=false)")
        return
    while True:
        try:
            await tick(datetime.now(IST))
        except Exception:  # noqa: BLE001 - the clock keeps going
            log.exception("journey scheduler tick failed")
        await asyncio.sleep(settings.journey_scheduler_interval_s)
