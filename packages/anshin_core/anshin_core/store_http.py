"""``EngineStore`` over HTTP, for processes without database access (the voice agent, A2.2).

The api owns the database and serves ``POST /internal/engine/{method}``
(``services/api/app/routers/engine_rpc.py``) on top of its SQL store. Both sides use the
codec below, so dates, enums and the store's dataclasses survive the JSON round trip.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime
from enum import Enum
from typing import Any

import httpx

from .journey.machine import JourneySnapshot
from .journey.states import JourneyState, Urgency
from .rag.retrieve import DocsNotReady, Passage
from .store import FamilyLinkRecord, HistoryLine, IdentityRecord, OutboxRow, PatientRecord

#: every method the RPC endpoint serves (the EngineStore protocol)
METHODS = (
    "hospital_name",
    "identity",
    "mark_identity_verified",
    "link_identity",
    "patient",
    "find_patients",
    "save_abha",
    "family_links",
    "open_journey",
    "get_journey",
    "create_journey",
    "save_journey",
    "create_callback",
    "create_escalation",
    "case_closed",
    "enqueue_outbox",
    "journey_history",
    "search_docs",
)


# ----------------------------------------------------------------------------- codec
def encode(value: Any) -> Any:
    """Plain JSON: dataclasses -> dicts, dates -> ISO strings, enums -> their value."""
    if hasattr(value, "model_dump"):  # pydantic models (Passage, ...)
        return encode(value.model_dump())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: encode(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [encode(v) for v in value]
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    return value


def _date(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None


def _datetime(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


def snapshot(d: dict[str, Any]) -> JourneySnapshot:
    return JourneySnapshot(
        journey_id=d["journey_id"],
        state=JourneyState(d["state"]),
        urgency=Urgency(d["urgency"]),
        version=d["version"],
        previous_state=JourneyState(d["previous_state"]) if d.get("previous_state") else None,
        lang=d.get("lang"),
    )


def patient_record(d: dict[str, Any]) -> PatientRecord:
    return PatientRecord(**(d | {"dob": _date(d.get("dob"))}))


def decode_args(method: str, args: dict[str, Any]) -> dict[str, Any]:
    """Server side: JSON arguments -> the Python values the SQL store expects."""
    out = dict(args)
    if "dob" in out:
        out["dob"] = _date(out["dob"])
    if "due_at" in out:
        out["due_at"] = _datetime(out["due_at"])
    if method == "save_journey":
        out["snap"] = snapshot(out["snap"])
    if method == "enqueue_outbox":
        out["row"] = OutboxRow(**out["row"])
    return out


def decode_result(method: str, value: Any) -> Any:
    """Client side: JSON result -> what the EngineStore protocol returns."""
    if value is None:
        return None
    if method in ("identity", "link_identity"):
        return IdentityRecord(
            id=value["id"],
            patient_id=value.get("patient_id"),
            verified_at=_datetime(value.get("verified_at")),
        )
    if method == "patient":
        return patient_record(value)
    if method == "find_patients":
        return [patient_record(p) for p in value]
    if method == "family_links":
        return [FamilyLinkRecord(**link) for link in value]
    if method in ("open_journey", "get_journey", "create_journey"):
        return snapshot(value)
    if method == "enqueue_outbox":
        return value[0], value[1]
    if method == "search_docs":
        return [Passage(**p) for p in value]
    if method == "journey_history":
        return [HistoryLine(**(h | {"ts": _datetime(h["ts"])})) for h in value]
    return value


# ---------------------------------------------------------------------------- client
class StoreUnavailable(RuntimeError):
    """The api did not answer; tools turn this into a refusal, never a crash."""


class HttpEngineStore:
    """Implements ``EngineStore`` by calling the api. Each call has the config timeout."""

    def __init__(self, base_url: str, *, timeout_s: float = 5.0, client=None) -> None:
        self._client = client or httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _call(self, method: str, **kwargs: Any) -> Any:
        try:
            r = await self._client.post(f"/internal/engine/{method}", json=encode(kwargs))
            r.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404 and method == "create_escalation":
                raise LookupError(exc.response.text) from exc
            raise StoreUnavailable(f"{method}: HTTP {exc.response.status_code}") from exc
        except httpx.HTTPError as exc:
            raise StoreUnavailable(f"{method}: {type(exc).__name__}") from exc
        return decode_result(method, r.json()["result"])

    async def hospital_name(self, hospital_id: str) -> str:
        return await self._call("hospital_name", hospital_id=hospital_id)

    async def identity(self, hospital_id: str, kind: str, value_hash: str):
        return await self._call(
            "identity", hospital_id=hospital_id, kind=kind, value_hash=value_hash
        )

    async def mark_identity_verified(self, identity_id: str) -> None:
        await self._call("mark_identity_verified", identity_id=identity_id)

    async def link_identity(
        self, hospital_id: str, kind: str, value_hash: str, last4: str, patient_id: str
    ) -> IdentityRecord:
        return await self._call(
            "link_identity",
            hospital_id=hospital_id,
            kind=kind,
            value_hash=value_hash,
            last4=last4,
            patient_id=patient_id,
        )

    async def patient(self, patient_id: str):
        return await self._call("patient", patient_id=patient_id)

    async def find_patients(
        self,
        hospital_id: str,
        *,
        name: str | None = None,
        dob: date | None = None,
        abha_number: str | None = None,
        phone: str | None = None,
    ):
        return await self._call(
            "find_patients",
            hospital_id=hospital_id,
            name=name,
            dob=dob,
            abha_number=abha_number,
            phone=phone,
        )

    async def save_abha(self, patient_id: str, abha_number: str) -> None:
        await self._call("save_abha", patient_id=patient_id, abha_number=abha_number)

    async def family_links(self, caller_patient_id: str):
        return await self._call("family_links", caller_patient_id=caller_patient_id)

    async def open_journey(self, hospital_id: str, patient_id: str):
        return await self._call("open_journey", hospital_id=hospital_id, patient_id=patient_id)

    async def get_journey(self, journey_id: str):
        return await self._call("get_journey", journey_id=journey_id)

    async def create_journey(self, hospital_id: str, patient_id: str, lang: str | None):
        return await self._call(
            "create_journey", hospital_id=hospital_id, patient_id=patient_id, lang=lang
        )

    async def save_journey(self, snap: JourneySnapshot, expected_version: int) -> bool:
        return await self._call("save_journey", snap=snap, expected_version=expected_version)

    async def create_callback(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        reason: str,
        details: str,
        due_at: datetime,
        phone: str | None = None,
    ) -> str:
        return await self._call(
            "create_callback",
            hospital_id=hospital_id,
            journey_id=journey_id,
            call_id=call_id,
            reason=reason,
            details=details,
            due_at=due_at,
            phone=phone,
        )

    async def create_escalation(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        urgency: str,
        target: str,
        reason: str,
        summary: dict[str, Any],
        phone: str | None = None,
    ) -> str:
        return await self._call(
            "create_escalation",
            hospital_id=hospital_id,
            journey_id=journey_id,
            call_id=call_id,
            urgency=urgency,
            target=target,
            reason=reason,
            summary=summary,
            phone=phone,
        )

    async def case_closed(self, escalation_id: str) -> bool:
        return await self._call("case_closed", escalation_id=escalation_id)

    async def enqueue_outbox(self, row: OutboxRow) -> tuple[str, bool]:
        return await self._call("enqueue_outbox", row=row)

    async def journey_history(self, journey_id: str, limit: int = 10) -> list[HistoryLine]:
        return await self._call("journey_history", journey_id=journey_id, limit=limit)

    async def search_docs(
        self, hospital_id: str, query: str, lang: str, k: int = 2, min_score: float = 0.8
    ) -> list[Passage]:
        try:
            return await self._call(
                "search_docs",
                hospital_id=hospital_id,
                query=query,
                lang=lang,
                k=k,
                min_score=min_score,
            )
        except StoreUnavailable as exc:
            if "503" in str(exc):
                raise DocsNotReady(str(exc)) from exc
            raise
