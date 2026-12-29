"""What a visit is for decides the department, a patient who comes back is offered the doctor
they know, and a visit that is moved stays with its doctor."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from anshin_core.journey.states import Channel
from anshin_core.journey.states import JourneyState as S
from anshin_core.models import ToolProposal
from anshin_core.prompts.builder import build_system_prompt
from anshin_core.session import ConversationState
from anshin_core.tools.common import now_ist
from anshin_core.tools.registry import run_tool
from anshin_core.visit_reason import department_for
from fakes import FakeHospital, heard, make_ctx

TOMORROW = now_ist().date() + timedelta(days=1)


async def run(ctx, tool, **args):
    return await run_tool(ToolProposal(tool_call_id="t", tool=tool, args=args), ctx)


def ravi(h, state=S.COLLECT_DETAILS):
    ctx = make_ctx(h, lang="en", caller_known=True, caller_verified=True, caller_turns=1)
    ctx.caller_patient_id = ctx.patient_id = "pat_ravi"
    ctx.can_book_for = frozenset({"pat_ravi"})
    ctx.journey = replace(ctx.journey, state=state)
    return ctx


def visit(h, prac="prac_patil", days=1, status="booked", aid="appt_1"):
    start = now_ist() + timedelta(days=days)
    h.appointments[aid] = {
        "id": aid,
        "status": status,
        "start": start,
        "slot": h.slot_id(prac, TOMORROW, 9, 0),
        "patient": "pat_ravi",
        "prac": prac,
        "key": aid,
    }
    return aid


@pytest.mark.parametrize(
    ("reason", "department"),
    [
        ("knee pain", "Orthopaedics"),
        ("my back pain is worse", "Orthopaedics"),
        ("ಮಂಡಿ ನೋವು", "Orthopaedics"),
        ("घुटने में दर्द", "Orthopaedics"),
        ("Sugar check-up", "Diabetology"),
        ("heart check-up", "Cardiology"),
        ("BP check", "General Medicine"),
        ("fever since two days", "General Medicine"),
        ("a routine check-up", None),  # fits every department
        ("a skin rash", None),
        ("a ship", None),  # not "hip"
        ("", None),
        (None, None),
    ],
)
def test_the_reason_decides_the_department(reason, department):
    assert department_for(reason) == department


async def test_slots_for_a_reason():
    ctx = ravi(FakeHospital())
    res = await run(ctx, "check_slots", reason="heart check-up", department="General Medicine")
    assert {o["department"] for o in res.result["options"]} == {"Cardiology"}  # code decides
    assert ctx.visit_department == "Cardiology"


@pytest.mark.parametrize("reason", ["a skin rash", "knee pain"])  # no Orthopaedics here
async def test_what_the_hospital_or_the_list_does_not_know_goes_to_general_medicine(reason):
    res = await run(ravi(FakeHospital()), "check_slots", reason=reason)
    assert {o["department"] for o in res.result["options"]} == {"General Medicine"}


async def test_a_department_the_caller_named_is_used():
    res = await run(ravi(FakeHospital()), "check_slots", department="cardiology")
    assert {o["department"] for o in res.result["options"]} == {"Cardiology"}
    res = await run(ravi(FakeHospital()), "check_slots", reason="follow-up", department="Cardio")
    assert {o["department"] for o in res.result["options"]} == {"Cardiology"}


async def test_a_routine_check_up_with_the_heart_doctor_is_with_the_heart_doctor():
    """Found by the call lab (bk-05): "check-up" was read as General Medicine."""
    ctx = ravi(FakeHospital())
    res = await run(ctx, "check_slots", reason="routine checkup", department="Cardiology")
    assert {o["department"] for o in res.result["options"]} == {"Cardiology"}
    res = await run(ctx, "check_slots", reason="routine checkup", part_of_day="evening")
    assert ctx.visit_department == "Cardiology"  # the next search, without the department
    await run(ctx, "check_slots", reason="a skin rash")
    assert ctx.visit_department == "General Medicine"  # a new reason


async def test_the_next_search_keeps_the_department_also_in_the_next_message():
    h = FakeHospital()
    ctx = ravi(h)
    res = await run(ctx, "check_slots", date_from="tomorrow")
    assert not res.ok and "what the visit is for" in res.reason
    await run(ctx, "check_slots", reason="heart check-up")
    later = make_ctx(h, lang="en")
    ConversationState.from_ctx(ctx).apply(later)
    res = await run(later, "check_slots", part_of_day="afternoon")
    assert {o["department"] for o in res.result["options"]} == {"Cardiology"}


async def test_an_urgent_reason_gets_no_visit():
    res = await run(ravi(FakeHospital()), "check_slots", reason="chest pain since morning")
    assert not res.ok and "escalate" in res.reason and "duty_nurse" in res.reason


async def test_a_patient_who_comes_back_is_offered_the_last_doctor():
    h = FakeHospital()
    visit(h, "prac_rao", days=-60, status="fulfilled", aid="appt_old")
    visit(h, "prac_patil", days=-20, aid="appt_last")
    visit(h, "prac_rao", days=-2, status="cancelled", aid="appt_cancelled")
    prompt = await build_system_prompt(ravi(h))
    (line,) = [x for x in prompt.splitlines() if "Last visit" in x]
    assert "Dr. Suresh Patil, Cardiology (`prac_patil`)" in line and "Rao" not in line
    assert "none booked" in prompt
    assert "Last visit" not in await build_system_prompt(ravi(FakeHospital()))


async def test_the_prompt_names_the_doctor_of_a_booked_visit():
    h = FakeHospital()
    visit(h, "prac_patil")
    prompt = await build_system_prompt(ravi(h, S.REMIND_RESCHEDULE))
    (line,) = [x for x in prompt.splitlines() if "Upcoming appointments" in x]
    assert "`appt_1`" in line and "Dr. Suresh Patil, Cardiology (`prac_patil`)" in line


async def test_the_greeting_is_known_to_the_llm_on_a_call_only():
    h = FakeHospital()
    assert "visited us before" in await build_system_prompt(make_ctx(h, channel=Channel.VOICE))
    assert "The call opened with" not in await build_system_prompt(make_ctx(h))


async def test_times_for_a_visit_that_is_moved_are_with_its_doctor():
    h = FakeHospital()
    visit(h, "prac_patil")
    ctx = ravi(h, S.REMIND_RESCHEDULE)
    res = await run(ctx, "check_slots", department="General Medicine")
    assert {o["practitioner_id"] for o in res.result["options"]} == {"prac_patil"}


async def test_a_moved_visit_stays_with_its_doctor():
    h = FakeHospital()
    aid = visit(h, "prac_patil")
    ctx = ravi(h, S.REMIND_RESCHEDULE)
    heard(ctx, h)
    other = h.slot_id("prac_rao", TOMORROW, 11, 0)
    move = {"patient_id": "pat_ravi", "appointment_id": aid}
    for claim in ({}, {"change_doctor": True}, {"change_doctor": True}):  # all in one turn
        res = await run(ctx, "reschedule", **move, new_slot_id=other, **claim)
        assert not res.ok and "Dr. Suresh Patil" in res.reason and "prac_patil" in res.reason
    assert h.appointments[aid]["status"] == "booked" and len(h.appointments) == 1

    same = h.slot_id("prac_patil", TOMORROW, 11, 0)
    res = await run(ctx, "reschedule", **move, new_slot_id=same)
    assert res.ok, res.reason
    assert h.appointments[aid]["status"] == "cancelled"


async def test_another_doctor_after_the_caller_said_yes():
    h = FakeHospital()
    aid = visit(h, "prac_patil")
    ctx = ravi(h, S.REMIND_RESCHEDULE)
    heard(ctx, h)
    slot = h.slot_id("prac_rao", TOMORROW, 11, 0)
    move = {"patient_id": "pat_ravi", "appointment_id": aid, "new_slot_id": slot}
    await run(ctx, "reschedule", **move)
    later = make_ctx(h, lang="en")
    ConversationState.from_ctx(ctx).apply(later)
    later.caller_turns += 1
    assert not (await run(later, "reschedule", **move)).ok  # a yes nobody mentions is no yes
    res = await run(later, "reschedule", **move, change_doctor=True)
    assert res.ok, res.reason
    assert later.doctor_change is None and h.appointments[aid]["status"] == "cancelled"


async def test_a_visit_is_not_moved_to_a_time_the_caller_did_not_choose():
    """The call lab, rs-07: "cancel my appointment", and the LLM looked for times and moved the
    visit in one turn, without a word to the caller."""
    h = FakeHospital()
    aid = visit(h, "prac_patil")
    ctx = ravi(h, S.REMIND_RESCHEDULE)
    found = await run(ctx, "check_slots", practitioner_id="prac_patil")
    slot = found.result["options"][0]["slot_id"]
    move = {"patient_id": "pat_ravi", "appointment_id": aid, "new_slot_id": slot}
    res = await run(ctx, "reschedule", **move)
    assert not res.ok and "has not chosen this time" in res.reason
    assert h.appointments[aid]["status"] == "booked" and len(h.appointments) == 1

    later = make_ctx(h, lang="en")  # the next message of the same chat: "the first one"
    ConversationState.from_ctx(ctx).apply(later)
    later.caller_turns += 1
    await run(later, "check_slots", practitioner_id="prac_patil")  # looking again changes nothing
    res = await run(later, "reschedule", **move)
    assert res.ok, res.reason


def test_a_clinic_brings_departments_that_the_demo_hospital_does_not_have():
    clinic = {"General Medicine", "Dentistry", "Paediatrics"}
    assert department_for("tooth pain", clinic) == "Dentistry"
    assert department_for("fever, for my child", clinic) == "Paediatrics"
    assert department_for("fever", clinic) == "General Medicine"
    assert department_for("knee pain", clinic) is None  # nobody here for it
    # and nothing changes for the demo hospital
    assert department_for("fever, for my child") == "General Medicine"
    assert department_for("tooth pain") is None
