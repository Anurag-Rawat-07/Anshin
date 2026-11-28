"""call.started / call.ended -> call row fields (fills the dashboard live-calls list)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from anshin_core.events.call_rows import call_ended_fields, call_started_fields
from anshin_core.models import Event
from pydantic import ValidationError

T0 = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def ev(type_: str, payload: dict, ts: datetime = T0) -> Event:
    return Event(
        type=type_,
        ts=ts,
        hospital_id="hsp_blr_demo",
        call_id="anshin-call-1a2b",
        channel="voice",
        payload=payload,
    )


STARTED = {"channel": "voice", "lang": "kn", "room": "anshin-call-1a2b", "caller_masked": "c"}


def test_started_creates_live_row() -> None:
    f = call_started_fields(ev("call.started", STARTED))
    assert f == {
        "id": "anshin-call-1a2b",
        "hospital_id": "hsp_blr_demo",
        "channel": "voice",
        "lang": "kn",
        "room": "anshin-call-1a2b",
        "status": "live",
        "started_at": T0,
    }


def test_ended_uses_measured_duration_when_given() -> None:
    e = ev("call.ended", {"duration_s": 146, "outcome": "booked"}, T0 + timedelta(seconds=150))
    f = call_ended_fields(e, started_at=T0)
    assert f == {
        "status": "ended",
        "outcome": "booked",
        "ended_at": T0 + timedelta(seconds=150),
        "duration_s": 146,
    }


def test_ended_computes_duration_from_started_at_when_missing() -> None:
    e = ev("call.ended", {"duration_s": 0, "outcome": "info"}, T0 + timedelta(seconds=42))
    assert call_ended_fields(e, started_at=T0)["duration_s"] == 42


def test_ended_without_start_row_or_clock_skew_is_never_negative() -> None:
    e = ev("call.ended", {"duration_s": 0, "outcome": "abandoned"})
    assert call_ended_fields(e, started_at=None)["duration_s"] == 0
    assert call_ended_fields(e, started_at=T0 + timedelta(seconds=5))["duration_s"] == 0


def test_bad_payload_is_rejected() -> None:
    with pytest.raises(ValidationError):
        call_ended_fields(ev("call.ended", {"duration_s": 1, "outcome": "exploded"}), T0)
