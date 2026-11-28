"""Terminal WhatsApp-simulator client: ``make chat ARGS="--phone 9845045567 --lang kn"``.

Talks to the same endpoint as the web simulator (docs/CONTRACTS.md):
  POST /api/whatsapp/threads/{patient_id}/messages  {"body", "lang"}  -> {inbound, reply}
and prints live tool calls, state changes, urgency and escalations for that patient's
journeys from /ws/dashboard. The phone number is resolved to a patient through the FHIR
mock (GET /mock/fhir/Patient?telecom=...). Type /quit or press Ctrl-D to leave.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

import httpx
import websockets

API = os.getenv("API_URL", "http://localhost:8000")
WS = API.replace("http", "ws", 1) + "/ws/dashboard"
DIM, BOLD, RED, GREEN, YELLOW, CYAN, RESET = (
    ("\033[2m", "\033[1m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m")
    if sys.stdout.isatty()
    else ("",) * 7
)


def say(line: str) -> None:
    print(f"\r{line}", flush=True)


async def find_patient(http: httpx.AsyncClient, phone: str) -> dict:
    r = await http.get("/mock/fhir/Patient", params={"telecom": phone})
    r.raise_for_status()
    entries = r.json().get("entry") or []
    if not entries:
        sys.exit(f"No patient with phone {phone}. Seed patients: see data/seed/patients.json.")
    p = entries[0]["resource"]
    lang = p["communication"][0]["language"]["coding"][0]["code"] if p["communication"] else "kn"
    return {"id": p["id"], "name": p["name"][0]["text"], "preferred_lang": lang}


async def journey_ids(http: httpx.AsyncClient, patient_id: str) -> set[str]:
    r = await http.get("/api/journeys")
    r.raise_for_status()
    ids = {j["id"] for j in r.json() if j["patient_id"] == patient_id}
    return ids | {f"adhoc_{patient_id}"}  # the router's id when there is no open journey


def describe(e: dict) -> str | None:
    p, t = e.get("payload") or {}, e.get("type")
    if t == "tool.proposed":
        args = json.dumps(p.get("args"), ensure_ascii=False)
        return f"{CYAN}  ⚙ propose {p.get('tool')}({args}){RESET}"
    if t == "tool.result":
        ok = p.get("ok")
        mark = f"{GREEN}✓" if ok else f"{RED}✗"
        tail = f" {DIM}{p.get('ms', 0)} ms{RESET}"
        if not ok and p.get("reason"):
            tail += f" {RED}{p['reason']}{RESET}"
        if p.get("holding_line_played"):
            tail += f" {DIM}(holding line){RESET}"
        return f"  {mark} {p.get('tool')}{RESET}{tail}"
    if t == "journey.state_changed":
        why = f" {DIM}({p['reason']}){RESET}" if p.get("reason") else ""
        return f"{YELLOW}  → state {p.get('from')} → {p.get('to')} v{p.get('version')}{RESET}{why}"
    if t == "urgency.changed":
        return f"{RED}  ! urgency {p.get('from')} → {p.get('to')}: {p.get('reason', '')}{RESET}"
    if t == "escalation.created":
        return f"{RED}{BOLD}  ‼ escalated to {p.get('target')}: {p.get('summary', '')}{RESET}"
    if t == "outbox.sent":
        return f"{DIM}  ✉ {p.get('channel')} {p.get('status')}{RESET}"
    return None  # whatsapp.message is printed from the POST response; skip the echo


async def watch(watched: set[str], ready: asyncio.Event) -> None:
    """Print this patient's live events. Reconnects if the api restarts."""
    while True:
        try:
            async with websockets.connect(WS) as ws:
                ready.set()
                async for raw in ws:
                    e = json.loads(raw)
                    if e.get("replay") or e.get("journey_id") not in watched:
                        continue
                    if line := describe(e):
                        say(line)
        except (OSError, websockets.ConnectionClosed) as exc:
            say(f"{DIM}  (live events disconnected: {exc}; retrying){RESET}")
            ready.set()
            await asyncio.sleep(2)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--phone", required=True, help="patient's phone, e.g. 9845045567")
    ap.add_argument("--lang", choices=("kn", "hi", "en"), help="default: patient's preference")
    args = ap.parse_args()

    async with httpx.AsyncClient(base_url=API, timeout=60) as http:
        patient = await find_patient(http, args.phone)
        lang = args.lang or patient["preferred_lang"]
        watched = await journey_ids(http, patient["id"])
        ready = asyncio.Event()
        watcher = asyncio.create_task(watch(watched, ready))
        await asyncio.wait_for(ready.wait(), 10)
        print(
            f"{BOLD}Anshin WhatsApp simulator{RESET} · patient {patient['id']} · lang {lang}"
            f"\n{DIM}Same endpoint as the web simulator. /quit or Ctrl-D to leave.{RESET}"
        )
        try:
            while True:
                try:
                    text = (await asyncio.to_thread(input, f"{BOLD}you ›{RESET} ")).strip()
                except EOFError:
                    break
                if text in ("/quit", "/exit"):
                    break
                if not text:
                    continue
                r = await http.post(
                    f"/api/whatsapp/threads/{patient['id']}/messages",
                    json={"body": text, "lang": lang},
                )
                if r.status_code >= 400:
                    say(f"{RED}  HTTP {r.status_code}: {r.text[:300]}{RESET}")
                    continue
                await asyncio.sleep(0.2)  # let live events for this turn print first
                say(f"{GREEN}{BOLD}anshin ›{RESET} {r.json()['reply']['body']}")
        finally:
            watcher.cancel()
    print()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print()
