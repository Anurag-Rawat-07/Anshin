"""Checks code runs before a proposed tool executes (rule 2: code decides).

``book_slot(patient, slot)`` must pass, in order (cheap checks first, network last):
  1. current journey state allows the tool
  2. caller verified *in this call*
  3. caller may book for this patient (self, or ``family_link.can_book``)
  4. not a repeat (idempotency key) -> return the earlier result instead of re-running
  5. the caller can have chosen this time: ``check_slots`` returned it in an earlier turn
  6. slot still free in FHIR

``reschedule`` has the same checks.

A failed check returns a ``reason`` that goes back to the LLM so it asks a question
instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..journey.machine import tool_denial_reason
from .context import CallContext
from .idempotency import idempotency_key


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    reason: str | None = None
    #: set when the call is a repeat; the caller returns this instead of running the tool
    duplicate_result: dict[str, Any] | None = None
    idempotency_key: str | None = None

    @classmethod
    def deny(cls, reason: str) -> GuardResult:
        return cls(ok=False, reason=reason)


def check_state(ctx: CallContext, tool: str) -> GuardResult:
    reason = tool_denial_reason(ctx.journey.state, tool)
    return GuardResult.deny(reason) if reason else GuardResult(ok=True)


def check_verified(ctx: CallContext) -> GuardResult:
    if ctx.caller_verified:
        return GuardResult(ok=True)
    return GuardResult.deny(
        "Caller is not verified in this call. Ask for the OTP or the patient's date of "
        "birth and call verify_caller first."
    )


def check_can_book_for(ctx: CallContext, patient_id: str) -> GuardResult:
    if patient_id == ctx.caller_patient_id or patient_id in ctx.can_book_for:
        return GuardResult(ok=True)
    return GuardResult.deny(
        "This caller is not linked to that patient for bookings. Ask how they are related, "
        "or offer to have the front desk call the patient."
    )


def check_reports_for(ctx: CallContext, patient_id: str) -> GuardResult:
    """Being allowed to book for somebody is not consent to hear about their reports."""
    if patient_id == ctx.caller_patient_id or patient_id in ctx.reports_consent_for:
        return GuardResult(ok=True)
    return GuardResult.deny(
        "This caller may not ask about that patient's reports. The caller was told that reports "
        "are only for the patient. Never say or hint whether there is a report."
    )


async def check_idempotent(ctx: CallContext, tool: str, args: dict[str, Any]) -> GuardResult:
    key = idempotency_key(ctx.journey.journey_id, tool, args)
    previous = await ctx.idempotency.get(key)
    if previous is not None:
        return GuardResult(ok=True, duplicate_result=previous, idempotency_key=key)
    return GuardResult(ok=True, idempotency_key=key)


def check_caller_chose(ctx: CallContext, slot_id: str) -> GuardResult:
    """The LLM may not look for times and take one in the same turn: the caller has not heard
    them yet. (The call lab: a caller asked to cancel, and the visit was moved to another day.)"""
    if ctx.slots_heard.get(slot_id, ctx.caller_turns) < ctx.caller_turns:
        return GuardResult(ok=True)
    return GuardResult.deny(
        "Nothing was booked or moved: the caller has not chosen this time. Say the times that "
        "check_slots returned, ask which one they want, and call this only after their answer. "
        "If they did not ask for a new time, do not look for one."
    )


async def _fhir_slot_is_free(ctx: CallContext, slot_id: str) -> bool:
    from . import fhir  # local import: fhir -> common -> context, no cycle at import time

    status = await fhir.slot_status(ctx, slot_id)
    if status is None:
        raise LookupError(slot_id)
    return status == "free"


async def check_slot_free(ctx: CallContext, slot_id: str) -> GuardResult:
    lookup = ctx.slot_is_free or (lambda sid: _fhir_slot_is_free(ctx, sid))
    try:
        free = await lookup(slot_id)
    except LookupError:
        return GuardResult.deny(
            f"There is no slot '{slot_id}'. Use a slot_id exactly as check_slots returned it."
        )
    except Exception:  # noqa: BLE001 - FHIR down or slow: deny, never crash
        return GuardResult.deny("Slot availability cannot be checked right now.")
    if free:
        return GuardResult(ok=True)
    return GuardResult.deny(
        "That slot was just taken. Call check_slots again and offer the caller the next options."
    )


async def guard_book_slot(ctx: CallContext, patient_id: str, slot_id: str) -> GuardResult:
    """All book_slot checks, in order. First failure wins."""
    for sync_check in (
        lambda: check_state(ctx, "book_slot"),
        lambda: check_verified(ctx),
        lambda: check_can_book_for(ctx, patient_id),
    ):
        res = sync_check()
        if not res.ok:
            return res
    idem = await check_idempotent(ctx, "book_slot", {"patient_id": patient_id, "slot_id": slot_id})
    if idem.duplicate_result is not None:
        return idem
    chosen = check_caller_chose(ctx, slot_id)
    if not chosen.ok:
        return chosen
    slot = await check_slot_free(ctx, slot_id)
    if not slot.ok:
        return slot
    return GuardResult(ok=True, idempotency_key=idem.idempotency_key)


async def guard_reschedule(
    ctx: CallContext,
    patient_id: str,
    appointment_id: str,
    new_slot_id: str,
    change_doctor: bool = False,
) -> GuardResult:
    """Same checks as booking, keyed on the appointment being moved. The tool itself checks
    that the visit stays with the same doctor (it reads the appointment anyway)."""
    for res in (
        check_state(ctx, "reschedule"),
        check_verified(ctx),
        check_can_book_for(ctx, patient_id),
    ):
        if not res.ok:
            return res
    idem = await check_idempotent(
        ctx, "reschedule", {"appointment_id": appointment_id, "slot_id": new_slot_id}
    )
    if idem.duplicate_result is not None:
        return idem
    chosen = check_caller_chose(ctx, new_slot_id)
    if not chosen.ok:
        return chosen
    slot = await check_slot_free(ctx, new_slot_id)
    return slot if not slot.ok else GuardResult(ok=True, idempotency_key=idem.idempotency_key)
