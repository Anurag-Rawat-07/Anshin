"""Conversation state that must outlive one HTTP request (WhatsApp, patient app).

A voice call keeps its ``CallContext`` in memory for the whole call. Text channels build a
new context per message, so they save this state between messages (Redis, with a
time-to-live: an idle WhatsApp chat starts a new session and the caller verifies again,
because verification is "in this call / session", never from a past one).
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from .journey.machine import JourneySnapshot
from .journey.states import JourneyState, Urgency
from .llm.base import LLMMessage
from .tools.context import CallContext

SESSION_TTL_S = 30 * 60
MAX_HISTORY = 30  # LLM messages kept per session (trimmed at a user message)


class ConversationState(BaseModel):
    journey_id: str
    journey_persisted: bool = False
    journey_state: str = JourneyState.VERIFY_CALLER.value
    journey_urgency: str = Urgency.LOW.value
    journey_version: int = 1
    lang: str = "kn"
    caller_identity_id: str | None = None
    caller_known: bool = False
    caller_verified: bool = False
    caller_patient_id: str | None = None
    can_book_for: list[str] = Field(default_factory=list)
    reports_consent_for: list[str] = Field(default_factory=list)
    relations: dict[str, str] = Field(default_factory=dict)
    patient_id: str | None = None
    pending_otp: dict[str, str] | None = None
    pending_registration: dict[str, Any] | None = None
    visit_department: str | None = None
    doctor_change: dict[str, Any] | None = None
    slots_heard: dict[str, int] = Field(default_factory=dict)
    caller_turns: int = 0
    verify_attempts: int = 0
    booking_failures: int = 0
    case_id: str | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)

    @classmethod
    def from_ctx(cls, ctx: CallContext) -> ConversationState:
        j = ctx.journey
        return cls(
            journey_id=j.journey_id,
            journey_persisted=ctx.journey_persisted,
            journey_state=j.state.value,
            journey_urgency=j.urgency.value,
            journey_version=j.version,
            lang=ctx.lang,
            caller_identity_id=ctx.caller_identity_id,
            caller_known=ctx.caller_known,
            caller_verified=ctx.caller_verified,
            caller_patient_id=ctx.caller_patient_id,
            can_book_for=sorted(ctx.can_book_for),
            reports_consent_for=sorted(ctx.reports_consent_for),
            relations=dict(ctx.relations),
            patient_id=ctx.patient_id,
            pending_otp=ctx.pending_otp,
            pending_registration=ctx.pending_registration,
            visit_department=ctx.visit_department,
            doctor_change=ctx.doctor_change,
            slots_heard=dict(ctx.slots_heard),
            caller_turns=ctx.caller_turns,
            verify_attempts=ctx.verify_attempts,
            booking_failures=ctx.booking_failures,
            case_id=ctx.case_id,
            history=[m.model_dump(exclude_none=True) for m in trim_history(ctx.history)],
        )

    def apply(self, ctx: CallContext) -> None:
        """Restore into a fresh context. A persisted journey is reloaded by the caller
        (``refresh_journey``) because staff may have changed it in between."""
        ctx.journey = JourneySnapshot(
            journey_id=self.journey_id,
            state=JourneyState(self.journey_state),
            urgency=Urgency(self.journey_urgency),
            version=self.journey_version,
            lang=self.lang,
        )
        ctx.journey_persisted = self.journey_persisted
        ctx.journey_db_version = self.journey_version
        ctx.caller_identity_id = self.caller_identity_id
        ctx.caller_known = self.caller_known
        ctx.caller_verified = self.caller_verified
        ctx.caller_patient_id = self.caller_patient_id
        ctx.can_book_for = frozenset(self.can_book_for)
        ctx.reports_consent_for = frozenset(self.reports_consent_for)
        ctx.relations = dict(self.relations)
        ctx.patient_id = self.patient_id
        ctx.pending_otp = self.pending_otp
        ctx.pending_registration = self.pending_registration
        ctx.visit_department = self.visit_department
        ctx.doctor_change = self.doctor_change
        ctx.slots_heard = dict(self.slots_heard)
        ctx.caller_turns = self.caller_turns
        ctx.verify_attempts = self.verify_attempts
        ctx.booking_failures = self.booking_failures
        ctx.case_id = self.case_id
        ctx.history = [LLMMessage.model_validate(m) for m in self.history]
        ctx.session_started = True


def trim_history(messages: list[LLMMessage], limit: int = MAX_HISTORY) -> list[LLMMessage]:
    """Keep the last ``limit`` messages, starting at a user message so a tool result is
    never separated from the assistant message that asked for it."""
    if len(messages) <= limit:
        return list(messages)
    tail = messages[-limit:]
    for i, m in enumerate(tail):
        if m.role == "user":
            return tail[i:]
    return []


class InMemorySessionStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    async def get(self, key: str) -> ConversationState | None:
        raw = self._data.get(key)
        return ConversationState.model_validate_json(raw) if raw else None

    async def put(self, key: str, state: ConversationState) -> None:
        self._data[key] = state.model_dump_json()


class RedisSessionStore:
    def __init__(self, redis: Any, ttl_s: int = SESSION_TTL_S, prefix: str = "anshin:session:"):
        self.redis, self.ttl_s, self.prefix = redis, ttl_s, prefix

    async def get(self, key: str) -> ConversationState | None:
        raw = await self.redis.get(self.prefix + key)
        return ConversationState.model_validate(json.loads(raw)) if raw else None

    async def put(self, key: str, state: ConversationState) -> None:
        await self.redis.set(self.prefix + key, state.model_dump_json(), ex=self.ttl_s)
