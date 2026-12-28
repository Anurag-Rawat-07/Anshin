"""The call lab's text run (C-09): 60 scenarios through the real engine, one after the other.

Started by ``make call-lab`` (``run.sh``) in a throwaway api container with its own database and
its own Redis. A turn is a WhatsApp message to the simulator endpoint: the same engine as a voice
call. Each finished call is saved at once in ``runs/<engine>/<id>.<n>.json``, so a stopped run
goes on where it was. ``report.py`` grades the saved calls; nothing is graded here for good.

Environment (set by run.sh): API_URL, API_LOG, RUN_DIR, LAB_CASES, BATCH, LLM_RPM, MAX_REQUESTS,
AGAIN (run saved calls again), GIT_SHA, ENGINE_SHA, EVAL_SERVER.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import run_conversations as rc  # noqa: E402
import world  # noqa: E402
from agent.replies import claims_booking  # noqa: E402
from anshin_core.config import get_settings, key_status  # noqa: E402
from grade import lab_checks  # noqa: E402
from pace import DayLimit, Pace  # noqa: E402
from scenarios import load, saved_call, select  # noqa: E402

RUN_DIR = Path(os.environ["RUN_DIR"])
TRIES = 4
KEEP = ("tool.proposed", "tool.result", "escalation.created", "journey.state_changed")


def problems(res: dict[str, Any]) -> list[str]:
    """Everything that is wrong with one saved call: C-01's checks and the lab's own."""
    return res.get("call_problems", []) + rc.check(res)[1] + lab_checks(res, claims_booking)


async def run_one(http: httpx.AsyncClient, pace: Pace, case: dict[str, Any]) -> dict[str, Any]:
    """One call. If the lab ran into the LLM's limit, the call is made again: that is the lab's
    mistake, not Anshin's. How often that happened is saved and is in the report."""
    for attempt in range(TRIES):
        offset = pace.size()
        try:
            res = await rc.run_case(http, case, prepare=world.prepare, before_turn=pace.turn)
        finally:
            failed, wait_s = pace.failures(offset)
        if res["error"] and "DayLimit" in res["error"]:
            raise DayLimit(res["error"].split(": ", 1)[1])
        if not wait_s:
            res["after"] = await world.after()
            res["again"] = attempt
            if failed:
                res["notes"] = [f"the LLM was slow or failed {failed} time(s) in this call"]
            return res
        print(f"  ! the LLM's limit is reached; the same call again in {wait_s:.0f} s", flush=True)
        await asyncio.sleep(wait_s)
    raise DayLimit(f"the LLM's limit was reached in {TRIES} tries of the same call")


def save(path: Path, res: dict[str, Any]) -> None:
    res["events"], marks = keep_events(res["events"], res["events_after_turn"])
    res["events_after_turn"] = marks
    s = get_settings()
    res |= {
        "kind": "text",
        "at": datetime.now(rc.IST).isoformat(timespec="seconds"),
        "commit": os.getenv("GIT_SHA", "unknown"),
        "engine": os.getenv("ENGINE_SHA", "unknown"),
        "server": os.getenv("EVAL_SERVER") or "laptop",
        "llm": f"{s.llm_provider} {s.llm_model}",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    part.replace(path)  # never half a file, also when the run is stopped now


def keep_events(events: list[dict], marks: list[int]) -> tuple[list[dict], list[int]]:
    """Only the events that the grader reads, with the turn marks moved to match."""
    kept = [i for i, e in enumerate(events) if e.get("type") in KEEP]
    return [events[i] for i in kept], [sum(i < m for i in kept) for m in marks]


async def main() -> int:
    if not key_status(get_settings())["LLM"].set:
        print("Key not set: LLM. The lab measures the LLM, so there is nothing to run.")
        return 1
    chosen = select(load(), os.getenv("LAB_CASES", ""), os.getenv("BATCH", ""))
    todo = []
    for case in chosen:
        for n in range(1, case["repeat"] + 1):
            path = RUN_DIR / f"{case['id']}.{n}.json"
            if os.getenv("AGAIN") or saved_call(path, case) is None:
                todo.append((case, n, path))
    total = sum(c["repeat"] for c in chosen)
    print(f"{len(chosen)} scenarios, {total} calls; {total - len(todo)} are already saved.")
    if not todo:
        return 0
    pace = Pace(
        os.environ["API_LOG"],
        per_minute=int(os.getenv("LLM_RPM") or 15),
        max_requests=int(os.getenv("MAX_REQUESTS") or 0),
    )
    began, done = time.monotonic(), 0
    stopped = None
    async with httpx.AsyncClient(base_url=rc.API, timeout=30) as http:
        await rc.wait_ready(http)
        for case, n, path in todo:
            again = f" (run {n} of {case['repeat']})" if case["repeat"] > 1 else ""
            print(f"\n== {case['id']}{again}: {case['title']}", flush=True)
            try:
                res = await run_one(http, pace, case)
            except DayLimit as exc:
                stopped = str(exc)
                break
            save(path, res)
            done += 1
            for text, reply, secs in res["transcript"]:
                print(f"  caller › {text}\n  anshin › {reply}   ({secs:.1f} s)")
            wrong = problems(res)
            print(f"  {'FAIL: ' + '; '.join(wrong) if wrong else 'PASS'}", flush=True)
    pace.count()
    minutes = (time.monotonic() - began) / 60
    print(f"\n{done} of {len(todo)} calls made in {minutes:.0f} min, {pace.used} LLM requests.")
    if stopped:
        print(f"STOPPED: {stopped}. The calls before that are saved; the same command goes on.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
