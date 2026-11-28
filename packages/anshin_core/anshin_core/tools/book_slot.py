"""Tool: book_slot. Guarded by guards.guard_book_slot (verified, family can_book, idempotency, slot
free, state).
"""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext
from .guards import guard_book_slot as guard  # noqa: E402,F401

HOLDING_LINE = "booking"

SPEC = ToolSpec(
    name="book_slot",
    description="Book a slot for a patient. Only after the caller chose a specific slot.",
    parameters={
        "type": "object",
        "properties": {"patient_id": {"type": "string"}, "slot_id": {"type": "string"}},
        "required": ["patient_id", "slot_id"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): POST {FHIR_BASE_URL}/Appointment (status=booked) with the idempotency key as
    an identifier. On failure increment ctx.booking_failures; after BOOKING_MAX_FAILURES (2)
    create_callback and NEVER tell the caller it is confirmed. Return {appointment_id, start,
    practitioner}.
    """
    raise NotImplementedError("TODO(anurag): book_slot")
