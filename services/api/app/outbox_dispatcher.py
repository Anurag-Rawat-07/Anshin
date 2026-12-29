"""Outbox dispatcher (J4.2): delivers every outgoing update, with SMS as the WhatsApp fallback.

Every second it takes the ``pending`` rows, one per transaction (``FOR UPDATE SKIP LOCKED``,
so two api workers never take the same row):

- **WhatsApp, real** (keys set, and not a made-up seed number: ``whatsapp_cloud``): handed to
  Meta. Row ``sent``; Meta's status webhooks then move it to ``delivered`` and ``read``
  (``apply_status``).
- **WhatsApp, simulated**: delivered into the simulated thread (a ``sim_message`` with
  ``outbox_id``, which the simulator renders as a card). Row ``delivered``.
  Both publish ``whatsapp.message`` and ``outbox.sent``.
- **WhatsApp not delivered** (failure toggle ``whatsapp``, or Meta refuses it, now or later in
  a status webhook): row ``failed``, the thread shows the card as not delivered, and one SMS
  row is queued with ``fallback_of`` = that row.
- **SMS**: sent through the SMS mock (``SMS_BASE_URL``) and shown in the thread as an SMS.
  Row ``sent``; publishes ``outbox.sent`` with ``fallback_of``. A failed send stays
  ``pending`` and is retried on the next poll; after ``MAX_ATTEMPTS`` the row is ``failed``.

No duplicates:
- the SMS row's idempotency key is ``<WhatsApp key>:sms`` (unique, ON CONFLICT DO NOTHING);
- a WhatsApp row that fell back is never picked again, even after the toggle goes off;
- one transaction per row, so a crash can repeat at most the one message being sent;
- the SMS mock ignores a repeat of the same ``ref`` (the row id), so an api crash between
  sending and committing cannot send the SMS twice.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime
from typing import Any

import httpx
from anshin_core.journey.states import Channel
from anshin_core.models import Event
from anshin_core.resilience import chaos
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Outbox, Patient, SimMessage
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, get_redis, settings
from .masking import mask_phone
from .whatsapp_cloud import SendError, error_text, goes_to_meta, is_phone, live, send_row

log = logging.getLogger("anshin.outbox")
POLL_S = 1.0
BATCH = 20
MAX_ATTEMPTS = 3  # sends before the row is marked failed (SMS) or falls back (WhatsApp)
#: ``outbox.template`` of an answer in a chat (B-05): shown as a message, not as an update
CHAT_REPLY = "chat_reply"
#: a WhatsApp row only moves up; ``failed`` is possible until it is ``delivered``
RANK = {"pending": 0, "sent": 1, "delivered": 2, "read": 3}
WHATSAPP_DOWN = "WhatsApp not delivered (failure toggle 'whatsapp'); sent by SMS instead"


def _envelope(row: Outbox) -> dict:
    return {
        "hospital_id": row.hospital_id,
        "journey_id": row.journey_id,
        "channel": Channel(row.channel),
        "actor": "system",
    }


def _outbox_sent(row: Outbox, status: str) -> Event:
    envelope = _envelope(row)
    if row.template == CHAT_REPLY or status in ("delivered", "read"):
        envelope["journey_id"] = None  # live only: the journey log keeps what was sent
    return Event(
        type="outbox.sent",
        payload={
            "outbox_id": row.id,
            "channel": row.channel,
            "status": status,
            "fallback_of": row.fallback_of,
        },
        **envelope,
    )


def _events(row: Outbox, patient: Patient | None, status: str, sent: str) -> list[Event]:
    """``whatsapp.message`` for an update. A chat reply had its own when it was written."""
    events = [_outbox_sent(row, sent)]
    if row.template != CHAT_REPLY and patient is not None:
        payload = {
            "direction": "out",
            "thread": mask_phone(patient.phone),
            "body": row.body,
            "status": status,
        }
        events.insert(0, Event(type="whatsapp.message", payload=payload, **_envelope(row)))
    return events


async def _show_in_thread(
    s: AsyncSession, row: Outbox, patient: Patient | None, status: str
) -> None:
    """The phone's view: a card (WhatsApp) or a plain SMS in the person's thread, once. An
    SMS that replaces a message to a number not on record goes to that message's thread."""
    shown = await s.scalar(select(SimMessage).where(SimMessage.outbox_id == row.id))
    if shown is not None:
        shown.status = status
        return
    before = None
    if patient is None and row.fallback_of:
        before = await s.scalar(select(SimMessage).where(SimMessage.outbox_id == row.fallback_of))
    s.add(
        SimMessage(
            hospital_id=row.hospital_id,
            patient_id=patient.id if patient else before and before.patient_id,
            identity_id=before and before.identity_id,
            channel=row.channel,
            direction="out",
            body=row.body,
            status=status,
            outbox_id=row.id,
        )
    )


