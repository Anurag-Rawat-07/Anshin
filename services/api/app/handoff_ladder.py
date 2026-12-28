"""The worker of the handoff ladder (B-07): no urgent caller is dropped, and no LLM is asked.

Once a second it looks at every case that is ringing (``escalation.next_action_at``), one
transaction per case (``FOR UPDATE SKIP LOCKED``). ``anshin_core/handoff/ladder.py`` says what
to do; this does it: page people, open the urgent callback, tell the dashboard and the call.

* Whether a person is in the call comes from LiveKit, not from a click. If LiveKit does not
  answer, nobody has joined.
* The step is stored in the same transaction as its work, so a restart loses nothing. A crash
  between a page and the commit repeats that one page with the same ``ref``, and the pager
  drops a repeat.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from enum import Enum

import httpx
from anshin_core.handoff.ladder import Action, Case, Line, Step, Times, decide, rung
from livekit import api as lk
from sqlalchemy import select

from .db.models import Call, Escalation
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, settings
from .handoff_cases import URGENT, case_event, ticket_details, urgent_ticket
from .ws.hub import hub

log = logging.getLogger("anshin.ladder")
POLL_S = 1.0
LIVEKIT_TIMEOUT_S = 2.0
TOPIC = "handoff"  # data topic to the caller's browser and the voice agent
ACTIVE, DISCONNECTED = lk.ParticipantInfo.State.ACTIVE, lk.ParticipantInfo.State.DISCONNECTED


class Room(Enum):
    STAFF = "a person is in the call"
    WAITING = "the caller is alone"
    EMPTY = "the caller has left"
    UNKNOWN = "LiveKit did not answer"


def times() -> Times:
    return Times(
        backup_s=settings.handoff_backup_s,
        callback_s=settings.handoff_callback_s,
        grace_s=settings.handoff_grace_s,
        repeat_s=settings.handoff_repeat_s,
    )


def _livekit() -> lk.LiveKitAPI:
    return lk.LiveKitAPI(
        settings.livekit_url, settings.livekit_api_key, settings.livekit_api_secret
    )


async def who_is_there(room: str) -> Room:
    async def ask():
        async with _livekit() as client:
            return await client.room.list_participants(lk.ListParticipantsRequest(room=room))

    try:
        people = (await asyncio.wait_for(ask(), LIVEKIT_TIMEOUT_S)).participants
    except lk.ServerError as exc:
        return Room.EMPTY if exc.code == "not_found" else Room.UNKNOWN
    except Exception as exc:  # noqa: BLE001 - see Room.UNKNOWN
        log.warning("LiveKit did not say who is in a call: %s", type(exc).__name__)
        return Room.UNKNOWN
    if any(p.identity.startswith("staff-") and p.state == ACTIVE for p in people):
        return Room.STAFF
    if any(p.identity.startswith("caller") and p.state != DISCONNECTED for p in people):
        return Room.WAITING
    return Room.EMPTY


async def tell_call(room: str | None, state: str) -> None:
    """The caller's screen shows it, and the voice agent can say it."""
    if not room:
        return

    async def send():
        async with _livekit() as client:
            await client.room.send_data(
                lk.SendDataRequest(
                    room=room,
                    data=json.dumps({"state": state}).encode(),
                    kind=lk.DataPacket.Kind.RELIABLE,
                    topic=TOPIC,
                )
            )

    try:
        await asyncio.wait_for(send(), LIVEKIT_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - a screen text never stops the ladder
        log.warning("could not tell the call %r: %s", state, type(exc).__name__)


async def _page(e: Escalation, person: str, now: datetime) -> None:
    """Ring one person. If the pager is down, the dashboard still rings, and so does the next
    round."""
    times_rung = next((r["times"] for r in e.rung_to if r["to"] == person), 0)
    body = {
        "target": person,
        "message": ticket_details(e),
        "journey_id": e.journey_id,
        "urgency": e.urgency,
        "ref": f"{e.id}:{person}:{times_rung + 1}",
    }
    if e.ringing_since != e.created_at:  # the caller called again: these are new pages
        body["ref"] += f":{int(e.ringing_since.timestamp())}"
    try:
        async with httpx.AsyncClient(timeout=settings.fhir_timeout_ms / 1000) as client:
            r = await client.post(f"{settings.paging_base_url.rstrip('/')}/page", json=body)
            r.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("paging the %s for %s failed: %s", person, e.id, type(exc).__name__)


def _reason(line: Line, accepted_by: str | None) -> str:
    if line is Line.CHAT:
        return f"{URGENT}: a chat, nobody can join it. Call the person"
    if line is Line.ENDED:
        return f"{URGENT}: the caller hung up before a person joined"
    if accepted_by:
        return f"{URGENT}: {accepted_by} took the case but did not join the call"
    return f"{URGENT}: nobody has joined the call"


async def step(case_id: str, room: Room) -> Action | None:
    """Do the next thing for one case, if it is time."""
    async with SessionLocal() as s:
        e = await s.scalar(
            select(Escalation)
            .where(Escalation.id == case_id, Escalation.next_action_at.is_not(None))
            .with_for_update(skip_locked=True)
        )
        if e is None:
            return None
        call = await s.get(Call, e.call_id) if e.call_id else None
        if call is None:
            line = Line.CHAT
        else:
            over = call.status != "live" or room is Room.EMPTY
            line = Line.ENDED if over else Line.LIVE
        now = datetime.now(UTC)
        case = Case(
            step=Step(e.ladder_step),
            created_at=e.ringing_since,
            due_at=e.next_action_at,
            line=line,
            staff_here=room is Room.STAFF,
            accepted_at=e.accepted_at,
        )
        action = decide(case, now, times())
        if action is None:
            return None
        await asyncio.gather(*(_page(e, person, now) for person in action.ring))
        callback_id = None
        if action.open_callback:
            reason = _reason(line, e.accepted_by)
            callback_id = await urgent_ticket(s, e, reason, ticket_details(e))
        if action.joined:
            e.joined_at = now
        e.rung_to = rung(e.rung_to, action.ring, now)
        e.ladder_step, e.next_action_at = int(action.step), action.next_at
        await s.commit()

    if action.joined:
        what = "joined"
    elif action.open_callback:
        what = "callback"
    elif action.ring:
        what = "ringing"
    else:
        what = "waiting" if action.next_at else "stopped"
    log.info("case %s: %s %s", case_id, what, ", ".join(action.ring))
    await hub.publish(case_event(e, what, action.ring, callback_id))
    if line is Line.LIVE and what != "waiting":
        states = {Step.NURSE: "ringing_nurse", Step.BACKUP: "ringing_backup"}
        await tell_call(call.room, "joined" if action.joined else states.get(action.step, "late"))
    return action


async def tick() -> None:
    async with SessionLocal() as s:
        rows = (
            await s.execute(
                select(Escalation.id, Call.room, Call.status)
                .join(Call, Escalation.call_id == Call.id, isouter=True)
                .where(
                    Escalation.hospital_id == HOSPITAL_ID, Escalation.next_action_at.is_not(None)
                )
                .order_by(Escalation.next_action_at)
            )
        ).all()

    async def one(case_id: str, room: str | None, status: str | None) -> None:
        there = await who_is_there(room) if room and status == "live" else Room.UNKNOWN
        await step(case_id, there)

    # A case that fails or waits for LiveKit must not hold up the others.
    results = await asyncio.gather(*(one(*row) for row in rows), return_exceptions=True)
    for row, result in zip(rows, results, strict=True):
        if isinstance(result, Exception):
            log.error("case %s: %r", row.id, result)


async def run_forever() -> None:
    while True:
        try:
            await tick()
        except Exception:  # noqa: BLE001 - the ladder never stops
            log.exception("ladder round failed")
        await asyncio.sleep(POLL_S)
