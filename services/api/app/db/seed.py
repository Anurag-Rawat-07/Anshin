"""Idempotent seed from data/seed/*.json. Runs on every api start (``python -m app.db.seed``).

Inserts only rows that don't exist yet (ON CONFLICT DO NOTHING), so it is safe to re-run.
Dates are relative to *today* in IST so the demo never looks stale; ``make clean`` resets.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from anshin_core.identity.hashing import hash_identity, last4, normalize_phone
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert

from ..deps import IST, settings
from .crypto import search_codes
from .models import (
    SEARCHED,
    Call,
    CallbackTicket,
    ChannelIdentity,
    Escalation,
    FamilyLink,
    Hospital,
    Journey,
    JourneyEvent,
    MockAppointment,
    MockDiagnosticReport,
    MockPractitioner,
    MockSlot,
    Outbox,
    Patient,
    SimMessage,
    TurnTiming,
)
from .session import SessionLocal, engine

log = logging.getLogger("anshin.seed")


def _load(name: str) -> Any:
    return json.loads((Path(settings.data_dir) / "seed" / name).read_text(encoding="utf-8"))


def _at(day_offset: int, hhmm: str) -> datetime:
    d = datetime.now(IST).date() + timedelta(days=day_offset)
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(d, time(h, m), tzinfo=IST)


def slot_id(prac: str, start: datetime) -> str:
    return f"slot_{prac}_{start:%Y%m%d_%H%M}"


def demo_phones(raw: str) -> dict[str, str]:
    """``DEMO_PHONE_MAP``: patient id -> a team member's real number (digits)."""
    out = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        patient_id, _, phone = item.partition("=")
        digits = normalize_phone(phone)
        if not 12 <= len(digits) <= 15:
            log.warning("DEMO_PHONE_MAP: no usable number for %s", patient_id.strip()[:40])
            continue
        out[patient_id.strip()] = digits
    return out


async def _use_real_phones(s) -> None:
    """Runs on every start, so a changed map works without a fresh database."""
    for patient_id, phone in demo_phones(settings.demo_phone_map).items():
        patient = await s.get(Patient, patient_id)
        if patient is None:
            log.warning("DEMO_PHONE_MAP: no patient %s", patient_id[:40])
            continue
        patient.phone = f"+{phone}"
        for kind in ("phone", "whatsapp"):
            value_hash = hash_identity(kind, phone)
            who = {"patient_id": patient_id, "verified_at": datetime.now(IST)}
            row = insert(ChannelIdentity).values(
                id=f"ci_{kind[0]}_{value_hash[:20]}",
                hospital_id=patient.hospital_id,
                kind=kind,
                value_hash=value_hash,
                last4=last4(phone),
                **who,
            )
            # The number may have written to us before it was in the map.
            await s.execute(
                row.on_conflict_do_update(
                    index_elements=["hospital_id", "kind", "value_hash"], set_=who
                )
            )


async def _use_seeded_phones(s, patients: list[dict]) -> None:
    """Who is no longer in ``DEMO_PHONE_MAP`` gets the made-up number back, and the real one is
    unknown again: its owner can call as a new patient."""
    mapped = demo_phones(settings.demo_phone_map)
    for p in patients:
        patient = None if p["id"] in mapped else await s.get(Patient, p["id"])
        if patient is None:
            continue
        patient.phone = p["phone"]
        seeded = [(kind, p["phone"]) for kind in ("phone", "whatsapp")]
        seeded += [(i["kind"], i["value"]) for i in p.get("identities", [])]
        await s.execute(
            update(ChannelIdentity)
            .where(
                ChannelIdentity.patient_id == p["id"],
                ChannelIdentity.kind.in_(("phone", "whatsapp")),
                ChannelIdentity.value_hash.not_in([hash_identity(k, v) for k, v in seeded]),
            )
            .values(patient_id=None, verified_at=None)
        )


async def _upsert(session, model, rows: list[dict]) -> None:
    if rows:
        await session.execute(insert(model).values(rows).on_conflict_do_nothing())


