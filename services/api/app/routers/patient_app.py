"""Patient mobile view (J5.1): token, appointment, medicines, reschedule, call staff.

A demo, not the real app: the patient is picked on screen, and that pick stands for a
signed-in app session, so the patient counts as verified. Every action still goes
through the engine's tools and guards (``anshin_core.tools.registry.run_tool``), so the
app is a third channel next to voice and WhatsApp: the patient's tap proposes, code
decides, and a journey that is ESCALATED stays paused until staff resolve it.
The tool events are published like any channel's, so the dashboard sees them live.
OWNER: Role B.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any, Literal

import httpx
from anshin_core.journey import JourneySnapshot
from anshin_core.journey.machine import apply_tool_result, tool_denial_reason
from anshin_core.journey.states import Channel, JourneyState
from anshin_core.models import Event, ToolProposal, ToolResult
from anshin_core.orchestrator import bind_journey, save_journey
from anshin_core.tools import fhir
from anshin_core.tools.common import ToolError
from anshin_core.tools.context import CallContext
from anshin_core.tools.idempotency import RedisIdempotencyStore
from anshin_core.tools.registry import run_tool
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Journey, MockAppointment, MockPractitioner, Patient
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST, get_redis, settings
from ..engine_store import SqlEngineStore
from ..mocks.queue import queue_info
from ..ws.hub import hub

router = APIRouter(prefix="/api/patient", tags=["patient-app"])

Lang = Literal["kn", "hi", "en"]
SLOT_DAYS = 7
#: booking failures in a row per patient, across taps (each tap is a new context)
FAILURES_KEY = "anshin:app:booking_failures:"
FAILURES_TTL_S = 1800


def _today_start() -> datetime:
    return datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)


async def _next_appointment(db: AsyncSession, patient_id: str) -> MockAppointment | None:
    """The patient's next booked appointment, counting the rest of today."""
    return await db.scalar(
        select(MockAppointment)
        .where(
            MockAppointment.patient_id == patient_id,
            MockAppointment.status == "booked",
            MockAppointment.start >= _today_start(),
        )
        .order_by(MockAppointment.start)
        .limit(1)
    )


async def _appointment(db: AsyncSession, appt: MockAppointment | None) -> dict | None:
    if appt is None:
        return None
    doctor = await db.get(MockPractitioner, appt.practitioner_id)
    return {
        "id": appt.id,
        "start": appt.start,
        "reason": appt.reason,
        "doctor": doctor.name if doctor else None,
        "department": doctor.department if doctor else None,
    }


async def _patient(db: AsyncSession, patient_id: str) -> Patient:
    p = await db.get(Patient, patient_id)
    if p is None or p.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "patient not found")
    return p


