from __future__ import annotations

from typing import Any

import httpx

from ..config import get_settings
from ..llm.base import ToolSpec
from ..resilience.fallbacks import FallbackAction, on_booking_failure
from . import fhir
from .common import ToolError, spoken_label
from .context import CallContext
from .create_callback import open_ticket
from .guards import guard_book_slot as guard  # noqa: F401
from .idempotency import idempotency_key

HOLDING_LINE = "booking"

SPEC = ToolSpec(
    name="book_slot",
    description=(
        "Book a slot for a patient. Only after the caller chose one of the options from "
        "check_slots. Use the exact slot_id and patient_id from earlier tool results."
    ),
    parameters={
        "type": "object",
        "properties": {"patient_id": {"type": "string"}, "slot_id": {"type": "string"}},
        "required": ["patient_id", "slot_id"],
    },
)


async def booking_failed(ctx: CallContext, what: str, details: str) -> ToolError:
    """Count a booking-system failure. The second in a row opens a callback ticket and
    tells the LLM never to confirm (failure table: booking)."""
    ctx.booking_failures += 1
    action = on_booking_failure(
        consecutive_failures=ctx.booking_failures,
        max_failures=get_settings().booking_max_failures,
    )
    if action is FallbackAction.CALLBACK_NEVER_CONFIRM:
        ticket = await open_ticket(ctx, f"{what} failed twice", details, within_minutes=60)
        return ToolError(
            f"The booking system failed again. Callback ticket {ticket} was opened with the "
            "details. Tell the caller the front desk will call back within the hour. Do NOT "
            "say the appointment is booked."
        )
    return ToolError(f"The booking system did not respond. Try {what} once more.")


async def book(ctx: CallContext, patient_id: str, slot_id: str, key: str, what: str) -> dict:
    """POST the appointment (conditional create keyed by ``key``) and describe it."""
    details = f"patient {patient_id}, slot {slot_id}"
    try:
        r = await fhir.create_appointment(ctx, patient_id, slot_id, key)
    except httpx.HTTPError as exc:
        raise await booking_failed(ctx, what, f"{details}; {type(exc).__name__}") from exc
    if r.status_code == 409:
        raise ToolError(
            "That slot was just taken. Call check_slots again and offer the next options."
        )
    if r.status_code >= 500:
        raise await booking_failed(ctx, what, f"{details}; HTTP {r.status_code}")
    if r.status_code not in (200, 201):
        raise ToolError(f"Booking was rejected: {fhir.outcome_text(r)}")
    ctx.booking_failures = 0
    appt = fhir.appointment_from(r.json())
    doc = await fhir.practitioner(ctx, appt["practitioner_id"]) if appt["practitioner_id"] else None
    return {
        "appointment_id": appt["id"],
        "patient_id": patient_id,
        "start": appt["start"].isoformat(),
        "label": spoken_label(appt["start"], ctx.lang),
        "doctor": doc["name"] if doc else None,
        "department": doc["department"] if doc else None,
    }


async def handler(ctx: CallContext, patient_id: str, slot_id: str) -> dict[str, Any]:
    """Guards (state, verified, may book for, idempotency, slot free) ran already."""
    key = idempotency_key(
        ctx.journey.journey_id, "book_slot", {"patient_id": patient_id, "slot_id": slot_id}
    )
    return await book(ctx, patient_id, slot_id, key, "book_slot")
