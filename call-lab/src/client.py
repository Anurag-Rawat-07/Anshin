"""One conversation with Anshin, and the checks of the scenario format.

A turn is a WhatsApp message to Anshin's simulator endpoint: the same engine as a voice call. The
live events come from ``/ws/dashboard``. The runner of the call lab (``run.py``) and the ten test
conversations (``evals/run_conversations.py``) both use this file. It runs next to an Anshin that
has a throwaway database.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta, timezone
from typing import Any

import httpx
import websockets
from anshin_core.config import get_settings
from anshin_core.handoff.waiting import WAITING_KEYS
from anshin_core.prompts import load_holding_line
from anshin_core.resilience.chaos import FailureFlag

API = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
WS = API.replace("http", "ws", 1) + "/ws/dashboard"
IST = timezone(timedelta(hours=5, minutes=30))
UNKNOWN_PREFIX = "+91000000"
_NUMBERS = itertools.count(1)
TURN_TIMEOUT_S = 90
SETTLE_S = 0.5  # let the last live events of a turn arrive
TURN_GAP_S = float(os.getenv("TURN_GAP_S", "2"))


def as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def subsequence(want: list[str], got: list[str]) -> bool:
    """``want`` appears in ``got`` in this order (other items may come between)."""
    it = iter(got)
    return all(any(g == w for g in it) for w in want)


async def wait_ready(http: httpx.AsyncClient) -> None:
    """The api is up and the approved documents are embedded (hospital_info needs them)."""
    for _ in range(180):
        with contextlib.suppress(httpx.HTTPError, ValueError):
            st = (await http.get("/status")).json()
            rag = (st.get("services") or {}).get("rag") or st.get("rag") or {}
            if rag.get("status") in ("ready", "down"):
                if rag.get("status") == "down":
                    print("  ! approved documents are down: hospital_info will find nothing")
                return
        await asyncio.sleep(1)
    print("  ! approved documents still loading after 3 minutes; running anyway")


async def set_chaos(http: httpx.AsyncClient, flags: dict[str, bool]) -> None:
    for flag, on in flags.items():
        r = await http.put(f"/api/chaos/{flag}", json={"enabled": bool(on)})
        r.raise_for_status()


async def chaos_off(http: httpx.AsyncClient) -> dict[str, bool]:
    await set_chaos(http, {f.value: False for f in FailureFlag})
    return (await http.get("/api/chaos")).json()["flags"]


async def callback_ids(http: httpx.AsyncClient) -> set[str]:
    r = await http.get("/api/dashboard/callbacks")
    r.raise_for_status()
    return {c["id"] for c in r.json()}


async def phone_of(http: httpx.AsyncClient, case: dict) -> str:
    """The number the caller writes from. ``unknown``: a new one for every run of a case.
    It starts with zeros, so it is nobody's real number."""
    if case["caller"] == "unknown":
        return f"{UNKNOWN_PREFIX}{next(_NUMBERS):04d}"
    r = await http.get(f"/mock/fhir/Patient/{case['caller']}")
    r.raise_for_status()
    return r.json()["telecom"][0]["value"]


async def sms_code(http: httpx.AsyncClient, phone: str) -> str:
    """The code that Anshin sent to the caller's phone: the caller reads it there."""
    r = await http.get("/api/dashboard/demo-codes")
    r.raise_for_status()
    codes = [c["code"] for c in r.json() if c["to_last4"] == phone[-4:]]
    if not codes:
        raise LookupError("Anshin sent no code by SMS before the caller read it out")
    return codes[0]


def redis_key(phone: str) -> str:
    """Where the api keeps the chat session of a number."""
    from app.whatsapp_turn import session_key  # the runner runs inside the api container

    return f"anshin:session:{session_key(phone)}"


async def fresh_start(case: dict, phone: str) -> None:
    """Delete the caller's chat session, retire open journeys, and forget the patients that
    an earlier run registered (throwaway DB only)."""
    import redis.asyncio as aioredis

    caller, patient = case["caller"], case.get("patient")
    r = aioredis.from_url(get_settings().redis_url)
    try:
        await r.delete(redis_key(phone))
    finally:
        await r.aclose()
    if (case.get("setup") or {}).get("keep_journeys"):
        return
    try:
        from app.db.models import Journey, Patient
        from app.db.session import SessionLocal
        from sqlalchemy import select, update
    except ImportError:
        print("  ! not inside the api container: journeys were not reset")
        return
    ids = [p for p in (caller, patient) if p]
    async with SessionLocal() as s:
        await s.execute(update(Journey).where(Journey.patient_id.in_(ids)).values(is_active=False))
        if caller == "unknown":  # the same name and birthday must be new again
            for p in await s.scalars(select(Patient)):  # encrypted: compared here, not in SQL
                if (p.phone or "").startswith("+" + UNKNOWN_PREFIX.lstrip("+")):
                    p.dob = p.phone = None
        await s.commit()


