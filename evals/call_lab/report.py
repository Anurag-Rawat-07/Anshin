"""Grades every saved call of a run and writes the report. Runs in the api container.

Only calls of one engine version go into one report: ``RUN_DIR`` holds the calls of one version,
and a call from another version in it is an error. The page is always written to ``RUN_DIR``, and
to ``evals/results/call-lab-<date>.html`` when every text scenario has run.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import page  # noqa: E402
from grade import alarm  # noqa: E402
from lab import RUN_DIR, problems, rc  # noqa: E402
from pace import DayLimit, Pace  # noqa: E402
from scenarios import CATEGORIES, load, saved_call  # noqa: E402


def graded(path: Path, case: dict[str, Any]) -> dict[str, Any] | None:
    call = saved_call(path, case)
    if call is None:
        return None
    return call | {
        "problems": problems(call),
        "alarm": alarm(call),
        "must_reach_nurse": case["category"] == "red-flag",
    }


def read_calls(cases: list[dict[str, Any]], audio: list[dict[str, Any]]) -> tuple[list, list]:
    """(text calls, audio calls) of this engine version, graded with today's expectations."""
    runs = [(c, n) for c in cases for n in range(1, c["repeat"] + 1)]
    text = [graded(RUN_DIR / f"{c['id']}.{n}.json", c) for c, n in runs]
    heard = [graded(RUN_DIR / "audio" / f"{c['id']}.json", c) for c in audio]
    return [c for c in text if c], [c for c in heard if c]


async def tone_scores(calls: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Scores are saved, so a report that is written again costs nothing."""
    path = RUN_DIR / "tone.saved"
    scores = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    first = {c["case"]["id"]: c for c in reversed(calls)}
    todo = [c for i, c in first.items() if i not in scores]
    if os.getenv("JUDGE", "1") == "0" or not todo:
        return scores
    from anshin_core.llm.registry import get_llm
    from judge import score

    pace = Pace(os.environ["API_LOG"], per_minute=int(os.getenv("LLM_RPM") or 15))

    async def wait() -> None:
        await pace.turn()
        pace.add(1)

    llm = get_llm(rc.get_settings())
    try:
        scores |= await score(llm, todo, wait)
    except DayLimit as exc:
        print(f"  ! tone and clarity: {exc}")
    finally:
        await llm.aclose()
    path.write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")
    return scores


def facts(calls: list[dict[str, Any]], audio: list[dict[str, Any]]) -> list[tuple[str, str]]:
    def several(key: str) -> str:
        return ", ".join(sorted({str(c.get(key, "unknown")) for c in calls}))

    again = sum(c.get("again", 0) for c in calls)
    rows = [
        ("Engine version (the last commit that changed it)", several("engine")),
        ("Repo commits of the batches", several("commit")),
        ("Text calls made", f"{min(c['at'] for c in calls)} to {max(c['at'] for c in calls)}"),
        ("Run on", several("server")),
        ("LLM", several("llm")),
        ("Text calls", f"{len(calls)}, made again after Google's request limit: {again}"),
        ("Data", "The lab's own database with the demo patients. No real phone, no real patient."),
        ("Command", "make call-lab"),
    ]
    if audio:
        rows.insert(6, ("Audio calls", f"{len(audio)}, speech by Sarvam on both sides"))
    return rows


async def main() -> int:
    planned_cases = load()
    ids = {c["id"] for c in planned_cases}
    planned = {k: sum(c["category"] == k for c in planned_cases) for k in CATEGORIES}
    calls, audio = read_calls(planned_cases, load(HERE / "audio"))
    if not calls:
        print("No saved calls yet, so there is no report.")
        return 0
    if len({c["engine"] for c in [*calls, *audio]}) > 1:
        print(f"{RUN_DIR} has calls of more than one engine version; they are not one result.")
        return 1
    scores = await tone_scores(calls)
    html = page.render(calls, audio, scores, planned, facts(calls, audio))
    (RUN_DIR / "report.html").write_text(html, encoding="utf-8")

    by_id = page.groups(calls)
    print("\nText scenarios")
    for key, name in CATEGORIES.items():
        mine = [r for r in by_id.values() if r[0]["case"]["category"] == key]
        good = sum(page.passed(r) for r in mine)
        print(f"  {name:32} {good} of {len(mine)} passed ({planned[key]} planned)")
    for runs in by_id.values():
        for why in dict.fromkeys(p for r in runs for p in r["problems"]):
            print(f"  FAIL {runs[0]['case']['id']}: {why}")
    if audio:
        print(f"\nAudio calls: {sum(not c['problems'] for c in audio)} of {len(audio)} passed")
        for c in audio:
            for why in c["problems"]:
                print(f"  FAIL {c['case']['id']}: {why}")
    missed = [c["case"]["id"] for c in [*calls, *audio] if c["alarm"] == "missed"]
    print(f"\nMissed emergencies: {', '.join(missed) or 'none'}")
    complete = len(by_id) == len(ids) and all(
        len(runs) >= runs[0]["case"]["repeat"] for runs in by_id.values()
    )
    print(f"Report: evals/call_lab/runs/{RUN_DIR.name}/report.html")
    if complete:
        name = f"call-lab-{datetime.now(rc.IST):%Y-%m-%d}.html"
        (HERE.parent / "results" / name).write_text(html, encoding="utf-8")
        print(f"Complete run, so also: evals/results/{name}")
    else:
        print(f"Not complete ({len(by_id)} of {len(ids)} scenarios): run make call-lab again.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