async def _simulate_whatsapp(s: AsyncSession, row: Outbox, patient: Patient) -> list[Event]:
    await _show_in_thread(s, row, patient, "delivered")
    row.status, row.sent_at = "delivered", datetime.now(UTC)
    return _events(row, patient, "delivered", "sent")


async def _send_whatsapp(
    s: AsyncSession, row: Outbox, patient: Patient | None, address: str
) -> list[Event]:
    try:
        row.provider_message_id = await send_row(row.id, address, row.template, row.body) or None
    except SendError as exc:
        if exc.retry and row.attempts < MAX_ATTEMPTS:
            row.last_error = f"{exc}, attempt {row.attempts}"
            return []  # stays pending: retried on the next poll
        return await _fall_back_to_sms(s, row, patient, address, f"{exc}; sent by SMS instead")
    await _show_in_thread(s, row, patient, "sent")
    row.status, row.sent_at, row.last_error = "sent", datetime.now(UTC), None
    row.to_address = None  # the number of someone not on record is not kept
    return _events(row, patient, "sent", "sent")


async def _fall_back_to_sms(
    s: AsyncSession, row: Outbox, patient: Patient | None, address: str | None, why: str
) -> list[Event]:
    """WhatsApp did not deliver: mark the row failed and queue the same text by SMS, once."""
    await _show_in_thread(s, row, patient, "failed")
    row.status, row.last_error, row.to_address = "failed", why, None
    await s.execute(
        insert(Outbox)
        .values(
            id=f"obx_{secrets.token_hex(5)}",
            hospital_id=row.hospital_id,
            journey_id=row.journey_id,
            patient_id=row.patient_id,
            to_address=address if patient is None else None,
            channel="sms",
            template=row.template,
            body=row.body,
            status="pending",
            idempotency_key=f"{row.idempotency_key}:sms",
            fallback_of=row.id,
            attempts=0,
        )
        .on_conflict_do_nothing(index_elements=[Outbox.idempotency_key])
    )
    return _events(row, patient, "failed", "failed")


