"""Outbox dispatcher (J4.2): delivers every outgoing update, with SMS as the WhatsApp fallback.

Every second it takes a batch of ``pending`` rows (``FOR UPDATE SKIP LOCKED``, so two api
workers never take the same row):

- **WhatsApp**: delivered into the simulated thread (a ``sim_message`` with ``outbox_id``,
  which the simulator renders as a card). Row ``delivered``; publishes ``whatsapp.message``
  and ``outbox.sent``.
- **WhatsApp not delivered** (failure toggle ``whatsapp``): row ``failed``, the thread shows
  the card as not delivered, and one SMS row is queued with ``fallback_of`` = that row.
- **SMS**: sent through the SMS mock (``SMS_BASE_URL``) and shown in the thread as an SMS.
  Row ``sent``; publishes ``outbox.sent`` with ``fallback_of``. A failed send stays
  ``pending`` and is retried on the next poll; after ``MAX_ATTEMPTS`` the row is ``failed``.

No duplicates:
- the SMS row's idempotency key is ``<WhatsApp key>:sms`` (unique, ON CONFLICT DO NOTHING);
- a WhatsApp row that fell back is never picked again, even after the toggle goes off;
- the SMS mock ignores a repeat of the same ``ref`` (the row id), so an api crash between
  sending and committing cannot send the SMS twice.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime

import httpx
from anshin_core.journey.states import Channel
from anshin_core.models import Event
from anshin_core.resilience import chaos
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Outbox, Patient, SimMessage
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, get_redis, settings
from .masking import mask_phone

log = logging.getLogger("anshin.outbox")
POLL_S = 1.0
BATCH = 20
MAX_ATTEMPTS = 3  # SMS sends before the row is marked failed
WHATSAPP_DOWN = "WhatsApp not delivered (failure toggle 'whatsapp'); sent by SMS instead"


def _envelope(row: Outbox) -> dict:
    return {
        "hospital_id": row.hospital_id,
        "journey_id": row.journey_id,
        "channel": Channel(row.channel),
        "actor": "system",
    }


def _outbox_sent(row: Outbox, status: str) -> Event:
    return Event(
        type="outbox.sent",
        payload={
            "outbox_id": row.id,
            "channel": row.channel,
            "status": status,
            "fallback_of": row.fallback_of,
        },
        **_envelope(row),
    )


def _whatsapp_message(row: Outbox, patient: Patient, status: str) -> Event:
    return Event(
        type="whatsapp.message",
        payload={
            "direction": "out",
            "thread": mask_phone(patient.phone),
            "body": row.body,
            "status": status,
        },
        **_envelope(row),
    )


def _show_in_thread(s: AsyncSession, row: Outbox, patient: Patient, status: str) -> None:
    """The simulated phone's view: a card (WhatsApp) or a plain SMS in the patient's thread."""
    s.add(
        SimMessage(
            hospital_id=row.hospital_id,
            patient_id=patient.id,
            channel=row.channel,
            direction="out",
            body=row.body,
            status=status,
            outbox_id=row.id,
        )
    )


def _deliver_whatsapp(s: AsyncSession, row: Outbox, patient: Patient) -> list[Event]:
    _show_in_thread(s, row, patient, "delivered")
    row.status, row.sent_at = "delivered", datetime.now(UTC)
    return [_whatsapp_message(row, patient, "delivered"), _outbox_sent(row, "sent")]


async def _fall_back_to_sms(s: AsyncSession, row: Outbox, patient: Patient) -> list[Event]:
    """WhatsApp did not deliver: mark the row failed and queue the same update by SMS, once."""
    _show_in_thread(s, row, patient, "failed")
    row.status, row.last_error = "failed", WHATSAPP_DOWN
    await s.execute(
        insert(Outbox)
        .values(
            id=f"obx_{secrets.token_hex(5)}",
            hospital_id=row.hospital_id,
            journey_id=row.journey_id,
            patient_id=row.patient_id,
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
    return [_whatsapp_message(row, patient, "failed"), _outbox_sent(row, "failed")]


async def _send_sms(
    s: AsyncSession, client: httpx.AsyncClient, row: Outbox, patient: Patient
) -> list[Event]:
    if not patient.phone:
        row.status, row.last_error = "failed", "no phone number for SMS"
        return [_outbox_sent(row, "failed")]
    try:
        r = await client.post(
            f"{settings.sms_base_url.rstrip('/')}/send",
            json={"to": patient.phone, "body": row.body, "ref": row.id},
        )
        r.raise_for_status()
    except httpx.HTTPError as exc:
        row.last_error = f"SMS send failed ({type(exc).__name__}), attempt {row.attempts}"
        if row.attempts < MAX_ATTEMPTS:
            return []  # stays pending: retried on the next poll
        row.status = "failed"
        return [_outbox_sent(row, "failed")]
    _show_in_thread(s, row, patient, "sent")
    row.status, row.sent_at, row.last_error = "sent", datetime.now(UTC), None
    return [_outbox_sent(row, "sent")]


async def deliver_pending() -> int:
    """Handle one batch. Returns how many rows were taken (delivered, sent, retried or failed)."""
    whatsapp_down = await chaos.is_failing(get_redis(), chaos.FailureFlag.WHATSAPP)
    events: list[Event] = []
    async with SessionLocal() as s:
        rows = (
            await s.scalars(
                select(Outbox)
                .where(Outbox.hospital_id == HOSPITAL_ID, Outbox.status == "pending")
                .order_by(Outbox.created_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        ).all()
        if not rows:
            return 0
        # Same timeout the engine uses for every mock call (tools/common.http).
        async with httpx.AsyncClient(timeout=settings.fhir_timeout_ms / 1000) as client:
            for row in rows:
                row.attempts = (row.attempts or 0) + 1
                patient = await s.get(Patient, row.patient_id) if row.patient_id else None
                if patient is None:
                    row.status, row.last_error = "failed", "no recipient"
                elif row.channel == "sms":
                    events += await _send_sms(s, client, row, patient)
                elif whatsapp_down:
                    events += await _fall_back_to_sms(s, row, patient)
                else:
                    events += _deliver_whatsapp(s, row, patient)
        await s.commit()
    from .ws.hub import hub  # imported late: the hub imports the db layer too

    for e in events:
        await hub.publish(e)
    return len(rows)


async def run_forever() -> None:
    while True:
        try:
            await deliver_pending()
        except Exception as exc:  # noqa: BLE001 - the dispatcher must never die
            log.warning("outbox delivery failed: %s", exc)
        await asyncio.sleep(POLL_S)
