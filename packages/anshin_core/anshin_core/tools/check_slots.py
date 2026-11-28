"""Tool: check_slots. GET {FHIR_BASE_URL}/Slot?status=free&schedule.actor=..."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

HOLDING_LINE = "checking_timings"

SPEC = ToolSpec(
    name="check_slots",
    description="List free slots for a department or doctor on a date range.",
    parameters={
        "type": "object",
        "properties": {
            "department": {"type": "string"},
            "practitioner_id": {"type": "string"},
            "date_from": {"type": "string"},
            "date_to": {"type": "string"},
            "part_of_day": {"type": "string", "enum": ["morning", "afternoon", "evening", "any"]},
        },
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): query FHIR Slot (status=free) via httpx against settings.fhir_base_url; return
    at most 3 options as {slot_id, practitioner, start, label_spoken} so the LLM offers 2-3
    choices.
    """
    raise NotImplementedError("TODO(anurag): check_slots")
