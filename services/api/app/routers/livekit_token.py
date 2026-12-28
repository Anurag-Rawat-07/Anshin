"""Issue LiveKit access tokens for the browser call page. Uses the public dev key pair."""

from __future__ import annotations

import json
import secrets

from anshin_core.config import key_status, livekit_client_url
from anshin_core.identity.hashing import hash_identity
from anshin_core.speech.health import speech_status
from fastapi import APIRouter
from livekit import api as lk
from pydantic import BaseModel

from ..db.models import Patient
from ..db.session import SessionLocal
from ..deps import settings
from ..handoff_cases import remember_number
from ..masking import mask_name, mask_phone

router = APIRouter(prefix="/api/livekit", tags=["call"])


class TokenRequest(BaseModel):
    lang: str = "kn"
    display_name: str = "Caller"
    #: demo caller ID: call "from" this seeded patient's phone; None = unknown number
    caller_patient_id: str | None = None


async def _caller_id(patient_id: str | None, room: str) -> dict:
    """What a phone network's caller ID would give the agent: the number, here only as
    its hash (never the raw number in room metadata), plus a masked label."""
    if not patient_id:
        return {}
    async with SessionLocal() as s:
        p = await s.get(Patient, patient_id)
    if p is None or not p.phone:
        return {}
    await remember_number(room, p.phone)
    return {
        "caller_hash": hash_identity("phone", p.phone),
        "caller_masked": f"{mask_name(p.name)} {mask_phone(p.phone)}",
    }


@router.post("/token")
async def token(req: TokenRequest) -> dict:
    room = f"anshin-call-{secrets.token_hex(4)}"
    identity = f"caller-{secrets.token_hex(3)}"
    metadata = {"lang": req.lang} | await _caller_id(req.caller_patient_id, room)
    jwt = (
        lk.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name(req.display_name)
        .with_metadata(json.dumps(metadata, ensure_ascii=False))
        .with_grants(
            lk.VideoGrants(
                room_join=True,
                room=room,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=True,
            )
        )
        .to_jwt()
    )
    keys = key_status(settings)
    speech = await speech_status()
    return {
        "token": jwt,
        "room": room,
        "identity": identity,
        # LiveKit Cloud: the wss:// URL. Local dev server: None, and the browser uses its
        # own NEXT_PUBLIC_LIVEKIT_URL (the host-published port, not the docker hostname).
        "url": livekit_client_url(settings),
        # Voice works with no keys (local speech); only replies need the LLM key.
        "voice": speech.get("status", "down"),
        "agent_ready": speech.get("status") == "ready",
        "missing_keys": [k for k, v in keys.items() if not v.set and k != "WHATSAPP"],
    }
