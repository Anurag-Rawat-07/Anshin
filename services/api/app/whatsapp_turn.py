"""One WhatsApp message in, one engine turn, one reply out.

``run_whatsapp_turn`` is the only way a chat reaches the engine: from the simulator and from
Meta's webhook (``whatsapp_receive.py``). The sender's number is the key. Conversation state (who is
verified, LLM history, pending OTP) lives in a Redis session under the *hashed* number and
expires after 30 idle minutes; after that the caller verifies again.
"""

from __future__ import annotations

import logging
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime

from anshin_core.identity.hashing import hash_identity, last4
from anshin_core.identity.resolver import ResolvedCaller, apply_caller, resolve_caller
from anshin_core.journey import JourneySnapshot
from anshin_core.journey.states import Channel, JourneyState
from anshin_core.models import Event, Turn
from anshin_core.orchestrator import handle_turn, refresh_journey
from anshin_core.prompts import load_holding_line
from anshin_core.session import ConversationState, RedisSessionStore
from anshin_core.tools.context import CallContext
from anshin_core.tools.idempotency import RedisIdempotencyStore
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Outbox, SimMessage
from .deps import HOSPITAL_ID, get_redis
from .engine_store import SqlEngineStore
from .handoff_cases import case_event, note_words
from .masking import mask_phone
from .outbox_dispatcher import CHAT_REPLY
from .whatsapp_cloud import is_phone
from .ws.hub import hub

log = logging.getLogger("anshin.whatsapp")
KIND = "whatsapp"


@dataclass(frozen=True)
class WhatsAppTurn:
    #: the patient's id, or the ``channel_identity`` id while the number is not on record
    thread_id: str
    inbound: SimMessage
    reply: SimMessage


def script_lang(text: str) -> str:
    """The language of a first message from a number we know nothing about, by its script."""
    if re.search(r"[\u0c80-\u0cff]", text):
        return "kn"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    return "en"


def session_key(phone: str) -> str:
    """Where a number's conversation state is kept (``RedisSessionStore``)."""
    return f"wa:{HOSPITAL_ID}:{hash_identity(KIND, phone)}"


async def _sender(store: SqlEngineStore, phone: str) -> ResolvedCaller:
    """Who the number belongs to. A new number gets an identity row without a patient, so
    its messages have a thread."""
    caller = await resolve_caller(store, HOSPITAL_ID, KIND, phone)
    value_hash = hash_identity(KIND, phone)
    if caller.patient_id is None:
        if caller.channel_identity_id is None:
            row = await store.ensure_identity(HOSPITAL_ID, KIND, value_hash, last4(phone))
            caller = caller.model_copy(update={"channel_identity_id": row.id})
        return caller
    # Wrote to us as an unknown number, then registered by phone: join the two.
    own = await store.identity(HOSPITAL_ID, KIND, value_hash)
    if own is not None and own.patient_id is None:
        await store.link_identity(HOSPITAL_ID, KIND, value_hash, last4(phone), caller.patient_id)
    return caller


async def _engine_reply(ctx: CallContext, body: str) -> str:
    turn = Turn(
        journey_id=ctx.journey.journey_id,
        channel=Channel.WHATSAPP,
        index=sum(1 for m in ctx.history if m.role == "user"),
        text=body,
        lang=ctx.lang,
    )
    parts: list[str] = []
    try:
        async for out in handle_turn(ctx, turn):
            if out.kind == "sentence":
                parts.append(out.text)
            elif out.kind == "event" and out.event is not None:
                await hub.publish(out.event)
            # holding lines are for voice; a chat just waits for the answer
    except Exception:  # noqa: BLE001 - never lose the patient's message over an engine bug
        log.exception("engine turn failed for %s", ctx.caller_identity_id)
        parts = []
    return "".join(parts).strip() or load_holding_line("engine_not_ready", ctx.lang)


