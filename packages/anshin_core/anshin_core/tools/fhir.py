"""Minimal FHIR R4 client for the tools (``FHIR_BASE_URL``; the mock or a real server)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from ..config import get_settings
from .common import ToolError, http
from .context import CallContext

DEPARTMENT_EXT = "urn:anshin:department"
IDEMPOTENCY_SYSTEM = "urn:anshin:idempotency"


def _base() -> str:
    return get_settings().fhir_base_url.rstrip("/")


def _entries(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [e["resource"] for e in bundle.get("entry") or []]


def _ref_id(ref: str) -> str:
    return ref.split("/")[-1]


async def _get(ctx: CallContext, path: str, **params: Any) -> httpx.Response:
    try:
        async with http(ctx) as client:
            return await client.get(f"{_base()}/{path}", params=params or None)
    except httpx.HTTPError as exc:
        raise ToolError(f"The scheduling system did not respond ({type(exc).__name__}).") from exc


def practitioner_from(resource: dict[str, Any]) -> dict[str, Any]:
    dept = next(
        (
            e.get("valueString")
            for e in resource.get("extension", [])
            if e.get("url") == DEPARTMENT_EXT
        ),
        "",
    )
    return {
        "id": resource["id"],
        "name": (resource.get("name") or [{}])[0].get("text", ""),
        "department": dept or "",
        "languages": [c["coding"][0]["code"] for c in resource.get("communication", [])],
    }


async def practitioners(ctx: CallContext) -> list[dict[str, Any]]:
    """The doctors who see patients now (FHIR ``active``)."""
    r = await _get(ctx, "Practitioner")
    r.raise_for_status()
    return [practitioner_from(p) for p in _entries(r.json()) if p.get("active", True)]


async def practitioner(ctx: CallContext, pid: str) -> dict[str, Any] | None:
    r = await _get(ctx, f"Practitioner/{pid}")
    return practitioner_from(r.json()) if r.status_code == 200 else None


async def free_slots(
    ctx: CallContext, practitioner_id: str, start_ge: datetime, start_lt: datetime
) -> list[dict[str, Any]]:
    r = await _get(
        ctx,
        "Slot",
        practitioner=practitioner_id,
        status="free",
        start=[f"ge{start_ge.isoformat()}", f"lt{start_lt.isoformat()}"],
        _count=100,
    )
    if r.status_code != 200:
        raise ToolError(f"The scheduling system returned HTTP {r.status_code}.")
    return [
        {
            "id": s["id"],
            "start": datetime.fromisoformat(s["start"]),
            "practitioner_id": _ref_id(s["schedule"]["reference"]).removeprefix("sch_"),
        }
        for s in _entries(r.json())
    ]


async def diagnostic_reports(ctx: CallContext, patient_id: str) -> list[dict[str, str]]:
    """Test name and status, newest first. A real server may also send a result or a
    conclusion; nothing but these two fields is read, so it can never reach the LLM."""
    r = await _get(ctx, "DiagnosticReport", patient=patient_id)
    if r.status_code != 200:
        raise ToolError(
            f"The report system returned HTTP {r.status_code}. Say you cannot check it now and "
            "offer a callback."
        )
    rows = sorted(_entries(r.json()), key=lambda d: d.get("effectiveDateTime") or "", reverse=True)
    return [
        {"test": (d.get("code") or {}).get("text") or "Test", "status": d.get("status") or ""}
        for d in rows
    ]


async def _slot(ctx: CallContext, slot_id: str) -> dict[str, Any] | None:
    r = await _get(ctx, f"Slot/{slot_id}")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


async def slot_status(ctx: CallContext, slot_id: str) -> str | None:
    """``free`` / ``busy``, or ``None`` if there is no such slot."""
    slot = await _slot(ctx, slot_id)
    return slot["status"] if slot else None


async def slot_practitioner(ctx: CallContext, slot_id: str) -> str | None:
    slot = await _slot(ctx, slot_id)
    return _ref_id(slot["schedule"]["reference"]).removeprefix("sch_") if slot else None


def appointment_from(a: dict[str, Any]) -> dict[str, Any]:
    refs = [p["actor"]["reference"] for p in a.get("participant", [])]
    return {
        "id": a["id"],
        "status": a["status"],
        "start": datetime.fromisoformat(a["start"]),
        "patient_id": next((_ref_id(r) for r in refs if r.startswith("Patient/")), None),
        "practitioner_id": next((_ref_id(r) for r in refs if r.startswith("Practitioner/")), None),
        "slot_id": _ref_id(a["slot"][0]["reference"]) if a.get("slot") else None,
        "description": a.get("description", ""),
    }


async def appointment(ctx: CallContext, aid: str) -> dict[str, Any] | None:
    r = await _get(ctx, f"Appointment/{aid}")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return appointment_from(r.json())


async def appointments(ctx: CallContext, patient_id: str) -> list[dict[str, Any]]:
    """All of the patient's appointments that were not cancelled, oldest first."""
    r = await _get(ctx, "Appointment", patient=patient_id)
    r.raise_for_status()
    rows = [appointment_from(e) for e in _entries(r.json())]
    kept = (a for a in rows if a["status"] in ("booked", "fulfilled"))
    return sorted(kept, key=lambda a: a["start"])


