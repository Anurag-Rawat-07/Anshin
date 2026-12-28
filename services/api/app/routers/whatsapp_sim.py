"""Simulated WhatsApp inbox (used when WHATSAPP_TOKEN is not set).

Patient messages go through the *same* engine as voice (``whatsapp_turn.run_whatsapp_turn``),
so WhatsApp picks up exactly where the call stopped. OWNER: Role B (HTTP) + Role C (engine).
"""

from __future__ import annotations

from typing import Annotated, Literal

from anshin_core.identity.hashing import normalize_phone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ChannelIdentity, Outbox, Patient, SimMessage
from ..db.session import get_session
from ..deps import HOSPITAL_ID
from ..masking import BULLETS, mask_name, mask_phone
from ..outbox_dispatcher import CHAT_REPLY
from ..whatsapp_turn import WhatsAppTurn, run_whatsapp_turn, script_lang

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp-sim"])


def _msg(m: SimMessage, template: str | None = None) -> dict:
    return {
        "id": m.id,
        "channel": m.channel,
        "direction": m.direction,
        "body": m.body,
        "status": m.status,
        "created_at": m.created_at,
        "template": None if template == CHAT_REPLY else template,
    }


async def _last_and_count(db: AsyncSession, where) -> tuple[SimMessage | None, int]:
    last = await db.scalar(
        select(SimMessage).where(where).order_by(SimMessage.created_at.desc()).limit(1)
    )
    count = await db.scalar(select(func.count()).select_from(SimMessage).where(where))
    return last, count or 0


@router.get("/threads")
async def threads(db: AsyncSession = Depends(get_session)) -> list[dict]:
    """One thread per patient, plus one per number that wrote to us and is not on record
    (``patient_id`` and ``name_masked`` are null). Newest first."""
    patients = (
        await db.scalars(
            select(Patient).where(Patient.hospital_id == HOSPITAL_ID).order_by(Patient.name)
        )
    ).all()
    out = []
    for p in patients:
        last, count = await _last_and_count(db, SimMessage.patient_id == p.id)
        out.append(
            {
                "thread_id": p.id,
                "patient_id": p.id,
                "name_masked": mask_name(p.name),
                "phone_masked": mask_phone(p.phone),
                "lang": p.preferred_lang,
                "messages": count,
                "last": _msg(last) if last else None,
            }
        )
    unknown = (
        await db.scalars(
            select(ChannelIdentity).where(
                ChannelIdentity.hospital_id == HOSPITAL_ID,
                ChannelIdentity.patient_id.is_(None),
                ChannelIdentity.kind == "whatsapp",
            )
        )
    ).all()
    for ident in unknown:
        last, count = await _last_and_count(db, SimMessage.identity_id == ident.id)
        if last is None:
            continue
        out.append(
            {
                "thread_id": ident.id,
                "patient_id": None,
                "name_masked": None,
                "phone_masked": f"{BULLETS}{ident.last4}",
                "lang": script_lang(last.body),
                "messages": count,
                "last": _msg(last),
            }
        )
    out.sort(
        key=lambda t: (
            t["last"] is None,
            -(t["last"]["created_at"].timestamp() if t["last"] else 0),
        )
    )
    return out


@router.get("/threads/{thread_id}")
async def thread(thread_id: str, db: AsyncSession = Depends(get_session)) -> list[dict]:
    rows = (
        await db.execute(
            select(SimMessage, Outbox.template)
            .outerjoin(Outbox, Outbox.id == SimMessage.outbox_id)
            .where(or_(SimMessage.patient_id == thread_id, SimMessage.identity_id == thread_id))
            .order_by(SimMessage.created_at)
        )
    ).all()
    return [_msg(m, template) for m, template in rows]


def _check_phone(value: str) -> str:
    if not 10 <= len(normalize_phone(value)) <= 15:
        raise ValueError("phone must have 10 to 15 digits")
    return value


class Inbound(BaseModel):
    body: str
    lang: Literal["kn", "hi", "en"] | None = None  # default: see run_whatsapp_turn


class InboundFrom(Inbound):
    body: str = Field(min_length=1, max_length=4096)  # WhatsApp's own limit
    phone: Annotated[str, AfterValidator(_check_phone)]


def _reply(t: WhatsAppTurn) -> dict:
    return {"thread_id": t.thread_id, "inbound": _msg(t.inbound), "reply": _msg(t.reply)}


@router.post("/messages")
async def send_from(msg: InboundFrom, db: AsyncSession = Depends(get_session)) -> dict:
    """Any number -> Anshin, on record or not: what Meta's webhook will do."""
    return _reply(await run_whatsapp_turn(db, msg.phone, msg.body, msg.lang))


@router.post("/threads/{patient_id}/messages")
async def send(patient_id: str, msg: Inbound, db: AsyncSession = Depends(get_session)) -> dict:
    """Patient -> Anshin: the same, from the number of a patient on record."""
    p = await db.get(Patient, patient_id)
    if not p:
        raise HTTPException(404, "patient not found")
    if not p.phone:
        raise HTTPException(409, "this patient has no phone number on record")
    return _reply(await run_whatsapp_turn(db, p.phone, msg.body, msg.lang))
