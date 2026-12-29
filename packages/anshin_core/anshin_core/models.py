"""Shared Pydantic schemas. Source of truth is docs/CONTRACTS.md; apps/web/lib/types.ts mirrors
this.

If you change a shape here, change CONTRACTS.md and types.ts in the same PR.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from .journey.states import Actor, Channel, JourneyState, Urgency

__all__ = [
    "Actor",
    "Channel",
    "JourneyState",
    "Urgency",
    "Turn",
    "ToolProposal",
    "ToolResult",
    "StageTimings",
    "SafetySignal",
    "SafetyDecision",
    "Event",
    "EventType",
    "EVENT_TYPES",
]


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# Engine-level objects
# ---------------------------------------------------------------------------


class Turn(BaseModel):
    """One caller utterance (voice) or message (text) handed to the orchestrator."""

    call_id: str | None = None
    journey_id: str
    channel: Channel
    index: int
    text: str
    lang: Literal["kn", "hi", "en", "mixed"] = "mixed"
    is_final: bool = True
    keypad: str | None = None  # DTMF digit(s) if the caller pressed keys
    started_at: datetime = Field(default_factory=utcnow)


class ToolProposal(BaseModel):
    """What the LLM *proposes* (rule 1). Code decides whether it runs."""

    tool_call_id: str
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """What code decided. ``reason`` goes back to the LLM so it asks instead of guessing."""

    tool_call_id: str
    tool: str
    ok: bool
    ms: int = 0
    result: dict[str, Any] | None = None
    reason: str | None = None  # guard failure or error explanation, for the LLM
    holding_line_played: bool = False


class StageTimings(BaseModel):
    """Per-turn latency breakdown (budget: ~1.1 s target, 1.5 s max on p95)."""

    turn: int
    end_of_turn_ms: int | None = None
    transcript_ms: int | None = None
    safety_ms: int | None = None
    llm_first_sentence_ms: int | None = None
    filter_first_audio_ms: int | None = None
    total_ms: int | None = None
    budget_ms: int = 1500


class SafetySignal(BaseModel):
    source: Literal["keyword", "classifier", "voice_distress", "human_request"]
    urgency: Urgency
    detail: str = ""
    lang: str | None = None


class SafetyDecision(BaseModel):
    urgency: Urgency
    action: Literal[
        "continue",  # LOW
        "calm_and_offer_person",  # MEDIUM: slower, calmer voice, offer a person
        "transfer_front_desk",  # explicit request for a human
        "stop_and_transfer_nurse",  # HIGH: stop mid-sentence, pause bookings, nurse
    ]
    signals: list[SafetySignal] = Field(default_factory=list)
    rules_only: bool = False  # classifier was unavailable


# ---------------------------------------------------------------------------
# Live events (WebSocket /ws/dashboard and journey_event rows)
# ---------------------------------------------------------------------------

EventType = Literal[
    "system.heartbeat",
    "call.started",
    "call.ended",
    "turn.transcript",
    "turn.reply",
    "tool.proposed",
    "tool.result",
    "journey.state_changed",
    "urgency.changed",
    "escalation.created",
    "escalation.updated",
    "stage.timing",
    "whatsapp.message",
    "outbox.sent",
    "visit.notes",
]
EVENT_TYPES: tuple[str, ...] = EventType.__args__  # type: ignore[attr-defined]


class Event(BaseModel):
    """Envelope for every live event. ``payload`` shape depends on ``type`` (see below)."""

    type: EventType
    ts: datetime = Field(default_factory=utcnow)
    hospital_id: str
    journey_id: str | None = None
    call_id: str | None = None
    seq: int | None = None  # journey_event.seq once persisted
    channel: Channel | None = None
    actor: Actor | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


# Typed payloads (validate with PAYLOADS[type].model_validate(event.payload)).


class SystemHeartbeat(BaseModel):
    clients: int | None = None  # every 5 s
    hello: bool | None = None  # first message after connect


class CallStarted(BaseModel):
    channel: Channel
    lang: str
    room: str | None = None
    caller_masked: str


class CallEnded(BaseModel):
    duration_s: int
    outcome: Literal["booked", "escalated", "callback", "info", "abandoned", "rescheduled"]


class TurnTranscript(BaseModel):
    turn: int
    text: str
    lang: str
    final: bool = True
    translation_en: str | None = None  # dashboard convenience; optional


class TurnReply(BaseModel):
    turn: int
    text: str  # only what was actually spoken (barge-in drops the rest)
    interrupted: bool = False
    sources: list[str] = Field(default_factory=list)  # approved doc ids used
    translation_en: str | None = None


class ToolProposed(BaseModel):
    tool_call_id: str
    tool: str
    args: dict[str, Any]


class StateChanged(BaseModel):
    from_: JourneyState = Field(alias="from")
    to: JourneyState
    version: int
    actor: Actor = Actor.SYSTEM
    reason: str = ""

    model_config = {"populate_by_name": True}


class UrgencyChanged(BaseModel):
    from_: Urgency = Field(alias="from")
    to: Urgency
    reason: str = ""
    signals: list[SafetySignal] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class EscalationCreated(BaseModel):
    escalation_id: str
    urgency: Urgency
    target: Literal["duty_nurse", "front_desk"]
    summary: str


#: What an alarm was. Only the person who closes the case says it, never the engine.
AlarmVerdict = Literal["emergency", "worry", "misuse"]


class EscalationUpdated(BaseModel):
    """The handoff ladder (B-07). ``ringing``: who was rung just now."""

    escalation_id: str
    action: Literal[
        "ringing",
        "callback",  # the urgent callback opened (and people are rung again)
        "accepted",  # "I'll take this": a short grace time
        "waiting",  # the grace time runs
        "joined",
        "words",  # the caller said something: ``summary.said_while_waiting``
        "stopped",
        "closed",
    ]
    ringing: list[Literal["duty_nurse", "backup_nurse"]] = Field(default_factory=list)
    ladder_step: int
    urgency: Urgency
    target: Literal["duty_nurse", "front_desk"]
    callback_id: str | None = None
    summary: str


class WhatsAppMessage(BaseModel):
    direction: Literal["in", "out"]
    thread: str  # masked number
    body: str
    status: Literal["queued", "sent", "delivered", "read", "failed"]


class OutboxSent(BaseModel):
    outbox_id: str
    channel: Literal["whatsapp", "sms"]
    status: Literal["sent", "delivered", "read", "failed", "fallback"]
    fallback_of: str | None = None


MedicineTime = Literal["morning", "afternoon", "night"]


class Medicine(BaseModel):
    """One line of a doctor's visit notes (A5.1). Copied into reminders as typed."""

    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(default="", max_length=200)
    times: list[MedicineTime] = Field(min_length=1)
    days: int = Field(ge=1, le=90)


