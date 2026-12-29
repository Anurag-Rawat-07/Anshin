"""Database tables. Every row carries ``hospital_id`` (multi-tenant from day 0).

Append-only tables (``journey_event``, ``audit_log``) are protected by a trigger in the
initial migration: UPDATE/DELETE raise. Hash chaining is future scope.

Mock-system tables (``mock_*``) back the FHIR/queue mocks; a real hospital system
replaces them by changing ``FHIR_BASE_URL``.

What says who somebody is, or what they said, is in ``Sealed...`` columns (``crypto.py``): the
database holds it encrypted, and SQL cannot compare or sort it.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .crypto import SealedDate, SealedJSON, SealedText, key_id, search_codes

EMBED_DIM = 384
#: the fields of a patient that a search can use
SEARCHED = ("name", "dob", "phone", "abha_number")


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _hid() -> Mapped[str]:
    return mapped_column(String(40), ForeignKey("hospital.id"), index=True, nullable=False)


class Hospital(Base):
    __tablename__ = "hospital"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    meta: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = _now()


class Patient(Base):
    """Add and change a patient through the object: only then the search codes follow. An
    ``insert(Patient)`` has to give them, and ``update(Patient)`` must not touch ``SEARCHED``."""

    __tablename__ = "patient"
    __table_args__ = (Index("ix_patient_codes", "codes", postgresql_using="gin"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    name: Mapped[str] = mapped_column(SealedText)
    gender: Mapped[str | None] = mapped_column(String(20))
    dob: Mapped[date | None] = mapped_column(SealedDate)
    preferred_lang: Mapped[str] = mapped_column(String(8), default="kn")
    phone: Mapped[str | None] = mapped_column(SealedText)
    abha_number: Mapped[str | None] = mapped_column(SealedText)
    medicines: Mapped[list[Any]] = mapped_column(SealedJSON, default=list)
    #: what a search compares instead of the values (``crypto.search_codes``)
    codes: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list, server_default="{}")
    #: the key behind ``codes``; empty = PII_KEY was not set
    key_id: Mapped[str | None] = mapped_column(String(8), default=key_id)
    #: conditional create (FHIR ``If-None-Exist``), so a retry never makes a second patient
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = _now()

    def renew_codes(self) -> None:
        self.codes = search_codes(**{f: getattr(self, f) for f in SEARCHED})
        self.key_id = key_id()


@event.listens_for(Patient, "before_insert")
@event.listens_for(Patient, "before_update")
def _renew_codes(_mapper: Any, _connection: Any, p: Patient) -> None:
    p.renew_codes()


class ChannelIdentity(Base):
    """Hashed phone / WhatsApp / app login / ABHA. ``verified_at`` set after DOB/OTP check.
    ``patient_id`` is empty while a number that wrote to us is not on record."""

    __tablename__ = "channel_identity"
    __table_args__ = (UniqueConstraint("hospital_id", "kind", "value_hash"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patient.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # phone | whatsapp | app | abha
    value_hash: Mapped[str] = mapped_column(String(64))
    #: the key behind ``value_hash``; empty = PII_KEY was not set
    key_id: Mapped[str | None] = mapped_column(String(8), default=key_id)
    last4: Mapped[str] = mapped_column(String(4))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class FamilyLink(Base):
    __tablename__ = "family_link"
    __table_args__ = (UniqueConstraint("hospital_id", "caller_patient_id", "patient_id"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    caller_patient_id: Mapped[str] = mapped_column(ForeignKey("patient.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.id"), index=True)
    relation: Mapped[str] = mapped_column(String(32))
    can_book: Mapped[bool] = mapped_column(Boolean, default=False)
    reports_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _now()


class Journey(Base):
    """One active journey per patient (partial unique index), one state at a time."""

    __tablename__ = "journey"
    __table_args__ = (
        Index(
            "uq_journey_active_patient",
            "hospital_id",
            "patient_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.id"), index=True)
    state: Mapped[str] = mapped_column(String(32), default="VERIFY_CALLER")
    urgency: Mapped[str] = mapped_column(String(8), default="LOW")
    version: Mapped[int] = mapped_column(Integer, default=1)  # optimistic locking
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    #: caller's language, fixed once per call (kn | hi | en); STT uses it for every turn
    lang: Mapped[str | None] = mapped_column(String(8))
    summary: Mapped[str | None] = mapped_column(SealedText)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class JourneyEvent(Base):
    """Append-only. ``seq`` is per journey, gap-free."""

    __tablename__ = "journey_event"
    __table_args__ = (UniqueConstraint("journey_id", "seq"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    hospital_id: Mapped[str] = _hid()
    journey_id: Mapped[str] = mapped_column(ForeignKey("journey.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    call_id: Mapped[str | None] = mapped_column(String(40), index=True)
    channel: Mapped[str] = mapped_column(String(16))
    actor: Mapped[str] = mapped_column(String(16))
    type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(SealedJSON, default=dict)
    created_at: Mapped[datetime] = _now()


class Call(Base):
    __tablename__ = "call"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    journey_id: Mapped[str | None] = mapped_column(ForeignKey("journey.id"), index=True)
    channel: Mapped[str] = mapped_column(String(16), default="voice")
    lang: Mapped[str] = mapped_column(String(8), default="kn")
    room: Mapped[str | None] = mapped_column(String(100))
    caller_patient_id: Mapped[str | None] = mapped_column(ForeignKey("patient.id"))
    caller_relation: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="live")  # live | ended
    outcome: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime] = _now()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_s: Mapped[int | None] = mapped_column(Integer)


class TurnTiming(Base):
    __tablename__ = "turn_timing"
    __table_args__ = (UniqueConstraint("call_id", "turn"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    hospital_id: Mapped[str] = _hid()
    call_id: Mapped[str] = mapped_column(ForeignKey("call.id"), index=True)
    turn: Mapped[int] = mapped_column(Integer)
    end_of_turn_ms: Mapped[int | None] = mapped_column(Integer)
    transcript_ms: Mapped[int | None] = mapped_column(Integer)
    safety_ms: Mapped[int | None] = mapped_column(Integer)
    llm_first_sentence_ms: Mapped[int | None] = mapped_column(Integer)
    filter_first_audio_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)
    budget_ms: Mapped[int] = mapped_column(Integer, default=1500)
    created_at: Mapped[datetime] = _now()


class Escalation(Base):
    __tablename__ = "escalation"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    #: empty for a caller who was not identified yet
    journey_id: Mapped[str | None] = mapped_column(ForeignKey("journey.id"), index=True)
    call_id: Mapped[str | None] = mapped_column(ForeignKey("call.id"), index=True)
    urgency: Mapped[str] = mapped_column(String(8))
    target: Mapped[str] = mapped_column(String(16), default="duty_nurse")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|accepted|closed
    reason: Mapped[str] = mapped_column(SealedText, default="")
    summary: Mapped[dict[str, Any]] = mapped_column(SealedJSON, default=dict)
    accepted_by: Mapped[str | None] = mapped_column(String(80))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # --- handoff ladder (B-07, app/handoff_ladder.py)
    #: when the ringing began; empty = never on the ladder (front desk, all seeded rows)
    ringing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ladder_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: when the worker looks at it next; empty = not ringing now
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    #: [{to, first_at, last_at, times}]
    rung_to: Mapped[list[Any]] = mapped_column(default=list, server_default="[]")
    #: a person was in the call
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: the caller's own number until the callback ticket has it, or the case is closed
    caller_number: Mapped[str | None] = mapped_column(SealedText)
    # --- misuse (DECISIONS 67)
    #: what it was, said by the person who closed the case: emergency | worry | misuse
    verdict: Mapped[str | None] = mapped_column(String(16))
    #: keyed hash of the number that called, to find its earlier alarms without keeping the number
    caller_code: Mapped[str | None] = mapped_column(String(32), index=True)
    created_at: Mapped[datetime] = _now()


class CallbackTicket(Base):
    __tablename__ = "callback_ticket"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    journey_id: Mapped[str | None] = mapped_column(ForeignKey("journey.id"), index=True)
    call_id: Mapped[str | None] = mapped_column(ForeignKey("call.id"))
    reason: Mapped[str] = mapped_column(SealedText)
    details: Mapped[str] = mapped_column(SealedText, default="")
    status: Mapped[str] = mapped_column(String(16), default="open")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: the urgent callback of this case: one per case
    escalation_id: Mapped[str | None] = mapped_column(ForeignKey("escalation.id"), unique=True)
    #: the number they called from, only while the ticket is open
    phone: Mapped[str | None] = mapped_column(SealedText)
    created_at: Mapped[datetime] = _now()


class Outbox(Base):
    """Every outgoing WhatsApp/SMS. Unique idempotency key -> never sent twice."""

    __tablename__ = "outbox"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    journey_id: Mapped[str | None] = mapped_column(ForeignKey("journey.id"), index=True)
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patient.id"))
    channel: Mapped[str] = mapped_column(String(16))  # whatsapp | sms
    template: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(SealedText)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)
    fallback_of: Mapped[str | None] = mapped_column(String(40))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    #: where to send it when the recipient is not a patient on record. Emptied once it is sent
    to_address: Mapped[str | None] = mapped_column(SealedText)
    #: Meta's message id, for its delivery statuses
    provider_message_id: Mapped[str | None] = mapped_column(String(200), index=True)
    created_at: Mapped[datetime] = _now()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SimMessage(Base):
    """What the simulated WhatsApp inbox / SMS log shows (demo only). A message from a number
    that is not on record has an ``identity_id`` and no patient, until the number is linked."""

    __tablename__ = "sim_message"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    hospital_id: Mapped[str] = _hid()
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patient.id"), index=True)
    identity_id: Mapped[str | None] = mapped_column(ForeignKey("channel_identity.id"), index=True)
    channel: Mapped[str] = mapped_column(String(16), default="whatsapp")  # whatsapp | sms
    direction: Mapped[str] = mapped_column(String(4))  # in | out
    body: Mapped[str] = mapped_column(SealedText)
    status: Mapped[str] = mapped_column(String(16), default="sent")
    outbox_id: Mapped[str | None] = mapped_column(String(40))
    seed_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = _now()


class AuditLog(Base):
    """Append-only, simple rows (no hash chain)."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    hospital_id: Mapped[str] = _hid()
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(80))
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[str] = mapped_column(String(80))
    detail: Mapped[dict[str, Any]] = mapped_column(default=dict)
    created_at: Mapped[datetime] = _now()


