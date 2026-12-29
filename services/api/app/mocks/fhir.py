"""FHIR R4-shaped mock: Patient, Practitioner, Schedule, Slot, Appointment, DiagnosticReport.

Responses use FHIR resource shapes and searchset Bundles so swapping in a real FHIR
server is a ``FHIR_BASE_URL`` change. Honours the ``booking`` chaos flag (503 on
Appointment and Patient create) so the failure row can be demoed live.

Supported search params (subset of the spec):
  GET /Slot?practitioner=<id>|schedule=Schedule/<id>&status=free&start=ge2026-01-01&start=le...
  GET /Appointment?patient=<id>&actor=<id>&status=booked
  GET /Patient?identifier=<abha>&name=<text>&telecom=<phone>
  GET /DiagnosticReport?patient=<id>&status=final (status and test name only, never a result)
  POST /Patient (conditional create with ``If-None-Exist``, like POST /Appointment)
Errors are FHIR ``OperationOutcome`` resources (404 not-found, 400 invalid, 409 conflict,
503 transient).
"""

from __future__ import annotations

import secrets
from datetime import date, datetime

from anshin_core.resilience.chaos import FailureFlag, is_failing
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.crypto import search_codes
from ..db.models import (
    MockAppointment,
    MockDiagnosticReport,
    MockPractitioner,
    MockSlot,
    Patient,
)
from ..db.session import get_session
from ..deps import HOSPITAL_ID, IST, get_redis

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
        "active": d.active,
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


def fhir_report(r: MockDiagnosticReport) -> dict:
    """No ``result``, ``conclusion`` or ``presentedForm``: this mock only knows the status."""
    return {
        "resourceType": "DiagnosticReport",
        "id": r.id,
        "status": r.status,
        "code": {"text": r.test_name},
        "subject": {"reference": f"Patient/{r.patient_id}"},
        "effectiveDateTime": r.taken_at.isoformat(),
    }


def _r(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=FHIR_JSON)


def outcome(status: int, code: str, diagnostics: str) -> JSONResponse:
    """FHIR OperationOutcome error (``code`` from the FHIR issue-type value set)."""
    return _r(
        {
            "resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": code, "diagnostics": diagnostics}],
        },
        status,
    )


def not_found(resource: str, rid: str) -> JSONResponse:
    return outcome(404, "not-found", f"{resource}/{rid} not found")


@router.get("/metadata")
async def capability() -> JSONResponse:
    """CapabilityStatement: FHIR 4.0.1, the resources this mock serves."""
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
                        for t in (
                            "Patient",
                            "Practitioner",
                            "Schedule",
                            "Slot",
                            "Appointment",
                            "DiagnosticReport",
                        )
                    ],
                }
            ],
        }
    )


