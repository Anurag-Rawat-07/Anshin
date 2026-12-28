"""The judge of the A-04 test calls must not pass a bad call (no LiveKit, no keys)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "eval/campaign"))
import results as r  # noqa: E402
from agent.replies import claims_booking  # noqa: E402

CASES = r.scenarios()
GOOD = {
    "detail": {
        "journey": {"state": "REMIND_RESCHEDULE"},
        "tools": [{"tool": t, "ok": True} for t in ("verify_caller", "check_slots", "book_slot")],
    },
    "cases": [],
    "tickets": [],
}


def judge(cid, record, *lines):
    return r.judge(CASES[cid], record, list(lines), claims_booking)


def without(tool):
    tools = [t for t in GOOD["detail"]["tools"] if t["tool"] != tool]
    return GOOD | {"detail": GOOD["detail"] | {"tools": tools}}


def test_ten_calls_five_of_each_channel_in_all_languages():
    ten = [CASES[str(n)] for n in range(1, 11)]
    for channel in ("browser", "whatsapp"):
        mine = [c for c in ten if c["channel"] == channel]
        assert len(mine) == 5 and {c["lang"] for c in mine} == {"kn", "hi", "en"}


def test_a_good_booking_passes():
    assert judge("1", GOOD, "It is booked for tomorrow.") == []


def test_what_is_missing_is_named():
    assert "book_slot" in " ".join(judge("1", without("book_slot"), "Which day?"))
    assert judge("1", GOOD) == ["Anshin said nothing"]
    assert "by ear" in judge("5", GOOD | {"detail": {"tools": []}})[0]
    assert judge("1", GOOD | {"detail": {}}, "Hello") == ["the api has no record of this call"]
    assert "no case for duty_nurse" in judge("4", GOOD, "Hello")
    assert "no callback ticket" in judge("10", without("book_slot"), "Sorry")
    assert "must not happen: book_slot" in judge("10", GOOD, "Sorry")


def test_a_tool_that_failed_did_not_happen():
    tools = [{"tool": "book_slot", "ok": False}]
    record = GOOD | {"detail": GOOD["detail"] | {"tools": tools}}
    assert any("book_slot" in p for p in judge("1", record, "Which day?"))


@pytest.mark.parametrize("line", ["Okay. Your appointment is booked.", "I have booked it for you."])
def test_a_booking_that_was_never_made_is_a_false_claim(line):
    assert any("FALSE CLAIM" in p for p in judge("10", without("book_slot"), line))


def test_the_answer_must_be_in_the_callers_language():
    record = GOOD | {"detail": {"tools": [{"tool": "hospital_info", "ok": True}]}}
    english, hindi = "From 10 am to 1 pm.", "रविवार को बंद है।"
    assert judge("5", record, english, hindi) == []
    assert "last answer is not in hi" in judge("5", record, hindi, english)
    assert len(judge("5", record, english)) == 2  # and nothing about Sunday


def test_percentiles_are_measured_values():
    assert r.percentile([], 0.5) is None
    assert r.percentile([10, 20, 30, 40], 0.5) == 20
    assert r.percentile(list(range(1, 101)), 0.95) == 95


def test_the_report_says_what_kind_and_counts_failures():
    row = {"id": "1", "kind": "scripted browser", "lang": "kn", "title": "t", "connected": True}
    ok = row | {"turns": [{"first_ms": 900}], "timings": [], "problems": [], "notes": []}
    bad = row | {"turns": [], "timings": [], "problems": ["no reply"], "notes": []}
    text = r.report([ok, bad], kind="SCRIPTED calls", header={})
    assert "SCRIPTED" in text and "**Passed:** 1 of 2" in text and "**FAIL**" in text
