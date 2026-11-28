"""Reveal (logged): unmask a patient field for staff and write an audit_log row."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AuditLog, Patient
from ..db.session import get_session
from ..deps import HOSPITAL_ID

router = APIRouter(prefix="/api/audit", tags=["audit"])


class RevealRequest(BaseModel):
    patient_id: str
    field: Literal["name", "phone", "dob", "abha_number"]
    staff: str = "front-desk-1"
    reason: str = "dashboard reveal"


@router.post("/reveal")
async def reveal(req: RevealRequest, db: AsyncSession = Depends(get_session)) -> dict:
    p = await db.get(Patient, req.patient_id)
    if not p or p.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "patient not found")
    value = getattr(p, req.field)
    db.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{req.staff}",
            action="reveal_field",
            target_type="patient",
            target_id=p.id,
            detail={"field": req.field, "reason": req.reason},
        )
    )
    await db.commit()
    return {
        "patient_id": p.id,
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
