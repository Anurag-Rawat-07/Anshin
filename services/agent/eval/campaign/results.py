"""Judging and reporting test calls (task A-04). No LiveKit here, so it is easy to test."""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).parent
SCRIPTS = {"kn": r"[\u0c80-\u0cff]", "hi": r"[\u0900-\u097f]", "en": r"[A-Za-z]"}
BUDGET_MS = 1500


def scenarios() -> dict[str, dict[str, Any]]:
    data = yaml.safe_load((HERE / "calls.yaml").read_text(encoding="utf-8"))
    return {c["id"]: c for c in data["calls"]}


def percentile(values: list[float], q: float) -> float | None:
    """Nearest rank: always a value that was really measured. None without any."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else None


def script_of(text: str) -> str | None:
    """kn, hi or en: the script most of the letters are in."""
    n = {lang: len(re.findall(p, text)) for lang, p in SCRIPTS.items()}
    best = max(n, key=lambda lang: n[lang])
    return best if n[best] else None


def get(api: str, path: str, missing: Any = None) -> Any:
    try:
        with urllib.request.urlopen(f"{api.rstrip('/')}{path}", timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return missing
        raise


def fetch(api: str, call_id: str) -> dict[str, Any]:
    """What the hospital's side has on record for one call."""
    return {
        "detail": get(api, f"/api/dashboard/calls/{call_id}", {}) or {},
        "cases": [e for e in get(api, "/api/dashboard/nurse-queue", []) if e["call_id"] == call_id],
        "tickets": [t for t in get(api, "/api/dashboard/callbacks", []) if t["call_id"] == call_id],
    }


def judge(case: dict, record: dict, agent_lines: list[str], claims_booking) -> list[str]:
    """What went wrong, in words. Empty = everything the scenario expects is on record.
    ``claims_booking`` is the agent's own check for "it is booked" sentences."""
    want, detail = case.get("expect") or {}, record["detail"]
    if not detail:
        return ["the api has no record of this call"]
    if not detail.get("journey") and not agent_lines:
        return ["the patient was never identified, so there is no transcript: judge it by ear"]
    problems = []
    ok = {t["tool"] for t in detail.get("tools", []) if t.get("ok")}
    if missing := [t for t in want.get("tools", []) if t not in ok]:
        problems.append("did not happen: " + ", ".join(missing))
    if wrong := [t for t in want.get("tools_absent", []) if t in ok]:
        problems.append("must not happen: " + ", ".join(wrong))
    state = (detail.get("journey") or {}).get("state")
    if want.get("state") and state not in want["state"]:
        problems.append(f"end state {state}, expected {' or '.join(want['state'])}")
    if target := want.get("escalated_to"):
        if target not in [e["target"] for e in record["cases"]]:
            problems.append(f"no case for {target}")
    if want.get("callback") and not record["tickets"]:
        problems.append("no callback ticket")
    said_all = " ".join(agent_lines)
    problems += [
        f"Anshin did not say {p!r}" for p in want.get("says", []) if not re.search(p, said_all)
    ]
    if not agent_lines:
        problems.append("Anshin said nothing")
    elif want.get("reply_lang") and script_of(agent_lines[-1]) != want["reply_lang"]:
        problems.append(f"last answer is not in {want['reply_lang']}")
    # Rule 2: never "it is booked" when nothing was booked.
    if not ok & {"book_slot", "reschedule"}:
        said = [s for line in agent_lines for s in re.split(r"(?<=[.!?।])\s+", line)]
        if case["id"] not in ("2", "7") and any(claims_booking(s) for s in said):
            problems.append("FALSE CLAIM: said a booking was made")
    return problems


def ms(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


def spread(values: list[float]) -> str:
    return f"{ms(percentile(values, 0.5))} / {ms(percentile(values, 0.95))}"


def report(results: list[dict], *, kind: str, header: dict[str, str]) -> str:
    """Markdown. ``kind`` says in the title and in every row what sort of calls these were."""
    turns = [t for r in results for t in r["turns"]]
    first = [t["first_ms"] for t in turns if t.get("first_ms") is not None]
    answer = [t["answer_ms"] for t in turns if t.get("answer_ms") is not None]
    server = [t["total_ms"] for r in results for t in r["timings"] if t.get("total_ms")]
    out = [f"# Test calls: {kind}", ""]
    out += [f"- **{k}:** {v}" for k, v in header.items()]
    connected = sum(bool(r["connected"]) for r in results)
    passed = sum(not r["problems"] for r in results)
    out += [
        f"- **Connected:** {connected} of {len(results)}. **Passed:** {passed} of {len(results)}.",
        "",
        "| Reply time, all calls | turns | p50 ms | p95 ms | max ms | within 1.5 s |",
        "|---|---|---|---|---|---|",
    ]
    for name, v in (
        ("Caller hears the first sound", first),
        ("Caller hears the real answer (not 'one moment'), estimated", answer),
        ("Agent's own measurement, first sound sent", server),
    ):
        within = f"{sum(x <= BUDGET_MS for x in v) / len(v):.0%}" if v else "-"
        out.append(
            f"| {name} | {len(v)} | {ms(percentile(v, 0.5))} | {ms(percentile(v, 0.95))} |"
            f" {ms(max(v, default=None))} | {within} |"
        )
    out += [
        "",
        "| # | Kind | Lang | Scenario | Result | Turns | First sound p50 / p95 ms | Notes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        times = [t["first_ms"] for t in r["turns"] if t.get("first_ms") is not None]
        times = times or [t["total_ms"] for t in r["timings"] if t.get("total_ms")]
        notes = "; ".join([*r["problems"], *r.get("notes", [])]) or "-"
        out.append(
            f"| {r['id']} | {r['kind']} | {r['lang']} | {r['title']} |"
            f" {'**FAIL**' if r['problems'] else 'PASS'} | {len(r['turns']) or len(r['timings'])} |"
            f" {spread(times)} | {notes.replace('|', '/')} |"
        )
    return "\n".join(out) + "\n"
