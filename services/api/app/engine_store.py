"""``anshin_core.store.EngineStore`` on the api's SQLAlchemy models.

Each method uses its own short session, so a tool's write is committed even if the turn
fails later (a callback ticket must survive a crash in the reply).
"""

from __future__ import annotations

import secrets
from datetime import UTC, date, datetime
from typing import Any

from anshin_core.handoff.ladder import on_ladder
from anshin_core.journey.machine import JourneySnapshot
from anshin_core.journey.states import JourneyState, Urgency
from anshin_core.rag.retrieve import Passage
from anshin_core.store import (
    FamilyLinkRecord,
    HistoryLine,
    IdentityRecord,
    OutboxRow,
    PatientRecord,
)
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from .db.crypto import search_codes
from .db.models import (
    Call,
    CallbackTicket,
    ChannelIdentity,
    Escalation,
    FamilyLink,
    Hospital,
    Journey,
    JourneyEvent,
    Outbox,
    Patient,
    SimMessage,
)
from .db.session import SessionLocal
from .handoff_cases import URGENT, clean_number, known_number, urgent_case_of, urgent_ticket

MAX_FOUND = 10


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def _patient(p: Patient) -> PatientRecord:
    return PatientRecord(
        id=p.id,
        name=p.name,
        dob=p.dob,
        gender=p.gender,
        phone=p.phone,
        abha_number=p.abha_number,
        preferred_lang=p.preferred_lang,
    )


def _snapshot(j: Journey) -> JourneySnapshot:
    return JourneySnapshot(
        journey_id=j.id,
        state=JourneyState(j.state),
        urgency=Urgency(j.urgency),
        version=j.version,
        lang=j.lang,
    )


