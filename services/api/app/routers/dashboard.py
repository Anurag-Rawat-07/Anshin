"""Dashboard read APIs (see docs/CONTRACTS.md). OWNER: Role B."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import median

from anshin_core.handoff.ladder import NURSE, is_dropped
from anshin_core.models import DemoCode
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    AuditLog,
    Call,
    CallbackTicket,
    Escalation,
    Journey,
    JourneyEvent,
    MockAppointment,
    Outbox,
    Patient,
    TurnTiming,
)
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST, settings
from ..handoff_cases import case_event
from ..handoff_ladder import times
from ..masking import age, mask_name, mask_phone
from ..mocks import sms
from ..outbox_dispatcher import CHAT_REPLY
from ..ws.hub import hub

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _today_start() -> datetime:
    n = datetime.now(IST)
    return n.replace(hour=0, minute=0, second=0, microsecond=0)


def _pct(values: list[int], p: float) -> int | None:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


@router.get("/stats")
async def stats(db: AsyncSession = Depends(get_session)) -> dict:
    since = _today_start()
    # Seeded calls happened "within the last day"; count the last 24 h so the demo isn't empty.
    window = datetime.now(IST) - timedelta(hours=24)
    calls_today = await db.scalar(
        select(func.count())
        .select_from(Call)
        .where(Call.hospital_id == HOSPITAL_ID, Call.started_at >= window)
    )
    live = await db.scalar(
        select(func.count())
        .select_from(Call)
        .where(Call.hospital_id == HOSPITAL_ID, Call.status == "live")
    )
    bookings = await db.scalar(
        select(func.count())
        .select_from(MockAppointment)
        .where(MockAppointment.hospital_id == HOSPITAL_ID, MockAppointment.created_at >= window)
    )
    nurse = await db.scalar(
        select(func.count())
        .select_from(Escalation)
        .where(Escalation.hospital_id == HOSPITAL_ID, Escalation.created_at >= window)
    )
    open_nurse = await db.scalar(
        select(func.count())
        .select_from(Escalation)
        .where(Escalation.hospital_id == HOSPITAL_ID, Escalation.status == "open")
    )
    callbacks = await db.scalar(
        select(func.count())
        .select_from(CallbackTicket)
        .where(CallbackTicket.hospital_id == HOSPITAL_ID, CallbackTicket.status == "open")
    )
    totals = [
        t
        for t in (
            await db.scalars(
                select(TurnTiming.total_ms).where(
                    TurnTiming.hospital_id == HOSPITAL_ID, TurnTiming.total_ms.is_not(None)
                )
            )
        ).all()
    ]
    return {
        "since": since.isoformat(),
        "window_hours": 24,
        "calls_today": calls_today or 0,
        "live_calls": live or 0,
        "bookings_today": bookings or 0,
        "sent_to_nurse_today": nurse or 0,
        "open_escalations": open_nurse or 0,
        "open_callbacks": callbacks or 0,
        **await _handoffs(db, window),
        "p50_turn_ms": _pct(totals, 0.5),
        "p95_turn_ms": _pct(totals, 0.95),
        "budget_ms": settings.latency_budget_ms,
    }


async def _handoffs(db: AsyncSession, since: datetime) -> dict:
    """How fast a person came to urgent cases (B-07). Sample rows never rang, so they do not
    count. ``dropped_handoffs`` must stay 0: past its time, no person and no callback."""
    rows = (
        await db.execute(
            select(Escalation, CallbackTicket.id)
            .join(CallbackTicket, CallbackTicket.escalation_id == Escalation.id, isouter=True)
            .where(Escalation.hospital_id == HOSPITAL_ID, Escalation.ringing_since >= since)
        )
    ).all()
    waits = [(e.joined_at - e.ringing_since).total_seconds() for e, _ in rows if e.joined_at]
    now, limits = datetime.now(UTC), times()
    dropped = [
        e.id
        for e, ticket_id in rows
        if is_dropped(
            {
                "status": e.status,
                "joined_at": e.joined_at,
                "has_callback": ticket_id is not None,
                "created_at": e.ringing_since,
            },
            now,
            limits,
        )
    ]
    return {
        "urgent_cases": len(rows),
        "median_time_to_person_s": round(median(waits)) if waits else None,
        "dropped_handoffs": len(dropped),
    }


@router.get("/calls")
async def list_calls(limit: int = 50, db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.execute(
            select(Call, Journey, Patient)
            .join(Journey, Call.journey_id == Journey.id, isouter=True)
            .join(Patient, Journey.patient_id == Patient.id, isouter=True)
            .where(Call.hospital_id == HOSPITAL_ID)
            .order_by(Call.started_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": c.id,
            "journey_id": c.journey_id,
            "channel": c.channel,
            "lang": c.lang,
            "status": c.status,
            "outcome": c.outcome,
            "started_at": c.started_at,
            "duration_s": c.duration_s,
            "caller_relation": c.caller_relation,
            "patient_masked": mask_name(p.name if p else None),
            "state": j.state if j else None,
            "urgency": j.urgency if j else None,
        }
        for c, j, p in rows
    ]


@router.get("/calls/{call_id}")
async def call_detail(call_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    call = await db.get(Call, call_id)
    if not call or call.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "call not found")
    journey = await db.get(Journey, call.journey_id) if call.journey_id else None
    patient = await db.get(Patient, journey.patient_id) if journey else None
    events = (
        await db.scalars(
            select(JourneyEvent).where(JourneyEvent.call_id == call_id).order_by(JourneyEvent.seq)
        )
    ).all()
    timings = (
        await db.scalars(
            select(TurnTiming).where(TurnTiming.call_id == call_id).order_by(TurnTiming.turn)
        )
    ).all()
    [escalation] = await escalations(db, Escalation.call_id == call_id, limit=1) or [None]

    transcript, tools = [], {}
    for e in events:
        p = e.payload
        if e.type in ("turn.transcript", "turn.reply"):
            transcript.append(
                {
                    "seq": e.seq,
                    "ts": e.created_at,
                    "speaker": "caller" if e.type == "turn.transcript" else "agent",
                    "text": p.get("text", ""),
                    "translation_en": p.get("translation_en"),
                    "interrupted": p.get("interrupted", False),
                    "sources": p.get("sources", []),
                }
            )
        elif e.type == "tool.proposed":
            tools[p["tool_call_id"]] = {
                "tool_call_id": p["tool_call_id"],
                "tool": p["tool"],
                "args": p.get("args", {}),
                "proposed_at": e.created_at,
                "ok": None,
                "ms": None,
                "reason": None,
                "result": None,
            }
        elif e.type == "tool.result":
            t = tools.setdefault(
                p["tool_call_id"],
                {"tool_call_id": p["tool_call_id"], "tool": p["tool"], "args": {}},
            )
            t.update(
                ok=p.get("ok"),
                ms=p.get("ms"),
                reason=p.get("reason"),
                result=p.get("result"),
                holding_line_played=p.get("holding_line_played"),
            )
    return {
        "call": {
            "id": call.id,
            "channel": call.channel,
            "lang": call.lang,
            "room": call.room,
            "status": call.status,
            "outcome": call.outcome,
            "started_at": call.started_at,
            "duration_s": call.duration_s,
            "caller_relation": call.caller_relation,
        },
        "journey": journey
        and {
            "id": journey.id,
            "state": journey.state,
            "urgency": journey.urgency,
            "version": journey.version,
            "summary": journey.summary,
            "lang": journey.lang,
        },
        "patient": patient
        and {
            "id": patient.id,
            "name_masked": mask_name(patient.name),
            "phone_masked": mask_phone(patient.phone),
            "age": age(patient.dob),
            "gender": patient.gender,
            "preferred_lang": patient.preferred_lang,
        },
        "transcript": transcript,
        "tools": list(tools.values()),
        "events": [
            {
                "seq": e.seq,
                "type": e.type,
                "actor": e.actor,
                "channel": e.channel,
                "ts": e.created_at,
                "payload": e.payload,
            }
            for e in events
        ],
        "timings": [_timing(t) for t in timings],
        "escalation": escalation,
    }


def _timing(t: TurnTiming) -> dict:
    return {
        "call_id": t.call_id,
        "turn": t.turn,
        "end_of_turn_ms": t.end_of_turn_ms,
        "transcript_ms": t.transcript_ms,
        "safety_ms": t.safety_ms,
        "llm_first_sentence_ms": t.llm_first_sentence_ms,
        "filter_first_audio_ms": t.filter_first_audio_ms,
        "total_ms": t.total_ms,
        "budget_ms": t.budget_ms,
    }


async def escalations(db: AsyncSession, *where, limit: int | None = None) -> list[dict]:
    """Cases as the nurse page shows them, open ones first, the newest on top."""
    rows = await db.execute(
        select(Escalation, CallbackTicket, Call, Patient)
        .join(CallbackTicket, CallbackTicket.escalation_id == Escalation.id, isouter=True)
        .join(Call, Escalation.call_id == Call.id, isouter=True)
        .join(Journey, Escalation.journey_id == Journey.id, isouter=True)
        .join(Patient, Journey.patient_id == Patient.id, isouter=True)
        .where(Escalation.hospital_id == HOSPITAL_ID, *where)
        .order_by(Escalation.status != "open", Escalation.created_at.desc())
        .limit(limit)
    )
    found = list(rows)
    alarms = await _alarms(db, {e.caller_code for e, *_ in found if e.caller_code})
    return [_escalation(*row, _earlier(row[0], alarms)) for row in found]


ALARM_DAYS = 30  # how far back the nurse sees earlier alarms from the same number


async def _alarms(db: AsyncSession, codes: set[str]) -> list[Escalation]:
    if not codes:
        return []
    return list(
        await db.scalars(
            select(Escalation).where(
                Escalation.hospital_id == HOSPITAL_ID,
                Escalation.target == NURSE,
                Escalation.caller_code.in_(codes),
            )
        )
    )


def _earlier(e: Escalation, alarms: list[Escalation]) -> dict | None:
    """Earlier calls to the nurse from the same number. Only for the nurse to read: it never
    changes the urgency, the order or the ringing. None: the number is not known."""
    if e.caller_code is None:
        return None
    since = e.created_at - timedelta(days=ALARM_DAYS)
    before = [
        a.verdict
        for a in alarms
        if a.caller_code == e.caller_code and a.id != e.id and since <= a.created_at < e.created_at
    ]
    return {"times": len(before)} | {v: before.count(v) for v in ("emergency", "worry", "misuse")}


def _escalation(
    e: Escalation,
    ticket: CallbackTicket | None,
    call: Call | None,
    patient: Patient | None,
    earlier: dict | None,
) -> dict:
    phone = (ticket.phone if ticket else None) or e.caller_number
    phone = phone or (patient.phone if patient else None)
    return {
        "id": e.id,
        "journey_id": e.journey_id,
        "call_id": e.call_id,
        "urgency": e.urgency,
        "target": e.target,
        "status": e.status,
        "reason": e.reason,
        "summary": e.summary,
        "created_at": e.created_at,
        "accepted_by": e.accepted_by,
        "accepted_at": e.accepted_at,
        "ringing": e.next_action_at is not None,
        "ringing_since": e.ringing_since,
        "ladder_step": e.ladder_step,
        "rung_to": e.rung_to,
        "joined_at": e.joined_at,
        "call_live": call is not None and call.status == "live",
        "phone_masked": mask_phone(phone) if phone else None,
        "callback": ticket and {"id": ticket.id, "status": ticket.status, "due_at": ticket.due_at},
        "verdict": e.verdict,
        "earlier_alarms": earlier,
    }


@router.get("/nurse-queue")
async def nurse_queue(db: AsyncSession = Depends(get_session)) -> list[dict]:
    return await escalations(db)


class AcceptBody(BaseModel):
    staff: str = "nurse-on-duty"


@router.post("/escalations/{esc_id}/accept")
async def accept_escalation(
    esc_id: str, body: AcceptBody, db: AsyncSession = Depends(get_session)
) -> dict:
    """Rule 3: a person confirms. Records who accepted (audit_log). This does not stop the
    ladder of a live call, it only gives them time to join (B-07). Joining the live call and
    resolving are in routers/escalations.py."""
    e = await db.get(Escalation, esc_id, with_for_update=True)
    if not e or e.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "escalation not found")
    if e.status == "closed":
        raise HTTPException(409, "This case is closed already.")
    e.status, e.accepted_by, e.accepted_at = "accepted", body.staff, datetime.now(IST)
    db.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{body.staff}",
            action="escalation.accept",
            target_type="escalation",
            target_id=esc_id,
        )
    )
    await db.commit()
    await hub.publish(case_event(e, "accepted"))
    return (await escalations(db, Escalation.id == esc_id))[0]


@router.get("/callbacks")
async def callbacks(db: AsyncSession = Depends(get_session)) -> list[dict]:
    """The front desk's work list (J4.3): open tickets first, then urgent cases (B-07), then
    the soonest due."""
    rows = (
        await db.execute(
            select(CallbackTicket, Journey, Patient)
            .join(Journey, CallbackTicket.journey_id == Journey.id, isouter=True)
            .join(Patient, Journey.patient_id == Patient.id, isouter=True)
            .where(CallbackTicket.hospital_id == HOSPITAL_ID)
            .order_by(
                CallbackTicket.status != "open",
                CallbackTicket.escalation_id.is_(None),
                CallbackTicket.due_at.asc().nulls_last(),
                CallbackTicket.created_at.desc(),
            )
        )
    ).all()
    return [
        {
            "id": c.id,
            "journey_id": c.journey_id,
            "call_id": c.call_id,
            "patient_id": p.id if p else None,
            "patient_masked": mask_name(p.name) if p else None,
            "phone_masked": mask_phone(c.phone or p.phone) if c.phone or p else None,
            "escalation_id": c.escalation_id,
            "lang": (j.lang if j else None) or (p.preferred_lang if p else None),
            "reason": c.reason,
            "details": c.details,
            "status": c.status,
            "due_at": c.due_at,
            "created_at": c.created_at,
        }
        for c, j, p in rows
    ]


@router.get("/outbox")
async def outbox(limit: int = 20, db: AsyncSession = Depends(get_session)) -> list[dict]:
    """Recent updates sent to patients (J4.2). An SMS row with ``fallback_of`` replaced a
    WhatsApp message that was not delivered."""
    rows = (
        await db.execute(
            select(Outbox, Patient)
            .join(Patient, Outbox.patient_id == Patient.id, isouter=True)
            .where(Outbox.hospital_id == HOSPITAL_ID, Outbox.template != CHAT_REPLY)
            .order_by(Outbox.created_at.desc())
            .limit(max(1, min(limit, 100)))
        )
    ).all()
    return [
        {
            "id": o.id,
            "journey_id": o.journey_id,
            "channel": o.channel,
            "template": o.template,
            "status": o.status,
            "fallback_of": o.fallback_of,
            "attempts": o.attempts,
            "last_error": o.last_error,
            "patient_masked": mask_name(p.name if p else None),
            "created_at": o.created_at,
            "sent_at": o.sent_at,
        }
        for o, p in rows
    ]


@router.get("/demo-codes")
async def demo_codes(call_id: str | None = None) -> list[DemoCode]:
    """Demo only: the codes that the SMS mock "sent", because no phone gets them. With a real
    SMS provider in ``SMS_BASE_URL`` the mock gets nothing and this list is empty."""
    return await sms.codes(call_id)


@router.get("/latency")
async def latency(limit: int = 200, db: AsyncSession = Depends(get_session)) -> dict:
    rows = (
        await db.scalars(
            select(TurnTiming)
            .where(TurnTiming.hospital_id == HOSPITAL_ID)
            .order_by(TurnTiming.created_at.desc(), TurnTiming.turn)
            .limit(limit)
        )
    ).all()
    totals = [r.total_ms for r in rows if r.total_ms is not None]
    within = sum(1 for t in totals if t <= settings.latency_budget_ms)
    return {
        "target_ms": settings.latency_target_ms,
        "budget_ms": settings.latency_budget_ms,
        "p50_ms": _pct(totals, 0.5),
        "p95_ms": _pct(totals, 0.95),
        "within_budget_pct": round(100 * within / len(totals), 1) if totals else None,
        "turns": [_timing(r) for r in rows],
    }
