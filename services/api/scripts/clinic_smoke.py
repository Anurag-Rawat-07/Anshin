"""The checks of ``clinic_smoke.sh``. Runs only on its throwaway database."""

from __future__ import annotations

import asyncio
import sys

import httpx
from anshin_core.config import get_settings
from anshin_core.journey.machine import JourneySnapshot
from anshin_core.journey.states import Channel
from anshin_core.tools import fhir
from anshin_core.tools.check_slots import handler as check_slots
from anshin_core.tools.common import ToolError
from anshin_core.tools.context import CallContext
from app.db.session import engine
from app.deps import HOSPITAL_ID, get_redis

API = "http://localhost:8000"
FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f': {detail}'}")
    if not ok:
        FAILED.append(name)


async def offered(**args) -> list[dict]:
    """What Anshin's own tool offers a caller."""
    ctx = CallContext(
        hospital_id=HOSPITAL_ID,
        journey=JourneySnapshot("session:smoke"),
        channel=Channel.WHATSAPP,
        lang="en",
    )
    return (await check_slots(ctx, **args))["options"]


async def main() -> int:
    if not get_settings().database_url.endswith("/anshin_clinic"):
        print("Run this with: bash services/api/scripts/clinic_smoke.sh")
        return 1
    async with httpx.AsyncClient(base_url=API, timeout=20) as http:

        async def book(slot: str, patient: str) -> httpx.Response:
            body = {
                "resourceType": "Appointment",
                "slot": [{"reference": f"Slot/{slot}"}],
                "participant": [{"actor": {"reference": f"Patient/{patient}"}}],
            }
            return await http.post("/mock/fhir/Appointment", json=body)

        async def status(slot: str) -> str:
            return (await http.get(f"/mock/fhir/Slot/{slot}")).json().get("status", "gone")

        before = (await http.get("/api/clinic")).json()
        check("it starts as the demo hospital", not before["uploaded"], before)
        sheet = (await http.get("/api/clinic/example.xlsx")).content
        r = await http.post("/api/clinic/preview", content=sheet, params={"filename": "x.xlsx"})
        doctors = r.json()["doctors"]
        check("the example sheet has three doctors and no problem", len(doctors) == 3, r.text)
        check("nothing is saved yet", (await http.get("/api/clinic")).json() == before)
        r = await http.post("/api/clinic/preview", content=b"\x89PNG\x00")
        check("a picture is refused", r.status_code == 422, r.status_code)
        r = await http.post("/api/clinic/preview", content=b"x" * 1_100_000)
        check("a large file is refused", r.status_code == 413, r.status_code)

        setup = {"clinic_name": "Smoke Clinic", "doctors": doctors}
        now = (await http.post("/api/clinic", json=setup)).json()
        check("Anshin works for the clinic", now["uploaded"] and now["name"] == "Smoke Clinic", now)
        price = (await http.get("/mock/billing/estimate")).json()
        check("the demo hospital's prices are not said", price["amount_inr"] is None, price)
        check("only with its doctors", len(now["doctors"]) == 3, now)
        check(
            "a tooth goes to the dentist",
            (await offered(reason="tooth pain"))[0]["doctor"] == "Dr. Vikram Hegde",
        )
        try:
            check("no slot with a doctor who left", not await offered(practitioner_id="prac_rao"))
        except ToolError as exc:
            check("no slot with a doctor who left", "General Medicine" in exc.reason, exc.reason)

        first, second, *_ = [o["slot_id"] for o in await offered(reason="tooth pain")]
        check("a visit is booked", (await book(first, "pat_mohan")).status_code == 201)
        cancelled = (await book(second, "pat_asha")).json()["id"]
        await http.patch(f"/mock/fhir/Appointment/{cancelled}", json={"status": "cancelled"})

        again = (await http.post("/api/clinic", json=setup)).json()
        free = {d["name"]: d["free_this_week"] for d in now["doctors"]}
        free["Dr. Vikram Hegde"] -= 1  # the visit booked above
        same = {d["name"]: d["free_this_week"] for d in again["doctors"]}
        check("the same list again changes nothing", same == free, (same, free))
        check("the booked slot stays taken", await status(first) == "busy", await status(first))
        check("the cancelled one stays free", await status(second) == "free", await status(second))

        # The dentist now comes on other days: old free times go, the booked visit stays.
        for d in doctors:
            if d["department"] == "Dentistry":
                d["hours"] = [{"days": [1], "start": "09:00", "end": "10:00"}]
        r = await http.post("/api/clinic", json=setup)
        starts = {o["label"] for o in await offered(reason="tooth pain")}
        check("new timings replace the old ones", all("9:" in x for x in starts), starts)
        check("the booked slot is still taken", await status(first) == "busy")
        check("the cancelled one is not offered", await status(second) == "busy")
        doctor = await fhir.practitioner(
            CallContext(
                hospital_id=HOSPITAL_ID,
                journey=JourneySnapshot("session:smoke"),
                channel=Channel.WHATSAPP,
                lang="en",
            ),
            "prac_rao",
        )
        check("an old visit still finds its doctor", doctor and doctor["name"] == "Dr. Ananya Rao")

        twice = {**setup, "doctors": [doctors[0], doctors[0]]}
        r = await http.post("/api/clinic", json=twice)
        check("a doctor twice is refused", r.status_code == 422, r.text)
        r = await http.post("/api/clinic/reset", json={})
        check("back to the demo hospital, as before", r.json() == before, r.text)
        price = (await http.get("/mock/billing/estimate")).json()
        check("and its prices are back", price["amount_inr"] == 500, price)
        fever = await offered(reason="fever")
        check("and Anshin offers its doctors", fever[0]["doctor"] == "Dr. Ananya Rao", fever)
        rows = (await http.get("/api/audit")).json()
        kinds = [x["action"] for x in rows if x["action"].startswith("clinic.")]
        check("every change is in the audit log", kinds.count("clinic.use") == 3, kinds)

    await get_redis().flushdb()
    await engine.dispose()
    print("PASS" if not FAILED else f"FAILED: {len(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
