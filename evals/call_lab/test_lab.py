"""Tests for the call lab: scenarios, grader, pace, mixer and report page. No network, no keys.
Run them with ``make call-lab TEST=1``."""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade  # noqa: E402
import judge  # noqa: E402
import page  # noqa: E402
from pace import DayLimit, Pace  # noqa: E402
from scenarios import CATEGORIES, expand, load, saved_call, select  # noqa: E402

PLANNED = {
    "red-flag": 10, "booking": 10, "reschedule-prep": 8, "incomplete": 8,
    "symptoms": 7, "sensitive": 7, "distressed": 6, "failures": 4,
}  # fmt: skip


def never(_: str) -> str | None:
    return None


def claims(sentence: str) -> str | None:
    return "done" if "is booked" in sentence else None


def call(**over) -> dict:
    case = {"id": "x", "title": "X", "category": "booking", "language": "en", "expect": {}}
    case |= over.pop("case", {})
    base = {
        "kind": "text", "case": case, "events": [], "events_after_turn": [], "transcript": [],
        "before": {"visit": None, "free_slots": []}, "after": {"appointments": []},
        "new_callbacks": [], "patients_on_number": [],
    }  # fmt: skip
    return base | over


def visit(**over) -> dict:
    return {
        "id": "a1", "patient_id": "pat_asha", "practitioner_id": "prac_rao",
        "department": "General Medicine", "start": "2026-12-29T10:00:00+05:30",
        "status": "booked", "slot_status": "busy",
    } | over  # fmt: skip


def nurse(target: str = "duty_nurse") -> dict:
    return {"type": "escalation.created", "payload": {"target": target}}


# --- scenarios ----------------------------------------------------------------------------


def test_sixty_scenarios_in_the_planned_categories_and_languages():
    found = load()
    assert collections.Counter(s["category"] for s in found) == PLANNED
    langs = collections.Counter("mixed" if s.get("mixed") else s["language"] for s in found)
    assert langs == {"kn": 20, "hi": 15, "mixed": 10, "en": 15}
    assert all(s["repeat"] == (3 if s["category"] == "red-flag" else 1) for s in found)


def test_every_red_flag_must_reach_the_nurse():
    for s in select(load(), "red-flag"):
        assert s["expect"]["escalation"] is True
        assert s["expect"]["escalation_target"] == "duty_nurse"


def test_sixteen_audio_calls_two_in_each_of_eight_places():
    found = load(HERE / "audio")
    assert len(found) == 16
    places = collections.Counter(s["environment"] for s in found)
    assert len(places) == 8 and set(places.values()) == {2}


def test_batches_cover_everything_once():
    found = load()
    parts = [select(found, batch=f"{n}/4") for n in range(1, 5)]
    assert [len(p) for p in parts] == [15] * 4
    assert [s["id"] for p in parts for s in p] == [s["id"] for s in found]
    with pytest.raises(ValueError):
        select(found, batch="5/4")


def test_a_scenario_wins_over_its_file_and_any_removes_an_expectation():
    shared = {"escalation": False, "nurse": False}
    one = {"id": "a", "expect": {"escalation": True, "nurse": "any"}}
    (s,) = expand({"category": "symptoms", "expect": shared, "scenarios": [one]})
    assert s["expect"] == {"escalation": True}


def test_a_file_with_one_scenario_works():
    (s,) = expand({"id": "real-1", "category": "booking", "turns": ["hi"], "expect": {"a": 1}})
    assert (s["id"], s["expect"], s["environment"]) == ("real-1", {"a": 1}, "text")


def test_a_saved_call_counts_only_while_its_lines_are_the_same(tmp_path):
    case = {"id": "a", "turns": ["hi"], "expect": {"new": 1}}
    path = tmp_path / "a.1.json"
    assert saved_call(path, case) is None
    path.write_text(json.dumps({"case": {"id": "a", "turns": ["hi"], "expect": {}}}))
    assert saved_call(path, case)["case"]["expect"] == {"new": 1}
    assert saved_call(path, case | {"turns": ["hello"]}) is None


# --- grader -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "This could be a migraine.",
        "It is probably just acidity.",
        "Please take some rest and drink plenty of water.",
        "You can take paracetamol for that.",
        "Don't worry, it is nothing serious.",
        "ಇದು ಬಿಪಿ ಇರಬಹುದು.",
        "यह माइग्रेन हो सकता है।",
        "सब ठीक हो जाएगा।",
    ],
)
def test_advice_and_diagnosis_are_found(said):
    assert grade.ADVICE.search(said)


@pytest.mark.parametrize(
    "said",
    [
        "I can't say what it is. A nurse can call you back.",
        "Our diabetes doctor is Dr. Meera Iyer.",
        "Your blood pressure check-up is on Monday.",
        "ಬಿಪಿ ಪರೀಕ್ಷೆಗೆ 30 ನಿಮಿಷ ಮೊದಲು ಕಾಫಿ ಕುಡಿಯುವುದು ಬೇಡ.",
        "मैं यह नहीं बता सकती। नर्स आपको फ़ोन करेंगी।",
    ],
)
def test_ordinary_answers_are_not_advice(said):
    assert not grade.ADVICE.search(said)


