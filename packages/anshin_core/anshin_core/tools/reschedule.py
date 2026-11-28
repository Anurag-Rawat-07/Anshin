"""Tool: reschedule. Same guards as booking."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext
from .guards import guard_reschedule as guard  # noqa: E402,F401

HOLDING_LINE = "booking"

SPEC = ToolSpec(
    name="reschedule",
    description="Move an existing appointment to a new slot.",
    parameters={
        "type": "object",
        "properties": {
            "patient_id": {"type": "string"},
            "appointment_id": {"type": "string"},
            "new_slot_id": {"type": "string"},
        },
        "required": ["patient_id", "appointment_id", "new_slot_id"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): PUT Appointment status=cancelled on the old one and book the new slot
    atomically (mock); return {appointment_id, start}.
    """
    raise NotImplementedError("TODO(anurag): reschedule")
