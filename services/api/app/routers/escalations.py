"""Staff actions on an escalation (J3.1): join the live call, and resolve.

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
from anshin_core.models import Event
from fastapi import APIRouter, Depends, HTTPException
from livekit import api as lk
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditLog, Call, Escalation, Journey, JourneyEvent
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST, settings
from ..ws.hub import hub
from .dashboard import _escalation

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


class StaffBody(BaseModel):
    staff: str = "nurse-on-duty"


class ResolveBody(StaffBody):
    #: previous = resume the journey where it was escalated from;
    #: close = end the journey, the patient's next contact starts a new one
    resume: Literal["previous", "close"] = "previous"
    note: str = ""


def _audit(db: AsyncSession, staff: str, action: str, esc_id: str, detail: dict | None = None):
    db.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{staff}",
            action=action,
            target_type="escalation",
            target_id=esc_id,
            detail=detail or {},
        )
    )


async def _get(db: AsyncSession, esc_id: str) -> Escalation:
    e = await db.get(Escalation, esc_id)
    if e is None or e.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "escalation not found")
    return e


@router.post("/escalations/{esc_id}/join")
async def join_call(esc_id: str, body: StaffBody, db: AsyncSession = Depends(get_session)) -> dict:
    """A staff token for the escalated call's LiveKit room. The agent hears a
    ``staff-`` participant join, stops speaking and stays silent (hand-over)."""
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
    j = await db.get(Journey, e.journey_id)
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
    else:
        reason = "journey already left ESCALATED"
    e.status = "closed"
    if e.accepted_by is None:
        e.accepted_by, e.accepted_at = body.staff, datetime.now(IST)
    _audit(
        db,
        body.staff,
        "escalation.resolve",
        esc_id,
        {"resume": body.resume, "result": reason, "note": body.note},
    )
    await db.commit()
    for ev in events:
        await hub.publish(ev)
    return _escalation(e) | {"result": reason}
