"""Call lifecycle + event ingest. The agent publishes events to Redis (preferred) or
POSTs them here. Both end up persisted (journey_event) and broadcast on /ws/dashboard.
"""

from __future__ import annotations

from anshin_core.models import Event
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Call
from ..db.session import get_session
from ..deps import HOSPITAL_ID
from ..ws.hub import hub

router = APIRouter(prefix="/api/calls", tags=["calls"])


@router.get("/live")
async def live_calls(db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.scalars(select(Call).where(Call.hospital_id == HOSPITAL_ID, Call.status == "live"))
    ).all()
    return [{"id": c.id, "room": c.room, "lang": c.lang, "started_at": c.started_at} for c in rows]


@router.post("/events", status_code=202)
async def ingest_event(event: Event) -> dict:
    """Persist + broadcast one event (shape: docs/CONTRACTS.md)."""
    await hub.publish(event)
    return {"accepted": True}


@router.post("/{call_id}/start")
async def start_call(call_id: str) -> dict:
    """TODO(anurag): agent calls this when a caller joins a room: create Call row (status
    live), resolve caller -> journey, emit call.started."""
    return {"call_id": call_id, "status": "todo"}


@router.post("/{call_id}/end")
async def end_call(call_id: str) -> dict:
    """TODO(anurag): mark ended, duration, outcome; emit call.ended."""
    return {"call_id": call_id, "status": "todo"}
