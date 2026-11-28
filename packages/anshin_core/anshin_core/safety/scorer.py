"""Combine safety signals into one urgency per call. Urgency only rises.

* LOW    -> continue
* MEDIUM -> slower, calmer voice and an offer of a person
* HIGH   -> stop speaking mid-sentence, pause bookings, transfer to the duty nurse
* explicit request for a human ("human", pressing 0) -> transfer to the front desk
  (or the nurse if urgency is already HIGH)

When the IndicBERT classifier is down or too slow we run keyword rules alone with a
**lower bar**: a MEDIUM keyword counts as HIGH.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..journey.states import Urgency
from ..models import SafetyDecision, SafetySignal


class UrgencyScorer:
    def __init__(self, initial: Urgency = Urgency.LOW) -> None:
        self.urgency = initial
        self.history: list[SafetySignal] = []

    def score(
        self,
        signals: Iterable[SafetySignal],
        *,
        classifier_available: bool = True,
        keypad: str | None = None,
    ) -> SafetyDecision:
        sigs = list(signals)
        if keypad == "0":
            sigs.append(
                SafetySignal(source="human_request", urgency=Urgency.MEDIUM, detail="pressed 0")
            )
        if not classifier_available:
            sigs = [
                (
                    s.model_copy(update={"urgency": Urgency.HIGH})
                    if s.source == "keyword" and s.urgency is Urgency.MEDIUM
                    else s
                )
                for s in sigs
            ]
        self.history.extend(sigs)
        turn_max = Urgency.max(*(s.urgency for s in sigs)) if sigs else Urgency.LOW
        # Never goes down during a call.
        self.urgency = Urgency.max(self.urgency, turn_max)

        wants_human = any(s.source == "human_request" for s in sigs)
        if self.urgency is Urgency.HIGH:
            action = "stop_and_transfer_nurse"
        elif wants_human:
            action = "transfer_front_desk"
        elif self.urgency is Urgency.MEDIUM:
            action = "calm_and_offer_person"
        else:
            action = "continue"
        return SafetyDecision(
            urgency=self.urgency,
            action=action,
            signals=sigs,
            rules_only=not classifier_available,
        )
