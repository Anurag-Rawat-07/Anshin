"""SMS mock: the WhatsApp fallback. Messages are kept in Redis for the demo."""

from __future__ import annotations

import json
import re
import secrets
import time
from datetime import UTC, datetime

from anshin_core.identity.otp import OTP_TTL_S, otp_works
from anshin_core.models import DemoCode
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
    #: the sender's reference (the outbox row id, or the id of a code). A repeat with the same
    #: ref returns the first message instead of sending a second SMS.
    ref: str | None = None
    #: the call a code belongs to, so the dashboard can show it on that call's page
    call_id: str | None = None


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
        "call_id": req.call_id,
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


async def codes(call_id: str | None = None) -> list[DemoCode]:
    """The verification codes that still work, newest first: only the last one per number."""
    out: list[DemoCode] = []
    seen: set[str] = set()
    for m in await messages():
        found = re.search(r"code: (\d{6})$", m["body"])
        if not found or m["to_last4"] in seen:
            continue
        seen.add(m["to_last4"])
        if not m.get("ref") or not await otp_works(get_redis(), m["ref"]):
            continue
        out.append(
            DemoCode(
                id=m["message_id"],
                code=found[1],
                to_last4=m["to_last4"],
                call_id=m.get("call_id"),
                expires_at=datetime.fromtimestamp(m["ts"] + OTP_TTL_S, UTC),
            )
        )
    return [c for c in out if call_id is None or c.call_id == call_id]
