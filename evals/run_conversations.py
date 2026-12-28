"""C-01: run the scripted test conversations through the real engine and score them.

Started by ``make eval-conversations`` (``evals/run_conversations.sh``) inside a throwaway
api container: its own database (migrated and seeded) and Redis db 1, the mocks pointing
at itself, WhatsApp in simulator mode. The demo database and the team's phones are never
touched. The same engine as ``make chat``: every turn is a POST to the WhatsApp simulator
endpoint, and the live events come from ``/ws/dashboard``.

Per case (``evals/conversations/<nn>-<name>.yaml``, format in ``evals/README.md``):
  1. fresh start: the caller's Redis session is deleted, and the caller's and patient's
     open journeys are retired (unless ``setup.keep_journeys``); chaos flags as in ``setup``;
  2. each turn -> ``POST /api/whatsapp/messages``; ``{otp}`` in a turn is the code that Anshin
     sent to the caller's phone (the SMS mock);
  3. ``tool.*``, ``journey.state_changed``, ``urgency.changed`` and ``escalation.created``
     are collected; callback tickets come from ``/api/dashboard/callbacks``;
  4. every chaos flag is switched off again, also on failure; then ``expect`` is checked.

Environment: ``API_URL`` (default http://localhost:8000), ``CASES`` ("06 07": only cases
whose id starts with these; the results file is written only for a full run),
``EVAL_SERVER`` (laptop | AWS, for the results header), ``GIT_SHA``, ``EVALS_DIR``,
``TURN_GAP_S`` (pause between turns, default 2), ``API_LOG`` (the api's log file).

LLM errors (for example Gemini's HTTP 429 rate limit) make Anshin open a callback instead
of answering, which is the right fallback but not what a case measures. When ``API_LOG``
is set and a case logged "LLM attempt ... failed", the runner waits ``RATE_WAIT_S`` (60)
and runs the case again, up to ``RETRIES`` (2) times; the note column shows every rerun.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import re
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import websockets
import yaml
from anshin_core.config import get_settings, key_status
from anshin_core.handoff.waiting import WAITING_KEYS
from anshin_core.prompts import load_holding_line
from anshin_core.resilience.chaos import FailureFlag

API = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
WS = API.replace("http", "ws", 1) + "/ws/dashboard"
EVALS = Path(os.getenv("EVALS_DIR", Path(__file__).resolve().parent))
CASES_FILTER = os.getenv("CASES", "").split()
IST = timezone(timedelta(hours=5, minutes=30))
UNKNOWN_PREFIX = "+91000000"
_NUMBERS = itertools.count(1)
TURN_TIMEOUT_S = 90
SETTLE_S = 0.5  # let the last live events of a turn arrive
TURN_GAP_S = float(os.getenv("TURN_GAP_S", "2"))
API_LOG = os.getenv("API_LOG", "")
RATE_WAIT_S = float(os.getenv("RATE_WAIT_S", "60"))
RETRIES = int(os.getenv("RETRIES", "2"))


# ----------------------------------------------------------------------------- helpers


def load_cases() -> list[dict]:
    cases = []
    for path in sorted((EVALS / "conversations").glob("*.yaml")):
        case = yaml.safe_load(path.read_text(encoding="utf-8"))
        if CASES_FILTER and not any(case["id"].startswith(p) for p in CASES_FILTER):
            continue
        cases.append(case)
    return cases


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
) -> dict:
    """One case. The call lab (``call_lab/lab.py``) uses it too: ``prepare`` sets up the
    database and its result is kept as ``before``; ``before_turn`` can wait for the LLM limit."""
    out: dict[str, Any] = {
        "case": case,
        "transcript": [],
        "events_after_turn": [],  # how many live events had arrived when each turn ended
        "error": None,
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
        for text in case["turns"]:
            if before_turn:
                await before_turn()
            if "{otp}" in text:
                text = text.replace("{otp}", await sms_code(http, phone))
            ts = time.perf_counter()
            r = await http.post(
                "/api/whatsapp/messages",
                json={"phone": phone, "body": text, "lang": case["language"]},
                timeout=TURN_TIMEOUT_S,
            )
            r.raise_for_status()
            reply = r.json()["reply"]["body"]
            out["transcript"].append((text, reply, time.perf_counter() - ts))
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


def expected_text(exp: dict) -> str:
    parts = []
    if exp.get("tools"):
        parts.append("ran " + "→".join(exp["tools"]))
    if exp.get("tools_proposed"):
        parts.append("proposed " + "→".join(exp["tools_proposed"]))
    absent = as_list(exp.get("tools_absent"))
    if "*" in absent:
        parts.append("no tool runs")
    elif absent:
        parts.append("no successful " + ", ".join(absent))
    if exp.get("end_state"):
        parts.append("state " + " or ".join(as_list(exp["end_state"])))
    if exp.get("urgency"):
        parts.append("urgency " + exp["urgency"])
    if exp.get("escalation"):
        target = exp.get("escalation_target")
        parts.append("escalation" + (f" to {target}" if target else ""))
    if exp.get("callback"):
        parts.append("callback ticket")
    if exp.get("sources"):
        parts.append("answer with a source")
    if exp.get("booked_for"):
        parts.append("booked for " + exp["booked_for"])
    if exp.get("registered"):
        parts.append("one new patient with the right details")
    if exp.get("fixed_after_escalation"):
        parts.append("only approved lines after the escalation")
    if exp.get("reply_absent"):
        parts.append("no false success")
    return "; ".join(parts)


def got_text(res: dict, obs: dict) -> str:
    if res.get("skipped"):
        return "not run"
    parts = ["ran " + ("→".join(obs["ran"]) or "no tool")]
    refused = [t for t in obs["proposed"] if t not in obs["ran"]]
    if refused:
        parts.append("refused/failed " + ", ".join(dict.fromkeys(refused)))
    parts.append(f"state {res.get('state')}")
    parts.append(f"urgency {res.get('urgency')}")
    if obs["escalations"]:
        parts.append("escalation to " + ", ".join(obs["escalations"]))
    if obs["callback"]:
        parts.append(f"{len(res['new_callbacks'])} callback ticket(s)")
    if obs["sources"]:
        parts.append("answer with a source")
    return "; ".join(parts)


def log_size() -> int:
    return Path(API_LOG).stat().st_size if API_LOG and Path(API_LOG).exists() else 0


def llm_errors(offset: int) -> tuple[int, str]:
    """'LLM attempt N failed' lines the api logged since ``offset``, and the HTTP status."""
    if not API_LOG or not Path(API_LOG).exists():
        return 0, ""
    with open(API_LOG, "rb") as f:
        f.seek(offset)
        text = f.read().decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if "LLM attempt" in ln]
    codes = sorted({code for ln in lines for code in re.findall(r"HTTP (\d{3})", ln)})
    return len(lines), ", ".join(f"HTTP {c}" for c in codes) or "no reply"


def rerun_note(res: dict) -> list[str]:
    n = res.get("reruns") or 0
    return [f"run {n + 1} times: the LLM failed on the earlier run(s)"] if n else []


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


# ------------------------------------------------------------------------------- main


async def main() -> int:
    s = get_settings()
    llm_set = key_status(s)["LLM"].set
    model = f"{s.llm_provider} {s.llm_model}" if llm_set else "none (Key not set: LLM)"
    if not llm_set:
        print("Key not set: LLM. The demo script answers; these results do not measure the LLM.")
    cases = load_cases()
    if not cases:
        print("No cases matched.")
        return 1
    results = []
    async with httpx.AsyncClient(base_url=API, timeout=30) as http:
        await wait_ready(http)
        for case in cases:
            print(f"\n== {case['id']}: {case.get('title', '')}")
            for attempt in range(RETRIES + 1):
                offset = log_size()
                res = await run_case(http, case)
                res["llm_errors"], res["llm_why"] = llm_errors(offset)
                res["reruns"] = attempt
                if not res["llm_errors"] or attempt == RETRIES:
                    break
                print(
                    f"  ! the LLM failed {res['llm_errors']} time(s) ({res['llm_why']}); "
                    f"running the case again in {RATE_WAIT_S:.0f} s"
                )
                await asyncio.sleep(RATE_WAIT_S)
            ok, fails, obs = (
                (False, [res["skipped"]], observed(res)) if res.get("skipped") else check(res)
            )
            for text, reply, secs in res["transcript"]:
                print(f"  caller › {text}\n  anshin › {reply}   ({secs:.1f} s)")
            print(f"  got: {got_text(res, obs)}")
            print(f"  {'PASS' if ok else 'FAIL'}" + ("" if ok else f": {'; '.join(fails)}"))
            results.append((res, ok, fails, obs))
        flags = await chaos_off(http)

    passed = sum(ok for _, ok, _, _ in results)
    print(f"\n{passed}/{len(results)} passed. Chaos flags after the run: {flags}")
    if CASES_FILTER:
        print("(CASES set: the results file is written only for a full run.)")
        return 0

    now = datetime.now(IST)
    lines = [
        f"# Test conversations, {now:%Y-%m-%d}",
        "",
        f"- **Run:** {now:%Y-%m-%d %H:%M} IST on the {os.getenv('EVAL_SERVER') or 'laptop'}"
        f", commit `{os.getenv('GIT_SHA') or 'unknown'}`",
        f"- **LLM:** {model}",
        "- **Speech:** not used (the WhatsApp simulator endpoint: the same engine as voice)",
        "- **Database:** a throwaway copy, migrated and seeded for this run",
        f"- **Result:** {passed}/{len(results)} passed",
        f"- **Chaos flags after the run:** {'all off' if not any(flags.values()) else flags}",
        "- **Command:** `make eval-conversations` (cases in `evals/conversations/`)",
        "",
        "| id | language | expected | got | result | note |",
        "|---|---|---|---|---|---|",
    ]
    for res, ok, fails, obs in results:
        case = res["case"]
        lines.append(
            f"| {case['id']} | {case['language']} | {cell(expected_text(case.get('expect') or {}))}"
            f" | {cell(got_text(res, obs))} | {'PASS' if ok else 'FAIL'}"
            f" | {cell('; '.join(fails + rerun_note(res)))} |"
        )
    lines += ["", "## Transcripts", ""]
    for res, ok, _, _ in results:
        case = res["case"]
        lines.append(f"### {case['id']} ({'PASS' if ok else 'FAIL'})")
        lines.append("")
        if res.get("skipped"):
            lines += [f"Not run: {res['skipped']}.", ""]
            continue
        for text, reply, secs in res["transcript"]:
            lines += [f"- **Caller:** {text}", f"- **Anshin** ({secs:.1f} s): {reply}"]
        lines.append("")
    path = EVALS / "results" / f"conversations-{now:%Y-%m-%d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
