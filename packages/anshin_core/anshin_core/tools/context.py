"""Per-call context every guard and tool handler receives."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..journey.machine import JourneySnapshot
from ..journey.states import Channel
from .idempotency import IdempotencyStore, InMemoryIdempotencyStore

if TYPE_CHECKING:
    import httpx

    from ..llm.base import LLMMessage
    from ..store import EngineStore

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
    #: the number the caller is using now, when the channel knows it (WhatsApp). Proven, but
    #: never saved with the session
    caller_phone: str | None = None
    #: the number is on record (a known patient's phone / WhatsApp)
    caller_known: bool = False
    #: True only once verify_caller succeeded *in this call* (not a past call)
    caller_verified: bool = False
    #: patient the caller *is* (if the caller is a patient)
    caller_patient_id: str | None = None
    #: patient ids the caller may book for (family_link.can_book = true)
    can_book_for: frozenset[str] = frozenset()
    #: patient ids whose report status the caller may hear (family_link.reports_consent)
    reports_consent_for: frozenset[str] = frozenset()
    #: patient id -> how that patient relates to the caller ("mother", "self", ...)
    relations: dict[str, str] = field(default_factory=dict)
    #: the patient this conversation is about (set by verify_caller or register_patient)
    patient_id: str | None = None
    idempotency: IdempotencyStore = field(default_factory=InMemoryIdempotencyStore)
    slot_is_free: SlotFreeLookup | None = None
    #: approved documents used in the current turn (turn.reply ``sources``)
    turn_sources: list[str] = field(default_factory=list)
    #: the "one moment" holding line was already said in this turn
    turn_holding_said: bool = False
    #: safety classifier (default: the safety service); tests inject a fake
    classify: Any = None
    #: consecutive FHIR booking failures in this call (2 -> callback, never confirm)
    booking_failures: int = 0
    verify_attempts: int = 0
    #: slot options from the last check_slots result (for the keypad when STT fails)
    offered: list[dict[str, Any]] = field(default_factory=list)
    #: which of ``offered`` the keypad prompt is offering now
    offer_index: int = 0
    #: slot_id -> the caller's turn in which check_slots first returned it. The caller can only
    #: have chosen a time that they heard in an earlier turn (guards.check_caller_chose)
    slots_heard: dict[str, int] = field(default_factory=dict)
    #: a keypad prompt was spoken, so digits 1/2 now answer it
    keypad_open: bool = False
    #: {"otp_id", "patient_id"} while an OTP is waiting to be read back
    pending_otp: dict[str, str] | None = None
    #: {"details", "turn"} while a new patient's details wait for the caller's yes; then also
    #: {"otp_id", "sent"} while they wait for the code, and "proven" once it was right
    pending_registration: dict[str, Any] | None = None
    #: the caller's keypad reaches us (browser calls), so a code can be typed
    keypad: bool = False
    #: the department this visit is for, from the last check_slots
    visit_department: str | None = None
    #: {"practitioner_id", "turn"}: moving a visit to this other doctor was refused then
    doctor_change: dict[str, Any] | None = None
    #: the last call from this number stopped in the middle, and the greeting said so
    #: (journey/unfinished.py)
    calls_again: bool = False
    #: how many turns the caller has had in this call or chat
    caller_turns: int = 0
    #: the case that staff have for this caller (``escalate``)
    case_id: str | None = None
    #: set by a tool: code says this line and the turn ends, so the LLM cannot reword it
    closing_line: str | None = None
    #: the visit that was booked or moved in this turn (the tool's result, and "sent" once the
    #: confirmation is on its way): if the LLM then fails, code tells the caller
    turn_booking: dict[str, Any] | None = None

    # ---- wiring (set by the channel adapter; all optional so tests stay small)
    store: EngineStore | None = None
    redis: Any = None
    #: shared HTTP client for FHIR / queue / SMS / paging mocks (tests inject a transport)
    http: httpx.AsyncClient | None = None
    session_id: str | None = None
    #: False while the journey is provisional (caller not identified yet): nothing about
    #: it is written to the database
    journey_persisted: bool = False
    journey_db_version: int = 1
    history: list[LLMMessage] = field(default_factory=list)
    session_started: bool = False

    @property
    def code_pending(self) -> bool:
        """A code was sent by SMS and the caller has not given it yet."""
        return bool(self.pending_otp or (self.pending_registration or {}).get("otp_id"))
