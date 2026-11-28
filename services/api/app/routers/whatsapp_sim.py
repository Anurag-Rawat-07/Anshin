"""Simulated WhatsApp inbox (used when WHATSAPP_TOKEN is not set).

Patient messages go through the *same* engine as voice (anshin_core.orchestrator),
so WhatsApp picks up exactly where the call stopped. OWNER: Jiten (UI/API) + Anurag (engine).
"""

from __future__ import annotations

from typing import Literal

from anshin_core.journey import JourneySnapshot
from anshin_core.journey.states import Channel, JourneyState, Urgency
from anshin_core.models import Event, Turn
from anshin_core.orchestrator import handle_turn
from anshin_core.tools.context import CallContext
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Journey, Patient, SimMessage
from ..db.session import get_session
from ..deps import HOSPITAL_ID
from ..masking import mask_name, mask_phone
from ..ws.hub import hub

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp-sim"])


def _msg(m: SimMessage) -> dict:
    return {
        "id": m.id,
        "channel": m.channel,
        "direction": m.direction,
        "body": m.body,
        "status": m.status,
        "created_at": m.created_at,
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
        await db.scalars(
            select(SimMessage)
            .where(SimMessage.patient_id == patient_id)
            .order_by(SimMessage.created_at)
        )
    ).all()
    return [_msg(m) for m in rows]


class Inbound(BaseModel):
    body: str
    lang: Literal["kn", "hi", "en"] | None = None  # default: the patient's preferred language


@router.post("/threads/{patient_id}/messages")
async def send(patient_id: str, msg: Inbound, db: AsyncSession = Depends(get_session)) -> dict:
    """Patient -> Anshin. Stores the message, runs one engine turn, stores the reply."""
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
    await db.flush()

    journey = await db.scalar(
        select(Journey).where(Journey.patient_id == patient_id, Journey.is_active)
    )
    snap = JourneySnapshot(
        journey_id=journey.id if journey else f"adhoc_{patient_id}",
        state=JourneyState(journey.state) if journey else JourneyState.VERIFY_CALLER,
        urgency=Urgency(journey.urgency) if journey else Urgency.LOW,
        version=journey.version if journey else 1,
    )
    lang = msg.lang or p.preferred_lang
    ctx = CallContext(hospital_id=HOSPITAL_ID, journey=snap, channel=Channel.WHATSAPP, lang=lang)
    turn = Turn(
        journey_id=snap.journey_id, channel=Channel.WHATSAPP, index=0, text=msg.body, lang=lang
    )
    reply_parts: list[str] = []
    try:
        async for out in handle_turn(ctx, turn):
            if out.kind == "sentence":
                reply_parts.append(out.text)
    except NotImplementedError:
        # TODO(anurag): remove once orchestrator.handle_turn is implemented.
        reply_parts = ["(Anshin engine not wired yet: TODO(anurag) orchestrator.handle_turn)"]
    reply = SimMessage(
        hospital_id=HOSPITAL_ID,
        patient_id=patient_id,
        channel="whatsapp",
        direction="out",
        body=" ".join(reply_parts),
        status="delivered",
    )
    db.add(reply)
    await db.commit()

    for m in (inbound, reply):
        await hub.publish(
            Event(
                type="whatsapp.message",
                hospital_id=HOSPITAL_ID,
                journey_id=journey.id if journey else None,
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
