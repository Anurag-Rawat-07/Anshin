"""Publish per-turn stage timings to the dashboard (``stage.timing`` events)."""

from __future__ import annotations

from typing import Any

from anshin_core.events.journey_events import publish
from anshin_core.models import Event
from anshin_core.tracing.stage_timer import StageTimer


async def publish_timing(
    redis: Any, timer: StageTimer, *, hospital_id: str, journey_id: str, call_id: str
) -> None:
    await publish(
        redis,
        Event(
            type="stage.timing",
            hospital_id=hospital_id,
            journey_id=journey_id,
            call_id=call_id,
            payload=timer.result().model_dump(),
        ),
    )
    # TODO(anurag): also persist a turn_timing row (api endpoint or direct insert).
