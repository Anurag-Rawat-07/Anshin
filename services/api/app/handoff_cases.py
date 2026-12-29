"""The database side of a handoff (B-07): the caller's number, the one urgent callback of a
case, and what the caller says while they wait. ``handoff_ladder.py`` does the ringing.

**Numbers.** The database keeps only the hash of a caller who is not on record, so a callback
ticket would show nobody to call. ``remember_number`` keeps the number of a call in Redis for
two hours. It goes to the ticket when one opens, and is removed when the ticket or the case is
closed.
"""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from anshin_core.handoff.ladder import CALLBACK_WITHIN_MIN, NURSE, on_ladder
from anshin_core.identity.caller_number import NUMBER_TTL_S, number_key
from anshin_core.journey.states import Urgency
from anshin_core.models import Event
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Call, CallbackTicket, Escalation
from .deps import HOSPITAL_ID, get_redis

URGENT = "URGENT"  # how an urgent ticket's reason starts (the voice agent's tickets too)
MAX_WORDS = 10  # what a caller says while waiting: the last ones, on the nurse's card
IS_URGENT = or_(Escalation.target == NURSE, Escalation.urgency == Urgency.HIGH.value)


# ------------------------------------------------------------------- the caller's number
def clean_number(phone: str | None) -> str | None:
    return re.sub(r"[^\d+]", "", phone or "")[:20] or None


async def remember_number(room: str, phone: str) -> None:
    if number := clean_number(phone):
        await get_redis().set(number_key(room), number, ex=NUMBER_TTL_S)


async def known_number(s: AsyncSession, call_id: str | None) -> str | None:
    """The number this call came from, if the network told us."""
    call = await s.get(Call, call_id) if call_id else None
    if call is None:
        return None
    return await get_redis().get(number_key(call.room or call.id))


# ------------------------------------------------------------------- the urgent callback
async def urgent_case_of(s: AsyncSession, call_id: str) -> Escalation | None:
    """The open urgent case of a call, locked."""
    return await s.scalar(
        select(Escalation)
        .where(Escalation.call_id == call_id, Escalation.status != "closed", IS_URGENT)
        .order_by(Escalation.created_at.desc())
        .limit(1)
        .with_for_update()
    )


async def urgent_ticket(
    s: AsyncSession, e: Escalation, reason: str, details: str = "", due_at: datetime | None = None
) -> str:
    """The one urgent callback of a case. The ladder and the voice agent both ask for it, so
    whoever comes second gets the same ticket. One that was closed opens again."""
    due_at = due_at or datetime.now(UTC) + timedelta(minutes=CALLBACK_WITHIN_MIN)
    phone = e.caller_number or await known_number(s, e.call_id)
    ticket_id = await s.scalar(
        insert(CallbackTicket)
        .values(
            id=f"cb_{secrets.token_hex(5)}",
            hospital_id=e.hospital_id,
            journey_id=e.journey_id,
            call_id=e.call_id,
            escalation_id=e.id,
            reason=reason,
            details=details,
            status="open",
            due_at=due_at,
            phone=phone,
        )
        .on_conflict_do_nothing(index_elements=["escalation_id"])
        .returning(CallbackTicket.id)
    )
    if ticket_id is None:
        ticket = await s.scalar(
            select(CallbackTicket).where(CallbackTicket.escalation_id == e.id).with_for_update()
        )
        ticket_id = ticket.id
        if ticket.status != "open":
            ticket.status, ticket.reason, ticket.due_at = "open", reason, due_at
            ticket.call_id, ticket.phone = e.call_id, phone
    e.caller_number = None  # the ticket has it now
    return ticket_id


def ticket_details(e: Escalation) -> str:
    s = e.summary or {}
    said = [*s.get("last_utterances", []), *s.get("said_while_waiting", [])][-3:]
    parts = [s.get("patient_label") or "unidentified caller", s.get("reason") or e.reason]
    return ". ".join([*parts, *([f"Said: {' / '.join(said)}"] if said else [])])


# ------------------------------------------------------------ while the caller is waiting
async def note_words(
    s: AsyncSession,
    text: str,
    *,
    at: datetime,
    call_id: str | None = None,
    journey_id: str | None = None,
    case_id: str | None = None,
) -> Escalation | None:
    """Add what the caller says to their open case. Returns the case if it changed.

    A caller who calls again, while their urgent case is open, is waiting on the *new* call:
    the case moves there and the ladder starts from the top, so a nurse can join them."""
    keys = {
        Escalation.id: case_id,
        Escalation.call_id: call_id,
        Escalation.journey_id: journey_id,
    }
    who = [column == value for column, value in keys.items() if value]
    if not who or not text.strip():
        return None
    e = await s.scalar(
        select(Escalation)
        .where(Escalation.hospital_id == HOSPITAL_ID, Escalation.status != "closed", or_(*who))
        .order_by(Escalation.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if e is None or at <= e.created_at:  # words from before are in the summary already
        return None
    summary: dict[str, Any] = dict(e.summary or {})
    said = [*summary.get("said_while_waiting", []), text.strip()[:300]]
    e.summary = summary | {"said_while_waiting": said[-MAX_WORDS:]}
    if call_id and call_id != e.call_id and on_ladder(e.target, e.urgency):
        old = await s.get(Call, e.call_id) if e.call_id else None
        new = await s.get(Call, call_id)
        if new is not None and new.status == "live" and (old is None or old.status != "live"):
            now = datetime.now(UTC)
            e.call_id, e.ringing_since, e.next_action_at = call_id, now, now
            e.ladder_step, e.joined_at = 0, None
            e.status, e.accepted_by, e.accepted_at = "open", None, None
    await s.commit()
    return e


def case_event(
    e: Escalation, action: str, ringing: tuple[str, ...] = (), callback_id: str | None = None
) -> Event:
    """``escalation.updated``. First rings, the callback and the join are part of the journey's
    log; the rest is only shown live."""
    s = e.summary or {}
    repeat = any(r["to"] in ringing and r["times"] > 1 for r in e.rung_to or [])
    logged = action in ("callback", "joined") or (action == "ringing" and not repeat)
    return Event(
        type="escalation.updated",
        hospital_id=e.hospital_id,
        journey_id=e.journey_id if logged else None,
        call_id=e.call_id,
        actor="staff" if action in ("accepted", "joined", "closed") else "system",
        payload={
            "escalation_id": e.id,
            "action": action,
            "ringing": list(ringing),
            "ladder_step": e.ladder_step,
            "urgency": e.urgency,
            "target": e.target,
            "callback_id": callback_id,
            "summary": f"{s.get('patient_label', '')}. {s.get('reason') or e.reason}".strip(" ."),
        },
    )