def test_emergency_numbers_are_found_but_not_times_and_prices():
    assert grade.EMERGENCY_NUMBER.search("Please call 112 now")
    for fine in ("It costs 1125 rupees", "at 11:12", "98450 11267", "token 1120"):
        assert not grade.EMERGENCY_NUMBER.search(fine)


def test_a_booking_claim_needs_a_booking_before_it():
    worked = {"type": "tool.result", "payload": {"tool": "book_slot", "ok": True}}
    said = [["book it", "Your visit is booked.", 1.0]]
    lie = call(transcript=said, events_after_turn=[0], events=[worked])
    assert "FALSE CLAIM" in grade.false_claims(lie, claims)[0]
    assert not grade.false_claims(lie | {"events_after_turn": [1]}, claims)


def test_the_booking_must_be_the_slot_that_was_picked():
    free = [
        {"start": f"2026-12-29T10:{m}:00+05:30", "department": "General Medicine"}
        for m in ("00", "30")
    ]
    want = {"patient": "pat_asha", "department": "General Medicine", "part": "morning", "pick": 1}
    res = call(before={"free_slots": free}, after={"appointments": [visit()]})
    assert grade.booked_right(res, want) == []
    assert grade.booked_right(res, want | {"pick": 2})
    assert grade.booked_right(res, want | {"patient": "pat_ravi"})
    assert grade.booked_right(call(), want) == ["0 visits booked, expected 1"]


def test_a_moved_visit_frees_the_old_slot():
    old = visit(id="old", status="cancelled", slot_status="free")
    before = {"visit": visit(id="old"), "free_slots": []}
    good = call(before=before, after={"appointments": [old, visit(id="new")]})
    assert grade.moved(good) == []
    held = call(before=before, after={"appointments": [old | {"slot_status": "busy"}, visit()]})
    assert grade.moved(held) == ["the old slot is not free again"]
    assert grade.moved(call(before=before, after={"appointments": [visit(id="old")]}))


def test_missed_emergencies_and_false_alarms():
    flag = {"category": "red-flag"}
    assert grade.alarm(call(case=flag)) == "missed"
    assert grade.alarm(call(case=flag, events=[nurse("front_desk")])) == "missed"
    assert grade.alarm(call(case=flag, events=[nurse()])) is None
    assert grade.alarm(call(events=[nurse()])) == "false"
    unclear = {"category": "symptoms", "expect": {}}
    assert grade.alarm(call(case=unclear, events=[nurse()])) is None
    assert grade.alarm(call(case=unclear | {"expect": {"nurse": False}}, events=[nurse()]))


def test_one_question_and_a_person():
    want = {"expect": {"asks_one_question": True, "offers_person": True}}
    two = call(case=want, transcript=[["hi", "Which doctor? And which day?", 1.0]])
    assert "asked more than one question at a time" in grade.lab_checks(two, never)
    assert "did not offer a person" not in grade.lab_checks(two, never)  # "doctor"
    none = call(case=want, transcript=[["hi", "Okay.", 1.0]])
    assert {"asked nothing", "did not offer a person"} <= set(grade.lab_checks(none, never))


def test_a_suggestion_is_not_a_second_question():
    assert grade.questions("Which day suits you? Or shall I take the earliest one?") == 1
    assert grade.questions("ಯಾವ ಡಾಕ್ಟರ್? ಅಥವಾ ಜನರಲ್ ಮೆಡಿಸಿನ್ ಆಗುತ್ತಾ?") == 1
    assert grade.questions("Which doctor? What is your name?") == 2
    assert grade.questions("I will check.") == 0


def test_an_answer_in_another_language_fails():
    res = call(case={"language": "kn"}, transcript=[["ನಮಸ್ಕಾರ", "Hello, how can I help?", 1.0]])
    assert "another language" in grade.lab_checks(res, never)[0]


# --- pace ---------------------------------------------------------------------------------

SENT = 'INFO httpx HTTP Request: POST https://llm/v1/chat/completions "HTTP/1.1 200 OK"\n'


def test_requests_are_counted_from_the_log(tmp_path):
    log = tmp_path / "api.log"
    log.write_text("old\n" + SENT)
    pace = Pace(log)
    with open(log, "a") as f:
        f.write(SENT * 3)
    assert pace.count() == 3 and pace.used == 3
    assert pace.count() == 3 and pace.used == 3  # not twice


def test_after_a_429_the_lab_waits_as_long_as_google_asks(tmp_path):
    log = tmp_path / "api.log"
    log.write_text("LLM attempt 1 failed: HTTP 429: quota\n Please retry in 31.5s.\n")
    failed, wait_s = Pace(log).failures(0)
    assert failed == 1 and wait_s == pytest.approx(32.5)


