"""Tool: create_callback. Always allowed, also in ESCALATED."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="create_callback",
    description=(
        "Open a callback ticket so a person calls back. Use when unsure, when a service "
        "failed, or when no approved document answers the question."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "details": {"type": "string"},
            "within_minutes": {"type": "integer", "default": 60},
        },
        "required": ["reason"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): insert callback_ticket row + journey_event; return {ticket_id,
    within_minutes}. Must work even when FHIR is down (it is the fallback).
    """
    raise NotImplementedError("TODO(anurag): create_callback")
