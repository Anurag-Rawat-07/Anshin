"""The hospital's side of a lab call: a clean start, and what is in the database afterwards.
Runs in the api container, only ever on the lab's own database.

From the shell (the audio run), with the folder of the saved calls:
``python world.py todo <folder> [cases]``, ``python world.py prepare|after <folder> <scenario id>``.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from anshin_core.config import get_settings
from app.db.models import (
    Call,
    CallbackTicket,
    Escalation,
    Journey,
    JourneyEvent,
    MockAppointment,
    MockPractitioner,
    MockSlot,
)
from app.db.session import SessionLocal
from app.deps import HOSPITAL_ID, IST
from sqlalchemy import select, update


def guard() -> None:
    """This file cancels every visit, so it refuses any database but the lab's."""
    if "/anshin_lab" not in os.environ.get("DATABASE_URL", ""):
        raise SystemExit("world.py works only on the database anshin_lab")


async def prepare(case: dict[str, Any]) -> dict[str, Any]:
    """No visits, no open journeys, no open cases (an open one would still ring the nurse and
    open a ticket in the next call). Then ``setup.visit``, and the free slots at that moment."""
    guard()
    visit = None
    async with SessionLocal() as s:
        old = (
            await s.scalars(select(MockAppointment).where(MockAppointment.status == "booked"))
        ).all()
        for a in old:
            a.status = "cancelled"
            if a.slot_id and (slot := await s.get(MockSlot, a.slot_id)):
                slot.status = "free"
        await s.execute(update(Journey).where(Journey.is_active).values(is_active=False))
        await s.execute(update(Escalation).values(status="closed", next_action_at=None))
        await s.flush()
        if spec := (case.get("setup") or {}).get("visit"):
            visit = await _visit(s, spec)
        await s.commit()
        doctors = {d.id: d for d in (await s.scalars(select(MockPractitioner))).all()}
        q = select(MockSlot).where(MockSlot.status == "free", MockSlot.start > datetime.now(IST))
        free = [
            {
                "id": x.id,
                "start": x.start.astimezone(IST).isoformat(),
                "department": doctors[x.practitioner_id].department,
            }
            for x in (await s.scalars(q.order_by(MockSlot.start))).all()
        ]
    return {"visit": visit, "free_slots": free}


async def _visit(s, spec: dict[str, Any]) -> dict[str, Any]:
    day = datetime.now(IST).replace(hour=0, minute=0, second=0) + timedelta(days=spec["days"])
    q = select(MockSlot).where(
        MockSlot.practitioner_id == spec["practitioner"],
        MockSlot.status == "free",
        MockSlot.start >= day,
    )
    slot = (await s.scalars(q.order_by(MockSlot.start))).first()
    slot.status = "busy"
    a = MockAppointment(
        id=f"appt_lab_{secrets.token_hex(4)}",
        hospital_id=HOSPITAL_ID,
        patient_id=spec["patient"],
        practitioner_id=slot.practitioner_id,
        slot_id=slot.id,
        start=slot.start,
        status="booked",
        reason="visit",
    )
    s.add(a)
    s.add(
        Journey(
            id=f"jrn_lab_{secrets.token_hex(4)}",
            hospital_id=HOSPITAL_ID,
            patient_id=spec["patient"],
            state="REMIND_RESCHEDULE",
            summary="Visit booked.",
        )
    )
    return {
        "id": a.id,
        "patient_id": a.patient_id,
        "practitioner_id": a.practitioner_id,
        "start": slot.start.astimezone(IST).isoformat(),
    }


async def after() -> dict[str, Any]:
    """Every visit that is booked now, and the one from ``setup`` even when it is cancelled."""
    guard()
    async with SessionLocal() as s:
        doctors = {d.id: d for d in (await s.scalars(select(MockPractitioner))).all()}
        q = select(MockAppointment).where(
            (MockAppointment.status == "booked") | MockAppointment.id.startswith("appt_lab_")
        )
        rows = []
        for a in (await s.scalars(q)).all():
            slot = await s.get(MockSlot, a.slot_id) if a.slot_id else None
            rows.append(
                {
                    "id": a.id,
                    "patient_id": a.patient_id,
                    "practitioner_id": a.practitioner_id,
                    "department": doctors[a.practitioner_id].department,
                    "start": a.start.astimezone(IST).isoformat(),
                    "status": a.status,
                    "slot_status": slot.status if slot else None,
                }
            )
    return {"appointments": rows}


async def heard(call: dict[str, Any]) -> dict[str, Any]:
    """An audio call in the same shape as a text call, from what the database has about it.
    A caller who was never identified has no journey, but always an escalation or a ticket."""
    room = call["room"]
    async with SessionLocal() as s:
        row = await s.get(Call, room)
        journey = await s.get(Journey, row.journey_id) if row and row.journey_id else None
        q = select(JourneyEvent).where(JourneyEvent.call_id == room).order_by(JourneyEvent.id)
        events = [
            {"type": e.type, "payload": e.payload}
            for e in (await s.scalars(q)).all()
            if e.type.startswith("tool.")
        ]
        cases = (await s.scalars(select(Escalation).where(Escalation.call_id == room))).all()
        events += [
            {"type": "escalation.created", "payload": {"target": e.target, "urgency": e.urgency}}
            for e in cases
        ]
        tickets = select(CallbackTicket.id).where(CallbackTicket.call_id == room)
        callbacks = list((await s.scalars(tickets)).all())
    rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    levels = [e.urgency for e in cases] + ([journey.urgency] if journey else [])
    transcript = []
    for t in call["turns"]:
        understood = f"\n(Anshin heard: {t['heard'] or 'nothing'})"
        secs = t["first_ms"] / 1000 if t["first_ms"] is not None else None
        transcript.append([t["caller"] + understood, t["agent"], secs])
    return {
        "kind": "audio",
        "turns": call["turns"],
        "transcript": transcript,
        "events": events,
        "events_after_turn": [len(events)] * len(transcript),
        "error": None,
        "state": journey.state if journey else None,
        "urgency": max(levels, key=rank.__getitem__, default=None),
        "new_callbacks": callbacks,
        "patients_on_number": [],
        "call_problems": call["problems"],
        "notes": call["notes"],
    }


async def main() -> None:
    from run import grade
    from scenarios import AUDIO, load, saved_call
    from scenarios import select as pick
    from version import commit

    what, folder = sys.argv[1], Path(sys.argv[2])
    cases = load(AUDIO)
    if what == "todo":
        for c in pick(cases, " ".join(sys.argv[3:])):
            if saved_call(folder / f"{c['id']}.json", c) is None:
                print(c["id"])
        return
    case = next(c for c in cases if c["id"] == sys.argv[3])
    before = folder / f"{case['id']}.before.json"
    if what == "prepare":
        before.write_text(json.dumps(await prepare(case), ensure_ascii=False), encoding="utf-8")
        return
    made = folder / f"{case['id']}.call.json"
    res = {
        "case": case,
        "before": json.loads(before.read_text(encoding="utf-8")),
        "after": await after(),
        **await heard(json.loads(made.read_text(encoding="utf-8"))),
        "at": datetime.now(IST).isoformat(timespec="seconds"),
        "commit": commit(),
        "engine": folder.parent.name.split("-")[0],
        "server": os.getenv("LAB_SERVER") or "laptop",
        "llm": f"{get_settings().llm_provider} {get_settings().llm_model}",
    }
    (folder / f"{case['id']}.json").write_text(
        json.dumps(grade(res), ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    before.unlink()
    made.unlink()


if __name__ == "__main__":
    asyncio.run(main())
