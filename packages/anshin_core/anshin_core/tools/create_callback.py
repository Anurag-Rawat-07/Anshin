from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ..llm.base import ToolSpec
from .common import ToolError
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


async def open_ticket(ctx: CallContext, reason: str, details: str, within_minutes: int) -> str:
    """Insert a callback ticket. Needs only the database, so it works while FHIR is down."""
    if ctx.store is None:
        raise ToolError("Callback tickets are not available on this channel yet.")
    who = ctx.patient_id or ctx.caller_patient_id
    full = details + (f" (patient {who})" if who and who not in details else "")
    return await ctx.store.create_callback(
        ctx.hospital_id,
        ctx.journey.journey_id if ctx.journey_persisted else None,
        ctx.call_id,
        reason,
        full.strip(),
        datetime.now(UTC) + timedelta(minutes=within_minutes),
        phone=None if who else ctx.caller_phone,
    )


async def handler(
    ctx: CallContext, reason: str, details: str = "", within_minutes: int = 60
) -> dict[str, Any]:
    within = max(5, min(int(within_minutes or 60), 24 * 60))
    ticket = await open_ticket(ctx, reason, details, within)
    return {"ticket_id": ticket, "within_minutes": within}
