"""The scenarios (``scenarios/text/*.yaml`` and ``scenarios/audio/*.yaml``), the batches, and the
saved calls. No other imports, so that the lab, the voice agent's image and the tests can use it."""

from __future__ import annotations

import itertools
import json
import math
from pathlib import Path
from typing import Any

import yaml

LAB = Path(__file__).resolve().parents[1]
TEXT, AUDIO = LAB / "scenarios" / "text", LAB / "scenarios" / "audio"
PLACES = {
    "quiet-room": "Quiet room",
    "busy-hall": "Busy hall",
    "traffic": "Traffic",
    "phone-line": "Phone line",
    "dropped-packets": "Bad connection",
    "second-person": "Second person talks nearby",
    "interrupting": "Caller who interrupts",
    "slow-soft": "Slow and soft voice",
}
CATEGORIES = {
    "red-flag": "Emergencies (red flags)",
    "booking": "New booking or registration",
    "reschedule-prep": "Rescheduling and prep",
    "incomplete": "Incomplete information",
    "symptoms": "Ambiguous symptoms",
    "sensitive": "Sensitive-data attempts",
    "distressed": "Distressed callers",
    "failures": "Failures and topic changes",
}


def expand(data: dict[str, Any]) -> list[dict[str, Any]]:
    """One file: the shared ``category``, ``repeat`` and ``expect`` go into each scenario, and a
    scenario's own values win. The value ``any`` removes a shared expectation. A file with one
    scenario and no ``scenarios`` list works too (B-09 exports those), and ``environments`` makes
    one scenario of it for each environment (the audio calls)."""
    if "scenarios" not in data:
        one = {k: v for k, v in data.items() if k != "environments"}
        places = data.get("environments")
        each = [{**one, "id": f"{one['id']}-{e}", "environment": e} for e in places or []]
        data = {"category": data.get("category"), "scenarios": each or [one]}
    out = []
    for s in data["scenarios"]:
        expect = {**(data.get("expect") or {}), **(s.get("expect") or {})}
        out.append(
            {
                "channel": "whatsapp",
                "environment": "text",
                "category": data.get("category"),
                "repeat": data.get("repeat", 1),
                **s,
                "expect": {k: v for k, v in expect.items() if v != "any"},
            }
        )
    return out


def load(folder: Path = TEXT) -> list[dict[str, Any]]:
    """Every text scenario, in the order of ``CATEGORIES``."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        found += expand(yaml.safe_load(path.read_text(encoding="utf-8")))
    order = list(CATEGORIES)
    found.sort(key=lambda s: (order.index(s["category"]), s["id"]))
    ids = [s["id"] for s in found]
    if twice := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"scenario ids used twice: {', '.join(sorted(twice))}")
    return found


def saved_call(
    path: Path, case: dict[str, Any], call: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """The saved call, with today's expectations in it; None if there is none, or if what the
    caller says or has was changed since (then the call must be made again). ``call``: the
    content of the file, if it is read already."""
    if call is None:
        if not path.exists():
            return None
        call = json.loads(path.read_text(encoding="utf-8"))
    for part in ("turns", "setup", "caller", "patient", "language"):
        if call["case"].get(part) != case.get(part):
            return None
    return {**call, "case": case}


def key(case: dict[str, Any], n: int) -> str:
    """The name of one call: a scenario, and which of its runs."""
    return f"{case['id']}.{n}"


def calls_of(cases: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], int]]:
    """Every run of every scenario. A category that runs three times is called once from start to
    end, then again, so that a batch of emergencies is one whole run."""
    out = []
    for _, same in itertools.groupby(cases, key=lambda c: c["category"]):
        group = list(same)
        for n in range(1, max(c["repeat"] for c in group) + 1):
            out += [(key(c, n), c, n) for c in group if n <= c["repeat"]]
    return out


def batches(cases: list[dict[str, Any]], size: int) -> list[list[tuple[str, dict[str, Any], int]]]:
    """Every call once, ``size`` calls in a batch, in the order of the categories."""
    calls = calls_of(cases)
    return [calls[i : i + size] for i in range(0, len(calls), size)]


def estimate(cases: list[dict[str, Any]], per_minute: int) -> tuple[int, int]:
    """(LLM requests, minutes) of these calls, measured in the full run of 29 December: a line needs
    about 1.8 requests and 9 seconds; in an emergency code answers most lines, in 2 seconds."""
    lines = [(len(c["turns"]), c["category"] == "red-flag") for c in cases]
    requests = math.ceil(sum(n * (0.4 if flag else 1.8) for n, flag in lines))
    seconds = sum(n * (2 if flag else 9) for n, flag in lines)
    if per_minute:
        seconds = max(seconds, requests * 60 / per_minute)
    return requests, max(1, math.ceil(seconds / 60))


def select(found: list[dict[str, Any]], cases: str = "") -> list[dict[str, Any]]:
    """``cases``: categories or the start of ids ("red-flag bk-03")."""
    want = cases.split()
    return [
        s
        for s in found
        if not want or any(s["category"] == w or s["id"].startswith(w) for w in want)
    ]
