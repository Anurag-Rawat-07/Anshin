"""Per-call context every guard and tool handler receives."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ..journey.machine import JourneySnapshot
from ..journey.states import Channel
from .idempotency import IdempotencyStore, InMemoryIdempotencyStore

#: async (slot_id) -> True if the slot is still free in FHIR, False if taken, raises on error
SlotFreeLookup = Callable[[str], Awaitable[bool]]


@dataclass
class CallContext:
    hospital_id: str
    journey: JourneySnapshot
    channel: Channel
    call_id: str | None = None
    lang: str = "kn"
    #: channel_identity.id of whoever is on the line (hashed number), if known
    caller_identity_id: str | None = None
    #: True only once verify_caller succeeded *in this call* (not a past call)
    caller_verified: bool = False
    #: patient the caller *is* (if the caller is a patient)
    caller_patient_id: str | None = None
    #: patient ids the caller may book for (family_link.can_book = true)
    can_book_for: frozenset[str] = frozenset()
    idempotency: IdempotencyStore = field(default_factory=InMemoryIdempotencyStore)
    slot_is_free: SlotFreeLookup | None = None
    #: consecutive FHIR booking failures in this call (2 -> callback, never confirm)
    booking_failures: int = 0
