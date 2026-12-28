from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .codes import check_code, send_code
from .common import ToolError, parse_date, store_of
from .context import CallContext

MAX_ATTEMPTS = 3

SPEC = ToolSpec(
    name="verify_caller",
    description=(
        "Verify the person on the line. Known number: method 'dob' with the patient's date "
        "of birth. Unknown number: method 'otp' with an empty value sends a 6-digit code "
        "to the patient's number on record; call again with the code the caller reads out."
    ),
    parameters={
        "type": "object",
        "properties": {
            "method": {"type": "string", "enum": ["dob", "otp"]},
            "value": {"type": "string", "description": "date of birth, or the OTP code"},
            "patient_id": {
                "type": "string",
                "description": (
                    "only for an OTP, or if lookup_patient returned it. For a date of birth "
                    "on a known number, leave it out: the caller and their family are checked."
                ),
            },
        },
        "required": ["method"],
    },
)


def _verified(ctx: CallContext, patient_id: str, first_name: str) -> dict[str, Any]:
    ctx.caller_verified = True
    ctx.patient_id = patient_id
    ctx.verify_attempts = 0
    ctx.pending_otp = None
    relation = ctx.relations.get(patient_id, "unknown")
    return {
        "verified": True,
        "patient_id": patient_id,
        "first_name": first_name,
        "caller_relation": relation,
        "caller_can_book": patient_id in ctx.can_book_for,
    }


def _fail(ctx: CallContext, reason: str) -> ToolError:
    ctx.verify_attempts += 1
    if ctx.verify_attempts >= MAX_ATTEMPTS:
        return ToolError(
            f"{reason} That was attempt {ctx.verify_attempts}; stop asking. Offer a callback "
            "from the front desk (create_callback)."
        )
    return ToolError(f"{reason} Ask the caller once more.")


async def _by_dob(ctx: CallContext, value: str, patient_id: str | None) -> dict[str, Any]:
    store = store_of(ctx)
    if not ctx.caller_known:
        raise ToolError(
            "This number is not on record, so a date of birth is not enough. Use the OTP: "
            "call lookup_patient to find the patient, then verify_caller with method 'otp' "
            "and an empty value."
        )
    candidates = list(ctx.relations)  # the caller and their linked family
    if patient_id:
        if patient_id not in candidates:
            raise ToolError(
                "This number is not linked to that patient. Ask how they are related, or "
                "verify with an OTP sent to the patient's own number."
            )
        candidates = [patient_id]
    dob = parse_date(value)
    if dob is None:
        raise ToolError("Could not read that date. Ask for the day, month and year of birth.")
    for pid in candidates:
        p = await store.patient(pid)
        if p and p.dob == dob:
            if ctx.caller_identity_id:
                await store.mark_identity_verified(ctx.caller_identity_id)
            return _verified(ctx, p.id, p.first_name)
    raise _fail(ctx, "That date of birth does not match our records.")


async def _send_otp(ctx: CallContext, patient_id: str | None) -> None:
    store = store_of(ctx)
    target = patient_id or ctx.caller_patient_id
    if target is None:
        raise ToolError(
            "I need to know which patient first. Ask for the patient's name and date of birth "
            "and call lookup_patient, then send the OTP with that patient_id."
        )
    p = await store.patient(target)
    if p is None or not p.phone:
        raise ToolError("No phone number on record for that patient. Offer a callback.")
    otp_id = await send_code(ctx, p.phone, target)
    ctx.pending_otp = {"otp_id": otp_id, "patient_id": target}
    # Not verified yet, so this is reported as a refusal: the journey must not advance.
    keypad = " (they may also type it on the keypad)" if ctx.keypad else ""
    raise ToolError(
        f"OTP sent by SMS to the number ending {p.phone[-4:]}. Ask the caller to read the "
        f"6-digit code{keypad}, then call verify_caller with method 'otp' and that code."
    )


async def _by_otp(ctx: CallContext, code: str) -> dict[str, Any]:
    if not ctx.pending_otp:
        if ctx.code_pending:
            raise ToolError(
                "This code is for the new patient. Call register_patient with it as code now."
            )
        raise ToolError("No OTP was sent in this call. Send one first (empty value).")
    subject = await check_code(ctx, ctx.pending_otp["otp_id"], code)
    if subject is None:
        raise _fail(ctx, "That code is wrong or has expired.")
    p = await store_of(ctx).patient(subject)
    ctx.can_book_for = ctx.can_book_for | {subject}
    ctx.relations.setdefault(subject, "verified by OTP")
    return _verified(ctx, subject, p.first_name if p else "")


async def handler(
    ctx: CallContext, method: str, value: str = "", patient_id: str | None = None
) -> dict[str, Any]:
    """Known number + DOB, or OTP to the patient's number. Sets ``ctx.caller_verified``.

    Verification is per call: a past call's verification never counts.
    """
    if ctx.verify_attempts >= MAX_ATTEMPTS:
        raise ToolError("Too many failed attempts in this call. Offer a callback instead.")
    if method == "dob":
        return await _by_dob(ctx, value, patient_id)
    if method == "otp":
        if not value.strip():
            await _send_otp(ctx, patient_id)
        return await _by_otp(ctx, value)
    raise ToolError("method must be 'dob' or 'otp'.")
