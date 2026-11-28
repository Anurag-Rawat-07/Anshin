"""Speech service readiness, reported separately from API key status."""

from __future__ import annotations

from typing import Any

import httpx

from ..config import get_settings


async def speech_status(timeout_s: float = 1.5) -> dict[str, Any]:
    """``{"status": "ready"|"loading"|"down", "models": {...}}``. Never raises."""
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as c:
            r = await c.get(f"{get_settings().speech_url}/health")
        r.raise_for_status()
        body = r.json()
        return {**body, "status": body.get("status", "loading")}
    except Exception:  # noqa: BLE001
        return {"status": "down", "models": {}}
