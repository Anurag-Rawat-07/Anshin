"""Run by ladder_smoke.sh inside the agent image: real participants join real LiveKit rooms,
and everything else is checked through the api. Times: backup 3 s, callback 6 s, grace 3 s."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
import time
from datetime import UTC, datetime
from statistics import median

import httpx
from livekit import api as lk
from livekit import rtc

API, LIVEKIT = os.environ["API"], os.environ["LIVEKIT_URL"]
HOSPITAL = "hsp_blr_demo"
NUMBER = "919800000001"  # made up
results: list[bool] = []


def check(name: str, ok: object, detail: object = "") -> None:
    results.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}{'' if ok else f': {detail}'}", flush=True)


class Call:
    """A caller in a room, and the case the engine would open for them."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http, self.id = http, f"call-{secrets.token_hex(4)}"
        self.rooms: list[rtc.Room] = []
        self.told: list[str] = []
        self.case = ""
        self.journey: str | None = None
        self.t0 = 0.0

    async def join(self, identity: str) -> rtc.Room:
        token = (
            lk.AccessToken()
            .with_identity(identity)
            .with_grants(lk.VideoGrants(room_join=True, room=self.id))
            .to_jwt()
        )
        return await self.join_with(token)

    async def join_with(self, token: str) -> rtc.Room:
        room = rtc.Room()
        await room.connect(LIVEKIT, token)
        self.rooms.append(room)
        return room

    async def event(self, type_: str, payload: dict) -> None:
        body = {
            "type": type_,
            "hospital_id": HOSPITAL,
            "call_id": self.id,
            "journey_id": self.journey,
            "channel": "voice",
            "actor": "caller",
            "ts": datetime.now(UTC).isoformat(),
            "payload": payload,
        }
        (await self.http.post("/api/calls/events", json=body)).raise_for_status()

    async def start(self, *, room: bool = True) -> Call:
        if room:
            caller = await self.join("caller-1")

            @caller.on("data_received")
            def _(packet: rtc.DataPacket) -> None:
                if packet.topic == "handoff" and packet.participant is None:
                    self.told.append(json.loads(packet.data)["state"])

        started = {"channel": "voice", "lang": "kn", "room": self.id, "caller_masked": "x"}
        await self.event("call.started", started)
        return self

    async def emergency(self, call_id: str | None = "", phone: str | None = None) -> None:
        body = {
            "hospital_id": HOSPITAL,
            "journey_id": self.journey,
            "call_id": self.id if call_id == "" else call_id,
            "urgency": "HIGH",
            "target": "duty_nurse",
            "reason": "chest pain",
            "summary": {
                "patient_label": "unidentified caller",
                "reason": "chest pain",
                "last_utterances": ["chest pain since morning"],
            },
            "phone": phone,
        }
        r = await self.http.post("/internal/engine/create_escalation", json=body)
        r.raise_for_status()
        self.case, self.t0 = r.json()["result"], time.monotonic()

    async def row(self) -> dict:
        rows = (await self.http.get("/api/dashboard/nurse-queue")).json()
        return next(r for r in rows if r["id"] == self.case)

    async def until(self, cond, timeout_s: float = 15) -> float | None:
        """Seconds since the case opened, or None if it never happened."""
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if cond(await self.row()):
                return time.monotonic() - self.t0
            await asyncio.sleep(0.1)
        return None

    async def pages(self) -> list[tuple[str, str]]:
        rows = (await self.http.get("/mock/paging/pages")).json()
        mine = [r for r in rows if (r.get("ref") or "").startswith(self.case)]
        return [(r["target"], r["ref"].split(":", 1)[1]) for r in reversed(mine)]

    async def leave(self) -> None:
        for room in self.rooms:
            await room.disconnect()


def rang(row: dict) -> list[str]:
    return [r["to"] for r in row["rung_to"]]


def took(seconds: float | None, low: float, high: float) -> bool:
    return seconds is not None and low <= seconds <= high


