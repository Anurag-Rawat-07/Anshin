from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from . import fhir
from .book_slot import book
from .common import ToolError
from .context import CallContext
from .guards import guard_reschedule as guard  # noqa: F401
from .idempotency import idempotency_key

HOLDING_LINE = "booking"

SPEC = ToolSpec(
    name="reschedule",
    description=(
        "Move an existing appointment to a new slot (from check_slots). The old one is "
        "cancelled only after the new one is booked."
    ),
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


async def handler(
    ctx: CallContext, patient_id: str, appointment_id: str, new_slot_id: str
) -> dict[str, Any]:
    """Book the new slot first, then cancel the old appointment, so a failure never leaves
    the patient with no appointment."""
    old = await fhir.appointment(ctx, appointment_id)
    if old is None:
        raise ToolError("No appointment with that id. Ask which appointment to move.")
    if old["patient_id"] != patient_id:
        raise ToolError("That appointment belongs to a different patient.")
    if old["status"] != "booked":
        raise ToolError(f"That appointment is already {old['status']}; book a new one instead.")
    key = idempotency_key(
        ctx.journey.journey_id,
        "reschedule",
        {"appointment_id": appointment_id, "slot_id": new_slot_id},
    )
    new = await book(ctx, patient_id, new_slot_id, key, "reschedule")
    await fhir.cancel_appointment(ctx, appointment_id)
    return new | {"cancelled_appointment_id": appointment_id}
