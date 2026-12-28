"""A clinic's own Excel or CSV list of doctors -> ``ClinicPreview``.

Code reads the sheet, not the LLM: the same sheet always gives the same answer, and a time that
could mean two things ("5 to 7") is a problem to correct, never a guess. A person confirms the
result before anything is saved (``routers/clinic.py``).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any

from anshin_core.models import ClinicDoctor, ClinicHours, ClinicPreview, ClinicProblem
from anshin_core.visit_reason import known_departments
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

MAX_BYTES = 1_000_000
MAX_UNPACKED = 20_000_000
MAX_ROWS = 300
MAX_DOCTORS = 50

COLUMNS = {
    "doctor": "doctor doctors doctorname nameofdoctor name dr consultant",
    "department": "department dept speciality specialty specialisation specialization",
    "days": "day days workingdays availabledays opddays",
    "start": "from start starttime fromtime",
    "end": "to till end endtime totime",
    "timings": "timing timings time times hours opdtimings opdhours consultationhours",
    "minutes": "minutes minutespervisit minutesperpatient slotminutes slot duration",
    "languages": "language languages languagesspoken",
    "qualification": "qualification qualifications degree degrees",
}
HEADERS = {word: column for column, words in COLUMNS.items() for word in words.split()}

#: how clinics write the departments that visit_reason.py knows
DEPARTMENTS = {
    "General Medicine": "general medicine|general physician|physician|internal medicine|medicine"
    "|family medicine|family physician|general practice|general practitioner|gp|general",
    "Cardiology": "cardiology|cardiologist|cardiac|heart",
    "Diabetology": "diabetology|diabetologist|diabetes",
    "Orthopaedics": "orthopaedics|orthopedics|orthopaedic|orthopedic|orthopaedician|ortho|bone",
    "Paediatrics": "paediatrics|pediatrics|paediatrician|pediatrician|child specialist|children",
    "Gynaecology": "gynaecology|gynecology|gynaecologist|gynecologist|obg|obgyn"
    "|obstetrics and gynaecology|obstetrics and gynecology",
    "Dentistry": "dentistry|dentist|dental",
    "Dermatology": "dermatology|dermatologist|skin",
    "ENT": "ent|ear nose throat|ear nose and throat|otolaryngology",
    "Ophthalmology": "ophthalmology|ophthalmologist|eye",
}
KNOWN_AS = {name: dept for dept, names in DEPARTMENTS.items() for name in names.split("|")}

LANGUAGES = {
    "kannada": "kn",
    "hindi": "hi",
    "english": "en",
    "tamil": "ta",
    "telugu": "te",
    "malayalam": "ml",
    "marathi": "mr",
    "urdu": "ur",
    "bengali": "bn",
    "gujarati": "gu",
}
DAY = (
    r"(mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?"
    r"|fri(?:day)?|sat(?:urday)?|sun(?:day)?)"
)
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
EVERY_DAY = {"daily", "all days", "every day", "everyday", "all"}
WEEKDAYS = {"weekdays", "week days"}


class SheetError(ValueError):
    """The file cannot be read at all."""


# ---------------------------------------------------------------------------------- the file
def rows_of(data: bytes, filename: str) -> list[list[Any]]:
    if len(data) > MAX_BYTES:
        raise SheetError("The file is larger than 1 MB. A list of doctors is much smaller.")
    if data[:4] == b"PK\x03\x04":
        return _xlsx(data)
    if data[:4] == b"\xd0\xcf\x11\xe0" or filename.lower().endswith(".xls"):
        raise SheetError("This is the old Excel format. In Excel, save it as .xlsx.")
    if b"\x00" in data[:2000] or not data.strip():
        raise SheetError("This is not an Excel (.xlsx) or CSV file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    head = text[:2000]
    delimiter = max(",;\t", key=head.count)
    return [list(r) for r in csv.reader(io.StringIO(text), delimiter=delimiter)][: MAX_ROWS + 1]


def _xlsx(data: bytes) -> list[list[Any]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                raise SheetError("The file is too large.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        return [list(r) for r in sheet.iter_rows(max_row=MAX_ROWS + 1, values_only=True)]
    except SheetError:
        raise
    except Exception as exc:  # noqa: BLE001 - a damaged file fails in many ways inside openpyxl
        raise SheetError("This Excel file cannot be opened. Save it again as .xlsx.") from exc


def clean(value: Any) -> str:
    """One line of plain text. The names go into the LLM's prompt, so no brackets or backticks."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = "".join(ch if ch.isprintable() and ch not in "`<>{}[]|" else " " for ch in str(value))
    return " ".join(text.split())


