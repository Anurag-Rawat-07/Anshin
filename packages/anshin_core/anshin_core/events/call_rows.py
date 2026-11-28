"""Map ``call.started`` / ``call.ended`` events to ``call`` table fields.

Pure functions: the api applies the result (``app/events_store.apply_call_event``), so the
dashboard's live-calls list fills from the same event stream the WebSocket broadcasts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models import CallEnded, CallStarted, Event

CALL_EVENTS = ("call.started", "call.ended")


def call_started_fields(event: Event) -> dict[str, Any]:
    """Fields for a new ``call`` row (status ``live``)."""
    p = CallStarted.model_validate(event.payload)
    return {
        "id": event.call_id,
        "hospital_id": event.hospital_id,
        "channel": p.channel.value,
        "lang": p.lang,
        "room": p.room,
        "status": "live",
        "started_at": event.ts,
    }


def call_ended_fields(event: Event, started_at: datetime | None) -> dict[str, Any]:
    """Fields that close a ``call`` row.

    ``duration_s`` comes from the payload when the producer measured it (> 0), otherwise
    from the row's ``started_at`` to the event time; never negative.
    """
    p = CallEnded.model_validate(event.payload)
    duration = p.duration_s
    if duration <= 0 and started_at is not None:
        duration = int((event.ts - started_at).total_seconds())
    return {
        "status": "ended",
        "outcome": p.outcome,
        "ended_at": event.ts,
        "duration_s": max(duration, 0),
    }
