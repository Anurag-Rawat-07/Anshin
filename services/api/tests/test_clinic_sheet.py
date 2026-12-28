"""Reading a clinic's own list of doctors (app/clinic_sheet.py, app/clinic_setup.py)."""

from __future__ import annotations

import io
from datetime import datetime, time

import pytest
from anshin_core.models import ClinicDoctor, ClinicHours, ClinicSetup
from app.clinic_setup import BadSetup, checked, doctor_id, slot_rows, timing_line
from app.clinic_sheet import (
    SheetError,
    days_of,
    department_of,
    example_sheet,
    range_of,
    read_sheet,
)
from app.deps import IST
from openpyxl import Workbook

HEAD = ["Doctor", "Department", "Days", "From", "To"]


def sheet(*rows) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(list(row))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def read(*rows):
    return read_sheet(sheet(*rows), "list.xlsx")


def hours(d) -> list[tuple]:
    return [(h.days, h.start, h.end) for h in d.hours]


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("Mon-Sat", [0, 1, 2, 3, 4, 5]),
        ("Monday to Friday", [0, 1, 2, 3, 4]),
        ("Mon, Wed & Fri", [0, 2, 4]),
        ("tue/thurs", [1, 3]),
        ("Mon – Wed, Sat", [0, 1, 2, 5]),
        ("Sat-Mon", [0, 5, 6]),
        ("Mon Wed Fri", [0, 2, 4]),
        ("Daily", [0, 1, 2, 3, 4, 5, 6]),
        ("Weekdays", [0, 1, 2, 3, 4]),
    ],
)
def test_days(text, days):
    assert days_of(text) == days


@pytest.mark.parametrize("text", ["", "MWF", "Mon-Sat except Wed", "by appointment", "monsoon"])
def test_days_that_are_not_clear(text):
    with pytest.raises(ValueError):
        days_of(text)


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("10:00 - 13:00", ("10:00", "13:00")),
        ("10 am to 1 pm", ("10:00", "13:00")),
        ("10 to 1 pm", ("10:00", "13:00")),
        ("10 am - 1", ("10:00", "13:00")),
        ("5-7 pm", ("17:00", "19:00")),
        ("9.30 A.M. - 12 noon", ("09:30", "12:00")),
        ("11 to 12 pm", ("11:00", "12:00")),
        ("5:30PM–8PM", ("17:30", "20:00")),
        ("06:30 am - 9 am", ("06:30", "09:00")),
    ],
)
def test_times(text, span):
    assert range_of(text) == span


@pytest.mark.parametrize("text", ["5 to 7", "10-1", "25:00 - 26:00", "13 pm - 2 pm", "morning"])
def test_a_time_that_can_mean_two_things_is_never_guessed(text):
    with pytest.raises(ValueError):
        range_of(text)


def test_departments_as_clinics_write_them():
    assert department_of("General Physician") == ("General Medicine", True)
    assert department_of("Ortho. Surgeon") == ("Orthopaedics", True)
    assert department_of("Obstetrics & Gynaecology") == ("Gynaecology", True)
    assert department_of("Physiotherapy") == ("Physiotherapy", False)


def test_the_example_sheet_is_read_without_a_problem():
    p = read_sheet(example_sheet(), "example.xlsx")
    assert not p.problems and p.clinic_name == "Sunrise Clinic (example)"
    kamath, hegde, thomas = p.doctors
    assert (kamath.name, kamath.department) == ("Dr. Nisha Kamath", "General Medicine")
    assert hours(kamath) == [
        ([0, 1, 2, 3, 4, 5], "10:00", "13:00"),
        ([0, 1, 2, 3, 4], "17:00", "20:00"),
    ]
    assert kamath.slots_per_week == 6 * 12 + 5 * 12 and kamath.languages == ["kn", "en"]
    assert (hegde.minutes, hegde.slots_per_week) == (30, 24)
    assert thomas.department == "Paediatrics"


