"""Issue LiveKit access tokens for the browser call page. Uses the public dev key pair."""

from __future__ import annotations

import secrets

from anshin_core.config import key_status
from anshin_core.speech.health import speech_status
from fastapi import APIRouter
from livekit import api as lk
from pydantic import BaseModel

from ..deps import settings

router = APIRouter(prefix="/api/livekit", tags=["call"])


class TokenRequest(BaseModel):
    lang: str = "kn"
    display_name: str = "Caller"


@router.post("/token")
async def token(req: TokenRequest) -> dict:
    room = f"anshin-call-{secrets.token_hex(4)}"
    identity = f"caller-{secrets.token_hex(3)}"
    jwt = (
        lk.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(identity)
        .with_name(req.display_name)
        .with_metadata(f'{{"lang": "{req.lang}"}}')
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
        # Browser connects to the host-published port, not the docker hostname.
        "url": None,
        # Voice works with no keys (local speech); only replies need the LLM key.
        "voice": speech.get("status", "down"),
        "agent_ready": speech.get("status") == "ready",
        "missing_keys": [k for k, v in keys.items() if not v.set and k != "WHATSAPP"],
    }
