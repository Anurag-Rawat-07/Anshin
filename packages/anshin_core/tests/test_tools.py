"""A1.2: every tool against the hospital mocks (in-process fakes, no network)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest
from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey.states import JourneyState as S
from anshin_core.models import ToolProposal
from anshin_core.tools.common import now_ist
from anshin_core.tools.registry import run_tool
from fakes import LAKSHMI_PHONE, RAVI_PHONE, FakeHospital, demo_store, heard, make_ctx


async def run(ctx, tool, **args):
    return await run_tool(ToolProposal(tool_call_id="t", tool=tool, args=args), ctx)


async def as_ravi(h: FakeHospital, state=S.VERIFY_CALLER, verified=False, **kw):
    """Ravi on WhatsApp (known number, may book for his mother Lakshmi). He heard the times."""
    store = kw.pop("store", demo_store())
    ctx = make_ctx(h, store, **kw)
    apply_caller(ctx, await resolve_caller(store, ctx.hospital_id, "whatsapp", RAVI_PHONE))
    ctx.journey = replace(ctx.journey, state=state)
    if verified:
        ctx.caller_verified, ctx.patient_id = True, "pat_lakshmi"
    return heard(ctx, h)


TOMORROW = now_ist().date() + timedelta(days=1)


# ------------------------------------------------------------------- identity


async def test_resolve_caller_by_hashed_number_with_family():
    store = demo_store()
    r = await resolve_caller(store, "hsp_blr_demo", "whatsapp", RAVI_PHONE)
    assert r.known and r.patient_id == "pat_ravi"
    assert set(r.can_book_for) == {"pat_ravi", "pat_lakshmi"}
    assert r.relations == {"pat_ravi": "self", "pat_lakshmi": "son"}
    # Lakshmi's number is only on record as "phone": WhatsApp falls back to it
    r = await resolve_caller(store, "hsp_blr_demo", "whatsapp", LAKSHMI_PHONE)
    assert r.known and r.patient_id == "pat_lakshmi"
    r = await resolve_caller(store, "hsp_blr_demo", "phone", "+91 90000 00000")
    assert not r.known and r.needs_otp


async def test_verify_caller_dob_for_family_member():
    h = FakeHospital()
    ctx = await as_ravi(h)
    res = await run(
        ctx, "verify_caller", method="dob", value="14/03/1962", patient_id="pat_lakshmi"
    )
    assert res.ok, res.reason
    assert res.result["patient_id"] == "pat_lakshmi" and res.result["caller_relation"] == "son"
    assert ctx.caller_verified and ctx.patient_id == "pat_lakshmi"
    assert "ci_ravi" in ctx.store.verified


async def test_verify_caller_wrong_dob_counts_then_stops():
    ctx = await as_ravi(FakeHospital())
    for _ in (1, 2):
        res = await run(ctx, "verify_caller", method="dob", value="1970-01-01")
        assert not res.ok and "does not match" in res.reason and "once more" in res.reason
    res = await run(ctx, "verify_caller", method="dob", value="1970-01-01")
    assert "callback" in res.reason and not ctx.caller_verified
    res = await run(ctx, "verify_caller", method="dob", value="1962-03-14")
    assert not res.ok and "Too many" in res.reason


async def test_unknown_number_must_use_otp():
    h = FakeHospital()
    ctx = make_ctx(h)
    res = await run(ctx, "verify_caller", method="dob", value="1997-01-09")
    assert not res.ok and "OTP" in res.reason
    # send: not verified yet, so reported as a refusal that explains the next step
    res = await run(ctx, "verify_caller", method="otp", value="", patient_id="pat_asha")
    assert not res.ok and "ending 3441" in res.reason
    code = h.sms[-1]["body"].split()[-1]
    assert h.sms[-1]["to"].endswith("3441")
    res = await run(ctx, "verify_caller", method="otp", value="000000")
    assert not res.ok and "wrong" in res.reason
    res = await run(ctx, "verify_caller", method="otp", value=f" {code} ")
    assert res.ok and ctx.caller_verified and "pat_asha" in ctx.can_book_for


async def test_lookup_patient():
    ctx = await as_ravi(FakeHospital())
    res = await run(ctx, "lookup_patient")
    family = [p for p in res.result["patients"] if p["caller_relation"] == "son"]
    assert family == [{"age": family[0]["age"], "caller_relation": "son", "caller_can_book": True}]
    assert "lakshmi" not in str(res.result).lower()  # not verified yet: no names, no ids
    ctx.caller_verified = True
    res = await run(ctx, "lookup_patient")
    people = {p["patient_id"]: p for p in res.result["patients"]}
    assert people["pat_lakshmi"]["first_name"] == "Lakshmi"
    assert "phone" not in str(res.result) and "1962" not in str(res.result)  # no PII
    res = await run(ctx, "lookup_patient", name="asha", dob="1997-01-09")
    assert [p["patient_id"] for p in res.result["patients"]] == ["pat_asha"]
    unknown = make_ctx(FakeHospital())
    res = await run(unknown, "lookup_patient")
    assert not res.ok and "not on record" in res.reason


# --------------------------------------------------------------------- slots


async def test_check_slots_by_department_and_part_of_day():
    ctx = await as_ravi(FakeHospital(), state=S.COLLECT_DETAILS, verified=True)
    res = await run(
        ctx,
        "check_slots",
        department="General Medicine OPD",
        date_from="tomorrow",
        part_of_day="morning",
    )
    assert res.ok, res.reason
    opts = res.result["options"]
    assert len(opts) == 3 and all(o["doctor"] == "Dr. Ananya Rao" for o in opts)
    assert [o["label"].split(", ")[-1] for o in opts] == [
        "ಬೆಳಿಗ್ಗೆ 9:00",
        "ಬೆಳಿಗ್ಗೆ 10:30",
        "ಬೆಳಿಗ್ಗೆ 11:00",
    ]
    assert all(o["label"].startswith("ನಾಳೆ, ") for o in opts)
    res = await run(ctx, "check_slots", department="Dermatology")
    assert not res.ok and "Cardiology" in res.reason and "General Medicine" in res.reason


async def test_book_slot_through_all_guards():
    h = FakeHospital()
    slot = h.slot_id("prac_rao", TOMORROW, 10, 30)
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK)
    res = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert not res.ok and "not verified" in res.reason
    ctx.caller_verified = True
    res = await run(ctx, "book_slot", patient_id="pat_asha", slot_id=slot)
    assert not res.ok and "not linked" in res.reason
    res = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert res.ok, res.reason
    assert res.result["doctor"] == "Dr. Ananya Rao" and h.slots[slot]["status"] == "busy"
    again = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert again.ok and again.result["duplicate"] and len(h.appointments) == 1
    res = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id="slot_nope")
    assert not res.ok and "has not chosen" in res.reason  # an id that no tool returned
    ctx.slots_heard["slot_gone"] = 0  # returned earlier, and since then not in the schedule
    ctx.caller_turns = 1
    res = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id="slot_gone")
    assert not res.ok and "no slot" in res.reason


async def test_book_slot_race_conflict_is_not_a_failure():
    h = FakeHospital()
    slot = h.slot_id("prac_rao", TOMORROW, 11, 0)
    h.race_taken.add(slot)  # free when the guard looks, taken when we POST
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK, verified=True)
    res = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert not res.ok and "just taken" in res.reason and ctx.booking_failures == 0


async def test_booking_down_twice_opens_callback_and_never_confirms():
    h = FakeHospital()
    h.booking_down = True
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK, verified=True)
    slot = h.slot_id("prac_rao", TOMORROW, 9, 0)
    first = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert not first.ok and "once more" in first.reason and not ctx.store.callbacks
    second = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=slot)
    assert not second.ok and "Do NOT say" in second.reason
    (ticket,) = ctx.store.callbacks.values()
    assert "pat_lakshmi" in ticket["details"] and slot in ticket["details"]
    assert not h.appointments


async def test_reschedule_books_new_then_cancels_old():
    h = FakeHospital()
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK, verified=True)
    old_slot = h.slot_id("prac_rao", TOMORROW, 9, 0)
    booked = await run(ctx, "book_slot", patient_id="pat_lakshmi", slot_id=old_slot)
    ctx.journey = replace(ctx.journey, state=S.REMIND_RESCHEDULE)
    new_slot = h.slot_id("prac_rao", TOMORROW, 15, 0)
    aid = booked.result["appointment_id"]
    wrong = await run(
        ctx, "reschedule", patient_id="pat_ravi", appointment_id=aid, new_slot_id=new_slot
    )
    assert not wrong.ok
    res = await run(
        ctx, "reschedule", patient_id="pat_lakshmi", appointment_id=aid, new_slot_id=new_slot
    )
    assert res.ok, res.reason
    assert h.appointments[aid]["status"] == "cancelled" and h.slots[old_slot]["status"] == "free"
    assert h.slots[new_slot]["status"] == "busy" and res.result["cancelled_appointment_id"] == aid


# ----------------------------------------------------------- messages / people


async def test_send_confirmation_kannada_and_idempotent():
    h = FakeHospital()
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK, verified=True)
    booked = await run(
        ctx, "book_slot", patient_id="pat_lakshmi", slot_id=h.slot_id("prac_rao", TOMORROW, 10, 30)
    )
    aid = booked.result["appointment_id"]
    ctx.journey = replace(ctx.journey, state=S.CONFIRM_WHATSAPP)
    res = await run(ctx, "send_confirmation", template="booking_confirmed", appointment_id=aid)
    assert res.ok, res.reason
    assert "ಖಚಿತವಾಗಿದೆ" in res.result["body"] and "Dr. Ananya Rao" in res.result["body"]
    assert "Lakshmi" in res.result["body"] and res.result["queued"]
    again = await run(ctx, "send_confirmation", template="booking_confirmed", appointment_id=aid)
    assert again.ok and not again.result["queued"] and len(ctx.store.outbox) == 1
    ((_, row),) = ctx.store.outbox.values()
    assert row.patient_id == "pat_ravi"  # the caller (son) gets the WhatsApp
    prep = await run(ctx, "send_confirmation", template="prep_instructions", appointment_id=aid)
    assert prep.ok and "ಟೀ, ಕಾಫಿ" in prep.result["body"]  # from the approved Kannada doc


async def test_queue_status():
    h = FakeHospital()
    ctx = await as_ravi(h, state=S.OFFER_AND_BOOK, verified=True)
    booked = await run(
        ctx, "book_slot", patient_id="pat_lakshmi", slot_id=h.slot_id("prac_rao", TOMORROW, 9, 0)
    )
    ctx.journey = replace(ctx.journey, state=S.QUEUE_VISIT_DAY)
    res = await run(ctx, "queue_status", appointment_id=booked.result["appointment_id"])
    assert res.result == {"token": 14, "now_serving": 9, "ahead": 5, "leave_by": "09:50"}
    res = await run(ctx, "queue_status", appointment_id="appt_nope")
    assert not res.ok and "No appointment" in res.reason


async def test_create_callback_works_without_fhir():
    h = FakeHospital()
    h.booking_down = True
    ctx = await as_ravi(h)
    res = await run(ctx, "create_callback", reason="wants a call", within_minutes=30)
    assert res.ok and res.result["within_minutes"] == 30
    assert ctx.store.callbacks[res.result["ticket_id"]]["journey_id"] is None  # provisional


@pytest.mark.parametrize("persisted", [True, False])
async def test_escalate_pages_staff_and_writes_row_when_possible(persisted):
    h = FakeHospital()
    store = demo_store()
    ctx = await as_ravi(h, store=store, verified=True)
    if persisted:
        ctx.journey = store.add_journey("pat_lakshmi")
        ctx.journey_persisted = True
    res = await run(ctx, "escalate", target="duty_nurse", reason="chest pain")
    assert res.ok and res.result["paged"] and h.pages[-1]["target"] == "duty_nurse"
    assert res.result["summary"]["patient_label"].startswith("L•••• M••••, ")
    row = store.escalations[res.result["escalation_id"]]  # also for a caller without a journey
    assert row["journey_id"] == (ctx.journey.journey_id if persisted else None)
    assert ctx.case_id == res.result["escalation_id"]


def test_spoken_labels_are_localized():
    from datetime import datetime, time

    from anshin_core.tools.common import IST, spoken_label

    monday = datetime.combine(date(2026, 11, 30), time(14, 30), IST)
    assert spoken_label(monday, "en").endswith("Monday 30 November, 2:30 afternoon")
    assert spoken_label(monday, "kn").endswith("ಸೋಮವಾರ 30 ನವೆಂಬರ್, ಮಧ್ಯಾಹ್ನ 2:30")
    assert spoken_label(monday, "hi").endswith("सोमवार 30 नवंबर, दोपहर 2:30")
    tomorrow = datetime.combine(TOMORROW, time(9, 0), IST)
    assert spoken_label(tomorrow, "kn").startswith("ನಾಳೆ, ")
    assert spoken_label(tomorrow, "hi").startswith("कल, ")


def test_calendar_line_names_relative_days() -> None:
    from datetime import date

    from anshin_core.prompts.builder import calendar_line

    line = calendar_line(date(2026, 11, 29))
    assert "Sun 2026-11-29 (today)" in line
    assert "Mon 2026-11-30 (tomorrow)" in line
    assert "Tue 2026-12-01 (day after tomorrow)" in line
    assert "Fri 2026-12-04" in line
