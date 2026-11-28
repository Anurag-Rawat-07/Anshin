"""FHIR R4-shaped mock: Patient, Practitioner, Schedule, Slot, Appointment.

Responses use FHIR resource shapes and searchset Bundles so swapping in a real FHIR
server is a ``FHIR_BASE_URL`` change. Honours the ``booking`` chaos flag (503 on
Appointment create) so the failure row can be demoed live.

Supported search params (subset of the spec):
  GET /Slot?practitioner=<id>|schedule=Schedule/<id>&status=free&start=ge2026-01-01&start=le...
  GET /Appointment?patient=<id>|actor=<id>
  GET /Patient?identifier=<abha>|name=<text>
"""

from __future__ import annotations

import secrets
from datetime import datetime

from anshin_core.resilience.chaos import FailureFlag, is_failing
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import MockAppointment, MockPractitioner, MockSlot, Patient
from ..db.session import get_session
from ..deps import HOSPITAL_ID, get_redis

router = APIRouter(prefix="/mock/fhir", tags=["mock: FHIR R4"])
FHIR_JSON = "application/fhir+json"


def bundle(resources: list[dict]) -> dict:
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(resources),
        "entry": [{"fullUrl": f"{r['resourceType']}/{r['id']}", "resource": r} for r in resources],
    }


def fhir_patient(p: Patient) -> dict:
    parts = p.name.split()
    return {
        "resourceType": "Patient",
        "id": p.id,
        "identifier": (
            [{"system": "https://healthid.abdm.gov.in", "value": p.abha_number}]
            if p.abha_number
            else []
        ),
        "name": [{"text": p.name, "family": parts[-1], "given": parts[:-1]}],
        "gender": p.gender,
        "birthDate": p.dob.isoformat() if p.dob else None,
        "telecom": [{"system": "phone", "value": p.phone}] if p.phone else [],
        "communication": [{"language": {"coding": [{"code": p.preferred_lang}]}}],
    }


def fhir_practitioner(d: MockPractitioner) -> dict:
    return {
        "resourceType": "Practitioner",
        "id": d.id,
        "name": [{"text": d.name}],
        "gender": d.gender,
        "qualification": [{"code": {"text": d.qualification}}],
        "communication": [{"coding": [{"code": lang}]} for lang in d.languages],
        "extension": [{"url": "urn:anshin:department", "valueString": d.department}],
    }


def fhir_schedule(d: MockPractitioner) -> dict:
    return {
        "resourceType": "Schedule",
        "id": f"sch_{d.id}",
        "active": True,
        "actor": [{"reference": f"Practitioner/{d.id}", "display": d.name}],
        "serviceType": [{"text": d.department}],
    }


def fhir_slot(s: MockSlot) -> dict:
    return {
        "resourceType": "Slot",
        "id": s.id,
        "schedule": {"reference": f"Schedule/sch_{s.practitioner_id}"},
        "status": s.status,
        "start": s.start.isoformat(),
        "end": s.end.isoformat(),
    }


def fhir_appointment(a: MockAppointment) -> dict:
    return {
        "resourceType": "Appointment",
        "id": a.id,
        "status": a.status,
        "start": a.start.isoformat(),
        "description": a.reason,
        "slot": [{"reference": f"Slot/{a.slot_id}"}] if a.slot_id else [],
        "participant": [
            {"actor": {"reference": f"Patient/{a.patient_id}"}, "status": "accepted"},
            {"actor": {"reference": f"Practitioner/{a.practitioner_id}"}, "status": "accepted"},
        ],
        "identifier": (
            [{"system": "urn:anshin:idempotency", "value": a.idempotency_key}]
            if a.idempotency_key
            else []
        ),
    }


def _r(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=FHIR_JSON)


@router.get("/metadata")
async def capability() -> JSONResponse:
    return _r(
        {
            "resourceType": "CapabilityStatement",
            "status": "active",
            "kind": "instance",
            "fhirVersion": "4.0.1",
            "format": ["json"],
            "rest": [
                {
                    "mode": "server",
                    "resource": [
                        {"type": t}
                        for t in ("Patient", "Practitioner", "Schedule", "Slot", "Appointment")
                    ],
                }
            ],
        }
    )


@router.get("/Patient")
async def search_patients(
    identifier: str | None = None, name: str | None = None, db: AsyncSession = Depends(get_session)
) -> JSONResponse:
    q = select(Patient).where(Patient.hospital_id == HOSPITAL_ID)
    if identifier:
        q = q.where(Patient.abha_number == identifier.split("|")[-1])
    if name:
        q = q.where(Patient.name.ilike(f"%{name}%"))
    return _r(bundle([fhir_patient(p) for p in (await db.scalars(q)).all()]))


