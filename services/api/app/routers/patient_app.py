"""Patient mobile web view: token, medicines, reschedule, call staff. OWNER: Jiten."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import CallbackTicket, Journey, MockAppointment, MockPractitioner, Patient
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST
from ..mocks.queue import queue_info

router = APIRouter(prefix="/api/patient", tags=["patient-app"])


@router.get("/{patient_id}/home")
async def home(patient_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    """Demo: patient picked by id. TODO(jiten): app login (OTP) -> session -> patient."""
    p = await db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "patient not found")
    appt = await db.scalar(
        select(MockAppointment)
        .where(MockAppointment.patient_id == patient_id, MockAppointment.status == "booked")
        .order_by(MockAppointment.start)
    )
    doctor = await db.get(MockPractitioner, appt.practitioner_id) if appt else None
    journey = await db.scalar(
        select(Journey).where(Journey.patient_id == patient_id, Journey.is_active)
    )
    return {
        "patient": {"id": p.id, "first_name": p.name.split()[0], "lang": p.preferred_lang},
        "journey": journey and {"state": journey.state, "urgency": journey.urgency},
        "appointment": appt
        and {
            "id": appt.id,
            "start": appt.start,
            "reason": appt.reason,
            "doctor": doctor.name if doctor else None,
            "department": doctor.department if doctor else None,
        },
        "queue": await queue_info(appt) if appt else None,
        "medicines": p.medicines,
    }


@router.post("/{patient_id}/call-staff")
async def call_staff(patient_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    """Opens a callback ticket (front desk calls back within the hour)."""
    journey = await db.scalar(
        select(Journey).where(Journey.patient_id == patient_id, Journey.is_active)
    )
    now = datetime.now(IST)
    t = CallbackTicket(
        id=f"cb_{secrets.token_hex(4)}",
        hospital_id=HOSPITAL_ID,
        journey_id=journey.id if journey else None,
        reason="patient app: call staff",
        details="",
        status="open",
        due_at=now + timedelta(hours=1),
    )
    db.add(t)
    await db.commit()
    return {"ticket_id": t.id, "within_minutes": 60}


@router.post("/{patient_id}/reschedule")
async def reschedule(patient_id: str) -> dict:
    """TODO(jiten): list free slots (FHIR mock) and call the engine's reschedule tool
    via the orchestrator so the same guards apply on every channel."""
    return {"status": "todo"}
