"""Publish live events. Every process publishes to Redis; the api WebSocket hub fans out.

Persisting ``journey_event`` rows happens in the api (owner of the DB session); the agent
publishes and the api's hub listener stores + broadcasts.
"""

from __future__ import annotations

from typing import Any

from ..models import Event

EVENTS_CHANNEL = "anshin:events"


async def publish(redis: Any, event: Event) -> None:
    """Fire-and-forget to the dashboard. Never raises (the call must keep going)."""
    try:
        await redis.publish(EVENTS_CHANNEL, event.model_dump_json())
    except Exception:  # noqa: BLE001
        pass