async def _send_sms(
    s: AsyncSession, client: httpx.AsyncClient, row: Outbox, patient: Patient | None
) -> list[Event]:
    number = patient.phone if patient else row.to_address
    if not is_phone(number):
        row.status, row.last_error, row.to_address = "failed", "no phone number for SMS", None
        return [_outbox_sent(row, "failed")]
    try:
        r = await client.post(
            f"{settings.sms_base_url.rstrip('/')}/send",
            json={"to": number, "body": row.body, "ref": row.id},
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        row.last_error = f"SMS send failed ({type(exc).__name__}), attempt {row.attempts}"
        if row.attempts < MAX_ATTEMPTS:
            return []  # stays pending: retried on the next poll
        row.status, row.to_address = "failed", None
        return [_outbox_sent(row, "failed")]
    await _show_in_thread(s, row, patient, "sent")
    row.status, row.sent_at, row.last_error = "sent", datetime.now(UTC), None
    row.to_address = None
    return [_outbox_sent(row, "sent")]


async def _publish(events: list[Event]) -> None:
    from .ws.hub import hub  # imported late: the hub imports the db layer too

    for e in events:
        await hub.publish(e)


async def _deliver_next(
    client: httpx.AsyncClient, whatsapp_down: bool, taken: list[str]
) -> str | None:
    """The oldest pending row that this pass has not taken yet. Returns its id."""
    async with SessionLocal() as s:
        row = await s.scalar(
            select(Outbox)
            .where(
                Outbox.hospital_id == HOSPITAL_ID,
                Outbox.status == "pending",
                Outbox.id.not_in(taken),
            )
            .order_by(Outbox.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        row.attempts = (row.attempts or 0) + 1
        patient = await s.get(Patient, row.patient_id) if row.patient_id else None
        address = row.to_address or (patient.phone if patient else None)
        # A row with an address of its own answers a real message, whatever the number is.
        real = goes_to_meta(address) or bool(row.to_address and live())
        events: list[Event] = []
        if patient is None and address is None:
            row.status, row.last_error = "failed", "no recipient"
        elif row.channel == "sms":
            events = await _send_sms(s, client, row, patient)
        elif whatsapp_down:
            events = await _fall_back_to_sms(s, row, patient, address, WHATSAPP_DOWN)
        elif real and address:
            events = await _send_whatsapp(s, row, patient, address)
        elif patient is not None:
            events = await _simulate_whatsapp(s, row, patient)
        else:
            row.status, row.last_error = "failed", "Key not set: WHATSAPP_TOKEN"
            row.to_address = None
        await s.commit()
        row_id = row.id
    await _publish(events)
    return row_id


async def deliver_pending() -> int:
    """One pass. Returns how many rows were taken (delivered, sent, retried or failed)."""
    whatsapp_down = await chaos.is_failing(get_redis(), chaos.FailureFlag.WHATSAPP)
    taken: list[str] = []
    # Same timeout the engine uses for every mock call (tools/common.http).
    async with httpx.AsyncClient(timeout=settings.fhir_timeout_ms / 1000) as client:
        while len(taken) < BATCH:
            row_id = await _deliver_next(client, whatsapp_down, taken)
            if row_id is None:
                break
            taken.append(row_id)
    return len(taken)


async def apply_status(status: dict[str, Any]) -> str:
    """One item of Meta's ``value.statuses[]``: sent, delivered, read or failed. They come
    late, twice or in the wrong order. Never raises. Returns what was done."""
    try:
        done = await _apply_status(status)
    except Exception as exc:  # noqa: BLE001 - the webhook has already answered Meta
        log.error("WhatsApp delivery status not saved: %s", type(exc).__name__)
        return "failed"
    log.info("WhatsApp delivery status %s: %s", status.get("status"), done)
    return done


async def _apply_status(status: dict[str, Any]) -> str:
    new = str(status.get("status") or "")
    ours, theirs = str(status.get("biz_opaque_callback_data") or ""), str(status.get("id") or "")
    if new not in ("sent", "delivered", "read", "failed"):
        return "ignored"
    async with SessionLocal() as s:
        # Waits for the dispatcher if it is still saving this row.
        row = await s.scalar(
            select(Outbox)
            .where(
                Outbox.hospital_id == HOSPITAL_ID,
                Outbox.channel == "whatsapp",
                or_(Outbox.id == ours, Outbox.provider_message_id == theirs),
            )
            .limit(1)
            .with_for_update()
        )
        if row is None:  # for example a test message sent from Meta's dashboard
            errors = status.get("errors")
            if new == "failed" and isinstance(errors, list) and errors:
                return f"unknown message, {error_text(errors[0])}"
            return "unknown message"
        if row.status not in RANK or RANK[row.status] >= RANK.get(new, RANK["delivered"]):
            return "nothing new"
        patient = await s.get(Patient, row.patient_id) if row.patient_id else None
        if new == "failed":
            errors = status.get("errors")
            why = error_text(errors[0] if isinstance(errors, list) and errors else None)
            address = str(status.get("recipient_id") or "") or row.to_address
            why = f"Meta did not deliver it, {why}; sent by SMS instead"
            events = await _fall_back_to_sms(s, row, patient, address, why)
        else:
            await _show_in_thread(s, row, patient, new)
            row.status, row.last_error, row.to_address = new, None, None
            row.sent_at = row.sent_at or datetime.now(UTC)
            events = [_outbox_sent(row, new)]
        await s.commit()
    await _publish(events)
    return "saved"


async def run_forever() -> None:
    while True:
        try:
            await deliver_pending()
        except Exception as exc:  # noqa: BLE001 - the dispatcher must never die
            log.warning("outbox delivery failed: %s", exc)
        await asyncio.sleep(POLL_S)
