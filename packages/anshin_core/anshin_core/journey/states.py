"""Enums shared by the whole engine. Kept dependency-free so everything can import them."""

from __future__ import annotations

from enum import StrEnum


class JourneyState(StrEnum):
    VERIFY_CALLER = "VERIFY_CALLER"
    COLLECT_DETAILS = "COLLECT_DETAILS"
    OFFER_AND_BOOK = "OFFER_AND_BOOK"
    CONFIRM_WHATSAPP = "CONFIRM_WHATSAPP"
    REMIND_RESCHEDULE = "REMIND_RESCHEDULE"
    QUEUE_VISIT_DAY = "QUEUE_VISIT_DAY"
    FOLLOW_UP = "FOLLOW_UP"
    ESCALATED = "ESCALATED"


#: The happy path, in order (used by the dashboard stepper).
HAPPY_PATH: tuple[JourneyState, ...] = (
    JourneyState.VERIFY_CALLER,
    JourneyState.COLLECT_DETAILS,
    JourneyState.OFFER_AND_BOOK,
    JourneyState.CONFIRM_WHATSAPP,
    JourneyState.REMIND_RESCHEDULE,
    JourneyState.QUEUE_VISIT_DAY,
    JourneyState.FOLLOW_UP,
)


class Urgency(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    @property
    def rank(self) -> int:
        return _URGENCY_RANK[self]

    @classmethod
    def max(cls, *values: Urgency) -> Urgency:
        return max(values, key=lambda u: u.rank) if values else cls.LOW


_URGENCY_RANK = {Urgency.LOW: 0, Urgency.MEDIUM: 1, Urgency.HIGH: 2}


class Actor(StrEnum):
    CALLER = "caller"  # patient or family member
    AGENT = "agent"  # the LLM-driven engine
    SYSTEM = "system"  # state machine, safety, schedulers
    STAFF = "staff"  # nurse / front desk (rule 3: people confirm)


class Channel(StrEnum):
    VOICE = "voice"
    WHATSAPP = "whatsapp"
    APP = "app"
    DASHBOARD = "dashboard"
    SMS = "sms"