# --------------------------------------------------------------------------------- the cells
def days_of(text: str) -> list[int]:
    """'Mon-Sat', 'Mon, Wed & Fri', 'Monday to Friday', 'Daily'. ValueError if not sure."""
    t = " ".join(text.lower().replace(".", "").split())
    if t in EVERY_DAY:
        return list(range(7))
    if t in WEEKDAYS:
        return list(range(5))
    item = rf"{DAY}(?:\s*(?:-|–|—|to)\s*{DAY})?"
    if not re.fullmatch(rf"{item}(?:\s*(?:,|&|/|;|and|\s)\s*{item})*", t):
        raise ValueError(f"the days '{text}' are not clear. Write for example Mon-Sat")
    out: set[int] = set()
    for a, b in re.findall(item, t):
        first, last = DAYS.index(a[:3]), DAYS.index((b or a)[:3])
        out |= {(first + i) % 7 for i in range((last - first) % 7 + 1)}
    return sorted(out)


CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?(?::\d{2})?\s*(am|pm|noon)?"


def _half(hour: int, minute: int, half: str | None) -> int:
    """Minutes since midnight."""
    if hour > 23 or minute > 59 or (half in ("am", "pm") and not 1 <= hour <= 12):
        raise ValueError
    if half in ("am", "pm"):
        hour = hour % 12 + (12 if half == "pm" else 0)
    return hour * 60 + minute


def range_of(text: str) -> tuple[str, str]:
    """'10:00 - 13:00', '10 am to 1 pm', '5-7 pm'. ValueError if it can mean two things."""
    t = re.sub(r"([ap])\.?\s?m\b\.?", r"\1m", text.lower())
    m = re.fullmatch(rf"\s*{CLOCK}\s*(?:-|–|—|to|till|until)\s*{CLOCK}\s*", t)
    unclear = ValueError(f"the time '{text}' is not clear. Write for example 10:00 am to 1:00 pm")
    if not m:
        raise unclear
    h1, m1, half1, h2, m2, half2 = m.groups()
    a = (int(h1), int(m1 or 0))
    b = (int(h2), int(m2 or 0))
    half1, half2 = (("pm" if h == "noon" else h) for h in (half1, half2))
    try:
        if half1 and half2 or not (half1 or half2):
            start, end = _half(*a, half1), _half(*b, half2)
            if not half1 and start < 7 * 60:  # "5 to 7": nobody can know
                raise unclear
        else:  # "10 to 1 pm", "10 am - 1": the other half is the one that makes sense
            pairs = [
                (_half(*a, half1 or x), _half(*b, half2 or x)) for x in (half1 or half2, "am", "pm")
            ]
            start, end = next(p for p in pairs if p[0] < p[1])
    except (ValueError, StopIteration):
        raise unclear from None
    if end <= start:
        raise ValueError(f"the time '{text}' ends before it starts. Write am or pm")
    return f"{start // 60:02}:{start % 60:02}", f"{end // 60:02}:{end % 60:02}"


