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


class Sms(BaseModel):
    to: str
    body: str
    sender: str = "ANSHIN"


@router.post("/send")
async def send(req: Sms) -> dict:
    """Send an SMS (the WhatsApp fallback). Stored, never delivered; only the last 4 digits
    of the number are kept."""
    item = {
        "message_id": f"sms_{secrets.token_hex(4)}",
        "ts": time.time(),
        "to_last4": req.to[-4:],
        "body": req.body,
        "sender": req.sender,
        "status": "sent",
    }
    await get_redis().lpush(KEY, json.dumps(item))
    await get_redis().ltrim(KEY, 0, 99)
    return item


@router.get("/messages")
async def messages() -> list[dict]:
    """The last 50 SMS sent, newest first."""
    return [json.loads(x) for x in await get_redis().lrange(KEY, 0, 49)]
