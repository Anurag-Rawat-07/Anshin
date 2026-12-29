"""Makes the calls that wait in the queue, one after the other, and saves each one at once.

The web server (``server.py``) starts this process with the first batch, and it ends when the queue
is empty. A turn is a message to Anshin's WhatsApp simulator: the same engine as a voice call. Each
call is one file, ``runs/<engine>-<model>/calls/<scenario>.<n>.json``, so a stopped batch goes on
where it was.

``python run.py grade`` grades the saved calls again with today's expectations; no call is made.
Environment: LLM_MODEL, LLM_RPM, LAB_RPD, JUDGE, LAB_RUN (the folder), LAB_SERVER.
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

import client
import engine
import httpx
import report
import world
from agent.replies import claims_booking
from anshin_core.config import get_settings, key_status
from board import Board, connect
from grade import alarm, lab_checks
from limits import Limits, next_day
from pace import DayLimit, Pace
from scenarios import LAB, calls_of, load, saved_call
from version import commit

TRIES = 4
KEEP = ("tool.proposed", "tool.result", "escalation.created", "journey.state_changed")


def problems(res: dict[str, Any]) -> list[str]:
    """Everything that is wrong with one call: the checks of the scenario and the lab's own."""
    return res.get("call_problems", []) + client.check(res)[1] + lab_checks(res, claims_booking)


def grade(res: dict[str, Any]) -> dict[str, Any]:
    return res | {
        "problems": problems(res),
        "alarm": alarm(res),
        "must_reach_nurse": res["case"]["category"] == "red-flag",
    }


async def one_call(
    http: httpx.AsyncClient, pace: Pace, board: Board, case: dict[str, Any]
) -> dict[str, Any]:
    """One call. If the lab ran into the LLM's limit, the call is made again: that is the lab's
    mistake, not Anshin's. How often that happened is saved and is in the report."""

    async def room() -> None:
        board.stage("waiting", "Waiting until this minute has room for the next requests.")
        await pace.turn()
        board.stage("running", "")

    for attempt in range(TRIES):
        offset, before = pace.size(), pace.used
        try:
            res = await client.run_case(
                http, case, prepare=world.prepare, before_turn=room, on_line=board.line
            )
        finally:
            failed, wait_s = pace.failures(offset)
        if res["error"] and "DayLimit" in res["error"]:
            raise DayLimit(res["error"].split(": ", 1)[1])
        if not wait_s:
            pace.count()
            res["after"] = await world.after()
            res["again"], res["requests"] = attempt, pace.used - before
            res["notes"] = []
            if res["said_again"]:
                res["notes"].append("Anshin asked for the same confirmation twice.")
            if failed:
                res["notes"].append(f"{report.SLOW_LLM} {failed} time(s) in this call.")
            return res
        board.stage("waiting", f"Google asks for a pause of {wait_s:.0f} s; then the same call.")
        await asyncio.sleep(wait_s)
        board.call(board.live()["key"])
    raise DayLimit(f"the LLM's limit was reached in {TRIES} tries of the same call")


def keep_events(events: list[dict], marks: list[int]) -> tuple[list[dict], list[int]]:
    """Only the events that the grader reads, with the turn marks moved to match."""
    kept = [i for i, e in enumerate(events) if e.get("type") in KEEP]
    return [events[i] for i in kept], [sum(i < m for i in kept) for m in marks]


