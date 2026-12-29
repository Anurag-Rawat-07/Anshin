"""Staff actions on an escalation (J3.1): join the live call, resolve, and call back (B-07).

Rule 3, people confirm: only staff leave ESCALATED, and every action writes audit_log.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime
from typing import Literal

from anshin_core.config import livekit_client_url
from anshin_core.journey.machine import JourneySnapshot, TransitionError, transition
from anshin_core.journey.states import Actor, JourneyState, Urgency
from anshin_core.models import AlarmVerdict, Event
from fastapi import APIRouter, Depends, HTTPException
from livekit import api as lk
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditLog, Call, CallbackTicket, Escalation, Journey, JourneyEvent
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST, settings
from ..handoff_cases import case_event
from ..handoff_ladder import tell_call
from ..ws.hub import hub
from .dashboard import escalations

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


class StaffBody(BaseModel):
    staff: str = "nurse-on-duty"


class ResolveBody(StaffBody):
    #: previous = resume the journey where it was escalated from;
    #: close = end the journey, the patient's next contact starts a new one
    resume: Literal["previous", "close"] = "previous"
    #: what the alarm was. A person says it; it never changes how the next call is handled
    verdict: AlarmVerdict | None = None
    note: str = ""


def _audit(
    db: AsyncSession,
    staff: str,
    action: str,
    target_id: str,
    detail: dict | None = None,
    target_type: str = "escalation",
):
    db.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{staff}",
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail or {},
        )
    )


async def _get(db: AsyncSession, esc_id: str) -> Escalation:
    e = await db.get(Escalation, esc_id, with_for_update=True)
    if e is None or e.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "escalation not found")
    return e


@router.post("/escalations/{esc_id}/join")
async def join_call(esc_id: str, body: StaffBody, db: AsyncSession = Depends(get_session)) -> dict:
    """A staff token for the escalated call's LiveKit room. The agent hears a
    ``staff-`` participant join, stops speaking and stays silent (hand-over). The ladder
    stops when LiveKit shows them in the call, not here (B-07)."""
    e = await _get(db, esc_id)
    call = await db.get(Call, e.call_id) if e.call_id else None
    if call is None or call.status != "live":
        raise HTTPException(409, "The call has ended. Call the patient back instead.")
    room = call.room or call.id
    who = re.sub(r"[^a-z0-9-]", "-", body.staff.lower())[:30] or "staff"
    identity = f"staff-{who}-{secrets.token_hex(2)}"
    token = (
        lk.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name(body.staff)
        .with_metadata(json.dumps({"role": "staff", "escalation_id": esc_id}))
        .with_grants(
            lk.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True)
        )
        .to_jwt()
    )
    if e.status == "open":
        e.status, e.accepted_by, e.accepted_at = "accepted", body.staff, datetime.now(IST)
    _audit(db, body.staff, "escalation.join", esc_id, {"room": room})
    await db.commit()
    await hub.publish(case_event(e, "accepted"))
    return {
        "token": token,
        "room": room,
        "identity": identity,
        "url": livekit_client_url(settings),
    }


async def _escalated_from(db: AsyncSession, journey_id: str) -> JourneyState:
    """The state the journey was in when it was escalated (from its event log)."""
    rows = (
        await db.scalars(
            select(JourneyEvent)
            .where(
                JourneyEvent.journey_id == journey_id,
                JourneyEvent.type == "journey.state_changed",
            )
            .order_by(JourneyEvent.seq.desc())
        )
    ).all()
    for r in rows:
        if (r.payload or {}).get("to") == "ESCALATED" and r.payload.get("from"):
            return JourneyState(r.payload["from"])
    return JourneyState.COLLECT_DETAILS


@router.post("/escalations/{esc_id}/resolve")
async def resolve(esc_id: str, body: ResolveBody, db: AsyncSession = Depends(get_session)) -> dict:
    """Staff close the escalation and decide what happens to the journey (rule 3)."""
    e = await _get(db, esc_id)
    j = await db.get(Journey, e.journey_id) if e.journey_id else None
    events: list[Event] = []
    if j is not None and j.state == JourneyState.ESCALATED.value:
        base = {"hospital_id": HOSPITAL_ID, "journey_id": j.id, "channel": "dashboard"}
        if body.resume == "close":
            j.is_active, j.version = False, j.version + 1
            reason = "journey closed by staff"
        else:
            snap = JourneySnapshot(
                journey_id=j.id,
                state=JourneyState(j.state),
                urgency=Urgency(j.urgency),
                version=j.version,
            )
            dst = await _escalated_from(db, j.id)
            try:
                new, changed = transition(snap, dst, actor=Actor.STAFF, reason="resolved by staff")
            except TransitionError as exc:
                raise HTTPException(409, str(exc)) from exc
            j.state, j.version = new.state.value, new.version
            events.append(
                Event(type="journey.state_changed", actor="staff", payload=changed, **base)
            )
            reason = f"resumed at {dst.value}"
        if j.urgency != Urgency.LOW.value:  # a new episode starts calm; staff decided
            events.append(
                Event(
                    type="urgency.changed",
                    actor="staff",
                    payload={"from": j.urgency, "to": "LOW", "reason": "resolved by staff"},
                    **base,
                )
            )
            j.urgency = Urgency.LOW.value
    elif j is None:
        reason = "the caller was never identified: no journey to change"
    else:
        reason = "journey already left ESCALATED"
    e.status, e.next_action_at, e.caller_number = "closed", None, None
    e.verdict = body.verdict or e.verdict
    if e.joined_at is not None:  # they have spoken: no need to call back as well
        await db.execute(
            update(CallbackTicket)
            .where(CallbackTicket.escalation_id == esc_id)
            .values(status="closed", phone=None)
        )
    if e.accepted_by is None:
        e.accepted_by, e.accepted_at = body.staff, datetime.now(IST)
    _audit(
        db,
        body.staff,
        "escalation.resolve",
        esc_id,
        {"resume": body.resume, "result": reason, "verdict": body.verdict, "note": body.note},
    )
    call = await db.get(Call, e.call_id) if e.call_id else None
    await db.commit()
    for ev in [*events, case_event(e, "closed")]:
        await hub.publish(ev)
    if call is not None and call.status == "live":
        await tell_call(call.room, "closed")
    return (await escalations(db, Escalation.id == esc_id))[0] | {"result": reason}


@router.post("/callbacks/{ticket_id}/close")
async def called_back(
    ticket_id: str, body: StaffBody, db: AsyncSession = Depends(get_session)
) -> dict:
    """Staff have called the person back. The number is removed from the ticket. An urgent
    case is then theirs, so its ringing stops; the case itself stays open until resolved."""
    t = await db.get(CallbackTicket, ticket_id, with_for_update=True)
    if t is None or t.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "callback not found")
    e = None
    if t.status == "open":
        t.status, t.phone = "closed", None
        _audit(db, body.staff, "callback.close", ticket_id, target_type="callback_ticket")
        e = await db.get(Escalation, t.escalation_id) if t.escalation_id else None
        if e is not None and e.status == "open":
            e.status, e.accepted_by, e.accepted_at = "accepted", body.staff, datetime.now(IST)
    await db.commit()
    if e is not None:
        await hub.publish(case_event(e, "accepted"))
    return {"id": ticket_id, "status": t.status}
