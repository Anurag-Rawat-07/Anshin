"""Build the summary a nurse reads in the 5 seconds before picking up."""

from __future__ import annotations

from pydantic import BaseModel

STATE_DOING = {
    "VERIFY_CALLER": "checking who is calling",
    "COLLECT_DETAILS": "collecting what the patient needs",
    "OFFER_AND_BOOK": "offering and booking a slot",
    "CONFIRM_WHATSAPP": "sending the booking confirmation",
    "REMIND_RESCHEDULE": "reminder / reschedule",
    "QUEUE_VISIT_DAY": "visit day, token and queue",
    "FOLLOW_UP": "follow-up after the visit",
    "ESCALATED": "already handed to staff",
}


class HandoffSummary(BaseModel):
    patient_label: str  # masked, e.g. "L•••• M••••, 64 F"
    caller_relation: str  # self / son / daughter ...
    lang: str
    urgency: str
    reason: str  # "chest pain mentioned (keyword: ಎದೆ ನೋವು)"
    what_was_happening: str  # "booking BP check-up for tomorrow 11:00"
    last_utterances: list[str]
    said_while_waiting: list[str] = []  # added by the api until a person takes over (B-07)


def build_summary(
    *,
    last_utterances: list[str],
    state: str,
    urgency: str,
    reason: str,
    lang: str,
    patient_label: str = "unidentified caller",
    caller_relation: str = "unknown",
) -> HandoffSummary:
    """Deterministic template; never waits on an LLM, so the transfer is never blocked."""
    return HandoffSummary(
        patient_label=patient_label,
        caller_relation=caller_relation,
        lang=lang,
        urgency=urgency,
        reason=reason,
        what_was_happening=STATE_DOING.get(state, state),
        last_utterances=[u for u in last_utterances if u][-3:],
    )


def mask_name(name: str) -> str:
    """'Lakshmi Murthy' -> 'L•••• M••••' (same style as the dashboard)."""
    return " ".join(w[0] + "•" * 4 for w in name.split() if w)
