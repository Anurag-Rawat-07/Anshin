"""Outbox pattern: outgoing WhatsApp/SMS go through the ``outbox`` table.

Rows are written in the same transaction as the journey change, then a worker delivers
them. Unique ``idempotency_key`` -> nothing is sent twice; rows stay ``pending`` until
delivered -> nothing is lost. WhatsApp undelivered -> a new SMS row with ``fallback_of``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

OutboxChannel = Literal["whatsapp", "sms"]
OutboxStatus = Literal["pending", "sent", "delivered", "failed", "fallback"]


class OutboxMessage(BaseModel):
    hospital_id: str
    journey_id: str | None
    channel: OutboxChannel
    to_hash: str
    template: str
    body: str
    idempotency_key: str


async def enqueue(session, msg: OutboxMessage) -> str:
    """TODO(jiten): INSERT ... ON CONFLICT (idempotency_key) DO NOTHING; return id."""
    raise NotImplementedError("TODO(jiten): outbox enqueue")


async def deliver_pending(session, redis) -> int:
    """TODO(anurag): pick pending rows (FOR UPDATE SKIP LOCKED), send via WhatsApp
    (simulator when no WHATSAPP_TOKEN), on failure or chaos flag 'whatsapp' enqueue the
    SMS fallback, publish ``outbox.sent``. Return count processed.
    """
    raise NotImplementedError("TODO(anurag): outbox delivery")
