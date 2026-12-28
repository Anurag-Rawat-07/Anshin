"""The call lab's web page and its small API (http://localhost:4000).

It knows nothing of Anshin's code: it plans the batches, starts the runner (``run.py``) as a process
of its own, so that each start tests the source files of that moment, and shows what is saved."""

from __future__ import annotations

import asyncio
import os
import re
import signal
import sys
import time
from contextlib import asynccontextmanager
from typing import Any

import page
import report
import uvicorn
from board import Board, connect
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from limits import Limits, next_day
from pydantic import BaseModel, Field
from scenarios import AUDIO, CATEGORIES, LAB, PLACES, batches, calls_of, estimate, load, select
from version import commit, engine_version

RUNS, RESULTS = LAB / "runs", LAB / "results"
MODEL = os.getenv("LLM_MODEL") or "gemini-3.5-flash-lite"  # what Anshin itself uses
MODELS = list(dict.fromkeys([MODEL, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]))
KEYS = ("GEMINI_API_KEY", "OPENAI_COMPATIBLE_API_KEY")
RPM, RPD = int(os.getenv("LAB_RPM") or 15), int(os.getenv("LAB_RPD") or 500)
SAFE = re.compile(r"[^A-Za-z0-9.\-]+")

redis = connect()
board = Board(redis)
runner: asyncio.subprocess.Process | None = None
_version = ("", 0.0)


class Start(BaseModel):
    """Which calls: some batches, some calls, or categories and ids; nothing = the queue goes on."""

    batches: list[int] = []
    keys: list[str] = []
    cases: str = ""
    everything: bool = False
    size: int = Field(10, ge=1, le=100)
    again: bool = False  # also the calls that are saved already
    model: str = Field(MODEL, min_length=3, max_length=80)
    per_minute: int = Field(RPM, ge=2, le=1000)
    judge: bool = True


async def version(fresh: bool = False) -> str:
    global _version
    if fresh or time.monotonic() - _version[1] > 20:
        _version = (await asyncio.to_thread(engine_version), time.monotonic())
    return _version[0]


def run_name(engine: str, model: str) -> str:
    return f"{engine}-{SAFE.sub('_', model)}"


def running() -> bool:
    return runner is not None and runner.returncode is None


def limits(model: str) -> Limits:
    return Limits(redis, RUNS / "usage.json", model, RPD)


def status_of(call: dict[str, Any] | None) -> str:
    return "todo" if call is None else "failed" if call["problems"] else "passed"


@asynccontextmanager
async def life(_: FastAPI):
    board.clear()  # a restart ends the run; what was made is saved
    board.stage("idle")
    yield
    await stop()


app = FastAPI(title="Call lab", lifespan=life)


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/", include_in_schema=False)
async def home() -> FileResponse:
    return FileResponse(LAB / "src" / "page.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/board")
async def show(model: str = MODEL, size: int = 10, per_minute: int = RPM) -> dict[str, Any]:
    """Everything the page shows, for this engine version and model."""
    state = board.state() | {"running": running()}
    if running():
        model = state["model"]
    name = state["run"] if running() else run_name(await version(), model)
    folder, cases = RUNS / name, load()
    text, audio = await asyncio.to_thread(report.read, folder)
    made = {f"{c['case']['id']}": c for c in audio}
    for c in text:
        made[c["key"]] = c
    parts = []
    for i, part in enumerate(batches(cases, max(1, min(size, 100))), start=1):
        todo = [c for key, c, _ in part if key not in made]
        requests, minutes = estimate(todo, per_minute) if todo else (0, 0)
        names = dict.fromkeys(
            CATEGORIES[c["category"]] + (f", run {n} of {c['repeat']}" if c["repeat"] > 1 else "")
            for _, c, n in part
        )
        parts.append(
            {
                "n": i,
                "name": "; ".join(names),
                "requests": requests,
                "minutes": minutes,
                "calls": [
                    {
                        "key": key,
                        "title": c["title"],
                        "run": n if c["repeat"] > 1 else None,
                        "status": status_of(made.get(key)),
                        "missed": bool(made.get(key) and made[key]["alarm"] == "missed"),
                    }
                    for key, c, n in part
                ],
            }
        )
    count = limits(model)
    return {
        "key_set": any(os.getenv(k) for k in KEYS),
        "model": model,
        "models": MODELS,
        "run": name,
        "engine": name.split("-")[0],
        "commit": commit(),
        "state": state,
        "queue": board.queue() if state.get("run") == name else [],
        "live": board.live(),
        "minute": count.last_minute(),
        "today": count.used_today(),
        "per_day": RPD,
        "opens": next_day().isoformat(),
        "batches": parts,
        "audio": [
            {
                "key": c["id"],
                "title": c["title"],
                "place": PLACES[c["environment"]],
                "script": c["script"],
                "status": status_of(made.get(c["id"])),
                "missed": bool(made.get(c["id"]) and made[c["id"]]["alarm"] == "missed"),
            }
            for c in load(AUDIO)
        ],
        "summary": await asyncio.to_thread(report.summary, folder),
    }


