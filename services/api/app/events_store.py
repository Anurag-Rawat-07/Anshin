"""Persist live events as journey_event rows (append-only, per-journey seq)."""

from __future__ import annotations

from anshin_core.models import Event
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import JourneyEvent


async def persist_event(session: AsyncSession, event: Event) -> Event:
    """Store events that belong to a journey; return the event with ``seq`` set.

    Concurrency note: (journey_id, seq) is unique, so two writers racing on the same
    journey make one fail; callers retry. Good enough for the demo.
    TODO(jiten): retry on IntegrityError.
    """
    if not event.journey_id or event.type == "system.heartbeat":
        return event
    seq = (
        await session.scalar(
            select(func.coalesce(func.max(JourneyEvent.seq), 0)).where(
                JourneyEvent.journey_id == event.journey_id
            )
        )
    ) + 1
    session.add(
        JourneyEvent(
            hospital_id=event.hospital_id,
            journey_id=event.journey_id,
            seq=seq,
            call_id=event.call_id,
            channel=(event.channel or "voice"),
            actor=(event.actor or "system"),
            type=event.type,
            payload=event.payload,
            created_at=event.ts,
        )
    )
    await session.commit()
    return event.model_copy(update={"seq": seq})
