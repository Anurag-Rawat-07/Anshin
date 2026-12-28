"""Loads the call lab's scenarios (``scenarios/*.yaml`` and ``audio/*.yaml``) and its saved calls.
No other imports, so that the api image, the voice agent's image and the tests can use it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
CATEGORIES = {
    "red-flag": "Red flags",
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


def load(folder: Path = HERE / "scenarios") -> list[dict[str, Any]]:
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


def saved_call(path: Path, case: dict[str, Any]) -> dict[str, Any] | None:
    """The saved call, with today's expectations in it; None if there is none, or if what the
    caller says or has was changed since (then the call must be made again)."""
    if not path.exists():
        return None
    call = json.loads(path.read_text(encoding="utf-8"))
    for key in ("turns", "setup", "caller", "patient", "language"):
        if call["case"].get(key) != case.get(key):
            return None
    return {**call, "case": case}


def select(found: list[dict[str, Any]], cases: str = "", batch: str = "") -> list[dict[str, Any]]:
    """``cases``: categories or the start of ids ("red-flag bk-03"). ``batch``: "2/4"."""
    if batch:
        part, parts = (int(n) for n in batch.split("/"))
        if not 1 <= part <= parts:
            raise ValueError(f"BATCH={batch}: write it as 1/4, 2/4, 3/4 or 4/4")
        size = -(-len(found) // parts)
        found = found[(part - 1) * size : part * size]
    want = cases.split()
    return [
        s
        for s in found
        if not want or any(s["category"] == w or s["id"].startswith(w) for w in want)
    ]
