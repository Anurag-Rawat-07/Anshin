"""Build the summary a nurse reads in the 5 seconds before picking up."""

from __future__ import annotations

from pydantic import BaseModel


class HandoffSummary(BaseModel):
    patient_label: str  # masked, e.g. "L•••• M••••, 64 F"
    caller_relation: str  # self / son / daughter ...
    lang: str
    urgency: str
    reason: str  # "chest pain mentioned (keyword: ಎದೆ ನೋವು)"
    what_was_happening: str  # "booking BP check-up for tomorrow 11:00"
    last_utterances: list[str]


def build_summary(journey_events: list[dict], urgency: str, reason: str) -> HandoffSummary:
    """TODO(anurag): derive from journey_event rows (last 3 transcripts, current state,
    pending tool). Deterministic template first; LLM summarisation is optional and must
    never block the transfer.
    """
    raise NotImplementedError("TODO(anurag): handoff summary")
