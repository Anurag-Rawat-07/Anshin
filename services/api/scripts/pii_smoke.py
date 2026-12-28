"""The checks of ``pii_smoke.sh``. Runs only on its throwaway database."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path

import httpx
from anshin_core.config import get_settings
from anshin_core.identity.abha import AbhaClient, AbhaRefused, save_abha
from anshin_core.identity.hashing import hash_identity
from anshin_core.identity.resolver import resolve_caller
from app.db.models import Base, ChannelIdentity, Journey, JourneyEvent, Patient
from app.db.session import SessionLocal, engine
from app.deps import HOSPITAL_ID, get_redis
from app.engine_store import SqlEngineStore
from app.main import app
from sqlalchemy import func, select, text

FAILED: list[str] = []
logging.getLogger("httpx").setLevel(logging.WARNING)


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f': {detail}'}")
    if not ok:
        FAILED.append(name)


async def raw(table: str, where: str = "true") -> str:
    """What somebody with a copy of the database sees."""
    async with engine.connect() as c:
        rows = await c.execute(text(f"SELECT row_to_json(t)::text FROM {table} t WHERE {where}"))
        return "\n".join(rows.scalars())


async def main() -> int:
    if not get_settings().database_url.endswith("/anshin_pii"):
        print("Run this with: bash services/api/scripts/pii_smoke.sh")
        return 1
    seeded = json.loads((Path(get_settings().data_dir) / "seed/patients.json").read_text("utf-8"))
    store = SqlEngineStore()
    transport = httpx.ASGITransport(app=app)

    print("What a copy of the database shows")
    skip = {"mock_practitioner", "doc_chunk", "hospital", "journey_event"}
    secrets_of = [
        v
        for p in seeded
        for v in (p["name"], p["dob"], p["phone"], p.get("abha_number"))
        if v is not None
    ]
    for table in sorted(set(Base.metadata.tables) - skip):
        found = [v for v in secrets_of if v in await raw(table)]
        check(f"{table}: no name, birth date, phone or ABHA number", not found, found)
    messages = await raw("sim_message") + await raw("outbox")
    check("messages are encrypted", '"body":"enc1:' in messages)

    print("The code still finds people")
    p = next(p for p in seeded if p["id"] == "pat_lakshmi")
    for how, query in {
        "name": {"name": p["name"].split()[0].lower()},
        "part of the name and the birth date": {
            "name": p["name"][:3],
            "dob": date.fromisoformat(p["dob"]),
        },
        "phone": {"phone": p["phone"].replace(" ", "")[-10:]},
        "ABHA number without dashes": {"abha_number": p["abha_number"].replace("-", "")},
    }.items():
        ids = [m.id for m in await store.find_patients(HOSPITAL_ID, **query)]
        check(f"by {how}", ids == [p["id"]], ids)
    check("nobody for a wrong ABHA", not await store.find_patients(HOSPITAL_ID, abha_number="1-2"))
    check("nobody for an ABHA of letters", not await store.find_patients("x", abha_number="abc"))
    caller = await resolve_caller(store, HOSPITAL_ID, "phone", p["phone"])
    check("the caller is known by the hash", caller.patient_id == p["id"], caller)
    async with SessionLocal() as s:
        hashes = list(await s.scalars(select(ChannelIdentity.value_hash)))
        get_settings().pii_key, key = "", get_settings().pii_key
        weak = hash_identity("phone", p["phone"])
        get_settings().pii_key = key
        check("no hash can be made with the public salt alone", weak not in hashes)

    print("A new patient")
    async with httpx.AsyncClient(transport=transport, base_url="http://api") as http:
        body = {
            "resourceType": "Patient",
            "name": [{"text": "Smoke Testperson"}],
            "birthDate": p["dob"],
            "telecom": [{"system": "phone", "value": "+91 00000 12345"}],
        }
        new = (await http.post("/mock/fhir/Patient", json=body)).json()
        r = await http.get("/mock/fhir/Patient", params={"telecom": "phone|0000012345"})
        check("found by FHIR telecom", [e["resource"] for e in r.json()["entry"]] == [new], r.text)
        r = await http.get("/mock/fhir/Patient")
        check("FHIR lists all without a filter", r.json()["total"] == len(seeded) + 1, r.text[:200])
        r = await http.get("/api/whatsapp/threads")
        check("the inbox opens", r.status_code == 200, r.status_code)
    row = await raw("patient", f"id = '{new['id']}'")
    check("stored encrypted", not any(v in row for v in ("Smoke", "12345", p["dob"])), row)
    async with SessionLocal() as s:
        patient = await s.get_one(Patient, new["id"])
        patient.phone = "+91 00000 54321"
        journey = await s.scalar(select(Journey).limit(1))
        last = await s.scalar(select(func.max(JourneyEvent.seq)))
        s.add(
            JourneyEvent(
                hospital_id=HOSPITAL_ID,
                journey_id=journey.id,
                seq=last + 1,
                channel="voice",
                actor="caller",
                type="turn.transcript",
                payload={"text": "smoke words"},
            )
        )
        await s.commit()
    check(
        "the search follows a changed phone",
        len(await store.find_patients(HOSPITAL_ID, phone="0000054321")) == 1
        and not await store.find_patients(HOSPITAL_ID, phone="0000012345"),
    )
    check("a new event is encrypted", "smoke words" not in await raw("journey_event"))
    lines = [h.text for h in await store.journey_history(journey.id, 50)]
    check("the history can read it", "smoke words" in lines, lines)

    print("ABHA (the mock of ABDM)")
    abha = AbhaClient(transport=transport)
    txn = await abha.send_code(p["phone"])
    check("a wrong code gives nothing", await abha.check_code(txn, "000000") is None)
    profile = await abha.check_code(txn, "123456")
    check("the right code gives the profile", profile and profile.number == p["abha_number"])
    await save_abha(store, HOSPITAL_ID, p["id"], profile)
    caller = await resolve_caller(store, HOSPITAL_ID, "abha", p["abha_number"])
    check("the patient is known by their ABHA", caller.patient_id == p["id"], caller)
    try:
        await save_abha(store, HOSPITAL_ID, new["id"], profile)
        check("the ABHA of somebody else is refused", False)
    except AbhaRefused as exc:
        check(f"the ABHA of somebody else is refused ({exc})", True)
    check("and not saved", (await store.patient(new["id"])).abha_number is None)

    await get_redis().flushdb()
    await engine.dispose()
    print("PASS" if not FAILED else f"FAILED: {len(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