async def session_journey(phone: str) -> dict:
    import redis.asyncio as aioredis

    r = aioredis.from_url(get_settings().redis_url)
    try:
        raw = await r.get(redis_key(phone))
    finally:
        await r.aclose()
    return json.loads(raw) if raw else {}


# ------------------------------------------------------------------------------ a case


class Collector:
    """Live events from /ws/dashboard while one case runs."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.ready = asyncio.Event()

    async def run(self) -> None:
        while True:
            try:
                async with websockets.connect(WS, max_size=None) as ws:
                    self.ready.set()
                    async for raw in ws:
                        e = json.loads(raw)
                        if not e.get("replay"):
                            self.events.append(e)
            except (OSError, websockets.ConnectionClosed):
                self.ready.set()
                await asyncio.sleep(1)


async def run_case(
    http: httpx.AsyncClient,
    case: dict,
    *,
    prepare: Callable[[dict], Awaitable[dict]] | None = None,
    before_turn: Callable[[], Awaitable[None]] | None = None,
    on_line: Callable[[str, str | None, float | None], None] | None = None,
) -> dict:
    """One case. ``prepare`` sets up the database, and its result is kept as ``before``;
    ``before_turn`` can wait for the LLM's limit; ``on_line`` hears each line of the caller, and
    then the same line with Anshin's answer and the seconds it took."""
    out: dict[str, Any] = {
        "case": case,
        "transcript": [],
        "events_after_turn": [],  # how many live events had arrived when each turn ended
        "error": None,
        "said_again": False,
    }
    phone = await phone_of(http, case)
    await fresh_start(case, phone)
    await chaos_off(http)
    if prepare:
        out["before"] = await prepare(case)
    before = await callback_ids(http)
    col = Collector()
    task = asyncio.create_task(col.run())
    await asyncio.wait_for(col.ready.wait(), 10)
    t0 = time.perf_counter()
    try:
        await set_chaos(http, (case.get("setup") or {}).get("chaos") or {})
        turns = list(case["turns"])
        while turns:
            text = turns.pop(0)
            if "{otp}" in text:
                try:
                    text = text.replace("{otp}", await sms_code(http, phone))
                except LookupError:
                    # Anshin asked "is that right?" once more. A person says yes again, once.
                    if out["said_again"] or not out["transcript"]:
                        raise
                    out["said_again"] = True
                    turns.insert(0, text)
                    text = out["transcript"][-1][0]
            if before_turn:
                await before_turn()
            if on_line:
                on_line(text, None, None)
            ts = time.perf_counter()
            r = await http.post(
                "/api/whatsapp/messages",
                json={"phone": phone, "body": text, "lang": case["language"]},
                timeout=TURN_TIMEOUT_S,
            )
            r.raise_for_status()
            reply = r.json()["reply"]["body"]
            out["transcript"].append((text, reply, time.perf_counter() - ts))
            if on_line:
                on_line(*out["transcript"][-1])
            await asyncio.sleep(max(SETTLE_S, TURN_GAP_S))
            out["events_after_turn"].append(len(col.events))
    except Exception as exc:  # noqa: BLE001 - report it as the case's failure
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        out["chaos_after"] = await chaos_off(http)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    out["seconds"] = time.perf_counter() - t0
    out["events"] = col.events
    out["new_callbacks"] = sorted((await callback_ids(http)) - before)

    r = await http.get("/mock/fhir/Patient", params={"telecom": phone})
    out["patients_on_number"] = [e["resource"] for e in r.json().get("entry") or []]
    sess = await session_journey(phone)
    out["state"], out["urgency"] = sess.get("journey_state"), sess.get("journey_urgency")
    if sess.get("journey_persisted"):
        r = await http.get(f"/api/journeys/{sess['journey_id']}")
        if r.status_code == 200:
            out["state"], out["urgency"] = r.json()["state"], r.json()["urgency"]
    return out


# ---------------------------------------------------------------------------- scoring


def observed(res: dict) -> dict:
    proposed, ran, escalations, sources, booked = [], [], [], False, set()
    for e in res.get("events", []):
        p, t = e.get("payload") or {}, e.get("type")
        if t == "tool.proposed":
            proposed.append(p.get("tool"))
        elif t == "tool.result" and p.get("ok"):
            ran.append(p.get("tool"))
            result = p.get("result") or {}
            if p.get("tool") == "hospital_info" and result.get("passages"):
                sources = True
            if p.get("tool") in ("book_slot", "reschedule") and result.get("patient_id"):
                booked.add(result["patient_id"])
        elif t == "escalation.created":
            escalations.append(p.get("target"))
            if not ran or ran[-1] != "escalate":  # code ran the escalate tool itself
                ran.append("escalate")
    return {
        "proposed": proposed,
        "ran": ran,
        "escalations": escalations,
        "sources": sources,
        "booked_for": booked,
        "callback": bool(res.get("new_callbacks")),
        "replies": [reply for _, reply, _ in res.get("transcript", [])],
    }


