"""What the engine needs from the hospital database, as an interface.

``anshin_core`` has no database dependency: the api implements ``EngineStore`` with its
SQLAlchemy models (``services/api/app/engine_store.py``) and tests use ``InMemoryStore``.
The agent can plug in its own implementation later (A2.2). See DECISIONS #25.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any, Protocol

from .journey.machine import JourneySnapshot
from .journey.states import JourneyState, Urgency
from .rag.retrieve import Passage, pick


def digits_of(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def last_ten(phone: str) -> str:
    """'+91 98450 45567' and '09845045567' are the same number."""
    return digits_of(phone)[-10:]


@dataclass(frozen=True)
class PatientRecord:
    id: str
    name: str
    dob: date | None = None
    gender: str | None = None
    phone: str | None = None
    abha_number: str | None = None
    preferred_lang: str = "kn"

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name else ""

    def age(self, today: date) -> int | None:
        if not self.dob:
            return None
        before_birthday = (today.month, today.day) < (self.dob.month, self.dob.day)
        return today.year - self.dob.year - before_birthday


@dataclass(frozen=True)
class FamilyLinkRecord:
    caller_patient_id: str
    patient_id: str
    relation: str  # how the caller relates to the patient, e.g. "son"
    can_book: bool = False
    reports_consent: bool = False


@dataclass(frozen=True)
class IdentityRecord:
    id: str
    patient_id: str | None
    verified_at: datetime | None = None


@dataclass(frozen=True)
class HistoryLine:
    """One thing said on a journey (any channel), for continuing on another channel."""

    ts: datetime
    channel: str  # voice | whatsapp | ...
    speaker: str  # caller | agent
    text: str
    call_id: str | None = None


@dataclass(frozen=True)
class OutboxRow:
    hospital_id: str
    journey_id: str | None
    patient_id: str | None
    channel: str  # whatsapp | sms
    template: str
    body: str
    idempotency_key: str


class EngineStore(Protocol):
    async def hospital_name(self, hospital_id: str) -> str: ...
    async def identity(
        self, hospital_id: str, kind: str, value_hash: str
    ) -> IdentityRecord | None: ...
    async def mark_identity_verified(self, identity_id: str) -> None: ...
    async def link_identity(
        self, hospital_id: str, kind: str, value_hash: str, last4: str, patient_id: str
    ) -> IdentityRecord:
        """Link a hashed number to a patient. Only for a number the caller has proven.

        A number that already belongs to someone else is left alone, so check ``patient_id``
        on the result. Chat messages from the number move to the patient."""
        ...

    async def patient(self, patient_id: str) -> PatientRecord | None: ...
    async def find_patients(
        self,
        hospital_id: str,
        *,
        name: str | None = None,
        dob: date | None = None,
        abha_number: str | None = None,
        phone: str | None = None,
    ) -> list[PatientRecord]:
        """Every filter given must match. ``phone`` compares the last ten digits. A ``name``
        on its own is compared by whole words, because the stored names are encrypted."""
        ...

    async def save_abha(self, patient_id: str, abha_number: str) -> None:
        """Only for a number that ABDM has confirmed (``identity/abha.py``)."""
        ...

    async def family_links(self, caller_patient_id: str) -> list[FamilyLinkRecord]: ...
    async def open_journey(self, hospital_id: str, patient_id: str) -> JourneySnapshot | None: ...
    async def get_journey(self, journey_id: str) -> JourneySnapshot | None: ...
    async def create_journey(
        self, hospital_id: str, patient_id: str, lang: str | None
    ) -> JourneySnapshot: ...
    async def save_journey(self, snap: JourneySnapshot, expected_version: int) -> bool:
        """Optimistic lock: write only if the stored version is ``expected_version``."""
        ...

    async def create_callback(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        reason: str,
        details: str,
        due_at: datetime,
        phone: str | None = None,
    ) -> str:
        """``phone``: the number to call, for somebody who is not on record. A second
        ``URGENT`` ticket for the same case is the same ticket (B-07)."""
        ...

    async def create_escalation(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        urgency: str,
        target: str,
        reason: str,
        summary: dict[str, Any],
        phone: str | None = None,
    ) -> str:
        """A case in the nurse queue. ``journey_id`` is None for a caller who is not
        identified. An urgent case starts the handoff ladder (``handoff/ladder.py``).
        ``phone``: the number that called. It is kept only without a journey; earlier alarms
        from the same number are found by a keyed hash."""
        ...

    async def case_closed(self, escalation_id: str) -> bool:
        """Staff have closed the case."""
        ...

    async def enqueue_outbox(self, row: OutboxRow) -> tuple[str, bool]:
        """Insert unless the idempotency key exists. Returns ``(outbox_id, created)``."""
        ...

    async def journey_history(self, journey_id: str, limit: int = 10) -> list[HistoryLine]:
        """The last ``limit`` lines said on the journey (transcripts, replies, chats),
        oldest first."""
        ...

    async def search_docs(
        self, hospital_id: str, query: str, lang: str, k: int = 2, min_score: float = 0.8
    ) -> list[Passage]:
        """Approved passages for ``query`` (RAG). Raises ``DocsNotReady`` while loading."""
        ...


def _id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


@dataclass
class InMemoryStore:
    """For tests and local experiments. Same behaviour as the SQL store, no database."""

    patients: dict[str, PatientRecord] = field(default_factory=dict)
    identities: dict[tuple[str, str], IdentityRecord] = field(default_factory=dict)
    links: list[FamilyLinkRecord] = field(default_factory=list)
    journeys: dict[str, tuple[str, JourneySnapshot, bool]] = field(default_factory=dict)
    callbacks: dict[str, dict[str, Any]] = field(default_factory=dict)
    escalations: dict[str, dict[str, Any]] = field(default_factory=dict)
    outbox: dict[str, tuple[str, OutboxRow]] = field(default_factory=dict)
    history: dict[str, list[HistoryLine]] = field(default_factory=dict)
    #: (doc_id, lang, title, text) for search_docs: a naive word-overlap score
    docs: list[tuple[str, str, str, str]] = field(default_factory=list)
    verified: set[str] = field(default_factory=set)
    name: str = "Anshin Demo Hospital"

    async def hospital_name(self, hospital_id: str) -> str:
        return self.name

    async def identity(self, hospital_id: str, kind: str, value_hash: str) -> IdentityRecord | None:
        return self.identities.get((kind, value_hash))

    async def mark_identity_verified(self, identity_id: str) -> None:
        self.verified.add(identity_id)

    async def link_identity(
        self, hospital_id: str, kind: str, value_hash: str, last4: str, patient_id: str
    ) -> IdentityRecord:
        row = self.identities.get((kind, value_hash)) or IdentityRecord(_id("ci"), None)
        if row.patient_id is None:
            row = replace(row, patient_id=patient_id, verified_at=datetime.now(UTC))
            self.identities[(kind, value_hash)] = row
        return row

    async def patient(self, patient_id: str) -> PatientRecord | None:
        return self.patients.get(patient_id)

    async def find_patients(
        self,
        hospital_id: str,
        *,
        name: str | None = None,
        dob: date | None = None,
        abha_number: str | None = None,
        phone: str | None = None,
    ) -> list[PatientRecord]:
        out = list(self.patients.values())
        if phone:
            out = [p for p in out if p.phone and last_ten(p.phone) == last_ten(phone)]
        if name:
            out = [p for p in out if name.lower() in p.name.lower()]
        if dob:
            out = [p for p in out if p.dob == dob]
        if abha_number:
            want = digits_of(abha_number)
            out = [p for p in out if want and digits_of(p.abha_number or "") == want]
        return out

    async def save_abha(self, patient_id: str, abha_number: str) -> None:
        self.patients[patient_id] = replace(self.patients[patient_id], abha_number=abha_number)

    async def family_links(self, caller_patient_id: str) -> list[FamilyLinkRecord]:
        return [link for link in self.links if link.caller_patient_id == caller_patient_id]

    async def open_journey(self, hospital_id: str, patient_id: str) -> JourneySnapshot | None:
        for pid, snap, active in self.journeys.values():
            if pid == patient_id and active:
                return snap
        return None

    async def get_journey(self, journey_id: str) -> JourneySnapshot | None:
        row = self.journeys.get(journey_id)
        return row[1] if row else None

    async def create_journey(
        self, hospital_id: str, patient_id: str, lang: str | None
    ) -> JourneySnapshot:
        snap = JourneySnapshot(journey_id=_id("jrn"), lang=lang)
        self.journeys[snap.journey_id] = (patient_id, snap, True)
        return snap

    async def save_journey(self, snap: JourneySnapshot, expected_version: int) -> bool:
        pid, current, active = self.journeys[snap.journey_id]
        if current.version != expected_version:
            return False
        self.journeys[snap.journey_id] = (pid, snap, active)
        return True

    async def create_callback(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        reason: str,
        details: str,
        due_at: datetime,
        phone: str | None = None,
    ) -> str:
        tid = _id("cb")
        self.callbacks[tid] = {
            "journey_id": journey_id,
            "reason": reason,
            "details": details,
            "phone": phone,
        }
        return tid

    async def create_escalation(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        urgency: str,
        target: str,
        reason: str,
        summary: dict[str, Any],
        phone: str | None = None,
    ) -> str:
        if journey_id is not None and journey_id not in self.journeys:
            raise LookupError(f"journey {journey_id} not found")
        eid = _id("esc")
        self.escalations[eid] = {
            "journey_id": journey_id,
            "urgency": urgency,
            "target": target,
            "summary": summary,
            "phone": phone,
            "status": "open",
        }
        return eid

    async def case_closed(self, escalation_id: str) -> bool:
        return self.escalations[escalation_id]["status"] == "closed"

    async def enqueue_outbox(self, row: OutboxRow) -> tuple[str, bool]:
        if row.idempotency_key in self.outbox:
            return self.outbox[row.idempotency_key][0], False
        oid = _id("obx")
        self.outbox[row.idempotency_key] = (oid, row)
        return oid, True

    async def journey_history(self, journey_id: str, limit: int = 10) -> list[HistoryLine]:
        return self.history.get(journey_id, [])[-limit:]

    async def search_docs(
        self, hospital_id: str, query: str, lang: str, k: int = 2, min_score: float = 0.8
    ) -> list[Passage]:
        words = {w.strip("?.,!").lower() for w in query.split() if len(w) > 3}
        found = []
        for doc_id, dlang, title, text in self.docs:
            hits = sum(w in text.lower() for w in words)
            score = 0.7 + 0.3 * hits / max(len(words), 1) if hits else 0.0
            found.append(Passage(doc_id=doc_id, lang=dlang, title=title, text=text, score=score))
        return pick(found, lang, k, min_score)

    # ---- test helpers
    def add_journey(
        self,
        patient_id: str,
        state: JourneyState = JourneyState.VERIFY_CALLER,
        urgency: Urgency = Urgency.LOW,
        journey_id: str | None = None,
    ) -> JourneySnapshot:
        snap = replace(
            JourneySnapshot(journey_id=journey_id or _id("jrn")), state=state, urgency=urgency
        )
        self.journeys[snap.journey_id] = (patient_id, snap, True)
        return snap