@router.get("/Patient/{pid}")
async def read_patient(pid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    p = await db.get(Patient, pid)
    if not p:
        raise HTTPException(404)
    return _r(fhir_patient(p))


@router.get("/Practitioner")
async def search_practitioners(db: AsyncSession = Depends(get_session)) -> JSONResponse:
    rows = (
        await db.scalars(
            select(MockPractitioner).where(MockPractitioner.hospital_id == HOSPITAL_ID)
        )
    ).all()
    return _r(bundle([fhir_practitioner(d) for d in rows]))


@router.get("/Practitioner/{pid}")
async def read_practitioner(pid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    d = await db.get(MockPractitioner, pid)
    if not d:
        raise HTTPException(404)
    return _r(fhir_practitioner(d))


@router.get("/Schedule")
async def search_schedules(
    actor: str | None = None, db: AsyncSession = Depends(get_session)
) -> JSONResponse:
    q = select(MockPractitioner).where(MockPractitioner.hospital_id == HOSPITAL_ID)
    if actor:
        q = q.where(MockPractitioner.id == actor.split("/")[-1])
    return _r(bundle([fhir_schedule(d) for d in (await db.scalars(q)).all()]))


def _date_filters(values: list[str]) -> list:
    out = []
    for v in values:
        op, val = (v[:2], v[2:]) if v[:2] in ("ge", "le", "gt", "lt") else ("eq", v)
        dt = datetime.fromisoformat(val)
        col = MockSlot.start
        out.append(
            {"ge": col >= dt, "gt": col > dt, "le": col <= dt, "lt": col < dt, "eq": col == dt}[op]
        )
    return out


@router.get("/Slot")
async def search_slots(
    practitioner: str | None = None,
    schedule: str | None = None,
    status: str | None = "free",
    start: list[str] = Query(default=[]),
    _count: int = 50,
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    q = select(MockSlot).where(MockSlot.hospital_id == HOSPITAL_ID)
    if practitioner:
        q = q.where(MockSlot.practitioner_id == practitioner.split("/")[-1])
    if schedule:
        q = q.where(MockSlot.practitioner_id == schedule.split("/")[-1].removeprefix("sch_"))
    if status:
        q = q.where(MockSlot.status == status)
    for f in _date_filters(start):
        q = q.where(f)
    rows = (await db.scalars(q.order_by(MockSlot.start).limit(_count))).all()
    return _r(bundle([fhir_slot(s) for s in rows]))


@router.get("/Slot/{sid}")
async def read_slot(sid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    s = await db.get(MockSlot, sid)
    if not s:
        raise HTTPException(404)
    return _r(fhir_slot(s))


@router.get("/Appointment")
async def search_appointments(
    patient: str | None = None, actor: str | None = None, db: AsyncSession = Depends(get_session)
) -> JSONResponse:
    q = select(MockAppointment).where(MockAppointment.hospital_id == HOSPITAL_ID)
    if patient:
        q = q.where(MockAppointment.patient_id == patient.split("/")[-1])
    if actor:
        q = q.where(MockAppointment.practitioner_id == actor.split("/")[-1])
    return _r(bundle([fhir_appointment(a) for a in (await db.scalars(q)).all()]))


@router.get("/Appointment/{aid}")
async def read_appointment(aid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    a = await db.get(MockAppointment, aid)
    if not a:
        raise HTTPException(404)
    return _r(fhir_appointment(a))


@router.post("/Appointment")
async def create_appointment(
    body: dict,
    if_none_exist: str | None = Header(default=None),
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Book: body is a FHIR Appointment with ``slot[0].reference`` and a Patient participant.

    Conditional create: ``If-None-Exist: identifier=urn:anshin:idempotency|<key>`` returns
    the existing appointment instead of booking twice.
    """
    if await is_failing(get_redis(), FailureFlag.BOOKING):
        return _r(
            {
                "resourceType": "OperationOutcome",
                "issue": [
                    {
                        "severity": "error",
                        "code": "transient",
                        "diagnostics": "Simulated outage (Dev / Failure toggles: booking)",
                    }
                ],
            },
            503,
        )
    key = if_none_exist.split("|")[-1] if if_none_exist else None
    if key and (
        existing := await db.scalar(
            select(MockAppointment).where(MockAppointment.idempotency_key == key)
        )
    ):
        return _r(fhir_appointment(existing), 200)
    try:
        slot_id = body["slot"][0]["reference"].split("/")[-1]
        patient_id = next(
            p["actor"]["reference"].split("/")[-1]
            for p in body["participant"]
            if p["actor"]["reference"].startswith("Patient/")
        )
    except (KeyError, IndexError, StopIteration) as exc:
        raise HTTPException(400, "Appointment needs slot[0] and a Patient participant") from exc
    slot = await db.get(MockSlot, slot_id, with_for_update=True)
    if not slot or slot.status != "free":
        return _r(
            {
                "resourceType": "OperationOutcome",
                "issue": [
                    {"severity": "error", "code": "conflict", "diagnostics": "Slot is not free"}
                ],
            },
            409,
        )
    slot.status = "busy"
    a = MockAppointment(
        id=f"appt_{secrets.token_hex(5)}",
        hospital_id=HOSPITAL_ID,
        patient_id=patient_id,
        practitioner_id=slot.practitioner_id,
        slot_id=slot.id,
        start=slot.start,
        status="booked",
        reason=body.get("description", ""),
        idempotency_key=key,
    )
    db.add(a)
    await db.commit()
    return _r(fhir_appointment(a), 201)


@router.patch("/Appointment/{aid}")
async def update_appointment(
    aid: str, body: dict, db: AsyncSession = Depends(get_session)
) -> JSONResponse:
    """Minimal patch: ``{"status": "cancelled"}`` frees the slot."""
    a = await db.get(MockAppointment, aid)
    if not a:
        raise HTTPException(404)
    if body.get("status") == "cancelled" and a.status != "cancelled":
        a.status = "cancelled"
        if a.slot_id and (slot := await db.get(MockSlot, a.slot_id)):
            slot.status = "free"
    await db.commit()
    return _r(fhir_appointment(a))
