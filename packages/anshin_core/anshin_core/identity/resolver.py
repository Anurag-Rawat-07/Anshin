"""Who is on the line: hashed number -> channel_identity -> patient + family links."""

from __future__ import annotations

from pydantic import BaseModel

from ..tools.context import CallContext
from .hashing import hash_identity


class ResolvedCaller(BaseModel):
    channel_identity_id: str | None
    known: bool
    patient_id: str | None = None  # the caller themself, if a patient
    can_book_for: list[str] = []  # family_link.can_book
    reports_consent_for: list[str] = []  # family_link.reports_consent
    #: patient id -> how the caller relates to that patient ("self", "son", ...)
    relations: dict[str, str] = {}
    needs_otp: bool = True  # unknown numbers get an OTP


async def resolve_caller(store, hospital_id: str, kind: str, raw_value: str) -> ResolvedCaller:
    """Look the number up by its hash (never the raw number). A WhatsApp number that is
    only on record as a phone number still counts, also when it has written to us before
    without being linked to a patient. Unknown -> ``known=False``, OTP needed.
    """
    kinds = [kind] + (["phone"] if kind == "whatsapp" else [])
    ident = None
    for k in kinds:
        found = await store.identity(hospital_id, k, hash_identity(k, raw_value))
        if found is not None and (ident is None or found.patient_id):
            ident = found
        if ident is not None and ident.patient_id:
            break
    return await _resolved(store, ident)


async def resolve_caller_hash(
    store, hospital_id: str, kind: str, value_hash: str | None
) -> ResolvedCaller:
    """Same, when only the hash is known (voice: the caller ID arrives pre-hashed)."""
    ident = await store.identity(hospital_id, kind, value_hash) if value_hash else None
    return await _resolved(store, ident)


async def _resolved(store, ident) -> ResolvedCaller:
    if ident is None or ident.patient_id is None:
        return ResolvedCaller(channel_identity_id=ident.id if ident else None, known=False)
    links = await store.family_links(ident.patient_id)
    return ResolvedCaller(
        channel_identity_id=ident.id,
        known=True,
        patient_id=ident.patient_id,
        can_book_for=[ident.patient_id] + [lk.patient_id for lk in links if lk.can_book],
        reports_consent_for=[lk.patient_id for lk in links if lk.reports_consent],
        relations={ident.patient_id: "self"} | {lk.patient_id: lk.relation for lk in links},
        needs_otp=False,
    )


def apply_caller(ctx: CallContext, caller: ResolvedCaller) -> None:
    """Copy what is known about the caller into the context. Not verified yet."""
    ctx.caller_identity_id = caller.channel_identity_id
    ctx.caller_known = caller.known
    ctx.caller_patient_id = caller.patient_id
    ctx.can_book_for = frozenset(caller.can_book_for)
    ctx.reports_consent_for = frozenset(caller.reports_consent_for)
    ctx.relations = dict(caller.relations)
    ctx.caller_verified = False
