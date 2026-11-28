"""Dev / failure toggles. Flags live in Redis; anshin_core.resilience.chaos reads them."""

from __future__ import annotations

from anshin_core.resilience.chaos import FLAG_INFO, FailureFlag, all_flags, set_flag
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..deps import get_redis

router = APIRouter(prefix="/api/chaos", tags=["dev"])


class Toggle(BaseModel):
    enabled: bool


@router.get("")
async def get_flags() -> dict:
    return {
        "flags": await all_flags(get_redis()),
        "info": {k.value: v for k, v in FLAG_INFO.items()},
    }


@router.put("/{flag}")
async def put_flag(flag: str, body: Toggle) -> dict:
    try:
        FailureFlag(flag)
    except ValueError as exc:
        raise HTTPException(404, f"unknown flag {flag}") from exc
    await set_flag(get_redis(), flag, body.enabled)
    return {"flags": await all_flags(get_redis())}
