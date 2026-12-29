"""Anshin starts to work for a clinic that uploaded its own doctors, or for the demo hospital again.

One installation serves one hospital, so this replaces the doctors: the others become inactive.
Nothing is deleted that a booked visit needs.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from anshin_core.models import ClinicDoctor, ClinicNow, ClinicSetup
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import rag
from .clinic_sheet import DAY_NAMES, check_hours, clean, department_of, doctor_name
from .db.models import AuditLog, Hospital, MockAppointment, MockPractitioner, MockSlot
from .db.seed import slot_id
from .deps import HOSPITAL_ID, IST, settings

DAYS_AHEAD = 14
UPLOADED = "prac_c_"  # the ids of doctors from a sheet; the demo hospital's have no "c_"
ROWS_PER_INSERT = 2000


class BadSetup(ValueError):
    """The list cannot be used (422)."""


def doctor_id(name: str) -> str:
    """The same doctor in a corrected sheet is the same row, so their visits stay theirs."""
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower().removeprefix("dr.")).strip("_")
    digest = hashlib.sha256(name.casefold().encode()).hexdigest()[:6]
    return f"{UPLOADED}{slug[:20].rstrip('_')}_{digest}".replace("__", "_")


def checked(setup: ClinicSetup) -> ClinicSetup:
    """The browser sends back what a person confirmed; it is checked like a new sheet."""
    clinic = clean(setup.clinic_name)
    doctors = []
    for d in setup.doctors:
        name, dept = doctor_name(clean(d.name)), department_of(clean(d.department))[0]
        if len(name) < 5 or len(dept) < 2:
            raise BadSetup("every doctor needs a name and a department")
        if any(h.end <= h.start for h in d.hours):
            raise BadSetup(f"{name}: a time ends before it starts")
        if why := check_hours(d.hours, d.minutes):
            raise BadSetup(f"{name}: {why}")
        languages = [x for x in d.languages if re.fullmatch(r"[a-z]{2}", x)]
        doctors.append(
            d.model_copy(
                update={
                    "name": name,
                    "department": dept,
                    "languages": languages,
                    "qualification": clean(d.qualification),
                }
            )
        )
    if len(clinic) < 2:
        raise BadSetup("the clinic needs a name")
    if len({d.name.casefold() for d in doctors}) < len(doctors):
        raise BadSetup("a doctor is in the list twice")
    return setup.model_copy(update={"clinic_name": clinic, "doctors": doctors})


def slot_rows(pid: str, d: ClinicDoctor, now: datetime) -> list[dict]:
    rows = []
    for offset in range(DAYS_AHEAD):
        day = now.astimezone(IST).date() + timedelta(days=offset)
        for h in d.hours:
            if day.weekday() not in h.days:
                continue
            start, end = (
                datetime.fromisoformat(f"{day.isoformat()}T{clock}:00").replace(tzinfo=IST)
                for clock in (h.start, h.end)
            )
            while (until := start + timedelta(minutes=d.minutes)) <= end:
                if start > now:
                    rows.append(
                        {
                            "id": slot_id(pid, start),
                            "hospital_id": HOSPITAL_ID,
                            "practitioner_id": pid,
                            "start": start,
                            "end": until,
                            "status": "free",
                        }
                    )
                start = until
    return rows


def timing_line(d: ClinicDoctor) -> str:
    def clock(x: str) -> str:
        return f"{datetime.strptime(x, '%H:%M'):%I:%M %p}".lstrip("0").lower()

    spans = [
        f"{', '.join(DAY_NAMES[i] for i in h.days)}: {clock(h.start)} to {clock(h.end)}"
        for h in d.hours
    ]
    return f"{d.department}, {d.name}: {'; '.join(spans)}."


async def _replace_free_slots(s: AsyncSession, ids: list[str], rows: list[dict]) -> None:
    """The timings of these doctors are now ``rows``. A taken slot stays taken."""
    old = (
        MockSlot.practitioner_id.in_(ids),
        MockSlot.status == "free",
        MockSlot.start > func.now(),
    )
    booked_once = select(MockAppointment.slot_id).where(MockAppointment.slot_id.is_not(None))
    await s.execute(delete(MockSlot).where(*old, MockSlot.id.not_in(booked_once)))
    keep = {r["id"] for r in rows}
    left = (await s.scalars(select(MockSlot).where(*old))).all()
    for slot in left:  # a cancelled visit still points to it, so it cannot be deleted
        if slot.id not in keep:
            slot.status = "busy"
    await s.flush()
    for i in range(0, len(rows), ROWS_PER_INSERT):
        await s.execute(
            insert(MockSlot).values(rows[i : i + ROWS_PER_INSERT]).on_conflict_do_nothing()
        )


def _audit(s: AsyncSession, staff: str, action: str, detail: dict) -> None:
    s.add(
        AuditLog(
            hospital_id=HOSPITAL_ID,
            actor=f"staff:{staff}",
            action=action,
            target_type="hospital",
            target_id=HOSPITAL_ID,
            detail=detail,
        )
    )


async def use_clinic(s: AsyncSession, setup: ClinicSetup) -> ClinicNow:
    setup = checked(setup)
    hospital = await s.get_one(Hospital, HOSPITAL_ID, with_for_update=True)
    now = datetime.now(IST)
    ids, rows = [], []
    await s.execute(
        update(MockPractitioner)
        .where(MockPractitioner.hospital_id == HOSPITAL_ID)
        .values(active=False)
    )
    for d in setup.doctors:
        pid = doctor_id(d.name)
        values = {
            "name": d.name,
            "department": d.department,
            "languages": d.languages,
            "qualification": d.qualification,
            "active": True,
        }
        await s.execute(
            insert(MockPractitioner)
            .values(id=pid, hospital_id=HOSPITAL_ID, gender="unknown", **values)
            .on_conflict_do_update(index_elements=["id"], set_=values)
        )
        ids.append(pid)
        rows += slot_rows(pid, d, now)
    await _replace_free_slots(s, ids, rows)
    hospital.name = setup.clinic_name
    timings = [timing_line(d) for d in setup.doctors]
    hospital.meta = {**hospital.meta, "uploaded": True, "timings": timings}
    _audit(s, setup.staff, "clinic.use", {"doctors": len(ids), "slots": len(rows)})
    await s.commit()
    await rag.save_timings()
    return await clinic_now(s)


async def use_demo_hospital(s: AsyncSession, staff: str) -> ClinicNow:
    hospital = await s.get_one(Hospital, HOSPITAL_ID, with_for_update=True)
    path = Path(settings.data_dir) / "seed" / "hospitals.json"
    seeded = json.loads(path.read_text(encoding="utf-8"))
    uploaded = MockPractitioner.id.startswith(UPLOADED, autoescape=True)
    await s.execute(
        update(MockPractitioner)
        .where(MockPractitioner.hospital_id == HOSPITAL_ID)
        .values(active=~uploaded)
        .execution_options(synchronize_session=False)
    )
    hospital.name = next(h["name"] for h in seeded if h["id"] == HOSPITAL_ID)
    hospital.meta = {k: v for k, v in hospital.meta.items() if k not in ("uploaded", "timings")}
    _audit(s, staff, "clinic.reset", {})
    await s.commit()
    return await clinic_now(s)


async def clinic_now(s: AsyncSession) -> ClinicNow:
    hospital = await s.get_one(Hospital, HOSPITAL_ID)
    week = func.now() + timedelta(days=7)
    free = (
        select(MockSlot.practitioner_id, func.count().label("n"))
        .where(MockSlot.status == "free", MockSlot.start > func.now(), MockSlot.start < week)
        .group_by(MockSlot.practitioner_id)
        .subquery()
    )
    rows = await s.execute(
        select(MockPractitioner.name, MockPractitioner.department, func.coalesce(free.c.n, 0))
        .join(free, free.c.practitioner_id == MockPractitioner.id, isouter=True)
        .where(MockPractitioner.hospital_id == HOSPITAL_ID, MockPractitioner.active)
        .order_by(MockPractitioner.name)
    )
    return ClinicNow(
        name=hospital.name,
        uploaded=bool(hospital.meta.get("uploaded")),
        doctors=[{"name": n, "department": d, "free_this_week": c} for n, d, c in rows],
    )
