"""A1.2 / A1.3 / A1.4 live check, run by engine_e2e.sh inside a throwaway api.

1. tools: every tool through ``run_tool`` against the real /mock/* endpoints and the SQL
   store (FHIR, queue, SMS, paging, Postgres).
2. conversation: Ravi books his mother Lakshmi's BP check-up over the WhatsApp simulator
   endpoint, in the language given (default Kannada), with the real LLM. Prints the
   transcript, the tool calls and the journey, then checks the booking in the database.
3. unknown (B-06): a number that is not on record writes, gets a thread of its own, and the
   thread moves to the patient when the number is linked.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from dataclasses import replace
from datetime import timedelta

import httpx
from anshin_core.identity.hashing import hash_identity, last4
from anshin_core.identity.resolver import apply_caller, resolve_caller
from anshin_core.journey.machine import JourneySnapshot
from anshin_core.journey.states import Channel
from anshin_core.journey.states import JourneyState as S
from anshin_core.models import ToolProposal
from anshin_core.tools.common import now_ist
from anshin_core.tools.context import CallContext
from anshin_core.tools.registry import run_tool
from app.deps import HOSPITAL_ID, get_redis
from app.engine_store import SqlEngineStore
from app.whatsapp_turn import session_key

API = "http://localhost:8000"
RAVI_PHONE = "+91 98860 12233"
NEW_PHONE = "+91 00000 00001"  # not a real number: Indian mobiles start with 6 to 9
CONVERSATIONS = {
    "kn": [
        "ನಮಸ್ಕಾರ, ನಮ್ಮ ಅಮ್ಮನಿಗೆ BP check-up ಗೆ appointment ಬೇಕಿತ್ತು",
        "ಅವರ ಜನ್ಮ ದಿನಾಂಕ 14 ಮಾರ್ಚ್ 1962",
        "ನಾಳೆ morning ಆದರೆ ಒಳ್ಳೆಯದು",
        "ಮೊದಲನೆಯದು ಆಗುತ್ತೆ",
        "ಸರಿ, ಧನ್ಯವಾದಗಳು",
    ],
    "hi": [
        "नमस्ते, मेरी माँ के लिए BP check-up का appointment चाहिए",
        "उनकी जन्म तारीख 14 मार्च 1962 है",
        "कल morning में हो जाए तो अच्छा",
        "पहला वाला ठीक है",
        "ठीक है, धन्यवाद",
    ],
    "en": [
        "Hi, I need a BP check-up appointment for my mother",
        "Her date of birth is 14 March 1962",
        "Tomorrow morning would be good",
        "The first one works",
        "Okay, thank you",
    ],
}
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}{'  ' + detail if detail else ''}")


async def tools_against_mocks() -> None:
    print("== A1.2: every tool against the real mocks + SQL store")
    store = SqlEngineStore()
    async with httpx.AsyncClient(timeout=10) as client:
        ctx = CallContext(
            hospital_id=HOSPITAL_ID,
            journey=JourneySnapshot("session:e2e-tools"),
            channel=Channel.WHATSAPP,
            lang="en",
            store=store,
            redis=get_redis(),
            http=client,
        )
        apply_caller(ctx, await resolve_caller(store, HOSPITAL_ID, "whatsapp", RAVI_PHONE))

        async def run(tool: str, **args):
            return await run_tool(ToolProposal(tool_call_id=tool, tool=tool, args=args), ctx)

        r = await run("lookup_patient")
        check("lookup_patient (known number + family)", r.ok and len(r.result["patients"]) == 2)
        r = await run("verify_caller", method="dob", value="1962-03-14", patient_id="pat_lakshmi")
        check("verify_caller dob (son for mother)", r.ok and ctx.caller_verified, r.reason or "")
        ctx.journey = replace(ctx.journey, state=S.COLLECT_DETAILS)
        tomorrow = (now_ist().date() + timedelta(days=1)).isoformat()
        r = await run(
            "check_slots", department="General Medicine", date_from=tomorrow, part_of_day="morning"
        )
        opts = (r.result or {}).get("options", [])
        check("check_slots (FHIR Slot search)", r.ok and len(opts) > 0, r.reason or "")
        ctx.journey = replace(ctx.journey, state=S.OFFER_AND_BOOK)
        r = await run("book_slot", patient_id="pat_lakshmi", slot_id=opts[-1]["slot_id"])
        check("book_slot before the caller chose is refused", not r.ok, r.reason or "")
        ctx.caller_turns += 1  # the caller heard the times and answers
        r = await run("book_slot", patient_id="pat_lakshmi", slot_id=opts[-1]["slot_id"])
        check("book_slot (FHIR Appointment, guards)", r.ok, r.reason or "")
        aid = r.result["appointment_id"]
        r2 = await run("book_slot", patient_id="pat_lakshmi", slot_id=opts[-1]["slot_id"])
        check("book_slot repeat -> earlier result", r2.ok and r2.result.get("duplicate") is True)
        ctx.journey = replace(ctx.journey, state=S.CONFIRM_WHATSAPP)
        r = await run("send_confirmation", template="booking_confirmed", appointment_id=aid)
        check("send_confirmation (outbox row)", r.ok and r.result["queued"], r.reason or "")
        ctx.journey = replace(ctx.journey, state=S.REMIND_RESCHEDULE)
        r = await run(
            "reschedule",
            patient_id="pat_lakshmi",
            appointment_id=aid,
            new_slot_id=opts[0]["slot_id"],
        )
        check("reschedule (book new, cancel old)", r.ok, r.reason or "")
        ctx.journey = replace(ctx.journey, state=S.QUEUE_VISIT_DAY)
        r = await run("queue_status", appointment_id=r.result["appointment_id"])
        check("queue_status (queue mock)", r.ok and "token" in (r.result or {}), r.reason or "")
        r = await run("create_callback", reason="e2e check")
        check("create_callback (callback_ticket row)", r.ok, r.reason or "")
        r = await run("escalate", target="front_desk", reason="e2e check")
        check("escalate (paging mock)", r.ok and r.result["paged"], r.reason or "")


async def conversation(lang: str) -> None:
    print(f"\n== A1.3 / A1.4: scripted WhatsApp conversation ({lang}), real LLM")
    async with httpx.AsyncClient(base_url=API, timeout=90) as http:
        for text in CONVERSATIONS[lang]:
            t0 = time.perf_counter()
            r = await http.post(
                "/api/whatsapp/threads/pat_ravi/messages", json={"body": text, "lang": lang}
            )
            ms = int((time.perf_counter() - t0) * 1000)
            r.raise_for_status()
            print(f"\n  Ravi   › {text}")
            print(f"  Anshin › {r.json()['reply']['body']}   ({ms} ms)")
        journeys = [
            j for j in (await http.get("/api/journeys")).json() if j["patient_id"] == "pat_lakshmi"
        ]
        jrn = next((j for j in journeys if j["id"] != "jrn_lakshmi"), None)
        appts = (
            await http.get(
                "/mock/fhir/Appointment", params={"patient": "pat_lakshmi", "status": "booked"}
            )
        ).json()
        print()
        if jrn:
            events = (await http.get(f"/api/journeys/{jrn['id']}/events")).json()
            for e in events:
                p = e["payload"]
                if e["type"] == "tool.result":
                    status = "ok" if p["ok"] else f"refused: {p['reason']}"
                    print(f"  tool  {p['tool']:<18} {p['ms']:>5} ms  {status}")
                elif e["type"] == "journey.state_changed":
                    print(f"  state {p['from']} -> {p['to']}")
        check("a new journey for Lakshmi", jrn is not None)
        check(
            "journey reached CONFIRM_WHATSAPP or later",
            bool(jrn) and jrn["state"] in ("CONFIRM_WHATSAPP", "REMIND_RESCHEDULE"),
            jrn["state"] if jrn else "",
        )
        booked = [
            e["resource"]
            for e in appts.get("entry", [])
            if e["resource"]["description"] != "mock smoke test"
        ]
        check(
            "an appointment is booked for Lakshmi (FHIR)", len(booked) >= 1, f"{len(booked)} booked"
        )


async def unknown_number() -> None:
    print("\n== B-06: a number that is not on record")
    store = SqlEngineStore()
    async with httpx.AsyncClient(base_url=API, timeout=90) as http:

        async def write(phone: str, body: str) -> dict:
            r = await http.post("/api/whatsapp/messages", json={"phone": phone, "body": body})
            r.raise_for_status()
            print(f"  {phone[-4:]}   › {body}\n  Anshin › {r.json()['reply']['body']}")
            return r.json()

        async def threads() -> dict[str, dict]:
            return {t["thread_id"]: t for t in (await http.get("/api/whatsapp/threads")).json()}

        first = await write(NEW_PHONE, "ನಮಸ್ಕಾರ, ನನಗೆ appointment ಬೇಕು")
        tid = first["thread_id"]
        row = (await threads()).get(tid, {})
        check("an unknown number gets a reply", bool(first["reply"]["body"]))
        check("it has its own thread, without a patient", row.get("patient_id", "x") is None)
        check("only the last four digits are shown", row.get("phone_masked") == "••••0001")
        check("the language comes from the script", row.get("lang") == "kn")
        second = await write("0000000001", "ಹೌದು")  # the same number, written another way
        check("the next message is in the same thread", second["thread_id"] == tid)
        history = (await http.get(f"/api/whatsapp/threads/{tid}")).json()
        check("the thread has all four messages", len(history) == 4, f"{len(history)}")
        urgent = await write("+91 00000 00003", "I have chest pain since morning")
        check("chest pain from an unknown number gets the nurse line", "nurse" in str(urgent))
        for bad in ("12345", "", "not a phone"):
            r = await http.post("/api/whatsapp/messages", json={"phone": bad, "body": "hi"})
            check(f"phone {bad!r} is refused", r.status_code == 422, str(r.status_code))

        r = await http.post(
            "/mock/fhir/Patient",
            json={
                "resourceType": "Patient",
                "name": [{"text": "Test Patient"}],
                "birthDate": "1990-02-28",
                "telecom": [{"system": "phone", "value": NEW_PHONE}],
            },
        )
        pid = r.json()["id"]
        link = (HOSPITAL_ID, "whatsapp", hash_identity("whatsapp", NEW_PHONE), last4(NEW_PHONE))
        linked = await store.link_identity(*link, pid)
        check("link_identity links the number", linked.patient_id == pid)
        again = await store.link_identity(*link, "pat_ravi")
        check("a linked number cannot be taken over", again.patient_id == pid)
        moved = (await http.get(f"/api/whatsapp/threads/{pid}")).json()
        check("the messages moved to the patient", len(moved) == 4, f"{len(moved)}")
        check("the unknown thread is gone from the list", tid not in await threads())
        third = await write(NEW_PHONE, "ಧನ್ಯವಾದ")
        check("the next message is in the patient's thread", third["thread_id"] == pid)

        a = await write(RAVI_PHONE, "Hello")
        r = await http.post("/api/whatsapp/threads/pat_ravi/messages", json={"body": "Thank you"})
        check("a patient on record: same thread", a["thread_id"] == r.json()["thread_id"])
        keys = await get_redis().keys(f"anshin:session:{session_key(RAVI_PHONE)}")
        check("both ways of writing share one session", len(keys) == 1)
        raw = json.loads(await get_redis().get(keys[0])) if keys else {}
        said = [m["content"] for m in raw.get("history", []) if m["role"] == "user"]
        check("  and that session has both messages", {"Hello", "Thank you"} <= set(said))


async def main() -> None:
    lang = sys.argv[1] if len(sys.argv) > 1 else "kn"
    phase = sys.argv[2] if len(sys.argv) > 2 else "all"
    if phase in ("all", "tools"):
        await tools_against_mocks()
    if phase in ("all", "chat"):
        await conversation(lang)
    if phase in ("all", "unknown"):
        await unknown_number()
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)} passed, {len(failed)} failed")
    print(json.dumps({"failed": failed}, ensure_ascii=False))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
