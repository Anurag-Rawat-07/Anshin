"""WebSocket hub for /ws/dashboard.

* sends a ``system.heartbeat`` every 5 s (the dashboard shows "live" while they arrive);
* on connect, replays the most recent journey events so the screen is never empty;
* listens on Redis channel ``anshin:events`` (agent and api publish there), persists
  journey events, and fans out to every connected dashboard.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from anshin_core.events.journey_events import EVENTS_CHANNEL
from anshin_core.models import Event
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from ..db.models import JourneyEvent
from ..db.session import SessionLocal
from ..deps import HOSPITAL_ID, get_redis
from ..events_store import apply_call_event, apply_timing_event, persist_event
from ..handoff_cases import case_event, note_words

log = logging.getLogger("anshin.ws")
router = APIRouter()
HEARTBEAT_S = 5
REPLAY_N = 30


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self._tasks: list[asyncio.Task] = []

    async def broadcast(self, message: dict) -> None:
        dead = []
        data = json.dumps(message, default=str, ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def publish(self, event: Event) -> None:
        """Write call rows, persist (if it belongs to a journey) and broadcast."""
        try:
            async with SessionLocal() as session:
                await apply_call_event(session, event)
                await apply_timing_event(session, event)
        except Exception as exc:  # noqa: BLE001
            log.warning("call row update failed for %s: %s", event.type, exc)
        try:
            async with SessionLocal() as session:
                event = await persist_event(session, event)
        except Exception as exc:  # noqa: BLE001
            log.warning("persist failed: %s", exc)
        await self.broadcast(event.model_dump(mode="json", by_alias=True))
        if event.type == "turn.transcript" and event.payload.get("final", True):
            await self._to_the_nurse(event)

    async def _to_the_nurse(self, event: Event) -> None:
        """What a caller says while they wait goes on the nurse's card (B-07)."""
        try:
            async with SessionLocal() as session:
                case = await note_words(
                    session,
                    str(event.payload.get("text") or ""),
                    at=event.ts,
                    call_id=event.call_id,
                    journey_id=event.journey_id,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("the caller's words did not reach the case: %s", type(exc).__name__)
            return
        if case is not None:
            await self.broadcast(case_event(case, "words").model_dump(mode="json"))

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            hb = Event(
                type="system.heartbeat",
                hospital_id=HOSPITAL_ID,
                payload={"clients": len(self.clients)},
            )
            await self.broadcast(hb.model_dump(mode="json"))

    async def _redis_listener(self) -> None:
        while True:
            try:
                pubsub = get_redis().pubsub()
                await pubsub.subscribe(EVENTS_CHANNEL)
                async for msg in pubsub.listen():
                    if msg.get("type") != "message":
                        continue
                    try:
                        await self.publish(Event.model_validate_json(msg["data"]))
                    except Exception as exc:  # noqa: BLE001
                        log.warning("bad event on %s: %s", EVENTS_CHANNEL, exc)
            except Exception as exc:  # noqa: BLE001
                log.warning("redis listener error, retrying: %s", exc)
                await asyncio.sleep(2)

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._heartbeat()),
            asyncio.create_task(self._redis_listener()),
        ]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await t


hub = Hub()


async def recent_events(limit: int = REPLAY_N) -> list[dict]:
    async with SessionLocal() as session:
        rows = (
            await session.scalars(
                select(JourneyEvent).order_by(JourneyEvent.created_at.desc()).limit(limit)
            )
        ).all()
    return [
        Event(
            type=r.type,
            ts=r.created_at,
            hospital_id=r.hospital_id,
            journey_id=r.journey_id,
            call_id=r.call_id,
            seq=r.seq,
            channel=r.channel,
            actor=r.actor,
            payload=r.payload,
        ).model_dump(mode="json")
        | {"replay": True}
        for r in reversed(rows)
    ]


@router.websocket("/ws/dashboard")
async def dashboard_ws(ws: WebSocket) -> None:
    await ws.accept()
    hub.clients.add(ws)
    try:
        hello = Event(type="system.heartbeat", hospital_id=HOSPITAL_ID, payload={"hello": True})
        await ws.send_text(hello.model_dump_json())
        for e in await recent_events():
            await ws.send_text(json.dumps(e, default=str, ensure_ascii=False))
        while True:
            await ws.receive_text()  # clients don't send anything meaningful yet
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)