@app.get("/api/calls/{run}/{key}")
async def call(run: str, key: str) -> dict[str, Any]:
    """One saved call with its lines, or the lines of the script if it is not made yet."""
    every = {k: c for k, c, _ in calls_of(load())} | {c["id"]: c for c in load(AUDIO)}
    if key not in every or SAFE.search(run):
        raise HTTPException(404, "There is no such call.")
    case = every[key]
    text, audio = await asyncio.to_thread(report.read, RUNS / run)
    saved = {c["key"]: c for c in text} | {c["case"]["id"]: c for c in audio}
    found = saved.get(key)
    out = {
        "key": key,
        "title": case["title"],
        "category": CATEGORIES[case["category"]],
        "rule": page.MUST_PASS[case["category"]],
        "language": page.language(case),
        "caller": (
            "somebody the hospital does not know"
            if case["caller"] == "unknown"
            else "a patient on record"
        ),
        "status": status_of(found),
        "turns": case["turns"],
    }
    if found:
        tone = report.scores(RUNS / run).get(case["id"])
        out |= {k: found.get(k) for k in ("problems", "notes", "at", "requests", "by_hand", "llm")}
        out |= {"lines": found["transcript"], "tone": tone}
    return out


@app.get("/api/runs")
async def runs() -> list[dict[str, Any]]:
    """Every run on this computer, and the finished ones that are in git, the newest first."""
    found = {}
    for path in RESULTS.glob("*.json"):
        found[path.stem] = report.stored(path) | {"stored": True}
    for folder in RUNS.glob("*/"):
        if s := await asyncio.to_thread(report.summary, folder):
            found[folder.name] = s | {"stored": folder.name in found}
    return sorted(found.values(), key=lambda s: s["to"], reverse=True)


@app.get("/runs/{run}", response_class=HTMLResponse, include_in_schema=False)
async def run_report(run: str) -> str:
    if not SAFE.search(run):
        if html := await asyncio.to_thread(report.html, RUNS / run):
            return html
        if (path := RESULTS / f"{run}.html").exists():
            return path.read_text(encoding="utf-8")
    raise HTTPException(404, "This run has no saved calls.")


@app.post("/api/start")
async def start(body: Start) -> dict[str, Any]:
    """Puts calls into the queue, and starts the runner if it is not running."""
    global runner
    if not any(os.getenv(k) for k in KEYS):
        raise HTTPException(409, "Key not set: GEMINI_API_KEY. Put it in .env and start the lab.")
    now = board.state()
    if running() and body.model != now["model"]:
        raise HTTPException(409, f"A run with {now['model']} is going on. Stop it first.")
    name = now["run"] if running() else run_name(await version(fresh=True), body.model)
    if now.get("run") != name:
        board.clear()  # calls that waited for another version or model
    cases = load()
    keys = [k for k, _, _ in calls_of(cases)]
    if body.batches:
        parts = batches(cases, body.size)
        if not all(1 <= n <= len(parts) for n in body.batches):
            raise HTTPException(422, f"There are {len(parts)} batches of {body.size} calls.")
        wanted = [k for n in body.batches for k, _, _ in parts[n - 1]]
    elif body.keys:
        wanted = [k for k in body.keys if k in keys]
    elif body.cases:
        wanted = [k for k, _, _ in calls_of(select(cases, body.cases))]
    else:
        wanted = keys if body.everything else []
    if not body.again:
        made = {c["key"] for c in (await asyncio.to_thread(report.read, RUNS / name))[0]}
        wanted = [k for k in wanted if k not in made]
    added = board.add(wanted)
    if not running():
        if not board.queue():
            raise HTTPException(409, "These calls are made already. Nothing to do.")
        env = {
            "LLM_MODEL": body.model,
            "LLM_RPM": str(body.per_minute),
            "LAB_RPD": str(RPD),
            "LAB_RUN": name,
            "JUDGE": "1" if body.judge else "0",
            "TURN_GAP_S": "1",
        }
        more = {"run": name, "model": body.model, "per_minute": body.per_minute}
        board.stage("starting", "Anshin starts with an empty database.", **more)
        folder = RUNS / name
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "run.log", "ab") as log:
            runner = await asyncio.create_subprocess_exec(
                *(sys.executable, str(LAB / "src" / "run.py")),
                env=os.environ | env,
                stdout=log,
                stderr=log,
                start_new_session=True,  # so that stop() also ends the Anshin it started
            )
        asyncio.create_task(watch(runner))
    return {"added": added, "waiting": len(board.queue()), "run": name}


async def watch(process: asyncio.subprocess.Process) -> None:
    await process.wait()
    if board.state()["stage"] not in ("idle", "error"):
        board.stage("error", "The runner ended by itself. See run.log in the folder of this run.")


@app.post("/api/stop")
async def stop() -> dict[str, bool]:
    """Ends the run now. The call that is going on is not saved; the ones before it are."""
    was = running()
    if was:
        board.stage("idle", "Stopped. The finished calls are saved.")
        os.killpg(runner.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(runner.wait(), 10)
        except TimeoutError:
            os.killpg(runner.pid, signal.SIGKILL)
        board.stage("idle", "Stopped. The finished calls are saved.")
    board.clear()
    return {"stopped": was}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=4000, log_level="warning")