class SqlEngineStore:
    async def hospital_name(self, hospital_id: str) -> str:
        async with SessionLocal() as s:
            h = await s.get(Hospital, hospital_id)
            return h.name if h else "the hospital"

    async def identity(self, hospital_id: str, kind: str, value_hash: str) -> IdentityRecord | None:
        async with SessionLocal() as s:
            row = await s.scalar(
                select(ChannelIdentity).where(
                    ChannelIdentity.hospital_id == hospital_id,
                    ChannelIdentity.kind == kind,
                    ChannelIdentity.value_hash == value_hash,
                )
            )
            return IdentityRecord(row.id, row.patient_id, row.verified_at) if row else None

    async def mark_identity_verified(self, identity_id: str) -> None:
        async with SessionLocal() as s:
            await s.execute(
                update(ChannelIdentity)
                .where(ChannelIdentity.id == identity_id)
                .values(verified_at=datetime.now(UTC))
            )
            await s.commit()

    async def ensure_identity(
        self, hospital_id: str, kind: str, value_hash: str, last4: str
    ) -> IdentityRecord:
        """The row for a number that wrote to us; created without a patient when it is new.
        Only the hash and the last four digits are kept, never the number."""
        async with SessionLocal() as s:
            await s.execute(
                insert(ChannelIdentity)
                .values(
                    id=_new_id("ci"),
                    hospital_id=hospital_id,
                    kind=kind,
                    value_hash=value_hash,
                    last4=last4,
                )
                .on_conflict_do_nothing(index_elements=["hospital_id", "kind", "value_hash"])
            )
            await s.commit()
        row = await self.identity(hospital_id, kind, value_hash)
        assert row is not None
        return row

    async def link_identity(
        self, hospital_id: str, kind: str, value_hash: str, last4: str, patient_id: str
    ) -> IdentityRecord:
        row = await self.ensure_identity(hospital_id, kind, value_hash, last4)
        async with SessionLocal() as s:
            linked = await s.scalar(
                update(ChannelIdentity)
                .where(ChannelIdentity.id == row.id, ChannelIdentity.patient_id.is_(None))
                .values(patient_id=patient_id, verified_at=datetime.now(UTC))
                .returning(ChannelIdentity.id)
            )
            if linked:
                await s.execute(
                    update(SimMessage)
                    .where(SimMessage.identity_id == linked, SimMessage.patient_id.is_(None))
                    .values(patient_id=patient_id)
                )
            await s.commit()
        return await self.identity(hospital_id, kind, value_hash) or row

    async def patient(self, patient_id: str) -> PatientRecord | None:
        async with SessionLocal() as s:
            p = await s.get(Patient, patient_id)
            return _patient(p) if p else None

    async def find_patients(
        self,
        hospital_id: str,
        *,
        name: str | None = None,
        dob: date | None = None,
        abha_number: str | None = None,
        phone: str | None = None,
    ) -> list[PatientRecord]:
        # The values are encrypted. With another filter there are few rows left, and a part of
        # the name is enough; on its own the name is compared by whole words.
        codes = search_codes(dob=dob, abha_number=abha_number, phone=phone)
        part = (name or "").strip().casefold() if codes else ""
        codes = codes or search_codes(name=name)
        if (name or dob or abha_number or phone) and not codes:
            return []  # for example an ABHA number without any digit
        q = select(Patient).where(Patient.hospital_id == hospital_id, Patient.codes.contains(codes))
        async with SessionLocal() as s:
            rows = await s.scalars(q if part else q.limit(MAX_FOUND))
            return [_patient(p) for p in rows if part in p.name.casefold()][:MAX_FOUND]

    async def save_abha(self, patient_id: str, abha_number: str) -> None:
        async with SessionLocal() as s:
            patient = await s.get_one(Patient, patient_id)
            patient.abha_number = abha_number
            await s.commit()

    async def family_links(self, caller_patient_id: str) -> list[FamilyLinkRecord]:
        async with SessionLocal() as s:
            rows = await s.scalars(
                select(FamilyLink).where(FamilyLink.caller_patient_id == caller_patient_id)
            )
            return [
                FamilyLinkRecord(
                    r.caller_patient_id, r.patient_id, r.relation, r.can_book, r.reports_consent
                )
                for r in rows.all()
            ]

    async def open_journey(self, hospital_id: str, patient_id: str) -> JourneySnapshot | None:
        async with SessionLocal() as s:
            j = await s.scalar(
                select(Journey).where(
                    Journey.hospital_id == hospital_id,
                    Journey.patient_id == patient_id,
                    Journey.is_active,
                )
            )
            return _snapshot(j) if j else None

    async def get_journey(self, journey_id: str) -> JourneySnapshot | None:
        async with SessionLocal() as s:
            j = await s.get(Journey, journey_id)
            return _snapshot(j) if j else None

    async def create_journey(
        self, hospital_id: str, patient_id: str, lang: str | None
    ) -> JourneySnapshot:
        async with SessionLocal() as s:
            j = Journey(
                id=_new_id("jrn"),
                hospital_id=hospital_id,
                patient_id=patient_id,
                state=JourneyState.VERIFY_CALLER.value,
                urgency=Urgency.LOW.value,
                version=1,
                is_active=True,
                lang=lang,
            )
            s.add(j)
            await s.commit()
            return _snapshot(j)

    async def save_journey(self, snap: JourneySnapshot, expected_version: int) -> bool:
        async with SessionLocal() as s:
            res = await s.execute(
                update(Journey)
                .where(Journey.id == snap.journey_id, Journey.version == expected_version)
                .values(
                    state=snap.state.value,
                    urgency=snap.urgency.value,
                    version=snap.version,
                    lang=snap.lang,
                )
            )
            await s.commit()
            return res.rowcount == 1

    async def create_callback(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        reason: str,
        details: str,
        due_at: datetime,
        phone: str | None = None,
    ) -> str:
        async with SessionLocal() as s:
            if call_id and reason.startswith(URGENT):
                case = await urgent_case_of(s, call_id)
                if case is not None:  # the ladder opens the same one (B-07)
                    ticket_id = await urgent_ticket(s, case, reason, details, due_at)
                    await s.commit()
                    return ticket_id
            t = CallbackTicket(
                id=_new_id("cb"),
                hospital_id=hospital_id,
                journey_id=journey_id,
                call_id=call_id,
                reason=reason,
                details=details,
                status="open",
                due_at=due_at,
                phone=clean_number(phone) or await known_number(s, call_id),
            )
            s.add(t)
            await s.commit()
            return t.id

    async def create_escalation(
        self,
        hospital_id: str,
        journey_id: str | None,
        call_id: str | None,
        urgency: str,
        target: str,
        reason: str,
        summary: dict[str, Any],
        phone: str | None = None,
    ) -> str:
        now = datetime.now(UTC)
        rings = now if on_ladder(target, urgency) else None
        async with SessionLocal() as s:
            if call_id and await s.get(Call, call_id) is None:
                call_id = None  # the row is late or lost: the case matters more than the link
            number = clean_number(phone) or await known_number(s, call_id)
            e = Escalation(
                id=_new_id("esc"),
                hospital_id=hospital_id,
                journey_id=journey_id,
                call_id=call_id,
                urgency=urgency,
                target=target,
                status="open",
                reason=reason,
                summary=summary,
                created_at=now,
                ringing_since=rings,
                next_action_at=rings,  # handoff_ladder.py takes it from here
                caller_number=None if journey_id else number,
                caller_code=next(iter(search_codes(phone=number)), None),
            )
            s.add(e)
            await s.commit()
            return e.id

    async def case_closed(self, escalation_id: str) -> bool:
        async with SessionLocal() as s:
            status = await s.scalar(select(Escalation.status).where(Escalation.id == escalation_id))
            return status == "closed"

    async def enqueue_outbox(self, row: OutboxRow) -> tuple[str, bool]:
        new_id = _new_id("obx")
        async with SessionLocal() as s:
            inserted = await s.scalar(
                insert(Outbox)
                .values(
                    id=new_id,
                    hospital_id=row.hospital_id,
                    journey_id=row.journey_id,
                    patient_id=row.patient_id,
                    channel=row.channel,
                    template=row.template,
                    body=row.body,
                    status="pending",
                    idempotency_key=row.idempotency_key,
                )
                .on_conflict_do_nothing(index_elements=["idempotency_key"])
                .returning(Outbox.id)
            )
            await s.commit()
            if inserted:
                return inserted, True
            existing = await s.scalar(
                select(Outbox.id).where(Outbox.idempotency_key == row.idempotency_key)
            )
            return existing, False

    async def journey_history(self, journey_id: str, limit: int = 10) -> list[HistoryLine]:
        """Caller and agent lines from every channel, from the append-only event log."""
        async with SessionLocal() as s:
            rows = (
                await s.scalars(
                    select(JourneyEvent)
                    .where(
                        JourneyEvent.journey_id == journey_id,
                        JourneyEvent.type.in_(
                            ("turn.transcript", "turn.reply", "whatsapp.message")
                        ),
                    )
                    .order_by(JourneyEvent.seq.desc())
                    .limit(limit)
                )
            ).all()
        out = []
        for r in reversed(rows):
            text = (r.payload or {}).get("text") or (r.payload or {}).get("body") or ""
            if r.type == "whatsapp.message":
                speaker = "caller" if r.payload.get("direction") == "in" else "agent"
            else:
                speaker = "caller" if r.type == "turn.transcript" else "agent"
            if text.strip():
                out.append(HistoryLine(r.created_at, r.channel, speaker, text.strip(), r.call_id))
        return out

    async def search_docs(
        self, hospital_id: str, query: str, lang: str, k: int = 2, min_score: float = 0.8
    ) -> list[Passage]:
        from .rag import search  # the embedding model lives in the api process

        return await search(hospital_id, query, lang, k=k, min_score=min_score)
