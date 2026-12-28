"""In-process fakes for tool / orchestrator tests: the hospital mocks over httpx.MockTransport,
an in-memory store with the demo family, and a scripted LLM. No network, no keys."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import fakeredis.aioredis
import httpx
from anshin_core.identity.hashing import hash_identity
from anshin_core.journey.machine import JourneySnapshot
from anshin_core.journey.states import Channel
from anshin_core.llm.base import LLMChunk
from anshin_core.store import FamilyLinkRecord, IdentityRecord, InMemoryStore, PatientRecord
from anshin_core.tools.common import IST, now_ist
from anshin_core.tools.context import CallContext

RAVI_PHONE = "+91 98860 12233"
LAKSHMI_PHONE = "+91 98450 45567"
DOCTORS = {
    "prac_rao": ("Dr. Ananya Rao", "General Medicine"),
    "prac_patil": ("Dr. Suresh Patil", "Cardiology"),
}


class FakeHospital:
    """FHIR R4 subset + queue + billing + SMS + paging, same behaviour as services/api mocks."""

    def __init__(self) -> None:
        self.slots: dict[str, dict[str, Any]] = {}
        self.appointments: dict[str, dict[str, Any]] = {}
        self.sms: list[dict[str, Any]] = []
        self.pages: list[dict[str, Any]] = []
        self.booking_down = False  # chaos flag "booking": POST /Appointment -> 503
        self.race_taken: set[str] = set()  # slot ids another caller books just before us
        self.store: InMemoryStore | None = None  # where POST /Patient puts new patients
        self.registered: dict[str, dict[str, Any]] = {}  # idempotency key -> FHIR Patient
        self.patient_posts = 0
        self.reports: dict[str, list[dict[str, Any]]] = {}  # patient id -> DiagnosticReport
        self.report_requests: list[str] = []
        self.fees = {"OPD_CONSULT": 500, "ECG": 350}
        self.billing_down = False
        tomorrow = now_ist().date() + timedelta(days=1)
        for prac in DOCTORS:
            for d in (tomorrow, tomorrow + timedelta(days=1)):
                for hh, mm in ((9, 0), (10, 30), (11, 0), (15, 0)):
                    start = datetime.combine(d, time(hh, mm), IST)
                    sid = f"slot_{prac}_{start:%Y%m%d_%H%M}"
                    self.slots[sid] = {"id": sid, "prac": prac, "start": start, "status": "free"}

    def slot_id(self, prac: str, day: date, hh: int, mm: int) -> str:
        return f"slot_{prac}_{datetime.combine(day, time(hh, mm), IST):%Y%m%d_%H%M}"

    # ------------------------------------------------------------------- FHIR shapes
    def _prac(self, pid: str) -> dict:
        name, dept = DOCTORS[pid]
        return {
            "resourceType": "Practitioner",
            "id": pid,
            "name": [{"text": name}],
            "communication": [{"coding": [{"code": "kn"}]}],
            "extension": [{"url": "urn:anshin:department", "valueString": dept}],
        }

    def _slot(self, s: dict) -> dict:
        return {
            "resourceType": "Slot",
            "id": s["id"],
            "schedule": {"reference": f"Schedule/sch_{s['prac']}"},
            "status": s["status"],
            "start": s["start"].isoformat(),
        }

    def _appt(self, a: dict) -> dict:
        return {
            "resourceType": "Appointment",
            "id": a["id"],
            "status": a["status"],
            "start": a["start"].isoformat(),
            "slot": [{"reference": f"Slot/{a['slot']}"}],
            "participant": [
                {"actor": {"reference": f"Patient/{a['patient']}"}},
                {"actor": {"reference": f"Practitioner/{a['prac']}"}},
            ],
        }

    @staticmethod
    def _bundle(rs: list[dict]) -> dict:
        return {"resourceType": "Bundle", "total": len(rs), "entry": [{"resource": r} for r in rs]}

    @staticmethod
    def _outcome(status: int, code: str) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "resourceType": "OperationOutcome",
                "issue": [{"code": code, "diagnostics": code}],
            },
        )

    # --------------------------------------------------------------------- routing
    def handler(self, req: httpx.Request) -> httpx.Response:  # noqa: C901 - a small router
        url = urlparse(str(req.url))
        path, q = url.path, parse_qs(url.query)
        m = req.method
        if path.endswith("/Practitioner") and m == "GET":
            return httpx.Response(200, json=self._bundle([self._prac(p) for p in DOCTORS]))
        if "/Practitioner/" in path:
            pid = path.rsplit("/", 1)[1]
            return (
                httpx.Response(200, json=self._prac(pid))
                if pid in DOCTORS
                else self._outcome(404, "not-found")
            )
        if path.endswith("/Slot") and m == "GET":
            rows = [s for s in self.slots.values() if s["status"] == q.get("status", ["free"])[0]]
            if "practitioner" in q:
                rows = [s for s in rows if s["prac"] == q["practitioner"][0]]
            for f in q.get("start", []):
                op, val = f[:2], datetime.fromisoformat(f[2:])
                rows = [s for s in rows if (s["start"] >= val if op == "ge" else s["start"] < val)]
            return httpx.Response(200, json=self._bundle([self._slot(s) for s in rows]))
        if "/Slot/" in path:
            s = self.slots.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json=self._slot(s)) if s else self._outcome(404, "not-found")
        if path.endswith("/Patient") and m == "POST":
            self.patient_posts += 1
            if self.booking_down:
                return self._outcome(503, "transient")
            key = req.headers["If-None-Exist"].split("|")[-1]
            if key in self.registered:
                return httpx.Response(200, json=self.registered[key])
            body = json.loads(req.content)
            pid = f"pat_new_{len(self.registered) + 1}"
            self.registered[key] = body | {"id": pid}
            if self.store is not None:
                self.store.patients[pid] = PatientRecord(
                    pid,
                    body["name"][0]["text"],
                    date.fromisoformat(body["birthDate"]),
                    phone=body["telecom"][0]["value"],
                    preferred_lang=body["communication"][0]["language"]["coding"][0]["code"],
                )
            return httpx.Response(201, json=self.registered[key])
        if path.endswith("/Appointment") and m == "POST":
            if self.booking_down:
                return self._outcome(503, "transient")
            body = json.loads(req.content)
            key = req.headers.get("If-None-Exist", "").split("|")[-1]
            for a in self.appointments.values():
                if key and a["key"] == key:
                    return httpx.Response(200, json=self._appt(a))
            sid = body["slot"][0]["reference"].split("/")[-1]
            s = self.slots[sid]
            if s["status"] != "free" or sid in self.race_taken:
                return self._outcome(409, "conflict")
            s["status"] = "busy"
            pid = body["participant"][0]["actor"]["reference"].split("/")[-1]
            aid = f"appt_{len(self.appointments) + 1}"
            self.appointments[aid] = {
                "id": aid,
                "status": "booked",
                "start": s["start"],
                "slot": sid,
                "patient": pid,
                "prac": s["prac"],
                "key": key,
            }
            return httpx.Response(201, json=self._appt(self.appointments[aid]))
        if path.endswith("/Appointment") and m == "GET":
            rows = [
                a
                for a in self.appointments.values()
                if a["patient"] == q.get("patient", [""])[0].split("/")[-1]
                and a["status"] in q.get("status", [a["status"]])
            ]
            return httpx.Response(200, json=self._bundle([self._appt(a) for a in rows]))
        if "/Appointment/" in path:
            a = self.appointments.get(path.rsplit("/", 1)[1])
            if a is None:
                return self._outcome(404, "not-found")
            if m == "PATCH":
                a["status"] = "cancelled"
                self.slots[a["slot"]]["status"] = "free"
            return httpx.Response(200, json=self._appt(a))
        if path.endswith("/DiagnosticReport"):
            pid = q["patient"][0].split("/")[-1]
            self.report_requests.append(pid)
            return httpx.Response(200, json=self._bundle(self.reports.get(pid, [])))
        if path.endswith("/estimate"):
            if self.billing_down:
                return httpx.Response(503, json={"detail": "down"})
            service = q["service"][0]
            fee = self.fees.get(service)
            return httpx.Response(
                200,
                json={
                    "service": service,
                    "amount_inr": fee,
                    "currency": "INR",
                    "known": fee is not None,
                    "services": list(self.fees),
                },
            )
        if "/tokens/" in path:
            aid = path.rsplit("/", 1)[1]
            if aid not in self.appointments:
                return httpx.Response(404, json={"detail": "Not Found"})
            return httpx.Response(
                200,
                json={
                    "appointment_id": aid,
                    "token": 14,
                    "now_serving": 9,
                    "ahead": 5,
                    "leave_by": "09:50",
                },
            )
        if path.endswith("/send"):
            self.sms.append(json.loads(req.content))
            return httpx.Response(200, json={"status": "sent"})
        if path.endswith("/page"):
            self.pages.append(json.loads(req.content))
            return httpx.Response(200, json={"delivered": True})
        return httpx.Response(404, json={"detail": f"no fake for {m} {path}"})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


def demo_store() -> InMemoryStore:
    """Lakshmi (64, Kannada) and her son Ravi, who may book for her; plus Asha (unknown)."""
    s = InMemoryStore()
    s.patients = {
        "pat_lakshmi": PatientRecord(
            "pat_lakshmi", "Lakshmi Murthy", date(1962, 3, 14), "female", LAKSHMI_PHONE, None, "kn"
        ),
        "pat_ravi": PatientRecord(
            "pat_ravi", "Ravi Murthy", date(1988, 7, 2), "male", RAVI_PHONE, None, "kn"
        ),
        "pat_asha": PatientRecord(
            "pat_asha", "Asha Nair", date(1997, 1, 9), "female", "+91 90080 33441", None, "en"
        ),
    }
    s.identities = {
        ("whatsapp", hash_identity("whatsapp", RAVI_PHONE)): IdentityRecord("ci_ravi", "pat_ravi"),
        ("phone", hash_identity("phone", LAKSHMI_PHONE)): IdentityRecord(
            "ci_lakshmi", "pat_lakshmi"
        ),
    }
    s.links = [FamilyLinkRecord("pat_ravi", "pat_lakshmi", "son", can_book=True)]
    return s


def classifier(status: str = "ok", urgency: str | None = "LOW", score: float = 0.9):
    """A fake safety classifier (the real one is a service)."""
    from anshin_core.journey.states import Urgency
    from anshin_core.safety.classifier_client import ClassifierResult

    async def classify(text: str, lang: str, *, chaos_down: bool = False) -> ClassifierResult:
        if chaos_down:
            return ClassifierResult(status="unavailable")
        u = Urgency(urgency) if urgency else None
        return ClassifierResult(status=status, urgency=u, score=score if u else None)

    return classify


def make_ctx(hospital: FakeHospital, store: InMemoryStore | None = None, **kw: Any) -> CallContext:
    base: dict[str, Any] = {
        "hospital_id": "hsp_blr_demo",
        "journey": JourneySnapshot("session:test"),
        "channel": Channel.WHATSAPP,
        "lang": "kn",
        "store": store if store is not None else demo_store(),
        "redis": fakeredis.aioredis.FakeRedis(decode_responses=True),
        "http": hospital.client(),
        "classify": classifier("ok", "LOW"),
    }
    base.update(kw)
    return CallContext(**base)


def heard(ctx: CallContext, hospital: FakeHospital) -> CallContext:
    """The caller heard every time of the hospital in an earlier turn and may choose now."""
    ctx.slots_heard = dict.fromkeys(hospital.slots, ctx.caller_turns - 1)
    return ctx


Round = list[LLMChunk] | Callable[[list], list[LLMChunk]]


class ScriptedLLM:
    """Plays one scripted round per ``stream`` call; records what it was sent."""

    name = "scripted"
    model = "scripted"

    def __init__(self, rounds: list[Round]):
        self.rounds = list(rounds)
        self.calls: list[dict[str, Any]] = []

    async def stream(self, messages, tools=(), *, temperature: float = 0.3):
        self.calls.append({"messages": list(messages), "tools": [t.name for t in tools]})
        if not self.rounds:
            raise AssertionError("LLM called more often than scripted")
        r = self.rounds.pop(0)
        chunks = r(messages) if callable(r) else r
        for c in chunks:
            if isinstance(c, Exception):
                raise c
            yield c
        yield LLMChunk(kind="done", finish_reason="stop")

    async def aclose(self) -> None:
        return None


def say(text: str) -> list[LLMChunk]:
    """A text-only round, streamed in small pieces like a real model."""
    return [LLMChunk(kind="text", text=text[i : i + 7]) for i in range(0, len(text), 7)]


def call(name: str, /, **args: Any) -> LLMChunk:
    return LLMChunk(kind="tool_call", tool_call_id=f"c_{name}", tool_name=name, tool_args=args)


def last_tool_result(messages: list, name: str) -> dict[str, Any]:
    for m in reversed(messages):
        if m.role == "tool" and m.name == name:
            return json.loads(m.content)
    raise AssertionError(f"no {name} result in history")