async def nobody_answers(http: httpx.AsyncClient) -> None:
    print("nobody answers (a caller who is not on record)")
    c = await Call(http).start()
    await c.emergency(phone=NUMBER)
    row = await c.row()
    check("the case is in the queue without a journey", row["journey_id"] is None, row)
    check("the nurse is rung at once", took(await c.until(rang), 0, 2))
    await c.event("turn.transcript", {"turn": 2, "text": "now my arm hurts", "final": True})
    said = await c.until(lambda r: "now my arm" in str(r["summary"].get("said_while_waiting")), 3)
    check("what the caller says goes on the card", said is not None)
    t = await c.until(lambda r: "backup_nurse" in rang(r))
    check("the backup is rung after 3 s", took(t, 2.9, 5), t)
    check("no callback before its time", (await c.row())["callback"] is None)
    t = await c.until(lambda r: r["callback"])
    check("the urgent callback opens after 6 s", took(t, 5.9, 8), t)
    t = await c.until(lambda r: all(p["times"] >= 2 for p in r["rung_to"]))
    check("both go on being rung", t is not None)
    pages = await c.pages()
    check("no page was sent twice", len(pages) == len(set(pages)), pages)
    states = list(dict.fromkeys(c.told))
    check("the call was told", states == ["ringing_nurse", "ringing_backup", "late"], c.told)

    row = await c.row()
    tickets = (await http.get("/api/dashboard/callbacks")).json()
    [ticket] = [x for x in tickets if x["escalation_id"] == c.case]
    check("the ticket shows a number, masked", ticket["phone_masked"] == "••••0001", ticket)
    again = await http.post(
        "/internal/engine/create_callback",
        json={
            "hospital_id": HOSPITAL,
            "journey_id": None,
            "call_id": c.id,
            "reason": "URGENT: Nobody joined a call that was handed to staff",
            "details": "",
            "due_at": datetime.now(UTC).isoformat(),
        },
    )
    check("the agent's own ticket is the same one", again.json()["result"] == ticket["id"])
    r = await http.post("/api/audit/reveal", json={"callback_id": ticket["id"], "field": "phone"})
    check("staff can reveal it", r.json()["value"] == NUMBER, r.text)
    await http.post(f"/api/dashboard/callbacks/{ticket['id']}/close", json={"staff": "n1"})
    r = await http.post("/api/audit/reveal", json={"callback_id": ticket["id"], "field": "phone"})
    check("the number is gone when the ticket is closed", r.json()["value"] is None, r.text)
    await c.leave()
    quiet = await c.until(lambda r: not r["ringing"])
    check("after the call, the person who called back has it", quiet is not None)


async def accept_and_join(http: httpx.AsyncClient) -> None:
    print("a nurse accepts, and then joins")
    c = await Call(http).start()
    await c.emergency()
    await c.until(rang)
    await http.post(f"/api/dashboard/escalations/{c.case}/accept", json={"staff": "n1"})
    t = await c.until(lambda r: "backup_nurse" in rang(r))
    check("accepting alone does not stop it", took(t, 2.9, 6), t)
    r = await http.post(f"/api/dashboard/escalations/{c.case}/join", json={"staff": "n1"})
    await asyncio.sleep(1.5)
    check("a token alone does not stop it", (await c.row())["ringing"])
    await c.join_with(r.json()["token"])
    joined = time.monotonic()
    await c.until(lambda r: r["joined_at"])
    check("a person in the call stops it", time.monotonic() - joined < 3)
    row = await c.row()
    await asyncio.sleep(4)
    later = await c.row()
    check("and it stays stopped", not later["ringing"] and later["rung_to"] == row["rung_to"])
    check("the call was told", c.told[-1:] == ["joined"], c.told)
    r = await http.post(
        f"/api/dashboard/escalations/{c.case}/resolve", json={"staff": "n1", "resume": "close"}
    )
    check("staff close a case without a journey", r.json().get("status") == "closed", r.text)
    closed = await http.post("/internal/engine/case_closed", json={"escalation_id": c.case})
    check("the engine sees that it is closed", closed.json()["result"] is True)
    await c.leave()


async def hang_up(http: httpx.AsyncClient) -> None:
    print("the caller hangs up")
    c = await Call(http).start()
    await c.emergency()
    await c.until(rang)
    await c.event("call.ended", {"duration_s": 5, "outcome": "escalated"})
    gone = time.monotonic()
    await c.until(lambda r: r["callback"])
    waited = time.monotonic() - gone
    check("the callback opens within 2 s", waited < 2, waited)
    await c.leave()

    c = await Call(http).start()
    await c.emergency()
    await c.until(rang)
    await c.leave()  # and the agent is down, so nobody says that the call has ended
    gone = time.monotonic()
    await c.until(lambda r: r["callback"])
    waited = time.monotonic() - gone
    check("also when only LiveKit knows", waited < 2, waited)


async def calls_again(http: httpx.AsyncClient) -> None:
    print("a known patient hangs up and calls again")
    first = await Call(http).start()
    args = {"hospital_id": HOSPITAL, "patient_id": "pat_asha"}
    journey = (await http.post("/internal/engine/open_journey", json=args)).json()["result"]
    if journey is None:
        r = await http.post("/internal/engine/create_journey", json=args | {"lang": "en"})
        journey = r.json()["result"]
    first.journey = journey["journey_id"]
    await first.emergency()
    await first.until(rang)
    await first.event("call.ended", {"duration_s": 5, "outcome": "escalated"})
    await first.until(lambda r: r["callback"])
    second = await Call(http).start()
    second.journey, second.case, second.t0 = first.journey, first.case, time.monotonic()
    await second.event("turn.transcript", {"turn": 1, "text": "I am back", "final": True})
    t = await second.until(lambda r: r["call_id"] == second.id and r["call_live"], 3)
    check("the case moves to the new call", t is not None)
    t = await second.until(lambda r: second.told[:1] == ["ringing_nurse"], 3)
    check("and the nurse is rung for it", t is not None, second.told)
    r = await http.post(f"/api/dashboard/escalations/{first.case}/join", json={"staff": "n1"})
    await second.join_with(r.json()["token"])
    check("so a person can join", await second.until(lambda r: r["joined_at"], 4))
    r = await http.post(
        f"/api/dashboard/escalations/{first.case}/resolve", json={"staff": "n1", "resume": "close"}
    )
    check("the callback closes with the case", r.json()["callback"]["status"] == "closed", r.text)
    await first.leave()
    await second.leave()