async def run_whatsapp_turn(
    db: AsyncSession,
    phone: str,
    body: str,
    lang: str | None = None,
    *,
    reply_key: str | None = None,
    fixed_reply: str | None = None,
) -> WhatsAppTurn:
    """Store the message, run one engine turn, store and broadcast the reply.

    ``lang``: the language to answer in. Default: this session's language, else the patient's
    preferred one, else the script the message is written in.
    ``reply_key``: the message came from Meta, so the reply goes back through the outbox, once
    per key. Without it the reply is only shown in the simulator.
    ``fixed_reply``: answer with this holding line and do not ask the engine.
    """
    redis = get_redis()
    store = SqlEngineStore()
    caller = await _sender(store, phone)
    inbound = SimMessage(
        hospital_id=HOSPITAL_ID,
        patient_id=caller.patient_id,
        identity_id=caller.channel_identity_id,
        channel=KIND,
        direction="in",
        body=body,
        status="read",
    )
    db.add(inbound)
    await db.commit()

    sessions = RedisSessionStore(redis)
    key = session_key(phone)
    state = await sessions.get(key)
    if lang is None and state:
        lang = state.lang
    if lang is None and caller.patient_id:
        patient = await store.patient(caller.patient_id)
        lang = patient.preferred_lang if patient else None
    ctx = CallContext(
        hospital_id=HOSPITAL_ID,
        journey=JourneySnapshot(journey_id=f"session:{secrets.token_hex(6)}"),
        channel=Channel.WHATSAPP,
        lang=lang or script_lang(body),
        store=store,
        redis=redis,
        idempotency=RedisIdempotencyStore(redis),
        session_id=key,
        caller_phone=phone if is_phone(phone) else None,
    )
    if state:
        reply_lang = ctx.lang
        state.apply(ctx)
        ctx.lang = reply_lang
        await refresh_journey(ctx)
    if state is None or (caller.known and not ctx.caller_known):
        apply_caller(ctx, caller)  # new session, or the number was linked in the meantime
    if ctx.journey.state is JourneyState.ESCALATED:
        journey_id = ctx.journey.journey_id if ctx.journey_persisted else None
        case = await note_words(
            db, body, at=datetime.now(UTC), journey_id=journey_id, case_id=ctx.case_id
        )
        if case is not None:
            await hub.publish(case_event(case, "words"))
    if fixed_reply:
        answer = load_holding_line(fixed_reply, ctx.lang)
    else:
        answer = await _engine_reply(ctx, body)
        await sessions.put(key, ConversationState.from_ctx(ctx))

    # The turn may have registered the sender: then the reply belongs to the new patient.
    patient_id = caller.patient_id
    if patient_id is None:
        patient_id = (await resolve_caller(store, HOSPITAL_ID, KIND, phone)).patient_id
    journey_id = ctx.journey.journey_id if ctx.journey_persisted else None
    outbox_id = f"obx_{secrets.token_hex(5)}" if reply_key else None
    if outbox_id:
        db.add(
            Outbox(
                id=outbox_id,
                hospital_id=HOSPITAL_ID,
                journey_id=journey_id,
                patient_id=patient_id,
                to_address=phone,
                channel=KIND,
                template=CHAT_REPLY,
                body=answer,
                idempotency_key=reply_key,
            )
        )
    reply = SimMessage(
        hospital_id=HOSPITAL_ID,
        patient_id=patient_id,
        identity_id=caller.channel_identity_id,
        channel=KIND,
        direction="out",
        body=answer,
        status="queued" if outbox_id else "delivered",
        outbox_id=outbox_id,
    )
    db.add(reply)
    await db.commit()

    for m in (inbound, reply):
        await hub.publish(
            Event(
                type="whatsapp.message",
                hospital_id=HOSPITAL_ID,
                journey_id=journey_id,
                channel=Channel.WHATSAPP,
                actor="caller" if m.direction == "in" else "agent",
                payload={
                    "direction": m.direction,
                    "thread": mask_phone(phone),
                    "body": m.body,
                    "status": m.status,
                },
            )
        )
    return WhatsAppTurn(patient_id or caller.channel_identity_id or "", inbound, reply)
