"""Journey read APIs. One record across channels."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Call, Journey, JourneyEvent
from ..db.session import get_session
from ..deps import HOSPITAL_ID

router = APIRouter(prefix="/api/journeys", tags=["journeys"])


@router.get("")
async def list_journeys(db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.scalars(
            select(Journey)
            .where(Journey.hospital_id == HOSPITAL_ID)
            .order_by(Journey.updated_at.desc())
        )
    ).all()
    return [
        {
            "id": j.id,
            "patient_id": j.patient_id,
            "state": j.state,
            "urgency": j.urgency,
            "version": j.version,
            "lang": j.lang,
            "summary": j.summary,
            "updated_at": j.updated_at,
        }
        for j in rows
    ]


@router.get("/{journey_id}")
async def get_journey(journey_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    j = await db.get(Journey, journey_id)
    if not j or j.hospital_id != HOSPITAL_ID:
        raise HTTPException(404, "journey not found")
    calls = (
        await db.scalars(
            select(Call).where(Call.journey_id == journey_id).order_by(Call.started_at)
        )
    ).all()
    return {
        "id": j.id,
        "patient_id": j.patient_id,
        "state": j.state,
        "urgency": j.urgency,
        "version": j.version,
        "lang": j.lang,
        "summary": j.summary,
        "calls": [
            {"id": c.id, "started_at": c.started_at, "outcome": c.outcome, "lang": c.lang}
            for c in calls
        ],
    }


@router.get("/{journey_id}/events")
async def journey_events(
    journey_id: str, after_seq: int = 0, db: AsyncSession = Depends(get_session)
) -> list[dict]:
    rows = (
        await db.scalars(
            select(JourneyEvent)
            .where(JourneyEvent.journey_id == journey_id, JourneyEvent.seq > after_seq)
            .order_by(JourneyEvent.seq)
        )
    ).all()
    return [
        {
            "seq": e.seq,
            "type": e.type,
            "channel": e.channel,
            "actor": e.actor,
            "call_id": e.call_id,
            "ts": e.created_at,
            "payload": e.payload,
        }
        for e in rows
    ]
