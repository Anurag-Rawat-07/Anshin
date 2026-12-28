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
        "Move an existing appointment to a new slot (from check_slots) with the same doctor. "
        "The old one is cancelled only after the new one is booked. Only after the caller chose "
        "the new time, and never for a caller who wants to cancel."
    ),
    parameters={
        "type": "object",
        "properties": {
            "patient_id": {"type": "string"},
            "appointment_id": {"type": "string"},
            "new_slot_id": {"type": "string"},
            "change_doctor": {
                "type": "boolean",
                "description": "true only after the caller agreed to see another doctor",
            },
        },
        "required": ["patient_id", "appointment_id", "new_slot_id"],
    },
)


async def _keep_the_doctor(
    ctx: CallContext, old: dict[str, Any], new_slot_id: str, change_doctor: bool
) -> None:
    """Moving a visit changes the time, not the doctor. Another doctor needs the caller's yes,
    and that can only come in a later turn than the one in which we refused."""
    old_id, new_id = old["practitioner_id"], await fhir.slot_practitioner(ctx, new_slot_id)
    if not old_id or new_id in (old_id, None):
        return
    asked = ctx.doctor_change or {}
    same = asked.get("practitioner_id") == new_id
    if change_doctor and same and asked["turn"] < ctx.caller_turns:
        ctx.doctor_change = None
        return
    if not same:
        ctx.doctor_change = {"practitioner_id": new_id, "turn": ctx.caller_turns}
    doctors = {p["id"]: p for p in await fhir.practitioners(ctx)}

    def who(pid: str) -> str:
        d = doctors.get(pid)
        return f"{d['name']}, {d['department']}" if d else "another doctor"

    raise ToolError(
        f"Not moved: that time is with {who(new_id)}, but the visit is with {who(old_id)}. Call "
        f"check_slots with practitioner_id '{old_id}' and offer those times. Only if the caller "
        "wants the other doctor: ask them to confirm the change of doctor, and after their yes "
        "call reschedule again with change_doctor true."
    )


async def handler(
    ctx: CallContext,
    patient_id: str,
    appointment_id: str,
    new_slot_id: str,
    change_doctor: bool = False,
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
    await _keep_the_doctor(ctx, old, new_slot_id, change_doctor)
    key = idempotency_key(
        ctx.journey.journey_id,
        "reschedule",
        {"appointment_id": appointment_id, "slot_id": new_slot_id},
    )
    new = await book(ctx, patient_id, new_slot_id, key, "reschedule")
    await fhir.cancel_appointment(ctx, appointment_id)
    return new | {"cancelled_appointment_id": appointment_id}
