"""J4.2 check: an undelivered WhatsApp update is resent by SMS (mock), once, never twice.

Runs inside the api container against the live stack (``make outbox-smoke``). Uses two
throwaway outbox rows with no journey, so nothing lands in the append-only journey log:

1. With the ``whatsapp`` failure toggle on, a pending WhatsApp row is marked failed and
   exactly one SMS row (``fallback_of`` = that row) is sent through the SMS mock.
2. The thread shows the WhatsApp card as not delivered plus the SMS; the dashboard's
   ``/api/dashboard/outbox`` and the live ``outbox.sent`` event carry ``fallback_of``.
3. Turning the toggle off delivers nothing more: no second SMS, no late WhatsApp.
4. The SMS mock drops a repeat of the same ``ref``.
5. With the toggle off, a WhatsApp row is delivered and gets no SMS.

Cleans up its rows and SMS log entries, and puts the toggle back as it found it.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import sys
import time

import httpx
import websockets
from app.db.models import Outbox, Patient, SimMessage
from app.db.session import SessionLocal
from app.deps import HOSPITAL_ID, get_redis
from app.mocks.sms import KEY as SMS_LOG
from app.mocks.sms import REF_KEY
from sqlalchemy import delete, select

API = "http://localhost:8000"
WS = "ws://localhost:8000/ws/dashboard"
results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> bool:
    results.append((ok, name))
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}{'' if ok else f': {detail}'}", flush=True)
    return ok


async def rows_where(*cond) -> list[Outbox]:
    async with SessionLocal() as s:
        return list((await s.scalars(select(Outbox).where(*cond))).all())


async def wait_for(pred, timeout_s: float = 10.0):
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if got := await pred():
            return got
        await asyncio.sleep(0.25)
    return None


async def add_whatsapp_row(patient_id: str, tag: str) -> Outbox:
    row = Outbox(
        id=f"obx_smoke_{secrets.token_hex(4)}",
        hospital_id=HOSPITAL_ID,
        journey_id=None,
        patient_id=patient_id,
        channel="whatsapp",
        template="booking_confirmed",
        body=f"J4.2 smoke ({tag})\nAppointment confirmed: Thu 10:30, Medicine OPD.",
        status="pending",
        idempotency_key=f"smoke:{secrets.token_hex(8)}",
    )
    async with SessionLocal() as s:
        s.add(row)
        await s.commit()
    return row


async def collect_events(sink: list[dict], stop: asyncio.Event) -> None:
    async with websockets.connect(WS) as ws:
        while not stop.is_set():
            try:
                sink.append(json.loads(await asyncio.wait_for(ws.recv(), 0.5)))
            except TimeoutError:
                continue


async def main() -> int:
    http = httpx.AsyncClient(base_url=API, timeout=5)
    redis = get_redis()
    was_on = (await http.get("/api/chaos")).json()["flags"].get("whatsapp", False)
    async with SessionLocal() as s:
        patient = await s.scalar(
            select(Patient)
            .where(Patient.hospital_id == HOSPITAL_ID, Patient.phone.is_not(None))
            .order_by(Patient.id)
            .limit(1)
        )
    if patient is None:
        print("No seeded patient with a phone number. Run make seed.")
        return 1
    print(f"J4.2 outbox smoke (patient {patient.id})")

    events: list[dict] = []
    stop = asyncio.Event()
    listener = asyncio.create_task(collect_events(events, stop))
    await asyncio.sleep(1.0)  # connected, replay received
    events.clear()
    made: list[str] = []
    try:
        # 1. WhatsApp down -> failed + one SMS
        await http.put("/api/chaos/whatsapp", json={"enabled": True})
        wa = await add_whatsapp_row(patient.id, "WhatsApp down")
        made.append(wa.id)

        async def sms_sent():
            rows = await rows_where(Outbox.fallback_of == wa.id)
            return rows if rows and all(r.status == "sent" for r in rows) else None

        sms_rows = await wait_for(sms_sent) or []
        made += [r.id for r in sms_rows]
        (wa_now,) = await rows_where(Outbox.id == wa.id)
        check(wa_now.status == "failed", "WhatsApp row failed (toggle on)", wa_now.status)
        check(len(sms_rows) == 1, "exactly one SMS row with fallback_of", f"{len(sms_rows)} rows")
        if not sms_rows:
            return 1
        sms = sms_rows[0]
        check(sms.channel == "sms" and sms.body == wa.body, "SMS carries the same update")
        log = [json.loads(x) for x in await redis.lrange(SMS_LOG, 0, 99)]
        sent = [m for m in log if m.get("ref") == sms.id]
        check(len(sent) == 1, "SMS mock got it once", f"{len(sent)} messages")

        # 2. what the patient, the dashboard and the live feed see
        thread = (await http.get(f"/api/whatsapp/threads/{patient.id}")).json()
        mine = [m for m in thread if m["body"] == wa.body]
        kinds = sorted((m["channel"], m["status"]) for m in mine)
        check(
            kinds == [("sms", "sent"), ("whatsapp", "failed")],
            "thread: WhatsApp card not delivered + the SMS",
            str(kinds),
        )
        outbox = (await http.get("/api/dashboard/outbox", params={"limit": 50})).json()
        badge = [o for o in outbox if o["id"] == sms.id and o["fallback_of"] == wa.id]
        check(len(badge) == 1, "/api/dashboard/outbox lists the SMS fallback")
        await asyncio.sleep(0.5)
        live = [
            e["payload"]
            for e in events
            if e["type"] == "outbox.sent" and e["payload"]["outbox_id"] in (wa.id, sms.id)
        ]
        check(
            {"outbox_id": wa.id, "channel": "whatsapp", "status": "failed", "fallback_of": None}
            in live
            and {"outbox_id": sms.id, "channel": "sms", "status": "sent", "fallback_of": wa.id}
            in live,
            "live outbox.sent: WhatsApp failed, then SMS with fallback_of",
            str(live),
        )

        # 3. toggle off -> nothing is delivered twice
        await http.put("/api/chaos/whatsapp", json={"enabled": False})
        await asyncio.sleep(3.0)  # three dispatcher polls
        (wa_now,) = await rows_where(Outbox.id == wa.id)
        again = await rows_where(Outbox.fallback_of == wa.id)
        log = [json.loads(x) for x in await redis.lrange(SMS_LOG, 0, 99)]
        thread = (await http.get(f"/api/whatsapp/threads/{patient.id}")).json()
        check(
            wa_now.status == "failed"
            and len(again) == 1
            and sum(m.get("ref") == sms.id for m in log) == 1
            and sum(m["body"] == wa.body for m in thread) == 2,
            "toggle off: no late WhatsApp, no second SMS",
        )

        # 4. the SMS mock drops a repeated ref (api died between send and commit)
        r = await http.post(
            "/mock/sms/send", json={"to": patient.phone, "body": wa.body, "ref": sms.id}
        )
        log = [json.loads(x) for x in await redis.lrange(SMS_LOG, 0, 99)]
        check(
            r.json().get("duplicate") is True and sum(m.get("ref") == sms.id for m in log) == 1,
            "SMS mock: same ref is not sent twice",
            r.text,
        )

        # 5. WhatsApp up -> delivered, no SMS
        ok_row = await add_whatsapp_row(patient.id, "WhatsApp up")
        made.append(ok_row.id)

        async def delivered():
            rows = await rows_where(Outbox.id == ok_row.id, Outbox.status == "delivered")
            return rows or None

        check(bool(await wait_for(delivered)), "toggle off: WhatsApp row delivered")
        check(not await rows_where(Outbox.fallback_of == ok_row.id), "no SMS when WhatsApp works")
    finally:
        stop.set()
        await listener
        await http.put("/api/chaos/whatsapp", json={"enabled": was_on})
        made += [r.id for r in await rows_where(Outbox.fallback_of.in_(made))]
        async with SessionLocal() as s:
            await s.execute(delete(SimMessage).where(SimMessage.outbox_id.in_(made)))
            await s.execute(delete(Outbox).where(Outbox.id.in_(made)))
            await s.commit()
        for x in await redis.lrange(SMS_LOG, 0, 99):
            if json.loads(x).get("ref") in made:
                await redis.lrem(SMS_LOG, 1, x)
        for oid in made:
            await redis.delete(REF_KEY + oid)
        await http.aclose()

    failed = sum(1 for ok, _ in results if not ok)
    print(f"{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


sys.exit(asyncio.run(main()))