@router.get("/{patient_id}/home")
async def home(patient_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    """Everything the home screen shows. ``can_reschedule`` asks the journey state machine
    (the same rule the reschedule guard applies); the token shows on the visit day only."""
    p = await _patient(db, patient_id)
    appt = await _next_appointment(db, patient_id)
    journey = await db.scalar(
        select(Journey).where(Journey.patient_id == patient_id, Journey.is_active)
    )
    state = JourneyState(journey.state) if journey else None
    visit_day = appt is not None and appt.start.astimezone(IST).date() == datetime.now(IST).date()
    return {
        "patient": {"id": p.id, "first_name": p.name.split()[0], "lang": p.preferred_lang},
        "journey": journey and {"state": journey.state, "urgency": journey.urgency},
        "appointment": await _appointment(db, appt),
        "queue": await queue_info(appt) if appt and visit_day else None,
        "medicines": p.medicines,
        "can_reschedule": bool(appt and state and tool_denial_reason(state, "reschedule") is None),
        "paused": state is JourneyState.ESCALATED,
    }


# ---------------------------------------------------------------- engine plumbing


def _context(lang: str) -> CallContext:
    redis = get_redis()
    return CallContext(
        hospital_id=HOSPITAL_ID,
        journey=JourneySnapshot(journey_id=f"session:{secrets.token_hex(6)}"),
        channel=Channel.APP,
        lang=lang,
        store=SqlEngineStore(),
        redis=redis,
        idempotency=RedisIdempotencyStore(redis),
    )


async def _session(p: Patient, lang: str | None) -> CallContext:
    """The signed-in patient, on their open journey (one is started if there is none)."""
    ctx = _context(lang or p.preferred_lang)
    # Demo: picking the patient stands for the app login, so the patient is verified.
    ctx.caller_patient_id = ctx.patient_id = p.id
    ctx.caller_known = ctx.caller_verified = True
    ctx.relations = {p.id: "self"}
    await bind_journey(ctx, p.id)
    return ctx


def _event(ctx: CallContext, type_: str, payload: dict[str, Any], actor: str) -> Event:
    return Event(
        type=type_,
        hospital_id=ctx.hospital_id,
        journey_id=ctx.journey.journey_id if ctx.journey_persisted else None,
        channel=Channel.APP,
        actor=actor,
        payload=payload,
    )


async def _act(ctx: CallContext, tool: str, args: dict[str, Any]) -> ToolResult:
    """One tap = one tool proposal from the patient. ``run_tool`` applies the guards; a
    success advances the journey, like the orchestrator does after a tool."""
    proposal = ToolProposal(tool_call_id=f"app_{secrets.token_hex(4)}", tool=tool, args=args)
    events = [_event(ctx, "tool.proposed", proposal.model_dump(), "caller")]
    result = await run_tool(proposal, ctx)
    events.append(_event(ctx, "tool.result", result.model_dump(), "system"))
    if result.ok:
        ctx.journey, changed = apply_tool_result(ctx.journey, tool, True)
        if changed:
            await save_journey(ctx)
            events.append(_event(ctx, "journey.state_changed", changed, "system"))
    for e in events:
        await hub.publish(e)
    return result


# ---------------------------------------------------------------- reschedule


@router.get("/{patient_id}/slots")
async def slots(patient_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    """Free slots with the same doctor over the next days (FHIR mock), soonest first."""
    await _patient(db, patient_id)
    appt = await _next_appointment(db, patient_id)
    if appt is None:
        raise HTTPException(404, "no upcoming appointment")
    now = datetime.now(IST)
    try:
        free = await fhir.free_slots(
            _context("en"), appt.practitioner_id, now, _today_start() + timedelta(days=SLOT_DAYS)
        )
    except (ToolError, httpx.HTTPError) as exc:
        raise HTTPException(503, "The scheduling system is not available.") from exc
    return {
        "appointment_id": appt.id,
        "slots": [
            {"id": s["id"], "start": s["start"]}
            for s in sorted(free, key=lambda s: s["start"])
            if s["id"] != appt.slot_id
        ],
    }


class RescheduleBody(BaseModel):
    appointment_id: str
    slot_id: str
    lang: Lang | None = None


RescheduleError = Literal["paused", "not_now", "slot_taken", "callback", "unavailable"]


async def _why(ctx: CallContext, slot_id: str) -> RescheduleError:
    """Turn a refusal into something the app can show in kn/hi/en."""
    if ctx.journey.state is JourneyState.ESCALATED:
        return "paused"
    if tool_denial_reason(ctx.journey.state, "reschedule"):
        return "not_now"
    if ctx.booking_failures >= settings.booking_max_failures:
        return "callback"  # the engine opened a callback ticket; never confirm
    try:
        if await fhir.slot_status(ctx, slot_id) != "free":
            return "slot_taken"
    except Exception:  # noqa: BLE001 - FHIR down: that is the answer
        pass
    return "unavailable"


@router.post("/{patient_id}/reschedule")
async def reschedule(
    patient_id: str, body: RescheduleBody, db: AsyncSession = Depends(get_session)
) -> dict:
    """Move the appointment with the engine's ``reschedule`` tool (book the new slot, then
    cancel the old one), then queue the WhatsApp confirmation through the outbox."""
    p = await _patient(db, patient_id)
    ctx = await _session(p, body.lang)
    redis = get_redis()
    ctx.booking_failures = int(await redis.get(FAILURES_KEY + p.id) or 0)
    ctx.slots_heard[body.slot_id] = ctx.caller_turns - 1  # the patient tapped this time
    res = await _act(
        ctx,
        "reschedule",
        {"patient_id": p.id, "appointment_id": body.appointment_id, "new_slot_id": body.slot_id},
    )
    if not res.ok:
        error = await _why(ctx, body.slot_id)
        if error == "callback":
            await redis.delete(FAILURES_KEY + p.id)
        else:
            await redis.set(FAILURES_KEY + p.id, ctx.booking_failures, ex=FAILURES_TTL_S)
        return {"ok": False, "error": error, "appointment": None, "confirmation_queued": False}
    await redis.delete(FAILURES_KEY + p.id)
    new_id = (res.result or {}).get("appointment_id")
    sent = await _act(
        ctx, "send_confirmation", {"template": "booking_confirmed", "appointment_id": new_id}
    )
    appt = await db.get(MockAppointment, new_id) if new_id else None
    return {
        "ok": True,
        "error": None,
        "appointment": await _appointment(db, appt),
        "confirmation_queued": sent.ok,
    }


# ---------------------------------------------------------------- call staff


class CallStaffBody(BaseModel):
    lang: Lang | None = None


@router.post("/{patient_id}/call-staff")
async def call_staff(
    patient_id: str,
    body: CallStaffBody | None = None,
    db: AsyncSession = Depends(get_session),
) -> dict:
    """A person calls the patient back: the engine's ``create_callback`` tool (allowed in
    every state, also while escalated). The ticket shows on the dashboard at once."""
    p = await _patient(db, patient_id)
    ctx = await _session(p, body.lang if body else None)
    res = await _act(
        ctx,
        "create_callback",
        {
            "reason": "patient app: call me back",
            "details": f"Tapped 'Call me back' in the patient app ({ctx.lang}).",
            "within_minutes": 60,
        },
    )
    if not res.ok or not res.result:
        raise HTTPException(503, "Could not reach the front desk. Please call the hospital.")
    return {"ticket_id": res.result["ticket_id"], "within_minutes": res.result["within_minutes"]}
