"""Prepares the demo data for a test call. Runs in the api container (run_calls.sh).

* ``save``: remember which journeys are open; ``restore``: put those back.
* ``fresh <patient>...``: put these patients' open journeys aside, so that a call starts clean (the
  demo data has one that is with the nurse, and then nothing may be booked).
* ``visit <patient>``: if their booked visit is in the past, move it to the day after tomorrow,
  where a new database would have it; and close, as staff do, a case an earlier test left open.

Nothing is deleted.
"""

import asyncio
import json
import sys
from datetime import datetime, timedelta

import httpx
from app.db.models import Escalation, Journey, MockAppointment
from app.db.session import SessionLocal
from app.deps import IST, get_redis
from sqlalchemy import select, update

API = "http://127.0.0.1:8000"
KEY = "anshin:campaign:open-journeys"


async def main(what: str, patients: list[str]) -> None:
    async with SessionLocal() as s:
        if what == "save":
            rows = await s.execute(select(Journey.id, Journey.patient_id).where(Journey.is_active))
            # NX: an earlier run that was cut off must not lose the first state
            await get_redis().set(KEY, json.dumps([list(r) for r in rows]), nx=True)
            return
        if what == "fresh":
            q = update(Journey).where(Journey.patient_id.in_(patients), Journey.is_active)
            await s.execute(q.values(is_active=False))
        elif what == "visit":
            a = MockAppointment
            q = select(a).where(a.patient_id.in_(patients), a.status == "booked")
            last = (await s.scalars(q.order_by(a.start.desc()))).first()
            if last is not None and last.start < datetime.now(IST):
                day = datetime.now(IST) + timedelta(days=2)
                last.start = day.replace(hour=9, minute=30, second=0, microsecond=0)
            mine = select(Journey.id).where(Journey.patient_id.in_(patients), Journey.is_active)
            cases = select(Escalation.id).where(
                Escalation.journey_id.in_(mine), Escalation.status != "closed"
            )
            async with httpx.AsyncClient(base_url=API, timeout=15) as c:
                for case in (await s.scalars(cases)).all():
                    r = await c.post(
                        f"/api/dashboard/escalations/{case}/resolve",
                        json={"staff": "Test staff", "resume": "previous", "note": "test call"},
                    )
                    r.raise_for_status()
        elif saved := json.loads(await get_redis().get(KEY) or "[]"):
            ids, owners = [r[0] for r in saved], {r[1] for r in saved}
            others = Journey.patient_id.in_(owners) & Journey.id.not_in(ids)
            await s.execute(update(Journey).where(others).values(is_active=False))
            await s.execute(update(Journey).where(Journey.id.in_(ids)).values(is_active=True))
        await s.commit()
    if what == "restore":
        await get_redis().delete(KEY)


asyncio.run(main(sys.argv[1], sys.argv[2:]))
