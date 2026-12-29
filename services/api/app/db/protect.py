"""Brings rows from before ``PII_KEY`` up to date: ``python -m app.db.protect``, on every start.

It encrypts plain values, and it renews the hashes and the search codes with the private key.
Without a key it only makes missing search codes. The second time there is nothing left to do.
``journey_event`` is append-only: what is already in it stays as it was written, and only new
events are encrypted.
"""

from __future__ import annotations

import asyncio
import logging

from anshin_core.identity.hashing import with_private_key
from sqlalchemy import (
    Column,
    ColumnElement,
    Table,
    Text,
    func,
    not_,
    or_,
    select,
    type_coerce,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from .crypto import MARK, PREFIX, SealedJSON, SealedText, key_id
from .models import Base, ChannelIdentity, JourneyEvent, Patient, SimMessage
from .session import SessionLocal, engine

log = logging.getLogger("anshin.protect")


def _sealed(table: Table) -> list[Column]:
    return [c for c in table.c if isinstance(c.type, SealedText | SealedJSON)]


def _still_plain(table: Table) -> ColumnElement[bool]:
    """At least one value of the row is not encrypted."""
    tests = [
        (
            not_(type_coerce(c, JSONB).has_key(MARK))
            if isinstance(c.type, SealedJSON)
            else not_(type_coerce(c, Text).startswith(PREFIX))
        )
        for c in _sealed(table)
    ]
    return or_(*tests)


async def _encrypt_values(s: AsyncSession) -> int:
    done = 0
    for table in Base.metadata.sorted_tables:
        sealed = _sealed(table)
        if not sealed or table is JourneyEvent.__table__:
            continue
        rows = (await s.execute(select(table.c.id, *sealed).where(_still_plain(table)))).all()
        for row in rows:  # read as it is, written encrypted
            values = {c: row._mapping[c] for c in sealed}
            if "updated_at" in table.c:  # nothing happened to the journey
                values[table.c.updated_at] = table.c.updated_at
            await s.execute(update(table).where(table.c.id == row.id).values(values))
        done += len(rows)
    return done


async def _renew_codes(s: AsyncSession) -> int:
    old = or_(Patient.key_id.is_distinct_from(key_id()), Patient.codes == [])
    rows = (await s.scalars(select(Patient).where(old))).all()
    for p in rows:
        p.renew_codes()
    await s.flush()
    return len(rows)


async def _renew_hashes(s: AsyncSession) -> int:
    rows = (await s.scalars(select(ChannelIdentity).where(ChannelIdentity.key_id.is_(None)))).all()
    for old in rows:
        value_hash = with_private_key(old.value_hash)
        same = await s.scalar(
            select(ChannelIdentity).where(
                ChannelIdentity.hospital_id == old.hospital_id,
                ChannelIdentity.kind == old.kind,
                ChannelIdentity.value_hash == value_hash,
            )
        )
        if same is None:
            old.value_hash, old.key_id = value_hash, key_id()
        else:  # the key was away for a while, and the number wrote again in that time
            if same.patient_id is None:
                same.patient_id, same.verified_at = old.patient_id, old.verified_at
            await s.execute(
                update(SimMessage)
                .where(SimMessage.identity_id == old.id)
                .values(identity_id=same.id)
            )
            await s.delete(old)
        await s.flush()
    return len(rows)


async def protect() -> None:
    async with SessionLocal() as s:
        other = await s.scalar(
            select(func.count())
            .select_from(Patient)
            .where(Patient.key_id.is_not(None), Patient.key_id.is_distinct_from(key_id()))
        )
        if other:  # new codes would be made from values that nobody can read
            log.error("PII_KEY is not the key of this database: %s patients are unreadable", other)
            return
        codes = await _renew_codes(s)
        if key_id() is None:
            await s.commit()
            print("[protect] Key not set: PII. Patient data is stored as plain text")
            return
        values = await _encrypt_values(s)
        hashes = await _renew_hashes(s)
        await s.commit()
        events = await s.scalar(
            select(func.count())
            .select_from(JourneyEvent)
            .where(_still_plain(JourneyEvent.__table__))
        )
    print(
        f"[protect] encrypted {values} rows, renewed {hashes} hashes and {codes} search codes; "
        f"{events} older events stay plain (append-only)"
    )


async def main() -> None:
    try:
        await protect()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
