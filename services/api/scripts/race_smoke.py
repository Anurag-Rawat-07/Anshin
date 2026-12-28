"""The checks of ``race_smoke.sh``. Runs only on its throwaway database."""

from __future__ import annotations

import asyncio
import sys
from collections import Counter

import httpx
from anshin_core.config import get_settings
from app.db.models import MockAppointment, MockSlot
from app.db.session import SessionLocal, engine
from sqlalchemy import func, select, text

FHIR = "http://localhost:8000/mock/fhir"
CALLERS = 40
PATIENTS = ("pat_mohan", "pat_asha")
FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f': {detail}'}")
    if not ok:
        FAILED.append(name)


async def booked(slot: str) -> int:
    async with SessionLocal() as s:
        q = select(func.count()).where(
            MockAppointment.slot_id == slot, MockAppointment.status == "booked"
        )
        return await s.scalar(q)


async def main() -> int:
    if not get_settings().database_url.endswith("/anshin_race"):
        print("Run this with: bash services/api/scripts/race_smoke.sh")
        return 1
    async with SessionLocal() as s:
        q = select(MockSlot.id).where(MockSlot.status == "free", MockSlot.start > func.now())
        slots = list(await s.scalars(q.order_by(MockSlot.start).limit(4)))
    limits = httpx.Limits(max_connections=CALLERS)
    async with httpx.AsyncClient(base_url=FHIR, timeout=30, limits=limits) as http:

        async def book(slot: str, n: int, key: str | None = None) -> httpx.Response:
            body = {
                "resourceType": "Appointment",
                "slot": [{"reference": f"Slot/{slot}"}],
                "participant": [{"actor": {"reference": f"Patient/{PATIENTS[n % 2]}"}}],
            }
            headers = {"If-None-Exist": f"identifier=urn:anshin:idempotency|{key or f'k{slot}{n}'}"}
            return await http.post("/Appointment", json=body, headers=headers)

        def codes(replies: list[httpx.Response]) -> dict[int, int]:
            return dict(Counter(r.status_code for r in replies))

        # 1. Forty callers want the same slot.
        got = await asyncio.gather(*(book(slots[0], n) for n in range(CALLERS)))
        check(
            f"{CALLERS} callers, one slot: one visit", codes(got) == {201: 1, 409: 39}, codes(got)
        )
        check("and one row in the database", await booked(slots[0]) == 1, await booked(slots[0]))

        # 2. One booking, sent again while the first is still running.
        got = await asyncio.gather(*(book(slots[1], 0, "same-key") for _ in range(10)))
        ids = {r.json().get("id") for r in got}
        check(
            "the same request ten times: every answer is the same visit", len(ids) == 1, codes(got)
        )
        print("      answers:", codes(got))
        check("and one row in the database", await booked(slots[1]) == 1)

        # 3. A visit is cancelled twice, and somebody books the slot between the two.
        first = (await book(slots[2], 0)).json()["id"]
        async with SessionLocal() as other:  # holds the first cancel until all of them wait
            await other.execute(
                text("select 1 from mock_slot where id = :id for update"), {"id": slots[2]}
            )
            cancel = {"status": "cancelled"}
            waiting = [
                asyncio.create_task(http.patch(f"/Appointment/{first}", json=cancel))
                for _ in range(5)
            ]
            await asyncio.sleep(1)
            new = asyncio.create_task(book(slots[2], 1))
            await asyncio.sleep(0.5)
            await other.rollback()
        await asyncio.gather(*waiting)
        again = [await new, *await asyncio.gather(*(book(slots[2], n) for n in range(2, 12)))]
        check("cancelled twice, booked again: one visit", await booked(slots[2]) == 1, codes(again))

        # 4. Forty callers, one slot, while its visit is cancelled again and again.
        old = (await book(slots[3], 0)).json()["id"]
        await asyncio.gather(
            *(http.patch(f"/Appointment/{old}", json=cancel) for _ in range(10)),
            *(book(slots[3], n) for n in range(1, 30)),
        )
        check("bookings and cancels mixed: never two visits", await booked(slots[3]) <= 1)

    await engine.dispose()
    print("PASS" if not FAILED else f"FAILED: {len(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
