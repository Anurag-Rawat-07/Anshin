"""Run by whatsapp_smoke.sh: signed webhooks go in, and a fake Meta records what comes out."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import itertools
import json
import secrets
import sys
import time
from pathlib import Path

import httpx
import uvicorn
from app.db.models import Journey, Outbox, SimMessage
from app.db.session import SessionLocal
from app.deps import HOSPITAL_ID
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

API = "http://localhost:8000"
STRANGER, LAKSHMI, REFUSED = "919800000001", "919800000002", "919800000003"  # made up
meta = FastAPI()
sent: list[dict] = []  # messages, without the read receipts
receipts: list[str] = []
failures: list[int] = []  # Meta's codes for the next messages
results: list[bool] = []
ids = itertools.count(1)


@meta.post("/v27.0/1/messages")
async def messages(request: Request):
    body = await request.json()
    if body.get("status") == "read":
        receipts.append(body["message_id"])
        return {"success": True}
    code = failures.pop(0) if failures else 131030 if body.get("to") == REFUSED else None
    if code:
        return JSONResponse({"error": {"code": code, "message": f"to {body.get('to')}"}}, 400)
    wamid = f"wamid.out{next(ids)}"
    sent.append(body | {"wamid": wamid})
    return {"messages": [{"id": wamid}]}


def check(name: str, ok: bool, detail: object = "") -> None:
    results.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}{'' if ok else f': {detail}'}", flush=True)


async def webhook(http: httpx.AsyncClient, secret: str = "fake-secret", **value) -> int:
    value = {"metadata": {"phone_number_id": "1"}} | value
    body = json.dumps({"entry": [{"changes": [{"field": "messages", "value": value}]}]})
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    headers = {"X-Hub-Signature-256": f"sha256={signature}"}
    return (await http.post("/webhooks/whatsapp", content=body, headers=headers)).status_code


def text(sender: str, body: str, id_: str | None = None) -> dict:
    id_ = id_ or f"wamid.in{next(ids)}"
    return {"from": sender, "id": id_, "type": "text", "text": {"body": body}}


async def until(ready, timeout_s: float = 12.0):
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        got = ready()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return got
        await asyncio.sleep(0.1)
    return None


async def rows(*where) -> list[Outbox]:
    async with SessionLocal() as s:
        q = select(Outbox).where(*where).order_by(Outbox.created_at)
        return list((await s.scalars(q)).all())


async def one(row_id: str, status: str) -> Outbox | None:
    found = await rows(Outbox.id == row_id, Outbox.status == status)
    return found[0] if found else None


async def update_for(patient_id: str) -> str:
    """What ``send_confirmation`` leaves in the outbox."""
    row_id = f"obx_{secrets.token_hex(5)}"
    async with SessionLocal() as s:
        s.add(
            Outbox(
                id=row_id,
                hospital_id=HOSPITAL_ID,
                patient_id=patient_id,
                channel="whatsapp",
                template="booking_confirmed",
                body="✅ Appointment confirmed\nAsha · Tue 10:30\nDr. Rao · OPD\nReply here.",
                idempotency_key=row_id,
            )
        )
        await s.commit()
    return row_id


async def sms_for(row_id: str) -> list[Outbox]:
    return await rows(Outbox.fallback_of == row_id, Outbox.channel == "sms")


async def stranger_writes(http: httpx.AsyncClient) -> None:
    print("a number that is not on record")
    check("a wrong signature is refused", await webhook(http, "wrong", messages=[]) == 401)
    message = text(STRANGER, "I want to book an appointment please")
    check("the webhook answers 200", await webhook(http, messages=[message]) == 200)
    await until(lambda: sent)
    check("one reply goes to the sender", [m["to"] for m in sent] == [STRANGER], sent)
    check("blue ticks for the message", receipts == [message["id"]], receipts)
    if not sent:
        return
    reply = sent[0]
    row = await until(lambda: one(reply["biz_opaque_callback_data"], "sent"))
    check("the row is sent, and the number is not kept", row and row.to_address is None)
    check("Meta's id is on the row", row and row.provider_message_id == reply["wamid"])
    await webhook(http, messages=[message])
    await asyncio.sleep(2.5)
    check("the same webhook again: no second reply", len(sent) == 1, len(sent))

    for status in ("delivered", "read", "delivered"):  # the last one comes late
        await webhook(http, statuses=[{"id": reply["wamid"], "status": status}])
        await asyncio.sleep(0.3)
    check("delivered, read, and never back", await one(row.id, "read"))
    threads = (await http.get("/api/whatsapp/threads")).json()
    thread = next((t for t in threads if t["patient_id"] is None), None)
    check("the number has a thread of its own", thread and thread["messages"] == 2, thread)
    if thread:
        shown = (await http.get(f"/api/whatsapp/threads/{thread['thread_id']}")).json()
        check("the reply shows as read, as a message", shown[-1]["status"] == "read")
        check("... not as an update card", shown[-1]["template"] is None)
    updates = (await http.get("/api/dashboard/outbox?limit=100")).json()
    check("chat replies are not listed as updates", all(o["id"] != row.id for o in updates))


async def lakshmi_writes(http: httpx.AsyncClient) -> None:
    print("a demo patient with a real phone (DEMO_PHONE_MAP)")
    sent.clear()
    row_id = await update_for("pat_lakshmi")
    await until(lambda: sent)
    template = sent[0].get("template") if sent else None
    check("outside 24 hours: the approved template", template and sent[0]["to"] == LAKSHMI, sent)
    check("... her row is sent", await until(lambda: one(row_id, "sent")))
    sent.clear()
    await webhook(http, messages=[text(LAKSHMI, "मेरी अपॉइंटमेंट कल शाम को कर दो")])
    await until(lambda: sent)
    said = sent[0]["text"]["body"] if sent else ""
    check("a Hindi message gets a Hindi reply", any("ऀ" <= c <= "ॿ" for c in said), said)
    async with SessionLocal() as s:
        last = await s.scalar(select(SimMessage).order_by(SimMessage.id.desc()).limit(1))
    check("it is in her own thread", last and last.patient_id == "pat_lakshmi")
    sent.clear()
    await update_for("pat_lakshmi")
    await until(lambda: sent)
    check("inside 24 hours: the normal text", sent and sent[0]["type"] == "text", sent)
    sent.clear()
    photo = {"from": LAKSHMI, "type": "image", "image": {"id": "1"}}
    await webhook(http, messages=[photo | {"id": f"wamid.p{n}"} for n in range(3)])
    await asyncio.sleep(3)
    check("three photos get one answer", len(sent) == 1, len(sent))


async def seeded_numbers(http: httpx.AsyncClient) -> None:
    print("a demo patient with a made-up number")
    sent.clear()
    row_id = await update_for("pat_ravi")
    check("delivered in the simulator", await until(lambda: one(row_id, "delivered")))
    check("nothing goes to Meta", not sent, sent)


async def not_delivered(http: httpx.AsyncClient) -> None:
    print("Meta does not deliver")
    sent.clear()
    await webhook(http, messages=[text(REFUSED, "I want to book an appointment please")])
    refused = (Outbox.status == "failed", Outbox.last_error.contains("131030"))
    failed = await until(lambda: rows(*refused))
    check("refused at once: the row says why", failed)
    if failed:
        sms = await until(lambda: rows(Outbox.fallback_of == failed[0].id, Outbox.status == "sent"))
        check("... one SMS, and no number is kept", sms and len(sms) == 1 and not sms[0].to_address)
        check("... no number in the reason", REFUSED not in failed[0].last_error)

    row_id = await update_for("pat_lakshmi")
    await until(lambda: one(row_id, "sent"))
    error = {"code": 131047, "title": "Re-engagement message"}
    status = {"id": "x", "biz_opaque_callback_data": row_id, "status": "failed", "errors": [error]}
    for _ in range(2):
        await webhook(http, statuses=[status])
    check("refused later: the row fails", await until(lambda: one(row_id, "failed")))
    await asyncio.sleep(2.5)
    check("... exactly one SMS", len(await sms_for(row_id)) == 1)

    sent.clear()
    failures.extend([131000, 131000])
    row_id = await update_for("pat_lakshmi")
    check("two short faults: sent at the third try", await until(lambda: one(row_id, "sent")))
    check("... once, without an SMS", len(sent) == 1 and not await sms_for(row_id), len(sent))

    sent.clear()
    await http.put("/api/chaos/whatsapp", json={"enabled": True})
    row_id = await update_for("pat_lakshmi")
    check("toggle on: the row fails", await until(lambda: one(row_id, "failed")))
    await asyncio.sleep(1.5)
    check("... Meta is not called, one SMS", not sent and len(await sms_for(row_id)) == 1)
    await http.put("/api/chaos/whatsapp", json={"enabled": False})


async def main() -> None:
    server = uvicorn.Server(uvicorn.Config(meta, port=9000, log_level="error"))
    running = asyncio.create_task(server.serve())
    async with SessionLocal() as s:  # the seeded case for Lakshmi waits for a nurse
        await s.execute(update(Journey).values(is_active=False))
        await s.commit()
    async with httpx.AsyncClient(base_url=API, timeout=30) as http:
        for step in (stranger_writes, lakshmi_writes, seeded_numbers, not_delivered):
            await step(http)
    log = Path("/tmp/api.log").read_text(encoding="utf-8", errors="replace")
    numbers = [n for n in (STRANGER, LAKSHMI, REFUSED) if n in log]
    check("no phone number and no token in the log", not numbers and "fake-token" not in log)
    server.should_exit = True
    await running
    print(f"{sum(results)} passed, {len(results) - sum(results)} failed")
    sys.exit(0 if all(results) else 1)


asyncio.run(main())
