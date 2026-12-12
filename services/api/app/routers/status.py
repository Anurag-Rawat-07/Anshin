"""/health (liveness) and /status (key status + service health). Never needs a secret."""

from __future__ import annotations

import asyncio
import json
import time

import httpx
from anshin_core.config import key_status
from anshin_core.resilience.chaos import all_flags
from anshin_core.speech.health import speech_status
from fastapi import APIRouter
from livekit import api as lk
from sqlalchemy import text

from .. import rag
from ..db.session import engine
from ..deps import get_redis, settings

router = APIRouter(tags=["status"])
AGENT_STALE_S = 30


@router.get("/health")
async def health() -> dict:
    return {"ok": True}


async def _check_db() -> str:
    try:
        async with engine.connect() as c:
            await c.execute(text("select 1"))
        return "ok"
    except Exception:  # noqa: BLE001
        return "down"


async def _check_http(url: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=1.5) as c:
            r = await c.get(url)
        return "ok" if r.status_code < 500 else "down"
    except Exception:  # noqa: BLE001
        return "down"


async def _check_livekit() -> str:
    """LiveKit Cloud (``wss://``): ask the server API for the room list with our key, which
    proves the URL, the key and the secret together. The local dev server has no such key
    check worth making, so it keeps the plain HTTP GET."""
    url = settings.livekit_url
    http_url = url.replace("ws://", "http://").replace("wss://", "https://")
    if not url.startswith("wss://"):
        return await _check_http(http_url)
    if not (settings.livekit_api_key and settings.livekit_api_secret):
        return "down"
    try:
        async with lk.LiveKitAPI(
            http_url, settings.livekit_api_key, settings.livekit_api_secret
        ) as client:
            await asyncio.wait_for(client.room.list_rooms(lk.ListRoomsRequest()), timeout=3)
        return "ok"
    except Exception:  # noqa: BLE001
        return "down"


async def _agent() -> dict:
    try:
        raw = await get_redis().get("anshin:agent:heartbeat")
    except Exception:  # noqa: BLE001
        return {"status": "unknown"}
    if not raw:
        return {"status": "down"}
    hb = json.loads(raw)
    stale = time.time() - hb.get("ts", 0) > AGENT_STALE_S
    return {**hb, "status": "down" if stale else hb.get("mode", "ok")}


@router.get("/status")
async def status() -> dict:
    """Key status (set / not set), service health incl. speech readiness (``down`` until
    task A-01 adds Sarvam), agent mode and failure toggles."""
    redis_ok = "ok"
    flags: dict[str, bool] = {}
    try:
        await get_redis().ping()
        flags = await all_flags(get_redis())
    except Exception:  # noqa: BLE001
        redis_ok = "down"
    return {
        "keys": {k: v.model_dump() for k, v in key_status(settings).items()},
        "services": {
            "api": "ok",
            "postgres": await _check_db(),
            "redis": redis_ok,
            "safety": await _check_http(f"{settings.safety_url}/health"),
            "livekit": await _check_livekit(),
            "speech": await speech_status(),
            "agent": await _agent(),
            "rag": dict(rag.STATE),
        },
        "chaos": flags,
        "llm": {
            "provider": settings.llm_provider,
            "model": settings.llm_model,
            # no key + DEMO_SCRIPT: replies come from the rule-based demo script
            "demo_script": settings.demo_script and not key_status(settings)["LLM"].set,
        },
        "hospital_id": settings.hospital_id,
    }
