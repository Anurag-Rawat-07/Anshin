"""Journey state machine: pure functions over an immutable snapshot.

Rule 2: *the LLM talks, the state machine decides*. The orchestrator calls these
functions; persistence (``journey.version`` optimistic locking, ``journey_event`` rows)
is done by the caller with the returned event dicts.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .states import Actor, JourneyState, Urgency
from .transitions import ALLOWED_TOOLS, TOOL_ADVANCES, TRANSITIONS


class TransitionError(ValueError):
    """Raised when code tries a state change the tables do not allow."""


@dataclass(frozen=True, slots=True)
class JourneySnapshot:
    journey_id: str
    state: JourneyState = JourneyState.VERIFY_CALLER
    urgency: Urgency = Urgency.LOW
    version: int = 1
    #: state to resume from if staff close the escalation without choosing one
    previous_state: JourneyState | None = None
    #: caller's language, chosen once per call (first-utterance detection or keypad 1/2/3)
    #: and then fixed for STT, prompts and TTS: "kn" | "hi" | "en"
    lang: str | None = None


def allowed_tools(state: JourneyState) -> frozenset[str]:
    return ALLOWED_TOOLS[state]


def tool_denial_reason(state: JourneyState, tool: str) -> str | None:
    """``None`` if ``tool`` may run in ``state``; otherwise a reason for the LLM."""
    if tool in ALLOWED_TOOLS[state]:
        return None
    if state is JourneyState.ESCALATED:
        return (
            f"paused: escalated. '{tool}' is paused because this call was handed to staff. "
            "Reassure the caller that a nurse is joining; do not book or change anything."
        )
    allowed = ", ".join(sorted(ALLOWED_TOOLS[state]))
    return f"'{tool}' is not allowed in state {state.value}. Allowed now: {allowed}."


def can_transition(src: JourneyState, dst: JourneyState, actor: Actor = Actor.SYSTEM) -> bool:
    if dst is JourneyState.ESCALATED:
        return src is not JourneyState.ESCALATED
    if src is JourneyState.ESCALATED:
        return actor is Actor.STAFF and dst in TRANSITIONS[src]
    return dst in TRANSITIONS[src]


def transition(
    snap: JourneySnapshot,
    dst: JourneyState,
    *,
    actor: Actor = Actor.SYSTEM,
    reason: str = "",
) -> tuple[JourneySnapshot, dict[str, Any]]:
    """Move to ``dst``. Returns the new snapshot and a ``journey.state_changed`` payload."""
    if not can_transition(snap.state, dst, actor):
        raise TransitionError(f"{snap.state.value} -> {dst.value} not allowed for {actor.value}")
    new = replace(
        snap,
        state=dst,
        version=snap.version + 1,
        previous_state=snap.state if dst is JourneyState.ESCALATED else snap.previous_state,
    )
    event = {
        "from": snap.state.value,
        "to": dst.value,
        "version": new.version,
        "actor": actor.value,
        "reason": reason,
    }
    return new, event


def apply_tool_result(
    snap: JourneySnapshot, tool: str, ok: bool
) -> tuple[JourneySnapshot, dict[str, Any] | None]:
    """Advance the journey if a successful tool result moves it forward.

    Returns ``(snapshot, state_changed_payload_or_None)``.
    """
    if tool == "escalate" and ok and snap.state is not JourneyState.ESCALATED:
        return transition(snap, JourneyState.ESCALATED, reason="escalate tool")
    nxt = TOOL_ADVANCES.get((snap.state, tool))
    if not ok or nxt is None:
        return snap, None
    return transition(snap, nxt, reason=f"{tool} succeeded")


def raise_urgency(
    snap: JourneySnapshot, urgency: Urgency, *, reason: str = ""
) -> tuple[JourneySnapshot, list[tuple[str, dict[str, Any]]]]:
    """Urgency never goes down during a call. HIGH escalates the journey.

    Returns the new snapshot and a list of ``(event_type, payload)`` to record.
    """
    events: list[tuple[str, dict[str, Any]]] = []
    if urgency.rank <= snap.urgency.rank:
        return snap, events
    new = replace(snap, urgency=urgency, version=snap.version + 1)
    events.append(
        (
            "urgency.changed",
            {"from": snap.urgency.value, "to": urgency.value, "reason": reason},
        )
    )
    if urgency is Urgency.HIGH and new.state is not JourneyState.ESCALATED:
        new, changed = transition(new, JourneyState.ESCALATED, reason=reason or "urgency HIGH")
        events.append(("journey.state_changed", changed))
    return new, events
