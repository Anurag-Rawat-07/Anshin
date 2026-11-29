"""Dev only: replay the seeded demo journeys over /ws/dashboard (J0.2).

Lets the dashboard be built and demoed without the engine. Events are re-timed to *now*
and broadcast only: they are not written to ``journey_event`` or ``call`` (the seed
already holds them), so replaying any number of times never duplicates rows.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from anshin_core.models import Event
from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..deps import HOSPITAL_ID, settings
from ..ws.hub import hub

log = logging.getLogger("anshin.dev")
router = APIRouter(prefix="/api/dev", tags=["dev"])
MAX_GAP_S = 3.0  # long silences inside a seeded call are shortened to this
_task: asyncio.Task | None = None


class ReplayRequest(BaseModel):
    speed: float = Field(4.0, ge=0.5, le=50, description="1 = real time, 4 = four times faster")


def _timeline() -> list[tuple[float, dict]]:
    """(seconds from the start of the replay, event) for every seeded journey event."""
    journeys = json.loads(
        (Path(settings.data_dir) / "seed" / "demo_journeys.json").read_text(encoding="utf-8")
    )
    out: list[tuple[float, dict]] = []
    offset = 0.0
    for j in journeys:
        by_call: dict[str, list[dict]] = {}
        for e in j["events"]:
            by_call.setdefault(e.get("call_id") or "", []).append(e | {"journey_id": j["id"]})
        for call_events in by_call.values():  # calls play one after another
            last_t = 0.0
            for e in sorted(call_events, key=lambda e: e.get("t", 0)):
                offset += min(max(e.get("t", 0) - last_t, 0.2), MAX_GAP_S)
                last_t = e.get("t", 0)
                out.append((offset, e))
            offset += MAX_GAP_S
    return out


async def _play(timeline: list[tuple[float, dict]], speed: float) -> None:
    start = asyncio.get_running_loop().time()
    for at, e in timeline:
        delay = at / speed - (asyncio.get_running_loop().time() - start)
        if delay > 0:
            await asyncio.sleep(delay)
        event = Event(
            type=e["type"],
            ts=datetime.now(UTC),
            hospital_id=HOSPITAL_ID,
            journey_id=e["journey_id"],
            call_id=e.get("call_id"),
            channel=e["channel"],
            actor=e["actor"],
            payload=e["payload"],
        )
        await hub.broadcast(event.model_dump(mode="json", by_alias=True))
    log.info("replay finished (%d events)", len(timeline))


@router.post("/replay")
async def replay(body: ReplayRequest | None = None) -> dict:
    """Start (or restart) the replay in the background. Returns at once."""
    global _task
    speed = (body or ReplayRequest()).speed
    if _task and not _task.done():
        _task.cancel()
    timeline = _timeline()
    _task = asyncio.create_task(_play(timeline, speed))
    duration = timeline[-1][0] / speed if timeline else 0
    return {"started": True, "events": len(timeline), "duration_s": round(duration, 1)}