def split_by_now(rows: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    """``appointments`` as (past visits, booked ones to come)."""
    now = datetime.now(UTC)
    past = [a for a in rows if a["start"] < now]
    return past, [a for a in rows if a["start"] >= now and a["status"] == "booked"]


async def upcoming_appointments(ctx: CallContext, patient_id: str) -> list[dict[str, Any]]:
    """The patient's booked appointments from now on, soonest first."""
    return split_by_now(await appointments(ctx, patient_id))[1]


async def create_appointment(
    ctx: CallContext, patient_id: str, slot_id: str, idempotency_key: str, description: str = ""
) -> httpx.Response:
    """POST a conditional create. Raises ``httpx.HTTPError`` on network failure."""
    body = {
        "resourceType": "Appointment",
        "status": "booked",
        "description": description,
        "slot": [{"reference": f"Slot/{slot_id}"}],
        "participant": [{"actor": {"reference": f"Patient/{patient_id}"}, "status": "accepted"}],
    }
    async with http(ctx) as client:
        return await client.post(
            f"{_base()}/Appointment",
            json=body,
            headers={"If-None-Exist": f"identifier={IDEMPOTENCY_SYSTEM}|{idempotency_key}"},
        )


async def create_patient(
    ctx: CallContext, name: str, dob: str, phone: str, lang: str, idempotency_key: str
) -> httpx.Response:
    """POST a conditional create. Raises ``httpx.HTTPError`` on network failure."""
    body = {
        "resourceType": "Patient",
        "name": [{"text": name}],
        "birthDate": dob,
        "telecom": [{"system": "phone", "value": phone}],
        "communication": [{"language": {"coding": [{"code": lang}]}}],
    }
    async with http(ctx) as client:
        return await client.post(
            f"{_base()}/Patient",
            json=body,
            headers={"If-None-Exist": f"identifier={IDEMPOTENCY_SYSTEM}|{idempotency_key}"},
        )


async def cancel_appointment(ctx: CallContext, aid: str) -> None:
    try:
        async with http(ctx) as client:
            r = await client.patch(f"{_base()}/Appointment/{aid}", json={"status": "cancelled"})
    except httpx.HTTPError as exc:
        raise ToolError(f"Could not cancel the old appointment ({type(exc).__name__}).") from exc
    if r.status_code != 200:
        raise ToolError(f"Could not cancel the old appointment (HTTP {r.status_code}).")


def outcome_text(r: httpx.Response) -> str:
    try:
        return r.json()["issue"][0]["diagnostics"]
    except (ValueError, KeyError, IndexError, TypeError):
        return r.text[:200]
