"""Simulated WhatsApp inbox (used when WHATSAPP_TOKEN is not set).

Patient messages go through the *same* engine as voice (anshin_core.orchestrator),
so WhatsApp picks up exactly where the call stopped. OWNER: Jiten (UI/API) + Anurag (engine).
"""

from __future__ import annotations

import logging
import secrets
from typing import Literal

from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey import JourneySnapshot
from anshin_core.journey.states import Channel
from anshin_core.models import Event, Turn
from anshin_core.orchestrator import handle_turn, refresh_journey
from anshin_core.prompts import load_holding_line
from anshin_core.session import ConversationState, RedisSessionStore
from anshin_core.tools.context import CallContext
from anshin_core.tools.idempotency import RedisIdempotencyStore
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Outbox, Patient, SimMessage
from ..db.session import get_session
from ..deps import HOSPITAL_ID, get_redis
from ..engine_store import SqlEngineStore
from ..masking import mask_name, mask_phone
from ..ws.hub import hub

log = logging.getLogger("anshin.whatsapp_sim")
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp-sim"])


def _msg(m: SimMessage, template: str | None = None) -> dict:
    return {
        "id": m.id,
        "channel": m.channel,
        "direction": m.direction,
        "body": m.body,
        "status": m.status,
        "created_at": m.created_at,
        "template": template,
    }


@router.get("/threads")
async def threads(db: AsyncSession = Depends(get_session)) -> list[dict]:
    patients = (
        await db.scalars(
            select(Patient).where(Patient.hospital_id == HOSPITAL_ID).order_by(Patient.name)
        )
    ).all()
    out = []
    for p in patients:
        last = await db.scalar(
            select(SimMessage)
            .where(SimMessage.patient_id == p.id)
            .order_by(SimMessage.created_at.desc())
            .limit(1)
        )
        count = await db.scalar(
            select(func.count()).select_from(SimMessage).where(SimMessage.patient_id == p.id)
        )
        out.append(
            {
                "patient_id": p.id,
                "name_masked": mask_name(p.name),
                "phone_masked": mask_phone(p.phone),
                "lang": p.preferred_lang,
                "messages": count or 0,
                "last": _msg(last) if last else None,
            }
        )
    out.sort(
        key=lambda t: (
            t["last"] is None,
            -(t["last"]["created_at"].timestamp() if t["last"] else 0),
        )
    )
    return out


@router.get("/threads/{patient_id}")
async def thread(patient_id: str, db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.execute(
            select(SimMessage, Outbox.template)
            .outerjoin(Outbox, Outbox.id == SimMessage.outbox_id)
            .where(SimMessage.patient_id == patient_id)
            .order_by(SimMessage.created_at)
        )
    ).all()
    return [_msg(m, template) for m, template in rows]


class Inbound(BaseModel):
    body: str
    lang: Literal["kn", "hi", "en"] | None = None  # default: the patient's preferred language


@router.post("/threads/{patient_id}/messages")
async def send(patient_id: str, msg: Inbound, db: AsyncSession = Depends(get_session)) -> dict:
    """Patient -> Anshin. Stores the message, runs one engine turn, stores the reply.

    The thread's number identifies the caller (hashed lookup). Conversation state (who is
    verified, LLM history, pending OTP) lives in a Redis session that expires after 30
    idle minutes; after that the caller verifies again.
    """
    p = await db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "patient not found")
    inbound = SimMessage(
        hospital_id=HOSPITAL_ID,
        patient_id=patient_id,
        channel="whatsapp",
        direction="in",
        body=msg.body,
        status="read",
    )
    db.add(inbound)
    await db.commit()

    redis = get_redis()
    sessions = RedisSessionStore(redis)
    key = f"wa:{HOSPITAL_ID}:{patient_id}"
    state = await sessions.get(key)
    store = SqlEngineStore()
    ctx = CallContext(
        hospital_id=HOSPITAL_ID,
        journey=JourneySnapshot(journey_id=f"session:{secrets.token_hex(6)}"),
        channel=Channel.WHATSAPP,
        lang=msg.lang or (state.lang if state else p.preferred_lang),
        store=store,
        redis=redis,
        idempotency=RedisIdempotencyStore(redis),
        session_id=key,
    )
    if state:
        state.apply(ctx)
        ctx.lang = msg.lang or state.lang
        await refresh_journey(ctx)
    else:
        apply_caller(ctx, await resolve_caller(store, HOSPITAL_ID, "whatsapp", p.phone or ""))
    turn = Turn(
        journey_id=ctx.journey.journey_id,
        channel=Channel.WHATSAPP,
        index=sum(1 for m in ctx.history if m.role == "user"),
        text=msg.body,
        lang=ctx.lang,
    )
    reply_parts: list[str] = []
    try:
        async for out in handle_turn(ctx, turn):
            if out.kind == "sentence":
                reply_parts.append(out.text)
            elif out.kind == "event" and out.event is not None:
                await hub.publish(out.event)
            # holding lines are for voice; a chat just waits for the answer
    except Exception:  # noqa: BLE001 - never lose the patient's message over an engine bug
        log.exception("engine turn failed for %s", patient_id)
        reply_parts = [load_holding_line("engine_not_ready", ctx.lang)]
    finally:
        await sessions.put(key, ConversationState.from_ctx(ctx))

    reply = SimMessage(
        hospital_id=HOSPITAL_ID,
        patient_id=patient_id,
        channel="whatsapp",
        direction="out",
        body="".join(reply_parts).strip() or load_holding_line("engine_not_ready", ctx.lang),
        status="delivered",
    )
    db.add(reply)
    await db.commit()

    journey_id = ctx.journey.journey_id if ctx.journey_persisted else None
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
                    "thread": mask_phone(p.phone),
                    "body": m.body,
                    "status": m.status,
                },
            )
        )
    return {"inbound": _msg(inbound), "reply": _msg(reply)}
