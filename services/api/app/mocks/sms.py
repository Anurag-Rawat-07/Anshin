"""SMS mock: the WhatsApp fallback. Messages are kept in Redis for the demo."""

from __future__ import annotations

import json
import secrets
import time

from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import get_redis

router = APIRouter(prefix="/mock/sms", tags=["mock: SMS"])
KEY = "anshin:mock:sms"
REF_KEY = "anshin:mock:sms:ref:"
REF_TTL_S = 86400


class Sms(BaseModel):
    to: str
    body: str
    sender: str = "ANSHIN"
    #: the sender's reference (the outbox row id). A repeat with the same ref returns the
    #: first message instead of sending a second SMS.
    ref: str | None = None


@router.post("/send")
async def send(req: Sms) -> dict:
    """Send an SMS (the WhatsApp fallback). Stored, never delivered; only the last 4 digits
    of the number are kept. A repeated `ref` is not sent again (`duplicate: true`)."""
    r = get_redis()
    item = {
        "message_id": f"sms_{secrets.token_hex(4)}",
        "ts": time.time(),
        "to_last4": req.to[-4:],
        "body": req.body,
        "sender": req.sender,
        "status": "sent",
        "ref": req.ref,
    }
    if req.ref and not await r.set(REF_KEY + req.ref, json.dumps(item), nx=True, ex=REF_TTL_S):
        first = await r.get(REF_KEY + req.ref)
        return (json.loads(first) if first else item) | {"duplicate": True}
    await r.lpush(KEY, json.dumps(item))
    await r.ltrim(KEY, 0, 99)
    return item


@router.get("/messages")
async def messages() -> list[dict]:
    """The last 50 SMS sent, newest first."""
    return [json.loads(x) for x in await get_redis().lrange(KEY, 0, 49)]
