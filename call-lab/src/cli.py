"""The lab without the page: ``bash call-lab/lab.sh run red-flag bk-03`` (see README.md)."""

from __future__ import annotations

import argparse
import sys
import time

import httpx

LAB = "http://127.0.0.1:4000"


def follow(http: httpx.Client, model: str) -> int:
    """Prints each call when it is finished, until the queue is empty."""
    seen, last = None, ""
    while True:
        b = http.get("/api/board", params={"model": model}).raise_for_status().json()
        now = {c["key"]: c["status"] for p in b["batches"] for c in p["calls"]}
        if seen is not None:
            for key in (k for k, s in now.items() if s != "todo" and seen.get(k) != s):
                call = http.get(f"/api/calls/{b['run']}/{key}").json()
                why = "; ".join(call["problems"])
                print(f"{'FAIL' if why else 'pass'}  {key}  {why}", flush=True)
        seen, state = now, b["state"]
        if state["detail"] and state["detail"] != last and state["stage"] != "waiting":
            last = state["detail"]
            print(f"--  {last}", flush=True)
        if not state["running"]:
            s = b["summary"]
            if s:
                print(f"{s['passed']} of {s['made']} scenarios passed ({s['scenarios']} planned).")
                print(f"Emergencies missed: {', '.join(s['missed']) or 'none'}")
                print(f"Report: http://localhost:4000/runs/{b['run']}")
            return 1 if state["stage"] == "error" else 0
        time.sleep(2)


def main() -> int:
    p = argparse.ArgumentParser(prog="lab.sh")
    sub = p.add_subparsers(dest="what", required=True)
    run = sub.add_parser("run", help="make calls and wait for the result")
    run.add_argument("cases", nargs="*", help="categories or the start of ids; nothing = all")
    run.add_argument("--batch", type=int, action="append", default=[], help="1, 2, 3 ...")
    run.add_argument("--size", type=int, default=10, help="calls in a batch")
    run.add_argument("--model")
    run.add_argument("--rpm", type=int, help="LLM requests a minute")
    run.add_argument("--again", action="store_true", help="also the calls that are saved")
    sub.add_parser("status", help="what is made and what is going on")
    sub.add_parser("stop", help="end the run now")
    a = p.parse_args()
    with httpx.Client(base_url=LAB, timeout=60) as http:
        if a.what == "stop":
            print(http.post("/api/stop").json())
            return 0
        b = http.get("/api/board").raise_for_status().json()
        if a.what == "status":
            for part in b["batches"]:
                marks = {"todo": ".", "passed": "o", "failed": "X"}
                line = "".join(marks[c["status"]] for c in part["calls"])
                print(f"{part['n']:2}  {line:12} {part['name']}")
            of = f" of {b['per_day']}" if b["per_day"] else ""
            used = f"{b['minute']} requests in the last minute, {b['today']}{of} today"
            print(f"{b['run']}: {used}. {b['state']['detail']}")
            return 0
        body = {"model": a.model or b["model"], "size": a.size, "again": a.again}
        body |= {"batches": a.batch} if a.batch else {}
        body |= {"cases": " ".join(a.cases)} if a.cases else {}
        body |= {"everything": True} if not a.batch and not a.cases else {}
        body |= {"per_minute": a.rpm} if a.rpm else {}
        r = http.post("/api/start", json=body)
        if r.is_error:
            print(r.json()["detail"])
            return 1
        print(f"{r.json()['waiting']} calls wait. The page: http://localhost:4000")
        return follow(http, body["model"])


if __name__ == "__main__":
    sys.exit(main())