def test_a_messy_sheet():
    p = read(
        ["Sri Clinic"],
        ["Contact the front desk for changes"],
        ["Sl No", "Name of Doctor", "Speciality", "Working Days", "OPD Timings"],
        [1, "asha  RAO", "Skin", "Mon-Fri", "10 am - 1 pm, 5 pm - 7 pm"],
        [2, None, None, "Sat", "10 am - 12 pm"],  # merged cells: still Dr. Rao
        [None, None, None, None, None],
        [3, "Dr Ravi", "Physio", "Daily", "5 to 7"],
        [4, "Doctor Uma", "Eye", "whenever", "10 am to 1 pm"],
    )
    assert p.clinic_name == "Sri Clinic"
    [d] = p.doctors
    assert (d.name, d.department) == ("Dr. asha RAO", "Dermatology")
    assert hours(d) == [
        ([0, 1, 2, 3, 4], "10:00", "13:00"),
        ([0, 1, 2, 3, 4], "17:00", "19:00"),
        ([5], "10:00", "12:00"),
    ]
    assert [x.row for x in p.problems] == [7, 8]
    assert "5 to 7" in p.problems[0].text and "whenever" in p.problems[1].text


def test_times_that_excel_stored_as_times():
    p = read(HEAD, ["Uma", "ENT", "Mon", time(6, 30), time(9)], ["Uma", "ENT", "Tue", 0.5, 0.75])
    assert not p.problems
    assert hours(p.doctors[0]) == [([0], "06:30", "09:00"), ([1], "12:00", "18:00")]


def test_rows_that_contradict_each_other():
    p = read(
        HEAD,
        ["Uma", "ENT", "Mon-Fri", "10 am", "1 pm"],
        ["Uma", "ENT", "Wed", "12 pm", "2 pm"],
        ["Uma", "Skin", "Sat", "10 am", "1 pm"],
    )
    assert len(p.doctors) == 1 and len(p.doctors[0].hours) == 1
    assert "overlaps" in p.problems[0].text and "already in ENT" in p.problems[1].text


def test_csv_from_excel():
    data = "Doctor;Dept;Days;From;To\r\nಉಮಾ;ENT;Mon;10:00;13:00\r\n".encode("utf-8-sig")
    p = read_sheet(data, "list.csv")
    assert p.doctors[0].name == "Dr. ಉಮಾ" and not p.problems


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"", "not an Excel"),
        (b"\x89PNG\r\n\x00\x00", "not an Excel"),
        (b"\xd0\xcf\x11\xe0 old", "old Excel"),
        (b"PK\x03\x04 broken", "cannot be opened"),
        (b"a,b\n1,2\n", "column names"),
        (b"x" * 1_000_001, "larger than 1 MB"),
    ],
)
def test_files_that_cannot_be_read(data, why):
    with pytest.raises(SheetError, match=why):
        read_sheet(data, "file")


def test_a_name_cannot_carry_marks_into_the_prompt():
    p = read(HEAD, ["Uma `{x}`\n# Rules", "ENT", "Mon", "10 am", "1 pm"])
    assert p.doctors[0].name == "Dr. Uma x # Rules"


UMA = ClinicDoctor(
    name="Dr. Uma", department="ENT", hours=[ClinicHours(days=[0], start="10:00", end="11:00")]
)


def test_what_the_browser_sends_back_is_checked_again():
    ok = checked(ClinicSetup(clinic_name=" Sri  Clinic ", doctors=[UMA]))
    assert ok.clinic_name == "Sri Clinic"
    wrong = ClinicHours(days=[0], start="11:00", end="10:00")
    backwards = UMA.model_copy(update={"hours": [wrong]})
    for doctors in ([UMA, UMA], [backwards], [UMA.model_copy(update={"hours": UMA.hours * 2})]):
        with pytest.raises(BadSetup):
            checked(ClinicSetup(clinic_name="Sri Clinic", doctors=doctors))


def test_slots_are_in_the_future_and_inside_the_hours():
    monday = datetime(2026, 12, 28, 10, 20, tzinfo=IST)
    rows = slot_rows("prac_c_uma", UMA, monday)
    assert [f"{r['start']:%a %H:%M}" for r in rows] == [
        *("Mon 10:30", "Mon 10:45"),  # today, what is left of it
        *("Mon 10:00", "Mon 10:15", "Mon 10:30", "Mon 10:45"),  # next week
    ]
    assert len({r["id"] for r in rows}) == len(rows)


def test_ids_and_the_line_for_questions_about_timings():
    assert doctor_id("Dr. Uma") == doctor_id("Dr. uma") != doctor_id("Dr. Ravi")
    assert len(doctor_id("Dr. " + "Very Long Name " * 6)) <= 40 and doctor_id("Dr. ಉಮಾ")
    assert timing_line(UMA) == "ENT, Dr. Uma: Monday: 10:00 am to 11:00 am."