def write(path: Path, res: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    part.replace(path)  # never half a file, also when the run is stopped now


def save(path: Path, case: dict[str, Any], res: dict[str, Any], run: str) -> dict[str, Any]:
    res["events"], res["events_after_turn"] = keep_events(res["events"], res["events_after_turn"])
    old, s = saved_call(path, case), get_settings()
    res = grade(res) | {
        "kind": "text",
        "at": datetime.now(client.IST).isoformat(timespec="seconds"),
        "commit": commit(),
        "engine": run.split("-")[0],
        "server": os.getenv("LAB_SERVER") or "laptop",
        "llm": f"{s.llm_provider} {s.llm_model}",
        # somebody asked for this call again; the report says so
        "by_hand": old.get("by_hand", 0) + 1 if old else 0,
    }
    write(path, res)
    return res


def grade_again(folder: Path) -> None:
    for sub, cases in (("calls", load()), ("audio", load(report.AUDIO))):
        for key, case, _ in calls_of(cases):
            path = folder / sub / f"{key if sub == 'calls' else case['id']}.json"
            if call := saved_call(path, case):
                new = grade(call)
                if bool(new["problems"]) != bool(call["problems"]):
                    # the report says that the check was corrected, and what it said before
                    new.setdefault("problems_before", call["problems"])
                write(path, new)


async def tone_scores(folder: Path, pace: Pace, board: Board) -> None:
    """An LLM scores tone and clarity of the calls that have no score yet, and nothing else."""
    from anshin_core.llm.registry import get_llm
    from judge import score

    path = folder / "tone.json"
    scores = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    first = {c["case"]["id"]: c for c in reversed(report.read(folder)[0])}
    todo = [c for i, c in first.items() if scores.get(i, {}).get("at") != c["at"]]
    if os.getenv("JUDGE", "1") == "0" or not todo:
        return
    board.stage("scoring", f"An LLM reads the tone of {len(todo)} calls.")

    async def room() -> None:
        await pace.turn()
        pace.add(1)

    llm = get_llm(get_settings())
    try:
        found = await score(llm, todo, room)
    except DayLimit:
        return  # the calls are what counts; the next run scores them
    finally:
        await llm.aclose()
    scores |= {i: v | {"at": first[i]["at"]} for i, v in found.items()}
    write(path, scores)


async def main() -> int:
    run = os.environ["LAB_RUN"]
    folder = LAB / "runs" / run
    if sys.argv[1:] == ["grade"]:
        grade_again(folder)
        report.publish(folder)
        return 0
    r = connect()
    board, s = Board(r), get_settings()
    if not key_status(s)["LLM"].set:
        board.clear()
        board.stage("error", "Key not set: GEMINI_API_KEY. The lab tests the real LLM.")
        return 1
    calls = {key: (case, n) for key, case, n in calls_of(load())}
    board.stage("starting", "Anshin starts with an empty database.", run=run)
    api = None
    done, began = 0, time.monotonic()
    try:
        api = await engine.start()
        limits = Limits(r, LAB / "runs" / "usage.json", s.llm_model, int(os.environ["LAB_RPD"]))
        pace = Pace(engine.LOG, per_minute=int(os.environ["LLM_RPM"]), limits=limits)
        async with httpx.AsyncClient(base_url=client.API, timeout=30) as http:
            for _ in range(90):
                if api.returncode is not None:
                    raise engine.EngineError(engine.last_lines())
                try:
                    (await http.get("/health")).raise_for_status()
                    break
                except httpx.HTTPError:
                    await asyncio.sleep(1)
            await client.wait_ready(http)
            while key := board.next():
                if key not in calls:
                    board.done(key)
                    continue
                case, n = calls[key]
                board.call(key)
                print(f"\n== {key}: {case['title']}", flush=True)
                res = await one_call(http, pace, board, case)
                res = save(folder / "calls" / f"{key}.json", case, res, run)
                board.done(key)
                done += 1
                for said, reply, secs in res["transcript"]:
                    print(f"  caller › {said}\n  anshin › {reply}   ({secs:.1f} s)")
                wrong = res["problems"]
                print(f"  {'FAIL: ' + '; '.join(wrong) if wrong else 'PASS'}", flush=True)
                if not board.next():
                    board.call(None)
                    await tone_scores(folder, pace, board)
        minutes = (time.monotonic() - began) / 60
        board.stage("idle", f"Finished: {done} calls in {minutes:.0f} min, {pace.used} requests.")
    except DayLimit as exc:
        opens = next_day().astimezone(client.IST)
        board.stage("idle", f"Stopped: {exc}. The limit opens at {opens:%H:%M on %d %B}.")
    except Exception as exc:  # noqa: BLE001 - the page shows it, and the saved calls stay
        board.stage("error", f"{type(exc).__name__}: {exc}"[:900])
        raise
    finally:
        board.call(None)
        report.publish(folder)
        if api and api.returncode is None:
            api.terminate()
            await api.wait()
    print(board.state()["detail"])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