async def seed() -> None:
    now = datetime.now(IST)
    async with SessionLocal() as s:
        hospitals = _load("hospitals.json")
        await _upsert(
            s,
            Hospital,
            [
                {
                    "id": h["id"],
                    "name": h["name"],
                    "city": h["city"],
                    "timezone": h["timezone"],
                    "meta": {
                        k: v for k, v in h.items() if k not in ("id", "name", "city", "timezone")
                    },
                }
                for h in hospitals
            ],
        )
        await _upsert(
            s,
            MockPractitioner,
            [
                {
                    k: d[k]
                    for k in (
                        "id",
                        "hospital_id",
                        "name",
                        "gender",
                        "department",
                        "languages",
                        "qualification",
                    )
                }
                for d in _load("doctors.json")
            ],
        )

        patients = _load("patients.json")
        for p in patients:
            p["dob"] = date.fromisoformat(p["dob"])
        await _upsert(
            s,
            Patient,
            [
                {
                    "id": p["id"],
                    "hospital_id": p["hospital_id"],
                    "name": p["name"],
                    "gender": p["gender"],
                    "dob": p["dob"],
                    "preferred_lang": p["preferred_lang"],
                    "phone": p["phone"],
                    "abha_number": p.get("abha_number"),
                    "medicines": p.get("medicines", []),
                    "codes": search_codes(**{f: p.get(f) for f in SEARCHED}),
                }
                for p in patients
            ],
        )
        await _upsert(
            s,
            ChannelIdentity,
            [
                {
                    "id": f"ci_{p['id']}_{i['kind']}",
                    "hospital_id": p["hospital_id"],
                    "patient_id": p["id"],
                    "kind": i["kind"],
                    "value_hash": hash_identity(i["kind"], i["value"]),
                    "last4": last4(i["value"]),
                    "verified_at": now - timedelta(days=30) if i.get("verified") else None,
                }
                for p in patients
                for i in p.get("identities", [])
            ],
        )
        await _use_seeded_phones(s, patients)
        await _use_real_phones(s)
        await _upsert(s, FamilyLink, _load("family_links.json"))
        await _upsert(
            s,
            MockDiagnosticReport,
            [
                {
                    "id": r["id"],
                    "hospital_id": settings.hospital_id,
                    "patient_id": r["patient_id"],
                    "test_name": r["test_name"],
                    "status": r["status"],
                    "taken_at": now - timedelta(days=r["taken_days_ago"]),
                }
                for r in _load("reports.json")
            ],
        )

        # Slots: next N days, relative to today.
        cfg = _load("slots.json")
        busy = {(b["practitioner_id"], b["day_offset"], b["time"]) for b in cfg.get("busy", [])}
        slot_rows = []
        for day in cfg["days"]:
            if (now.date() + timedelta(days=day)).weekday() in cfg.get("skip_weekdays", []):
                continue
            for rule in cfg["rules"]:
                for t in rule["times"]:
                    start = _at(day, t)
                    slot_rows.append(
                        {
                            "id": slot_id(rule["practitioner_id"], start),
                            "hospital_id": settings.hospital_id,
                            "practitioner_id": rule["practitioner_id"],
                            "start": start,
                            "end": start + timedelta(minutes=cfg["duration_min"]),
                            "status": (
                                "busy" if (rule["practitioner_id"], day, t) in busy else "free"
                            ),
                        }
                    )
        await _upsert(s, MockSlot, slot_rows)
        await s.commit()

        for j in _load("demo_journeys.json"):
            if await s.get(Journey, j["id"]):
                continue
            await _seed_journey(s, j, now)
            await s.commit()
            log.info("seeded journey %s", j["id"])
    print("[seed] done")