async def no_livekit(http: httpx.AsyncClient) -> None:
    print("a chat")
    c = Call(http)
    await c.emergency(call_id=None, phone=NUMBER)
    t = await c.until(lambda r: r["callback"])
    check("the callback opens with the backup's ring", took(t, 2.9, 5), t)
    check("nurse and backup were rung", rang(await c.row()) == ["duty_nurse", "backup_nurse"])


async def misuse(http: httpx.AsyncClient) -> None:
    print("the same number raises alarms again")
    other = "919800000002"  # made up
    c = Call(http)
    for verdict in ("worry", "misuse", "misuse", None):
        c = await Call(http).start()
        await c.emergency(phone=other)
        if verdict is None:
            break
        r = await http.post(
            f"/api/dashboard/escalations/{c.case}/resolve",
            json={"staff": "n1", "resume": "close", "verdict": verdict},
        )
        check(f"staff say what it was: {verdict}", r.json().get("verdict") == verdict, r.text)
        await c.event("call.ended", {"duration_s": 5, "outcome": "escalated"})
        await c.leave()
    row = await c.row()
    seen = {"times": 3, "emergency": 0, "worry": 1, "misuse": 2}
    check("the nurse sees the earlier alarms", row["earlier_alarms"] == seen, row["earlier_alarms"])
    check("the call is still urgent", row["urgency"] == "HIGH" and row["verdict"] is None, row)
    check("and the nurse is rung at once", took(await c.until(rang), 0, 2))
    r = await http.post(
        f"/api/dashboard/escalations/{c.case}/resolve", json={"staff": "n1", "verdict": "liar"}
    )
    check("only the three results are accepted", r.status_code == 422, r.text)
    await http.post(
        f"/api/dashboard/escalations/{c.case}/resolve", json={"staff": "n1", "resume": "close"}
    )
    check("closed without a result is possible", (await c.row())["verdict"] is None)
    await c.event("call.ended", {"duration_s": 5, "outcome": "escalated"})
    await c.leave()
    new = Call(http)
    await new.emergency(call_id=None, phone="919800000003")
    check("another number has none", (await new.row())["earlier_alarms"]["times"] == 0)
    unknown = Call(http)
    await unknown.emergency(call_id=None)
    check("no number, no history", (await unknown.row())["earlier_alarms"] is None)
    for x in (new, unknown):
        await http.post(f"/api/dashboard/escalations/{x.case}/resolve", json={"resume": "close"})


async def numbers(http: httpx.AsyncClient) -> None:
    print("dashboard")
    s = (await http.get("/api/dashboard/stats")).json()
    rows = (await http.get("/api/dashboard/nurse-queue")).json()
    urgent = [r for r in rows if r["ringing_since"]]
    check("urgent cases", s["urgent_cases"] == len(urgent), (s, len(urgent)))
    waits = [
        datetime.fromisoformat(r["joined_at"]) - datetime.fromisoformat(r["ringing_since"])
        for r in urgent
        if r["joined_at"]
    ]
    expected = round(median(w.total_seconds() for w in waits))
    check(
        "median time to a person",
        len(waits) == 2 and s["median_time_to_person_s"] == expected,
        (s["median_time_to_person_s"], waits),
    )
    check("no dropped handoff", s["dropped_handoffs"] == 0, s)
    check("sample cases never ring", not any(r["ringing"] for r in rows if not r["rung_to"]))


async def main(part: str) -> None:
    async with httpx.AsyncClient(base_url=API, timeout=10) as http:
        for _ in range(60):
            try:
                if (await http.get("/health")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        if part == "before":
            await nobody_answers(http)
            await accept_and_join(http)
            await hang_up(http)
            await calls_again(http)
            await no_livekit(http)
            await misuse(http)
            await numbers(http)
            c = Call(http)
            await c.emergency(call_id=None)
            await c.until(rang)
        else:
            print("the api was killed after the first ring")
            rows = (await http.get("/api/dashboard/nurse-queue")).json()
            c = Call(http)
            c.case = max(rows, key=lambda r: r["created_at"])["id"]
            c.t0 = time.monotonic()
            t = await c.until(lambda r: r["callback"])
            check("the ladder goes on", t is not None)
            pages = await c.pages()
            first = [p for p in pages if p == ("duty_nurse", "duty_nurse:1")]
            check("the first ring was not repeated", len(first) == 1, pages)
            check("the backup was not left out", ("backup_nurse", "backup_nurse:1") in pages, pages)
    failed = results.count(False)
    print(f"{len(results) - failed} passed, {failed} failed")
    sys.exit(bool(failed))


asyncio.run(main(sys.argv[1]))
