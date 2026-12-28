"""The result of one run: the numbers for the web page, and the report as one HTML file.

A run is one engine version with one model (``runs/<engine>-<model>/``); calls of two versions are
never one result. The calls are graded when they are made (``run.py``), so nothing here needs
Anshin's code. When every text call is there, the report and its numbers also go to ``results/``."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import page
from scenarios import AUDIO, CATEGORIES, LAB, calls_of, load, saved_call

SLOW_LLM = "The LLM was slow or failed"  # how the note of such a call starts (run.py)


@lru_cache(maxsize=2000)
def _file(path: Path, _changed: int) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _call(path: Path, case: dict[str, Any]) -> dict[str, Any] | None:
    try:
        saved = _file(path, path.stat().st_mtime_ns)
    except OSError:
        return None
    return saved_call(path, case, saved)


def read(folder: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(text calls, calls with sound) that are saved and still match their scenario."""
    text = [(k, _call(folder / "calls" / f"{k}.json", c)) for k, c, _ in calls_of(load())]
    audio = [_call(folder / "audio" / f"{c['id']}.json", c) for c in load(AUDIO)]
    return [c | {"key": k} for k, c in text if c], [c for c in audio if c]


def failed_with_slow_llm(calls: list[dict[str, Any]]) -> tuple[int, int]:
    """(failed calls in which the LLM was slow or gave no answer, all failed calls)."""
    bad = [c for c in calls if c["problems"]]
    slow = [c for c in bad if any(n.startswith(SLOW_LLM) for n in c.get("notes") or [])]
    return len(slow), len(bad)


def scores(folder: Path) -> dict[str, dict[str, Any]]:
    path = folder / "tone.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def complete(text: list[dict[str, Any]]) -> bool:
    return len(text) == len(calls_of(load()))


def stored(path: Path) -> dict[str, Any]:
    """The numbers of a finished run from ``results/``."""
    return _file(path, path.stat().st_mtime_ns)


def summary(folder: Path) -> dict[str, Any] | None:
    text, audio = read(folder)
    if not text and not audio:
        return None
    everything, by_id = [*text, *audio], page.groups(text)
    planned = load()
    times = [t for c in text if not c["must_reach_nurse"] for _, _, t in c["transcript"]]
    return {
        "run": folder.name,
        "llm": everything[0].get("llm", "unknown"),
        "commits": sorted({c["commit"] for c in everything}),
        "from": min(c["at"] for c in everything),
        "to": max(c["at"] for c in everything),
        "complete": complete(text),
        "scenarios": len(planned),
        "made": len(by_id),
        "passed": sum(page.passed(runs) for runs in by_id.values()),
        "missed": sorted({c["case"]["id"] for c in everything if c["alarm"] == "missed"}),
        "false_alarms": sorted({c["case"]["id"] for c in everything if c["alarm"] == "false"}),
        "reply_median_s": page.percentile(times, 0.5),
        "reply_p95_s": page.percentile(times, 0.95),
        "requests": sum(c.get("requests", 0) for c in text),
        "failed_calls": failed_with_slow_llm(text)[1],
        "failed_calls_with_slow_llm": failed_with_slow_llm(text)[0],
        "audio_made": len(audio),
        "audio_passed": sum(not c["problems"] for c in audio),
        "categories": [
            {
                "key": k,
                "name": name,
                "rule": page.MUST_PASS[k],
                "planned": sum(c["category"] == k for c in planned),
                "made": sum(r[0]["case"]["category"] == k for r in by_id.values()),
                "passed": sum(
                    r[0]["case"]["category"] == k and page.passed(r) for r in by_id.values()
                ),
            }
            for k, name in CATEGORIES.items()
        ],
        "failures": {
            i: list(dict.fromkeys(p for r in runs for p in r["problems"]))
            for i, runs in {**by_id, **page.groups(audio)}.items()
            if not page.passed(runs)
        },
    }


def facts(text: list[dict[str, Any]], audio: list[dict[str, Any]]) -> list[tuple[str, str]]:
    calls = [*text, *audio]

    def several(key: str) -> str:
        return ", ".join(sorted({str(c[key]) for c in calls if c.get(key)}))

    again, by_hand = (sum(c.get(k, 0) for c in calls) for k in ("again", "by_hand"))
    return [
        ("Engine version (a hash of its source files)", several("engine")),
        ("Repo commits of the batches", several("commit")),
        ("Calls made", f"{min(c['at'] for c in calls)} to {max(c['at'] for c in calls)}"),
        ("Run on", several("server")),
        ("LLM", several("llm")),
        ("Text calls", f"{len(text)}, with {sum(c.get('requests', 0) for c in text)} LLM requests"),
        ("Calls with sound", f"{len(audio)}, speech by Sarvam on both sides" if audio else "none"),
        (
            "Failed text calls in which the LLM was slow or gave no answer",
            "{} of {}".format(*failed_with_slow_llm(text)),
        ),
        ("Made again after Google's request limit", str(again)),
        ("Made again by hand (the last one counts)", str(by_hand)),
        ("Data", "The lab's own database with made-up patients. No real phone, no real patient."),
    ]


def html(folder: Path) -> str | None:
    text, audio = read(folder)
    if not text and not audio:
        return None
    planned = {k: sum(c["category"] == k for c in load()) for k in CATEGORIES}
    return page.render(text, audio, scores(folder), planned, facts(text, audio))


def publish(folder: Path) -> bool:
    """A complete run is stored in ``results/``, which is in git."""
    text, _ = read(folder)
    if not complete(text):
        return False
    out = LAB / "results"
    out.mkdir(exist_ok=True)
    (out / f"{folder.name}.html").write_text(html(folder), encoding="utf-8")
    numbers = json.dumps(summary(folder), ensure_ascii=False, indent=1)
    (out / f"{folder.name}.json").write_text(numbers + "\n", encoding="utf-8")
    return True