def _clock_text(value: Any) -> str:
    """Excel keeps a time as a time, or as a part of a day (0.5 = noon). Both are clear."""
    if isinstance(value, float) and 0 < value < 1:
        minutes = round(value * 24 * 60)
        value = time(minutes // 60, minutes % 60)
    return f"{value:%I:%M %p}" if isinstance(value, datetime | time) else clean(value)


def department_of(text: str) -> tuple[str, bool]:
    """The name that Anshin uses, and if it can choose it from the reason of a visit."""
    key = " ".join(re.sub(r"[^a-z ]", " ", text.lower().replace("&", " and ")).split())
    dept = KNOWN_AS.get(key.removesuffix(" department").removesuffix(" surgeon"))
    return (dept, True) if dept else (text, text in known_departments())


def doctor_name(text: str) -> str:
    bare = re.sub(r"^(?:dr|doctor)\b[.\s]*", "", text, flags=re.IGNORECASE).strip()
    return f"Dr. {bare}" if bare else ""


def _languages(text: str) -> list[str]:
    out = []
    for word in filter(None, re.split(r"[,;/&\s]+|\band\b", text.lower())):
        code = LANGUAGES.get(word) or (word if word in LANGUAGES.values() else None)
        if code is None:
            raise ValueError(f"the language '{word}' is not known")
        out.append(code)
    return list(dict.fromkeys(out))


# --------------------------------------------------------------------------------- the sheet
@dataclass
class _Doctor:
    row: int
    department: str
    by_reason: bool
    minutes: int = 15
    languages: list[str] = field(default_factory=list)
    qualification: str = ""
    hours: list[ClinicHours] = field(default_factory=list)


def _header(rows: list[list[Any]]) -> tuple[int, dict[str, int]]:
    for i, row in enumerate(rows[:15]):
        found: dict[str, int] = {}
        for col, cell in enumerate(row):
            word = re.sub(r"\(.*?\)|[^a-z]", "", clean(cell).lower())
            if word in HEADERS:
                found.setdefault(HEADERS[word], col)
        if "doctor" in found and len(found) >= 3:
            return i, found
    raise SheetError(
        "No row with the column names was found. The sheet needs the columns Doctor, Department, "
        "Days, From and To. The example sheet shows how."
    )


def _title(rows: list[list[Any]]) -> str | None:
    """A sheet often has the clinic's name above the table."""
    cells = [clean(c) for row in rows for c in row if clean(c)]
    return cells[0][:80] if cells and len(cells[0]) >= 2 else None


def slots_per_week(hours: list[ClinicHours], minutes: int) -> int:
    return sum(len(h.days) * ((_min(h.end) - _min(h.start)) // minutes) for h in hours)


def _min(clock: str) -> int:
    return int(clock[:2]) * 60 + int(clock[3:])


def check_hours(hours: list[ClinicHours], minutes: int) -> str | None:
    """Why these hours cannot be used, or ``None``."""
    for i, a in enumerate(hours):
        if _min(a.end) - _min(a.start) < minutes:
            return f"{a.start} to {a.end} is shorter than one visit of {minutes} minutes"
        for b in hours[:i]:
            if set(a.days) & set(b.days) and a.start < b.end and b.start < a.end:
                return f"{a.start} to {a.end} overlaps {b.start} to {b.end}"
    return None


def read_sheet(data: bytes, filename: str) -> ClinicPreview:
    rows = rows_of(data, filename)
    top, col = _header(rows)
    has_time = "timings" in col or {"start", "end"} <= col.keys()
    if not {"department", "days"} <= col.keys() or not has_time:
        raise SheetError(
            "The sheet needs the columns Department and Days, and From and To (or Timings)."
        )
    problems = []
    if len(rows) > MAX_ROWS:
        problems.append(ClinicProblem(row=0, text=f"Only the first {MAX_ROWS} rows were read."))
    doctors: dict[str, _Doctor] = {}
    names: dict[str, str] = {}
    name = dept = ""
    for i, row in enumerate(rows[top + 1 : MAX_ROWS], start=top + 2):
        cell = {k: row[c] if c < len(row) else None for k, c in col.items()}
        if not any(clean(v) for v in cell.values()):
            continue
        try:
            # An empty name or department is the one above: merged cells, a second timing.
            if clean(cell["doctor"]):
                name, dept = doctor_name(clean(cell["doctor"])), ""
            dept = clean(cell["department"]) or dept
            if not name or len(name) > 80:
                raise ValueError("the doctor's name is missing or too long")
            if not dept or len(dept) > 80:
                raise ValueError("the department is missing or too long")
            canonical, by_reason = department_of(dept)
            days = days_of(clean(cell["days"]))
            if "start" in col and "end" in col and clean(cell["start"]):
                spans = [f"{_clock_text(cell['start'])} - {_clock_text(cell['end'])}"]
            else:
                text = clean(str(cell.get("timings") or "").replace("\n", ","))
                spans = [x for x in re.split(r"[,;&/]|\band\b", text) if x.strip()]
            if not spans:
                raise ValueError("the time is missing")
            hours = [
                ClinicHours(days=days, start=a, end=b) for a, b in (range_of(x) for x in spans)
            ]
            minutes_text = clean(cell.get("minutes")).lower().removesuffix("minutes")
            minutes_text = minutes_text.removesuffix("mins").removesuffix("min").strip()
            if minutes_text and not (minutes_text.isdigit() and 5 <= int(minutes_text) <= 120):
                raise ValueError("the minutes per visit must be a number from 5 to 120")
            languages = _languages(clean(cell.get("languages")))
            d = doctors.get(name.casefold()) or _Doctor(i, canonical, by_reason)
            if d.department != canonical:
                raise ValueError(f"{name} is already in {d.department}. One doctor, one department")
            minutes = int(minutes_text) if minutes_text else d.minutes
            if why := check_hours([*d.hours, *hours], minutes):
                raise ValueError(why)
        except ValueError as exc:
            problems.append(ClinicProblem(row=i, text=str(exc)))
            continue
        d.minutes = minutes
        d.languages = languages or d.languages
        d.qualification = clean(cell.get("qualification"))[:200] or d.qualification
        d.hours += hours
        doctors[name.casefold()] = d
        names.setdefault(name.casefold(), name)
    if len(doctors) > MAX_DOCTORS:
        problems.append(ClinicProblem(row=0, text=f"Only {MAX_DOCTORS} doctors can be used."))
    if not doctors and not problems:
        problems.append(ClinicProblem(row=0, text="There is no doctor under the column names."))
    return ClinicPreview(
        clinic_name=_title(rows[:top]),
        doctors=[
            ClinicDoctor(
                name=names[key],
                department=d.department,
                by_reason=d.by_reason,
                hours=d.hours,
                minutes=d.minutes,
                languages=d.languages,
                qualification=d.qualification,
                slots_per_week=slots_per_week(d.hours, d.minutes),
            )
            for key, d in list(doctors.items())[:MAX_DOCTORS]
        ],
        problems=problems,
    )


# ------------------------------------------------------------------------------- the example
EXAMPLE = [
    ["Sunrise Clinic (example)"],
    [],
    ["Doctor", "Department", "Days", "From", "To", "Minutes per visit", "Languages"]
    + ["Qualification"],
    ["Dr. Nisha Kamath", "General Physician", "Mon-Sat", "10:00 am", "1:00 pm", 15]
    + ["Kannada, English", "MBBS, MD"],
    ["Dr. Nisha Kamath", "General Physician", "Mon-Fri", "5:00 pm", "8:00 pm", 15, "", ""],
    ["Dr. Vikram Hegde", "Dentist", "Mon, Wed, Fri", "4:00 pm", "8:00 pm", 30]
    + ["Kannada, Hindi, English", "BDS, MDS"],
    ["Dr. Leela Thomas", "Child specialist", "Mon-Sat", "9:30 am", "12:30 pm", 20]
    + ["Hindi, English", "MBBS, DCH"],
]


def example_sheet() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Doctors"
    for row in EXAMPLE:
        sheet.append(row)
    for cell in (sheet["A1"], *sheet[3]):
        cell.font = Font(bold=True)
    for letter, width in zip("ABCDEFGH", (24, 20, 16, 11, 11, 18, 26, 18), strict=True):
        sheet.column_dimensions[letter].width = width
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
