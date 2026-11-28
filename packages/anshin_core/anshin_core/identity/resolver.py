"""Resolve who is calling: channel identity -> patient + family links."""

from __future__ import annotations

from pydantic import BaseModel


class ResolvedCaller(BaseModel):
    channel_identity_id: str | None
    known: bool
    patient_id: str | None = None  # the caller themself, if a patient
    can_book_for: list[str] = []  # family_link.can_book
    reports_consent_for: list[str] = []  # family_link.reports_consent
    needs_otp: bool = True  # unknown numbers and report requests get an OTP


async def resolve_caller(session, hospital_id: str, kind: str, raw_value: str) -> ResolvedCaller:
    """TODO(anurag): hash_identity(kind, raw_value) -> channel_identity row (scoped by
    hospital_id) -> patient + family_link rows. Unknown -> known=False, needs_otp=True.
    WhatsApp must pick up exactly where the call stopped: use the same patient's open
    journey regardless of channel.
    """
    raise NotImplementedError("TODO(anurag): caller resolution")