@router.get("/Patient")
async def search_patients(
    identifier: str | None = None,
    name: str | None = None,
    telecom: str | None = None,
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Search patients by ABHA number (``identifier=[system|]value``), ``name`` (whole words)
    or ``telecom`` (phone; the last 10 digits are compared). Returns a searchset Bundle."""
    abha = identifier.split("|")[-1] if identifier else None
    phone = telecom.split("|")[-1] if telecom else None
    codes = search_codes(name=name, abha_number=abha, phone=phone)
    if (identifier or name or telecom) and not codes:
        return _r(bundle([]))
    q = select(Patient).where(Patient.hospital_id == HOSPITAL_ID, Patient.codes.contains(codes))
    return _r(bundle([fhir_patient(p) for p in (await db.scalars(q)).all()]))


@router.get("/Patient/{pid}")
async def read_patient(pid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    """Read one Patient (404 OperationOutcome if unknown)."""
    p = await db.get(Patient, pid)
    if not p:
        return not_found("Patient", pid)
    return _r(fhir_patient(p))


class InvalidPatient(ValueError):
    """The Patient body cannot be stored (400)."""


def _parse_patient(body: dict) -> dict:
    """The columns of a FHIR Patient. A name and a real, past ``birthDate`` are required."""
    try:
        human = (body.get("name") or [{}])[0]
        name = human.get("text") or " ".join([*human.get("given", []), human.get("family", "")])
        telecom = body.get("telecom") or []
        phone = next((t["value"] for t in telecom if t.get("system") == "phone"), None)
        coding = [c for x in body.get("communication") or [] for c in x["language"]["coding"]]
        name, birth = str(name).strip(), date.fromisoformat(str(body.get("birthDate") or ""))
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise InvalidPatient("Patient is not a valid FHIR resource") from exc
    except ValueError as exc:
        raise InvalidPatient("Patient needs a birthDate (YYYY-MM-DD)") from exc
    if not name or len(name) > 200:
        raise InvalidPatient("Patient needs a name (up to 200 characters)")
    if birth > datetime.now(IST).date():
        raise InvalidPatient("birthDate is in the future")
    if phone is not None and not 10 <= sum(ch.isdigit() for ch in str(phone)) <= 15:
        raise InvalidPatient("telecom phone must have 10 to 15 digits")
    gender = body.get("gender")
    if gender not in (None, "male", "female", "other", "unknown"):
        raise InvalidPatient("gender must be male, female, other or unknown")
    lang = next((c.get("code") for c in coding if c.get("code") in ("kn", "hi", "en")), "kn")
    return {
        "name": name,
        "dob": birth,
        "phone": str(phone).strip()[:32] if phone is not None else None,
        "gender": gender,
        "preferred_lang": lang,
    }


@router.post("/Patient")
async def create_patient(
    body: dict,
    if_none_exist: str | None = Header(default=None),
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Register: body is a FHIR Patient with a ``name`` and a ``birthDate``; ``telecom``
    (phone), ``gender`` and ``communication`` are optional.

    Conditional create: ``If-None-Exist: identifier=urn:anshin:idempotency|<key>`` returns
    the existing patient (200) instead of registering twice. 201 for a new patient, 400
    OperationOutcome for a bad body, 503 while the ``booking`` chaos flag is on.
    """
    if await is_failing(get_redis(), FailureFlag.BOOKING):
        return outcome(503, "transient", "Simulated outage (Dev / Failure toggles: booking)")
    key = if_none_exist.split("|")[-1] if if_none_exist else None
    if key and len(key) > 80:
        return outcome(400, "invalid", "If-None-Exist key is longer than 80 characters")
    same_key = select(Patient).where(
        Patient.hospital_id == HOSPITAL_ID, Patient.idempotency_key == key
    )
    if key and (existing := await db.scalar(same_key)):
        return _r(fhir_patient(existing), 200)
    try:
        fields = _parse_patient(body)
    except InvalidPatient as exc:
        return outcome(400, "invalid", str(exc))
    p = Patient(
        id=f"pat_{secrets.token_hex(5)}", hospital_id=HOSPITAL_ID, idempotency_key=key, **fields
    )
    db.add(p)
    try:
        await db.commit()
    except IntegrityError:  # the same request arrived twice at once
        await db.rollback()
        if key and (existing := await db.scalar(same_key)):
            return _r(fhir_patient(existing), 200)
        raise
    return _r(fhir_patient(p), 201)


@router.get("/Practitioner")
async def search_practitioners(db: AsyncSession = Depends(get_session)) -> JSONResponse:
    """All doctors, with department (extension) and languages (communication)."""
    rows = (
        await db.scalars(
            select(MockPractitioner).where(MockPractitioner.hospital_id == HOSPITAL_ID)
        )
    ).all()
    return _r(bundle([fhir_practitioner(d) for d in rows]))


@router.get("/Practitioner/{pid}")
async def read_practitioner(pid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    """Read one Practitioner."""
    d = await db.get(MockPractitioner, pid)
    if not d:
        return not_found("Practitioner", pid)
    return _r(fhir_practitioner(d))


@router.get("/Schedule")
async def search_schedules(
    actor: str | None = None, db: AsyncSession = Depends(get_session)
) -> JSONResponse:
    """One Schedule per doctor (``sch_<practitioner id>``); filter with
    ``actor=Practitioner/<id>``."""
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
    """Free slots by default. Filter by ``practitioner``, ``schedule``, ``status`` and
    ``start`` with FHIR date prefixes (``start=ge2026-12-01T00:00:00+05:30&start=lt...``);
    a bad date is a 400 OperationOutcome."""
    try:
        filters = _date_filters(start)
    except ValueError as exc:
        return outcome(400, "invalid", f"bad start parameter: {exc}")
    q = select(MockSlot).where(MockSlot.hospital_id == HOSPITAL_ID)
    if practitioner:
        q = q.where(MockSlot.practitioner_id == practitioner.split("/")[-1])
    if schedule:
        q = q.where(MockSlot.practitioner_id == schedule.split("/")[-1].removeprefix("sch_"))
    if status:
        q = q.where(MockSlot.status == status)
    for f in filters:
        q = q.where(f)
    rows = (await db.scalars(q.order_by(MockSlot.start).limit(_count))).all()
    return _r(bundle([fhir_slot(s) for s in rows]))


@router.get("/Slot/{sid}")
async def read_slot(sid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    """Read one Slot (``free`` or ``busy``)."""
    s = await db.get(MockSlot, sid)
    if not s:
        return not_found("Slot", sid)
    return _r(fhir_slot(s))


@router.get("/Appointment")
async def search_appointments(
    patient: str | None = None,
    actor: str | None = None,
    status: str | None = None,
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Appointments by ``patient``, ``actor`` (practitioner) and ``status``
    (booked | cancelled | fulfilled)."""
    q = select(MockAppointment).where(MockAppointment.hospital_id == HOSPITAL_ID)
    if patient:
        q = q.where(MockAppointment.patient_id == patient.split("/")[-1])
    if actor:
        q = q.where(MockAppointment.practitioner_id == actor.split("/")[-1])
    if status:
        q = q.where(MockAppointment.status == status)
    return _r(bundle([fhir_appointment(a) for a in (await db.scalars(q)).all()]))


@router.get("/Appointment/{aid}")
async def read_appointment(aid: str, db: AsyncSession = Depends(get_session)) -> JSONResponse:
    """Read one Appointment."""
    a = await db.get(MockAppointment, aid)
    if not a:
        return not_found("Appointment", aid)
    return _r(fhir_appointment(a))


@router.post("/Appointment")
async def create_appointment(
    body: dict,
    if_none_exist: str | None = Header(default=None),
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Book: body is a FHIR Appointment with ``slot[0].reference`` and a Patient participant.

    Conditional create: ``If-None-Exist: identifier=urn:anshin:idempotency|<key>`` returns
    the existing appointment (200) instead of booking twice. 201 on a new booking, 409
    OperationOutcome if the slot is taken, 503 while the ``booking`` chaos flag is on.
    """
    if await is_failing(get_redis(), FailureFlag.BOOKING):
        return outcome(503, "transient", "Simulated outage (Dev / Failure toggles: booking)")
    key = if_none_exist.split("|")[-1] if if_none_exist else None
    same_key = select(MockAppointment).where(MockAppointment.idempotency_key == key)
    if key and (existing := await db.scalar(same_key)):
        return _r(fhir_appointment(existing), 200)
    try:
        slot_id = body["slot"][0]["reference"].split("/")[-1]
        patient_id = next(
            p["actor"]["reference"].split("/")[-1]
            for p in body["participant"]
            if p["actor"]["reference"].startswith("Patient/")
        )
    except (KeyError, IndexError, StopIteration, AttributeError, TypeError):
        return outcome(400, "invalid", "Appointment needs slot[0] and a Patient participant")
    if not await db.get(Patient, patient_id):
        return outcome(400, "invalid", f"Patient/{patient_id} not found")
    slot = await db.get(MockSlot, slot_id, with_for_update=True)
    if not slot:
        return outcome(400, "invalid", f"Slot/{slot_id} not found")
    if slot.status != "free":
        # This request waited for the lock: the one before it can be the same booking, sent twice.
        if key and (existing := await db.scalar(same_key)):
            return _r(fhir_appointment(existing), 200)
        return outcome(409, "conflict", "Slot is not free")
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
    """Minimal patch: ``{"status": "cancelled"}`` frees the slot (reschedule = cancel the
    old appointment, then book the new slot)."""
    # The lock: cancelled twice at once, only the first frees the slot. Without it the second one
    # could free a slot that somebody else has booked in between.
    a = await db.get(MockAppointment, aid, with_for_update=True)
    if not a:
        return not_found("Appointment", aid)
    if body.get("status") not in (None, "cancelled"):
        return outcome(400, "not-supported", "only status=cancelled can be patched")
    if body.get("status") == "cancelled" and a.status != "cancelled":
        a.status = "cancelled"
        if a.slot_id and (slot := await db.get(MockSlot, a.slot_id, with_for_update=True)):
            slot.status = "free"
    await db.commit()
    return _r(fhir_appointment(a))


@router.get("/DiagnosticReport")
async def search_reports(
    patient: str | None = None,
    status: str | None = None,
    db: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """Test reports by ``patient`` and ``status`` (registered = not ready | final = ready),
    newest first. Only the test name and the status: never a result or a conclusion."""
    if not patient:
        return outcome(400, "required", "DiagnosticReport search needs a patient")
    q = select(MockDiagnosticReport).where(
        MockDiagnosticReport.hospital_id == HOSPITAL_ID,
        MockDiagnosticReport.patient_id == patient.split("/")[-1],
    )
    if status:
        q = q.where(MockDiagnosticReport.status == status)
    rows = (await db.scalars(q.order_by(MockDiagnosticReport.taken_at.desc()))).all()
    return _r(bundle([fhir_report(r) for r in rows]))
