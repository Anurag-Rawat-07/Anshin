"""B-07: who is rung when, and what stops it. No clock, no database, no LLM."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from anshin_core.handoff.ladder import (
    BACKUP,
    NURSE,
    Case,
    Line,
    Step,
    Times,
    decide,
    is_dropped,
    on_ladder,
    rung,
)

T0 = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)
TIMES = Times(backup_s=20, callback_s=40, grace_s=15, repeat_s=20)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


class Ladder:
    """What the worker does: ask once a second, store the answer."""

    def __init__(self, line: Line = Line.LIVE) -> None:
        self.line, self.step, self.due = line, Step.WAITING, T0
        self.accepted: datetime | None = None
        self.staff = False
        self.log: list[tuple] = []

    def run(self, start: int, end: int) -> list[tuple]:
        for second in range(start, end):
            if self.due is None:
                break
            case = Case(self.step, T0, self.due, self.line, self.staff, self.accepted)
            action = decide(case, at(second), TIMES)
            if action is None:
                continue
            self.step, self.due = action.step, action.next_at
            if action.ring or action.open_callback or action.joined:
                self.log.append((second, action.ring, action.open_callback))
        return self.log


def test_nobody_answers():
    assert Ladder().run(0, 81) == [
        (0, (NURSE,), False),
        (20, (BACKUP,), False),
        (40, (NURSE, BACKUP), True),
        (60, (NURSE, BACKUP), False),  # the ringing goes on after the callback opened
        (80, (NURSE, BACKUP), False),
    ]


def test_a_person_in_the_call_stops_it():
    ladder = Ladder()
    ladder.run(0, 10)
    ladder.staff = True
    ladder.run(10, 100)
    assert ladder.due is None and len(ladder.log) == 2
    assert not any(callback for _, _, callback in ladder.log)


@pytest.mark.parametrize("second", [5, 19, 39])
def test_accept_alone_does_not_stop_it(second):
    ladder = Ladder()
    ladder.run(0, second)
    ladder.accepted = at(second)
    log = ladder.run(second, 100)
    assert next(s for s, _, callback in log if callback) <= 55


def test_accept_gives_a_grace_time():
    ladder = Ladder()
    ladder.run(0, 18)
    ladder.accepted = at(18)
    assert ladder.run(18, 40)[1:] == [(33, (BACKUP,), False)]


def test_accepting_every_second_cannot_hold_the_callback_back():
    ladder = Ladder()
    for second in range(0, 100):
        ladder.accepted = at(second) if second else None
        ladder.run(second, second + 1)
    assert next(s for s, _, callback in ladder.log if callback) == 56


@pytest.mark.parametrize("second", [1, 25])
def test_a_hang_up_opens_the_callback_at_once(second):
    ladder = Ladder()
    ladder.run(0, second)
    ladder.line = Line.ENDED
    assert ladder.run(second, second + 1)[-1] == (second, (NURSE, BACKUP), True)
    assert ladder.due == at(second + 20)  # and both go on ringing


def test_after_a_hang_up_whoever_accepts_has_the_callback():
    ladder = Ladder()
    ladder.run(0, 5)
    ladder.line = Line.ENDED
    ladder.run(5, 7)
    ladder.accepted = at(7)
    ladder.run(7, 100)
    assert ladder.due is None and len(ladder.log) == 2


def test_accepted_and_then_the_caller_hangs_up():
    ladder = Ladder()
    ladder.run(0, 5)
    ladder.accepted, ladder.line = at(5), Line.ENDED
    assert ladder.run(5, 100)[-1] == (5, (), True) and ladder.due is None


def test_a_chat_goes_to_the_callback_with_the_backup():
    assert Ladder(Line.CHAT).run(0, 41) == [
        (0, (NURSE,), False),
        (20, (BACKUP,), True),
        (40, (NURSE, BACKUP), False),
    ]


def test_a_chat_that_was_taken_gets_its_callback_at_once():
    ladder = Ladder(Line.CHAT)
    ladder.run(0, 5)
    ladder.accepted = at(5)
    assert ladder.run(5, 100)[-1] == (5, (), True) and ladder.due is None


def test_a_restart_leaves_no_step_out_and_repeats_none():
    ladder = Ladder()
    ladder.run(0, 5)  # the nurse was rung, then the api was down for 90 seconds
    assert ladder.run(95, 100)[1:] == [(95, (BACKUP,), False), (96, (NURSE, BACKUP), True)]


def test_which_cases_are_on_the_ladder():
    assert on_ladder("duty_nurse", "MEDIUM") and on_ladder("front_desk", "HIGH")
    assert not on_ladder("front_desk", "MEDIUM")


def test_the_ring_log_keeps_the_first_and_the_last_time():
    first = rung([], (NURSE,), at(0))
    log = rung(first, (NURSE, BACKUP), at(40))
    assert [(e["to"], e["times"]) for e in log] == [(NURSE, 2), (BACKUP, 1)]
    assert log[0]["first_at"] == at(0).isoformat() and log[0]["last_at"] == at(40).isoformat()
    assert first[0]["times"] == 1  # the stored list is not changed in place


@pytest.mark.parametrize(
    ("change", "dropped"),
    [
        ({}, True),
        ({"has_callback": True}, False),
        ({"joined_at": T0}, False),
        ({"status": "closed"}, False),
        ({"status": "accepted"}, True),
        ({"created_at": at(150)}, False),
    ],
)
def test_a_dropped_handoff(change, dropped):
    case = {"status": "open", "joined_at": None, "has_callback": False, "created_at": T0}
    assert is_dropped(case | change, at(180), TIMES) is dropped
