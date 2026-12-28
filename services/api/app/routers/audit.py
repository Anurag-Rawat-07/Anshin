"""Reveal (logged): unmask a patient field for staff and write an audit_log row."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditLog, CallbackTicket, Escalation, Journey, Patient
from ..db.session import get_session
from ..deps import HOSPITAL_ID

router = APIRouter(prefix="/api/audit", tags=["audit"])


class RevealRequest(BaseModel):
    """One of the three ids. A case or a callback only has a ``phone``: the number the caller
    used, or else the patient's (B-07)."""

    patient_id: str | None = None
    escalation_id: str | None = None
    callback_id: str | None = None
    field: Literal["name", "phone", "dob", "abha_number"]
    staff: str = "front-desk-1"
    reason: str = "dashboard reveal"


async def _number_to_call(
    db: AsyncSession, escalation_id: str | None, callback_id: str | None
) -> str | None:
    model = Escalation if escalation_id else CallbackTicket
    row = await db.get(model, escalation_id or callback_id)
    if row is None or row.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "not found")
    if escalation_id:
        ticket = await db.scalar(
            select(CallbackTicket).where(CallbackTicket.escalation_id == escalation_id)
        )
        number = (ticket.phone if ticket else None) or row.caller_number
    else:
        number = row.phone
    if number is None and row.journey_id:
        journey = await db.get(Journey, row.journey_id)
        number = (await db.get(Patient, journey.patient_id)).phone
    return number


@router.post("/reveal")
async def reveal(req: RevealRequest, db: AsyncSession = Depends(get_session)) -> dict:
    kind, target_id = "patient", req.patient_id
    if req.patient_id:
        p = await db.get(Patient, req.patient_id)
        if not p or p.hospital_id != HOSPITAL_ID:
            raise HTTPException(404, "patient not found")
        value = getattr(p, req.field)
    elif (req.escalation_id or req.callback_id) and req.field == "phone":
        kind = "escalation" if req.escalation_id else "callback_ticket"
        target_id = req.escalation_id or req.callback_id
        value = await _number_to_call(db, req.escalation_id, req.callback_id)
    else:
        raise HTTPException(422, "patient_id, or escalation_id / callback_id with field phone")
    db.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{req.staff}",
            action="reveal_field",
            target_type=kind,
            target_id=target_id,
            detail={"field": req.field, "reason": req.reason},
        )
    )
    await db.commit()
    return {
        "patient_id": req.patient_id,
        "field": req.field,
        "value": str(value) if value else None,
        "logged": True,
    }


@router.get("")
async def recent(limit: int = 50, db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.hospital_id == HOSPITAL_ID)
            .order_by(AuditLog.id.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": r.id,
            "actor": r.actor,
            "action": r.action,
            "target_type": r.target_type,
            "target_id": r.target_id,
            "detail": r.detail,
            "created_at": r.created_at,
        }
        for r in rows
    ]