class DocChunk(Base):
    __tablename__ = "doc_chunk"
    __table_args__ = (UniqueConstraint("hospital_id", "doc_id", "chunk_index"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    hospital_id: Mapped[str] = _hid()
    doc_id: Mapped[str] = mapped_column(String(120))
    lang: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))
    created_at: Mapped[datetime] = _now()


# ----- Mock hospital systems (FHIR R4-shaped API is generated from these) -----


class MockPractitioner(Base):
    __tablename__ = "mock_practitioner"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    name: Mapped[str] = mapped_column(String(200))
    gender: Mapped[str] = mapped_column(String(16))
    department: Mapped[str] = mapped_column(String(80))
    languages: Mapped[list[Any]] = mapped_column(default=list)
    qualification: Mapped[str] = mapped_column(String(200), default="")
    #: false: not offered any more, but the visits already booked keep their doctor
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class MockSlot(Base):
    __tablename__ = "mock_slot"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("mock_practitioner.id"), index=True)
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="free")  # free | busy


class MockAppointment(Base):
    __tablename__ = "mock_appointment"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.id"), index=True)
    practitioner_id: Mapped[str] = mapped_column(ForeignKey("mock_practitioner.id"))
    slot_id: Mapped[str | None] = mapped_column(ForeignKey("mock_slot.id"))
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="booked")  # booked|cancelled|fulfilled
    reason: Mapped[str] = mapped_column(SealedText, default="")
    queue_token: Mapped[int | None] = mapped_column(Integer)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = _now()


class MockDiagnosticReport(Base):
    """Only whether a report is ready. There is no column for a result on purpose, so no code
    path can leak one."""

    __tablename__ = "mock_diagnostic_report"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    hospital_id: Mapped[str] = _hid()
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient.id"), index=True)
    test_name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16))  # FHIR: registered | final
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
