"""Real WhatsApp Cloud API webhook (only used when WHATSAPP_TOKEN is set)."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from ..deps import settings

router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


@router.get("")
async def verify(
    mode: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
) -> Response:
    """Meta's subscription handshake. TODO(role-b): add WHATSAPP_VERIFY_TOKEN setting."""
    if mode == "subscribe" and settings.whatsapp_token and token:
        return Response(challenge, media_type="text/plain")
    return Response("Key not set: WHATSAPP_TOKEN", status_code=403)


@router.post("", status_code=202)
async def receive(request: Request) -> dict:
    """TODO(role-b): parse entry[].changes[].value.messages[], resolve the sender via
    identity.resolver (kind=whatsapp), then reuse the same flow as whatsapp_sim.send.
    """
    if not settings.whatsapp_token:
        return {"accepted": False, "reason": "Key not set: WHATSAPP_TOKEN (simulator in use)"}
    await request.json()
    return {"accepted": True, "todo": "TODO(role-b)"}
