"""Outbox dispatcher, WhatsApp delivery part (pulled forward from J4.2 for J1.4 / M1).

Every second: pick ``pending`` WhatsApp rows (``FOR UPDATE SKIP LOCKED``, so two api
workers never deliver the same row), deliver them into the simulated WhatsApp thread
(a ``sim_message`` row with ``outbox_id``, which the simulator renders as a card), mark the
row ``delivered`` and publish ``whatsapp.message`` + ``outbox.sent``.

Not here yet (J4.2): the SMS fallback. While the chaos flag ``whatsapp`` is on, rows stay
``pending`` (nothing is lost, nothing is sent twice) until J4.2 adds the SMS path.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from anshin_core.journey.states import Channel
from anshin_core.models import Event
from anshin_core.resilience import chaos
from sqlalchemy import select

from .db.models import Outbox, Patient, SimMessage
from .db.session import SessionLocal
from .deps import HOSPITAL_ID, get_redis
from .masking import mask_phone

log = logging.getLogger("anshin.outbox")
POLL_S = 1.0
BATCH = 20


async def deliver_pending() -> int:
    """Deliver one batch. Returns how many rows were delivered."""
    if await chaos.is_failing(get_redis(), chaos.FailureFlag.WHATSAPP):
        return 0  # J4.2: SMS fallback
    events: list[Event] = []
    async with SessionLocal() as s:
        rows = (
            await s.scalars(
                select(Outbox)
                .where(
                    Outbox.hospital_id == HOSPITAL_ID,
                    Outbox.status == "pending",
                    Outbox.channel == "whatsapp",
                )
                .order_by(Outbox.created_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for row in rows:
            row.attempts = (row.attempts or 0) + 1
            patient = await s.get(Patient, row.patient_id) if row.patient_id else None
            if patient is None:
                row.status, row.last_error = "failed", "no recipient"
                continue
            s.add(
                SimMessage(
                    hospital_id=row.hospital_id,
                    patient_id=patient.id,
                    channel="whatsapp",
                    direction="out",
                    body=row.body,
                    status="delivered",
                    outbox_id=row.id,
                )
            )
            row.status, row.sent_at = "delivered", datetime.now(UTC)
            common = {
                "hospital_id": row.hospital_id,
                "journey_id": row.journey_id,
                "channel": Channel.WHATSAPP,
                "actor": "system",
            }
            events += [
                Event(
                    type="whatsapp.message",
                    payload={
                        "direction": "out",
                        "thread": mask_phone(patient.phone),
                        "body": row.body,
                        "status": "delivered",
                    },
                    **common,
                ),
                Event(
                    type="outbox.sent",
                    payload={
                        "outbox_id": row.id,
                        "channel": "whatsapp",
                        "status": "sent",
                        "fallback_of": None,
                    },
                    **common,
                ),
            ]
        await s.commit()
    from .ws.hub import hub  # imported late: the hub imports the db layer too

    for e in events:
        await hub.publish(e)
    return len(events) // 2


async def run_forever() -> None:
    while True:
        try:
            await deliver_pending()
        except Exception as exc:  # noqa: BLE001 - the dispatcher must never die
            log.warning("outbox delivery failed: %s", exc)
        await asyncio.sleep(POLL_S)