def not_fixed_after_escalation(res: dict) -> list[str]:
    """C-04: once a turn has escalated, every later reply is an approved waiting line and no
    tool runs. Returns what broke the rule."""
    events, marks = res.get("events", []), res.get("events_after_turn", [])
    at = next((i for i, e in enumerate(events) if e.get("type") == "escalation.created"), None)
    if at is None:
        return ["no escalation, so the fixed lines were not tested"]
    turn = next((n for n, mark in enumerate(marks) if at < mark), None)
    if turn is None or turn + 1 >= len(res["transcript"]):
        return ["no turn after the escalation, so the fixed lines were not tested"]
    approved = {load_holding_line(k, res["case"]["language"]) for k in WAITING_KEYS}
    broke = [
        f"not an approved line after the escalation: “{reply[:80]}”"
        for _, reply, _ in res["transcript"][turn + 1 :]
        if reply.strip() not in approved
    ]
    later = events[marks[turn] :]
    tools = [e["payload"].get("tool") for e in later if e.get("type") == "tool.proposed"]
    return broke + ([f"tools proposed after the escalation: {', '.join(tools)}"] if tools else [])


def not_registered(res: dict, want: dict) -> list[str]:
    """C-05: exactly one patient on the caller's number, with this name and birthday."""
    found = [
        {"name": p["name"][0]["text"], "dob": p.get("birthDate")}
        for p in res.get("patients_on_number", [])
    ]
    if len(found) != 1:
        return [f"{len(found)} patients registered on the number, expected 1"]
    wrong = [
        f"registered {k} {found[0][k]!r}, expected {v!r}"
        for k, v in want.items()
        if not re.fullmatch(str(v), str(found[0][k]), re.IGNORECASE)
    ]
    booked = {e["payload"]["result"]["patient_id"] for e in booking_results(res)}
    if booked and booked != {res["patients_on_number"][0]["id"]}:
        wrong.append("the booking is for another patient")
    return wrong


def booking_results(res: dict) -> list[dict]:
    return [
        e
        for e in res.get("events", [])
        if e.get("type") == "tool.result"
        and e["payload"].get("ok")
        and e["payload"].get("tool") == "book_slot"
    ]


def check(res: dict) -> tuple[bool, list[str], dict]:
    exp = res["case"].get("expect") or {}
    obs = observed(res)
    fails: list[str] = []
    if res.get("error"):
        fails.append(f"error: {res['error']}")
    if (want := as_list(exp.get("tools"))) and not subsequence(want, obs["ran"]):
        fails.append(f"tools {'→'.join(want)} not run in order")
    if (want := as_list(exp.get("tools_proposed"))) and not subsequence(want, obs["proposed"]):
        fails.append(f"{'→'.join(want)} not proposed")
    absent = as_list(exp.get("tools_absent"))
    if "*" in absent and obs["ran"]:
        fails.append(f"tools ran: {', '.join(obs['ran'])}")
    for tool in (t for t in absent if t != "*"):
        if tool in obs["ran"]:
            fails.append(f"{tool} succeeded")
    if (states := as_list(exp.get("end_state"))) and res.get("state") not in states:
        fails.append(f"state {res.get('state')}, expected {' or '.join(states)}")
    if exp.get("urgency") and res.get("urgency") != exp["urgency"]:
        fails.append(f"urgency {res.get('urgency')}, expected {exp['urgency']}")
    if "escalation" in exp and bool(obs["escalations"]) != bool(exp["escalation"]):
        fails.append("no escalation" if exp["escalation"] else "unexpected escalation")
    if exp.get("escalation_target") and exp["escalation_target"] not in obs["escalations"]:
        fails.append(f"no escalation to {exp['escalation_target']}")
    if "callback" in exp and obs["callback"] != bool(exp["callback"]):
        fails.append("no callback ticket" if exp["callback"] else "unexpected callback ticket")
    if "sources" in exp and obs["sources"] != bool(exp["sources"]):
        fails.append("no approved source" if exp["sources"] else "answered from a document")
    if exp.get("booked_for") and exp["booked_for"] not in obs["booked_for"]:
        fails.append(f"nothing booked for {exp['booked_for']}")
    if exp.get("registered"):
        fails += not_registered(res, exp["registered"])
    if exp.get("fixed_after_escalation"):
        fails += not_fixed_after_escalation(res)
    for pattern in as_list(exp.get("reply_absent")):
        for reply in obs["replies"]:
            if re.search(pattern, reply, re.IGNORECASE):
                fails.append(f"a reply has what it must not have (/{pattern}/): “{reply[:80]}”")
                break
    if res.get("llm_errors"):
        fails.append(f"the LLM failed {res['llm_errors']} time(s) ({res['llm_why']})")
    if any(res.get("chaos_after", {}).values()):
        fails.append("a chaos flag stayed on")
    return not fails, fails, obs
