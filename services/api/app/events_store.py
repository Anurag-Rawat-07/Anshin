"""Persist live events as journey_event rows (append-only, per-journey seq)."""

from __future__ import annotations

from anshin_core.events.call_rows import CALL_EVENTS, call_ended_fields, call_started_fields
from anshin_core.models import Event
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Call, Journey, JourneyEvent, TurnTiming


async def apply_call_event(session: AsyncSession, event: Event) -> None:
    """Create / close the ``call`` row for ``call.started`` / ``call.ended``.

    Idempotent: a repeated start keeps the existing row; an end without a start creates an
    ended row so the call still shows up. ``journey_id`` is linked only if that journey
    exists (the agent's provisional ``call:<room>`` journeys are not rows yet, A2.2).
    """
    if event.type not in CALL_EVENTS or not event.call_id:
        return
    call = await session.get(Call, event.call_id)
    if event.type == "call.started":
        if call is None:
            call = Call(**call_started_fields(event))
            session.add(call)
    else:
        if call is None:  # missed the start: still list the call, as ended
            call = Call(
                id=event.call_id,
                hospital_id=event.hospital_id,
                channel=event.channel or "voice",
                started_at=event.ts,
            )
            session.add(call)
            started_at = None
        else:
            started_at = call.started_at
        for k, v in call_ended_fields(event, started_at=started_at).items():
            setattr(call, k, v)
    if event.journey_id and call.journey_id is None:
        if await session.get(Journey, event.journey_id) is not None:
            call.journey_id = event.journey_id
    await session.commit()


TIMING_FIELDS = (
    "end_of_turn_ms",
    "transcript_ms",
    "safety_ms",
    "llm_first_sentence_ms",
    "filter_first_audio_ms",
    "total_ms",
    "budget_ms",
)


async def apply_timing_event(session: AsyncSession, event: Event) -> None:
    """Store a ``stage.timing`` event as a ``turn_timing`` row (latency page, p50/p95).
    Idempotent per (call, turn). Needs the call row, which ``call.started`` created."""
    if event.type != "stage.timing" or not event.call_id:
        return
    p = event.payload or {}
    if p.get("turn") is None or await session.get(Call, event.call_id) is None:
        return
    await session.execute(
        insert(TurnTiming)
        .values(
            hospital_id=event.hospital_id,
            call_id=event.call_id,
            turn=p["turn"],
            created_at=event.ts,
            **{k: p.get(k) for k in TIMING_FIELDS if p.get(k) is not None},
        )
        .on_conflict_do_nothing(index_elements=["call_id", "turn"])
    )
    await session.commit()


async def persist_event(session: AsyncSession, event: Event) -> Event:
    """Store events that belong to a journey; return the event with ``seq`` set.

    Concurrency note: (journey_id, seq) is unique, so two writers racing on the same
    journey make one fail; callers retry. Good enough for the demo.
    TODO(role-b): retry on IntegrityError.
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
