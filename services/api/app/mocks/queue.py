"""Queue / token mock (visit day). ``now_serving`` per doctor lives in Redis."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import MockAppointment
from ..db.session import get_session
from ..deps import IST, get_redis

router = APIRouter(prefix="/mock/queue", tags=["mock: queue/token"])
DEFAULT_NOW_SERVING = 9
TRAVEL_AND_REGISTRATION_MIN = 70


async def queue_info(a: MockAppointment) -> dict:
    raw = await get_redis().get(f"anshin:queue:now_serving:{a.practitioner_id}")
    now_serving = int(raw) if raw else DEFAULT_NOW_SERVING
    token = a.queue_token or (now_serving + 3)
    leave_by = a.start.astimezone(IST) - timedelta(minutes=TRAVEL_AND_REGISTRATION_MIN)
    return {
        "appointment_id": a.id,
        "token": token,
        "now_serving": now_serving,
        "ahead": max(0, token - now_serving),
        "leave_by": leave_by.strftime("%H:%M"),
    }


@router.get("/tokens/{appointment_id}")
async def token(appointment_id: str, db: AsyncSession = Depends(get_session)) -> dict:
    """Visit-day token for an appointment: token, now serving, people ahead, leave-by time
    (IST, appointment start minus travel and registration)."""
    a = await db.get(MockAppointment, appointment_id)
    if not a:
        raise HTTPException(404)
    return await queue_info(a)


class NowServing(BaseModel):
    now_serving: int


@router.post("/now-serving/{practitioner_id}")
async def set_now_serving(practitioner_id: str, body: NowServing) -> dict:
    """Move a doctor's queue (demo control): set the token now being served."""
    await get_redis().set(f"anshin:queue:now_serving:{practitioner_id}", body.now_serving)
    return {"practitioner_id": practitioner_id, "now_serving": body.now_serving}
