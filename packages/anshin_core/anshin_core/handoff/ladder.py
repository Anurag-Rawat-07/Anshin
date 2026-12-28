"""The handoff ladder (B-07): what happens to an urgent case until a person has the caller.

Pure functions, no clock, no database, no LLM. The api's worker
(``services/api/app/handoff_ladder.py``) asks ``decide`` once a second and does what it says:

    0 s   ring the duty nurse
    20 s  ring the backup nurse
    40 s  open an urgent callback, and go on ringing both

* Only a person **in the call** stops the ladder. Saying "I'll take this" buys a short grace
  time, never more than ``grace_s`` after the callback is due.
* If the caller hangs up first, the callback opens at once.
* A chat has no call to join: the callback opens together with the backup's ring.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import IntEnum, StrEnum
from typing import Any

from ..journey.states import Urgency

NURSE, BACKUP = "duty_nurse", "backup_nurse"
CALLBACK_WITHIN_MIN = 5  # when an urgent callback is due


class Step(IntEnum):
    """The last step that was done (``escalation.ladder_step``)."""

    WAITING = 0
    NURSE = 1
    BACKUP = 2
    CALLBACK = 3


class Line(StrEnum):
    """Can a person still join the caller?"""

    LIVE = "live"
    ENDED = "ended"
    CHAT = "chat"


@dataclass(frozen=True)
class Times:
    backup_s: float = 20
    callback_s: float = 40
    grace_s: float = 15
    repeat_s: float = 20


@dataclass(frozen=True)
class Case:
    step: Step
    created_at: datetime
    due_at: datetime
    line: Line
    staff_here: bool = False
    accepted_at: datetime | None = None


@dataclass(frozen=True)
class Action:
    step: Step
    ring: tuple[str, ...] = ()
    open_callback: bool = False
    joined: bool = False
    #: when to look again; None = the ladder stops
    next_at: datetime | None = None


def on_ladder(target: str, urgency: str) -> bool:
    """Which cases ring people. A front-desk request waits in the queue."""
    return target == NURSE or urgency == Urgency.HIGH.value


def decide(case: Case, now: datetime, times: Times) -> Action | None:
    """The one thing to do now, or None. Never two steps at once: after a pause (the api was
    down) the missed steps follow one second apart, and none is left out."""
    if case.staff_here:
        return Action(case.step, joined=True)

    accepted = case.accepted_at is not None
    again = now + timedelta(seconds=times.repeat_s)
    if case.step >= Step.CALLBACK:
        if accepted and case.line is not Line.LIVE:
            return Action(Step.CALLBACK)  # that person has the callback; nobody can join
    elif case.line is Line.ENDED or (case.line is Line.CHAT and accepted):
        ring = () if accepted else (NURSE, BACKUP)
        return Action(Step.CALLBACK, ring, open_callback=True, next_at=None if accepted else again)

    if now < case.due_at:
        return None
    if (grace := grace_until(case, times)) and now < grace:
        return Action(case.step, next_at=grace)
    if case.step is Step.WAITING:
        return Action(Step.NURSE, (NURSE,), next_at=_after(case, times.backup_s))
    if case.step is Step.NURSE and case.line is Line.LIVE:
        return Action(Step.BACKUP, (BACKUP,), next_at=_after(case, times.callback_s))
    if case.step is Step.NURSE:
        return Action(Step.CALLBACK, (BACKUP,), open_callback=True, next_at=again)
    return Action(
        Step.CALLBACK, (NURSE, BACKUP), open_callback=case.step < Step.CALLBACK, next_at=again
    )


def grace_until(case: Case, times: Times) -> datetime | None:
    """Clicking "I'll take this" again and again cannot hold back the callback."""
    if case.accepted_at is None:
        return None
    grace = case.accepted_at + timedelta(seconds=times.grace_s)
    if case.step >= Step.CALLBACK:
        return grace
    return min(grace, _after(case, times.callback_s + times.grace_s))


def _after(case: Case, seconds: float) -> datetime:
    return case.created_at + timedelta(seconds=seconds)


def rung(log: list[dict[str, Any]], people: tuple[str, ...], now: datetime) -> list[dict[str, Any]]:
    """``escalation.rung_to`` after ringing ``people``: one entry each, with the first and the
    last time. A new list, so the database sees the change."""
    out = [dict(entry) for entry in log]
    at = now.isoformat()
    for person in people:
        entry = next((e for e in out if e["to"] == person), None)
        if entry is None:
            out.append({"to": person, "first_at": at, "last_at": at, "times": 1})
        else:
            entry |= {"last_at": at, "times": entry["times"] + 1}
    return out


def is_dropped(case: Mapping[str, Any], now: datetime, times: Times) -> bool:
    """An urgent case that is past its time with no person and no callback. Always a fault."""
    late = timedelta(seconds=times.callback_s + times.grace_s + 10)
    return (
        case["status"] != "closed"
        and case["joined_at"] is None
        and not case["has_callback"]
        and now - case["created_at"] > late
    )
