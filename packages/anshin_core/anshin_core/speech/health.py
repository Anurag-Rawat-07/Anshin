"""Speech readiness, reported beside the key status (``/status`` -> ``services.speech``)."""

from __future__ import annotations

from typing import Any

from ..config import Settings, get_settings


async def speech_status(settings: Settings | None = None) -> dict[str, Any]:
    """``{"status": "ready"|"down", "models": {...}}``. Never raises.

    Sarvam is a hosted API, so speech is ``ready`` as soon as ``SARVAM_API_KEY`` is set
    (a bad key shows up as failed turns in the agent log) and ``down`` without it."""
    s = settings or get_settings()
    if not s.sarvam_api_key:
        return {"status": "down", "models": {}}
    return {"status": "ready", "models": {"stt": s.sarvam_stt_model, "tts": s.sarvam_tts_model}}