async def _seed_journey(s, j: dict, now: datetime) -> None:
    hid = settings.hospital_id
    s.add(
        Journey(
            id=j["id"],
            hospital_id=hid,
            patient_id=j["patient_id"],
            state=j["state"],
            urgency=j["urgency"],
            version=j["version"],
            summary=j.get("summary"),
            lang=j.get("lang"),
            created_at=now - timedelta(days=2),
        )
    )
    await s.flush()

    call_start: dict[str, datetime] = {}
    for c in j["calls"]:
        start = now - timedelta(minutes=c["started_minutes_ago"])
        call_start[c["id"]] = start
        s.add(
            Call(
                id=c["id"],
                hospital_id=hid,
                journey_id=j["id"],
                channel=c["channel"],
                lang=c["lang"],
                room=c.get("room"),
                caller_patient_id=c.get("caller_patient_id"),
                caller_relation=c.get("caller_relation"),
                status="ended",
                outcome=c.get("outcome"),
                started_at=start,
                ended_at=start + timedelta(seconds=c["duration_s"]),
                duration_s=c["duration_s"],
            )
        )
    await s.flush()

    for a in j.get("appointments", []):
        start = _at(a["day_offset"], a["time"])
        sid = slot_id(a["practitioner_id"], start)
        has_slot = await s.get(MockSlot, sid)
        if has_slot:
            has_slot.status = "busy"
        s.add(
            MockAppointment(
                id=a["id"],
                hospital_id=hid,
                patient_id=j["patient_id"],
                practitioner_id=a["practitioner_id"],
                slot_id=sid if has_slot else None,
                start=start,
                status=a["status"],
                reason=a.get("reason", ""),
                queue_token=a.get("queue_token"),
            )
        )

    def ts(e: dict) -> datetime:
        if e.get("call_id"):
            return call_start[e["call_id"]] + timedelta(seconds=e["t"])
        return now - timedelta(minutes=e["minutes_ago"])

    for seq, e in enumerate(sorted(j["events"], key=ts), start=1):
        s.add(
            JourneyEvent(
                hospital_id=hid,
                journey_id=j["id"],
                seq=seq,
                call_id=e.get("call_id"),
                channel=e["channel"],
                actor=e["actor"],
                type=e["type"],
                payload=e["payload"],
                created_at=ts(e),
            )
        )

    for t in j.get("timings", []):
        s.add(TurnTiming(hospital_id=hid, created_at=call_start[t["call_id"]], **t))

    if esc := j.get("escalation"):
        s.add(
            Escalation(
                id=esc["id"],
                hospital_id=hid,
                journey_id=j["id"],
                call_id=esc["call_id"],
                urgency=esc["urgency"],
                target=esc["target"],
                status=esc["status"],
                reason=esc["reason"],
                summary=esc["summary"],
                created_at=now - timedelta(minutes=esc["minutes_ago"]),
            )
        )

    for cb in j.get("callbacks", []):
        created = now - timedelta(minutes=cb["minutes_ago"])
        s.add(
            CallbackTicket(
                id=cb["id"],
                hospital_id=hid,
                journey_id=j["id"],
                call_id=cb.get("call_id"),
                reason=cb["reason"],
                details=cb["details"],
                status=cb["status"],
                created_at=created,
                due_at=created + timedelta(minutes=cb["within_minutes"]),
            )
        )

    for i, m in enumerate(j.get("whatsapp", [])):
        created = now - timedelta(minutes=m["minutes_ago"])
        oid = f"obx_{j['id']}_wa{i}"
        s.add(
            Outbox(
                id=oid,
                hospital_id=hid,
                journey_id=j["id"],
                patient_id=m["thread_patient_id"],
                channel="whatsapp",
                template=m.get("template", "seed"),
                body=m["body"],
                status="failed" if m["status"] == "failed" else "delivered",
                idempotency_key=f"seed:{oid}",
                attempts=1,
                created_at=created,
                sent_at=created,
            )
        )
        s.add(
            SimMessage(
                hospital_id=hid,
                patient_id=m["thread_patient_id"],
                channel="whatsapp",
                direction=m["direction"],
                body=m["body"],
                status=m["status"],
                outbox_id=oid,
                seed_key=f"{j['id']}:wa:{i}",
                created_at=created,
            )
        )
    for i, m in enumerate(j.get("sms", [])):
        created = now - timedelta(minutes=m["minutes_ago"])
        oid = f"obx_{j['id']}_sms{i}"
        s.add(
            Outbox(
                id=oid,
                hospital_id=hid,
                journey_id=j["id"],
                patient_id=m["patient_id"],
                channel="sms",
                template="seed",
                body=m["body"],
                status="delivered",
                idempotency_key=f"seed:{oid}",
                fallback_of=f"obx_{j['id']}_wa0",
                attempts=1,
                created_at=created,
                sent_at=created,
            )
        )
        s.add(
            SimMessage(
                hospital_id=hid,
                patient_id=m["patient_id"],
                channel="sms",
                direction="out",
                body=m["body"],
                status="delivered",
                outbox_id=oid,
                seed_key=f"{j['id']}:sms:{i}",
                created_at=created,
            )
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        await seed()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