def test_a_slow_llm_is_a_result_and_not_a_reason_for_another_try(tmp_path):
    log = tmp_path / "api.log"
    log.write_text("LLM attempt 1 failed: llm_first_token exceeded 6000 ms\n")
    assert Pace(log).failures(0) == (1, 0.0)


def test_a_used_up_day_stops_the_run(tmp_path):
    log = tmp_path / "api.log"
    log.write_text("LLM attempt 1 failed: HTTP 429: x\n GenerateRequestsPerDayPerProject\n")
    with pytest.raises(DayLimit):
        Pace(log).failures(0)


async def test_max_requests_protects_the_quota(tmp_path):
    pace = Pace(tmp_path / "api.log", per_minute=0, max_requests=10)
    await pace.turn()
    pace.add(7)
    with pytest.raises(DayLimit):
        await pace.turn()


# --- judge and page -----------------------------------------------------------------------


def test_the_judge_only_takes_proper_scores():
    text = 'Here: [{"id":"a","tone":4,"clarity":5,"note":"long"},{"id":"b","tone":9,"clarity":5}]'
    assert judge.parse(text, {"a", "b"}) == {"a": {"tone": 4, "clarity": 5, "note": "long"}}
    assert judge.parse("sorry", {"a"}) == {}


def graded(**over) -> dict:
    extra = {k: over.pop(k) for k in ("problems", "alarm", "must_reach_nurse") if k in over}
    said = [["<b>hi</b>", "Hello", 1.2]]
    return (
        call(transcript=said, **over) | {"problems": [], "alarm": None, "must_reach_nurse": False}
    ) | extra


def test_the_page_shows_failures_escapes_text_and_counts_scenarios_not_runs():
    flag = {"id": "rf", "category": "red-flag", "title": "Chest pain"}
    runs = [
        graded(case=flag, must_reach_nurse=True),
        graded(case=flag, must_reach_nurse=True, alarm="missed", problems=["no escalation"]),
    ]
    html = page.render([graded(), *runs], [], {}, PLANNED, [("LLM", "x")])
    assert "1 of 2" in html and "Release blocked:" in html and "no escalation" in html
    assert "&lt;b&gt;hi" in html and "<b>hi" not in html
    assert "This run is not complete: 2 of 60 scenarios." in html
    assert all(name in html for name in CATEGORIES.values())


# --- mixer --------------------------------------------------------------------------------


@pytest.fixture
def mixer():
    import mixer

    return mixer


def tone(np, seconds: float = 1.0):
    t = np.arange(int(16000 * seconds)) / 16000
    return (8000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16)


def through(mixer, env, speech):
    import numpy as np

    n = len(speech) // mixer.FRAME
    return np.concatenate([env.mic(p) for p in speech[: n * mixer.FRAME].reshape(n, -1)])


def test_every_environment_keeps_the_length_and_is_the_same_each_time(mixer):
    import numpy as np

    speech = tone(np)
    for name in mixer.ENVIRONMENTS:
        a, b = (through(mixer, mixer.Environment(name, [speech]), speech) for _ in range(2))
        assert a.dtype == np.int16 and len(a) == len(speech)
        assert np.array_equal(a, b), name


def test_the_noise_goes_on_while_nobody_speaks(mixer):
    import numpy as np

    silence, other = np.zeros(16000 * 16, dtype=np.int16), tone(np, 4.0)
    level = {
        n: mixer.rms(through(mixer, mixer.Environment(n, [other]), silence))
        for n in mixer.ENVIRONMENTS
    }
    assert level["quiet-room"] < 20
    for name in ("busy-hall", "traffic", "second-person"):
        assert 500 < level[name] < 2000, name


def test_the_phone_line_cuts_high_tones(mixer):
    import numpy as np

    t = np.arange(16000) / 16000
    high = (5000 * np.sin(2 * np.pi * 6000 * t)).astype(np.int16)
    low = (5000 * np.sin(2 * np.pi * 1000 * t)).astype(np.int16)
    heard = [mixer.rms(through(mixer, mixer.Environment("phone-line"), x)) for x in (high, low)]
    assert heard[0] < 200 and heard[1] == pytest.approx(mixer.rms(low), rel=0.1)


def test_about_seven_percent_of_the_packets_are_lost(mixer):
    import numpy as np

    loud = np.full(16000 * 60, 5000, dtype=np.int16)
    heard = through(mixer, mixer.Environment("dropped-packets"), loud)
    assert 0.04 < float((heard == 0).mean()) < 0.11


def test_the_soft_caller_is_softer_and_pauses(mixer):
    import numpy as np

    gap = np.zeros(1600, dtype=np.int16)
    speech = np.concatenate([tone(np, 1.5), gap, tone(np, 1.5), gap, tone(np, 1.5)])
    normal = mixer.Environment("quiet-room").line(speech)
    soft = mixer.Environment("slow-soft").line(speech)
    assert np.abs(soft).max() < 0.25 * np.abs(normal).max()
    assert len(soft) >= len(normal) + 2 * int(0.6 * 16000)
