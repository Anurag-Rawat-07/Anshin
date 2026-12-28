"""Staff paging mock (duty nurse / front desk). Pages are kept in Redis for the demo."""

from __future__ import annotations

import json
import secrets
import time

from fastapi import APIRouter
from pydantic import BaseModel

from ..deps import get_redis

router = APIRouter(prefix="/mock/paging", tags=["mock: staff paging"])
KEY = "anshin:mock:pages"


class Page(BaseModel):
    target: str = "duty_nurse"
    message: str
    journey_id: str | None = None
    urgency: str = "HIGH"
    #: a page with a ref that was seen before is not sent again
    ref: str | None = None


@router.post("/page")
async def page(req: Page) -> dict:
    """Page staff (``duty_nurse``, ``backup_nurse`` or ``front_desk``)."""
    redis = get_redis()
    if req.ref and not await redis.set(f"{KEY}:{req.ref}", "1", nx=True, ex=3600):
        return req.model_dump() | {"delivered": True, "duplicate": True}
    item = {
        "page_id": f"pg_{secrets.token_hex(4)}",
        "ts": time.time(),
        **req.model_dump(),
        "delivered": True,
    }
    await redis.lpush(KEY, json.dumps(item))
    await redis.ltrim(KEY, 0, 99)
    return item


@router.get("/pages")
async def pages() -> list[dict]:
    """The last 50 pages, newest first."""
    return [json.loads(x) for x in await get_redis().lrange(KEY, 0, 49)]
