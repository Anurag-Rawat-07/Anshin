"""Outbox pattern: outgoing WhatsApp/SMS go through the ``outbox`` table.

Rows are written in the same transaction as the journey change, then a worker delivers
them. Unique ``idempotency_key`` -> nothing is sent twice; rows stay ``pending`` until
delivered -> nothing is lost. WhatsApp undelivered -> a new SMS row with ``fallback_of``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

OutboxChannel = Literal["whatsapp", "sms"]
OutboxStatus = Literal["pending", "sent", "delivered", "read", "failed", "fallback"]


class OutboxMessage(BaseModel):
    hospital_id: str
    journey_id: str | None
    patient_id: str | None  # recipient; the number is looked up at delivery
    channel: OutboxChannel
    template: str
    body: str
    idempotency_key: str


async def enqueue(store, msg: OutboxMessage) -> tuple[str, bool]:
    """Insert the row unless its idempotency key exists. Returns ``(outbox_id, created)``.

    Goes through ``EngineStore.enqueue_outbox`` (api: INSERT ... ON CONFLICT DO NOTHING).
    """
    from ..store import OutboxRow

    return await store.enqueue_outbox(OutboxRow(**msg.model_dump()))


# Delivery lives in the api (it owns the database): services/api/app/outbox_dispatcher.py.