class VisitNotes(BaseModel):
    """Payload of ``visit.notes``: what the doctor wrote after the visit. The journey moves to
    FOLLOW_UP and the medicines become WhatsApp reminders in the patient's language."""

    doctor: str = Field(min_length=1, max_length=80)
    medicines: list[Medicine] = Field(min_length=1, max_length=10)
    note: str = Field(default="", max_length=500)
    start: date | None = None  # first reminder day (IST); code sets it to the save day
    staff: str | None = None


PAYLOADS: dict[str, type[BaseModel]] = {
    "system.heartbeat": SystemHeartbeat,
    "call.started": CallStarted,
    "call.ended": CallEnded,
    "turn.transcript": TurnTranscript,
    "turn.reply": TurnReply,
    "tool.proposed": ToolProposed,
    "tool.result": ToolResult,
    "journey.state_changed": StateChanged,
    "urgency.changed": UrgencyChanged,
    "escalation.created": EscalationCreated,
    "escalation.updated": EscalationUpdated,
    "stage.timing": StageTimings,
    "whatsapp.message": WhatsAppMessage,
    "outbox.sent": OutboxSent,
    "visit.notes": VisitNotes,
}


class DemoCode(BaseModel):
    """A verification code that the SMS mock "sent" (``/api/dashboard/demo-codes``)."""

    id: str
    code: str
    to_last4: str
    call_id: str | None = None  # null for a code of a WhatsApp chat
    expires_at: datetime


class ClinicHours(BaseModel):
    """0 = Monday. Times are ``HH:MM`` in the clinic's own time."""

    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class ClinicDoctor(BaseModel):
    """One doctor of a clinic's own list (the clinic setup page)."""

    name: str = Field(min_length=2, max_length=80)
    department: str = Field(min_length=2, max_length=80)
    hours: list[ClinicHours] = Field(min_length=1, max_length=20)
    minutes: int = Field(15, ge=5, le=120)
    languages: list[str] = Field(default=[], max_length=12)
    qualification: str = Field("", max_length=200)
    #: Anshin can choose this department from the reason of the visit (``visit_reason.py``)
    by_reason: bool = True
    slots_per_week: int = 0


class ClinicProblem(BaseModel):
    """A row that was not understood. ``row`` as Excel counts them; 0 = the whole sheet."""

    row: int
    text: str


class ClinicPreview(BaseModel):
    """What the uploaded sheet says. Nothing is saved until a person confirms it."""

    clinic_name: str | None = None
    doctors: list[ClinicDoctor] = []
    problems: list[ClinicProblem] = []


class ClinicSetup(BaseModel):
    clinic_name: str = Field(min_length=2, max_length=80)
    doctors: list[ClinicDoctor] = Field(min_length=1, max_length=50)
    staff: str = Field("front-desk-1", max_length=80)


class ClinicNow(BaseModel):
    """Who Anshin works for now. ``uploaded`` is false for the demo hospital."""

    name: str
    uploaded: bool
    doctors: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# LiveKit data topics (agent <-> browser)
# ---------------------------------------------------------------------------


class DtmfMessage(BaseModel):
    """Topic ``dtmf`` (browser -> agent). "0" = a person, please."""

    digit: str
    language: bool = False  # from the language buttons: never a digit of a code


class CaptionMessage(BaseModel):
    """Topic ``captions`` (agent -> browser). Partials about every second."""

    speaker: Literal["caller", "agent"]
    text: str
    final: bool = False


class AgentStatusMessage(BaseModel):
    """Topic ``agent_status`` (agent -> browser)."""

    voice: Literal["loading", "ready", "down"]
    llm: bool
    lang: Literal["kn", "hi", "en"] | None = None
    lang_locked: bool = False
    message: str | None = None


class HandoffMessage(BaseModel):
    """Topic ``handoff`` (api -> browser and agent), during an urgent case (B-07)."""

    state: Literal["ringing_nurse", "ringing_backup", "late", "joined", "closed"]


DATA_TOPICS: dict[str, type[BaseModel]] = {
    "dtmf": DtmfMessage,
    "captions": CaptionMessage,
    "agent_status": AgentStatusMessage,
    "handoff": HandoffMessage,
}
