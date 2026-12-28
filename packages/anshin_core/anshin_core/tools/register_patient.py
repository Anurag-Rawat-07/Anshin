"""Register a new patient (C-05). Three steps, and code owns them all.

1. The first call saves nothing. Code reads the details back to the caller itself
   (``ctx.closing_line`` ends the turn), so the LLM cannot skip or reword it.
2. A call with ``confirm`` sends a code to the phone number, but only for the same details and
   only in a *later* caller turn, so the LLM cannot confirm for the caller. A changed detail
   is read back again.
3. A call with the right ``code`` saves. The number is then proven, so it is linked to the
   patient and the next call from it is known.
"""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

import httpx

from ..identity.hashing import hash_identity, last4, normalize_phone
from ..journey.states import Channel
from ..llm.base import ToolSpec
from ..prompts import load_holding_line
from . import fhir
from .codes import check_code, send_code
from .common import MONTHS, ToolError, now_ist, parse_date, store_of
from .context import CallContext
from .create_callback import open_ticket
from .guards import GuardResult, check_state
from .idempotency import idempotency_key
from .verify_caller import MAX_ATTEMPTS

log = logging.getLogger("anshin.register")

HOLDING_LINE = "one_moment"
SELF = "self"
MAX_AGE_YEARS = 120
MAX_CODES = 3  # sent for one registration
# Latin letters only: hospital records use them, so the same person is found again, and a
# name goes into later prompts, so it must not carry anything but a name.
NAME = re.compile(r"[A-Za-z][A-Za-z .'-]{0,59}")

SPEC = ToolSpec(
    name="register_patient",
    description=(
        "Register a patient who has no record yet. First call: give the details; nothing is "
        "saved, and the caller hears them read back. Only after the caller says they are "
        "right, call again with confirm true and no other field: a 6-digit code is then sent "
        "to their phone. When the caller gives the code, call with code and no other field. "
        "If they correct something, call with the corrected field and without confirm."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "description": "the patient's full name, written in English letters",
            },
            "dob": {"type": "string", "description": "date of birth, YYYY-MM-DD"},
            "phone": {
                "type": "string",
                "description": "only if the caller gave a number for the confirmation",
            },
            "relation": {
                "type": "string",
                "description": (
                    "who the caller is to the patient: 'self' if the caller is the patient, "
                    "otherwise for example 'son' or 'wife'"
                ),
            },
            "confirm": {
                "type": "boolean",
                "description": "true only after the caller agreed to the details read back",
            },
            "code": {
                "type": "string",
                "description": "the 6 digits of the code, as the caller gave them",
            },
            "resend": {
                "type": "boolean",
                "description": "true only if the caller says that the code did not arrive",
            },
        },
    },
)

READ_BACK_SENT = (
    "Not saved yet. The details were just read back to the caller. Wait for the answer: if "
    "they agree, call register_patient with confirm true and no other field; if they correct "
    "something, call it with the corrected field."
)
CODE_SENT = (
    "Not saved yet. A 6-digit code was just sent to the caller's phone and the caller was asked "
    "for it. When they give it, call register_patient with code and no other field."
)
CODE_WAITING = (
    "Not saved yet: the code is still missing. Ask the caller for the 6-digit code from the SMS. "
    "If it did not arrive, call register_patient with resend true."
)
ON_RECORD = (
    "This person may already be on record, so they are not registered again. Tell the caller "
    "you may already have their details. Call lookup_patient with the name and date of birth, "
    "then verify_caller with method 'otp', that patient_id and an empty value. If they cannot "
    "get the code, or say it is somebody else, offer a callback."
)


@dataclass(frozen=True)
class Details:
    name: str
    dob: str  # ISO
    phone: str  # digits with the country code
    relation: str = SELF


def _name(value: str) -> str:
    name = re.sub(r"\s+", " ", value or "").strip()
    if not name:
        raise ToolError("Ask for the patient's full name.")
    if not name.isascii():
        raise ToolError(
            "Write the name in English letters as it sounds and call register_patient again "
            "now. Do not ask the caller for this: they hear the name read back."
        )
    if not NAME.fullmatch(name):
        raise ToolError("The name must be letters only. Ask the caller for the name again.")
    return name


def _dob(value: str) -> date:
    if not value:
        raise ToolError("Ask for the patient's date of birth.")
    dob, today = parse_date(value), now_ist().date()
    if dob is None:
        raise ToolError("Could not read that date. Ask for the day, month and year of birth.")
    if dob > today or dob.year < today.year - MAX_AGE_YEARS:
        raise ToolError("That date of birth cannot be right. Ask for it again.")
    return dob


async def _phone(ctx: CallContext, value: str | None) -> str:
    """The number for the confirmation: the one given, else the one the caller uses now."""
    own = ctx.caller_phone
    if not value and own is None and ctx.caller_patient_id:  # a known caller on a voice call
        caller = await store_of(ctx).patient(ctx.caller_patient_id)
        own = caller.phone if caller else None
    digits = normalize_phone(value or own or "")
    if not digits:
        raise ToolError("Ask for a ten-digit phone number for the confirmation.")
    if not 12 <= len(digits) <= 15:
        raise ToolError("That phone number is not complete. Ask for all ten digits again.")
    return digits


async def _details(
    ctx: CallContext, name: str | None, dob: str | None, phone: str | None, relation: str | None
) -> Details:
    """The proposed details. A field left out keeps what was read back before."""
    before = (ctx.pending_registration or {}).get("details") or {}
    who = (relation or before.get("relation") or SELF).strip().lower()
    return Details(
        name=_name(name or before.get("name", "")),
        dob=_dob(dob or before.get("dob", "")).isoformat(),
        phone=await _phone(ctx, phone or before.get("phone")),
        relation=who[:32],
    )


def _words(name: str) -> set[str]:
    return {w for w in re.split(r"[^a-z]+", name.lower()) if len(w) > 1}


async def _refuse_if_on_record(ctx: CallContext, d: Details) -> None:
    """Same date of birth and a matching name ("Lakshmi" / "Lakshmi Murthy"), or the phone."""
    store, new = store_of(ctx), _words(d.name)
    for p in await store.find_patients(ctx.hospital_id, dob=date.fromisoformat(d.dob)):
        old = _words(p.name)
        if new and old and (new <= old or old <= new):
            raise ToolError(ON_RECORD)
    for p in await store.find_patients(ctx.hospital_id, phone=d.phone):
        if d.relation != SELF and p.id == ctx.caller_patient_id:
            continue  # the caller gives their own number for a family member
        raise ToolError(ON_RECORD)


async def guard(
    ctx: CallContext,
    name: str | None = None,
    dob: str | None = None,
    phone: str | None = None,
    relation: str | None = None,
    confirm: bool = False,
    code: str | None = None,
    resend: bool = False,
) -> GuardResult:
    """Real details, and nobody on record already. Checked on every call."""
    state = check_state(ctx, SPEC.name)
    if not state.ok:
        return state
    try:
        details = await _details(ctx, name, dob, phone, relation)
        if details.relation == SELF and ctx.caller_known:
            raise ToolError(
                "This number is already on record. If the caller is that patient, verify them "
                "with the date of birth. If the new patient is somebody else, ask how the "
                "caller is related to them and pass it as relation."
            )
        await _refuse_if_on_record(ctx, details)
    except ToolError as exc:
        return GuardResult.deny(exc.reason)
    return GuardResult(ok=True)


def read_back(ctx: CallContext, d: Details) -> str:
    """The line code says. The phone's last digits only when the caller gave the number."""
    lang = ctx.lang if ctx.lang in MONTHS else "en"
    born = date.fromisoformat(d.dob)
    said = f"{born.day} {MONTHS[lang].split()[born.month - 1]} {born.year}"
    own = normalize_phone(ctx.caller_phone or "")
    if d.phone == own:
        return load_holding_line("register_read_back", lang).format(name=d.name, dob=said)
    line = load_holding_line("register_read_back_phone", lang)
    return line.format(name=d.name, dob=said, last4=_tail(ctx, d.phone))


def _tail(ctx: CallContext, phone: str) -> str:
    """The last four digits; on a call digit by digit, not "four thousand"."""
    return (" " if ctx.channel is Channel.VOICE else "").join(last4(phone))


async def _send_code(ctx: CallContext, pending: dict[str, Any]) -> None:
    """Send the code and let code ask for it. Always raises: nothing is saved yet."""
    if pending.get("sent", 0) >= MAX_CODES:
        raise await _give_up(ctx, pending, f"{MAX_CODES} codes did not arrive")
    phone = pending["details"]["phone"]
    pending["otp_id"] = await send_code(ctx, f"+{phone}", "new patient")
    pending["sent"] = pending.get("sent", 0) + 1
    key = "code_sent_keypad" if ctx.keypad else "code_sent"
    ctx.closing_line = load_holding_line(key, ctx.lang).format(last4=_tail(ctx, phone))
    raise ToolError(CODE_SENT)


async def _check_code(ctx: CallContext, pending: dict[str, Any], code: str) -> None:
    if await check_code(ctx, pending["otp_id"], code) is not None:
        del pending["otp_id"]
        pending["proven"] = True  # if saving fails, the caller does not need a new code
        ctx.verify_attempts = 0
        return
    ctx.verify_attempts += 1
    if ctx.verify_attempts >= MAX_ATTEMPTS:
        raise await _give_up(ctx, pending, "the code was wrong")
    raise ToolError(
        "Not saved: that code is wrong or has expired. Ask the caller to read it once more, "
        "digit by digit."
    )


async def _give_up(ctx: CallContext, pending: dict[str, Any], why: str) -> ToolError:
    """A person calls back: code opens the ticket and says so."""
    d = pending["details"]
    ctx.pending_registration = None
    await open_ticket(
        ctx,
        "new patient could not confirm the phone number",
        f"{d['name'].split()[0]}, phone ending {last4(d['phone'])} ({why})",
        within_minutes=60,
    )
    ctx.closing_line = load_holding_line("front_desk_callback", ctx.lang)
    return ToolError(
        f"The patient is NOT registered: {why}. A callback ticket was opened and the caller was "
        "told that the front desk will call back. Do not try again in this call."
    )


async def _save(ctx: CallContext, d: Details) -> str:
    """POST the patient (conditional create, so the retry cannot make a second one)."""
    key = idempotency_key(
        ctx.hospital_id, SPEC.name, {"name": d.name.lower(), "dob": d.dob, "phone": d.phone}
    )
    why = ""
    for _ in range(2):
        try:
            r = await fhir.create_patient(ctx, d.name, d.dob, f"+{d.phone}", ctx.lang, key)
        except httpx.HTTPError as exc:
            why = type(exc).__name__
            continue
        if r.status_code in (200, 201):
            return r.json()["id"]
        if r.status_code < 500:
            raise ToolError(f"Registration was rejected: {fhir.outcome_text(r)}")
        why = f"HTTP {r.status_code}"
    await open_ticket(
        ctx,
        "new patient could not be registered",
        f"{d.name.split()[0]}, phone ending {last4(d.phone)} ({why})",
        within_minutes=60,
    )
    ctx.closing_line = load_holding_line("front_desk_callback", ctx.lang)
    raise ToolError(
        "The booking system is down. The patient is NOT registered. A callback ticket was "
        "opened and the caller was told that the front desk will call back."
    )


async def _link_number(ctx: CallContext, patient_id: str, phone: str) -> None:
    """Link the number the caller is using now: the network proves that one. If we cannot see
    it (a browser call), link the number that got the code: the caller read the code from it."""
    if ctx.caller_known:
        return
    number = ctx.caller_phone or phone
    store, tail = store_of(ctx), last4(number)
    own = "phone" if ctx.channel is Channel.VOICE else ctx.channel.value
    try:
        for kind in ("whatsapp", "phone"):  # so the other channel knows them too
            row = await store.link_identity(
                ctx.hospital_id, kind, hash_identity(kind, number), tail, patient_id
            )
            if kind == own and row.patient_id == patient_id:
                ctx.caller_identity_id, ctx.caller_known = row.id, True
    except Exception:  # noqa: BLE001 - the patient is saved; the number can be linked later
        log.exception("could not link the number of %s", patient_id)


async def handler(
    ctx: CallContext,
    name: str | None = None,
    dob: str | None = None,
    phone: str | None = None,
    relation: str | None = None,
    confirm: bool = False,
    code: str | None = None,
    resend: bool = False,
) -> dict[str, Any]:
    if ctx.verify_attempts >= MAX_ATTEMPTS:
        raise ToolError("Too many failed attempts in this call. Offer a callback instead.")
    details = await _details(ctx, name, dob, phone, relation)
    pending = ctx.pending_registration
    if pending is None or pending["details"] != asdict(details):  # new, or something changed
        sent = (pending or {}).get("sent", 0)
        ctx.pending_registration = {
            "details": asdict(details),
            "turn": ctx.caller_turns,
            "sent": sent,
        }
        ctx.closing_line = read_back(ctx, details)
        raise ToolError(READ_BACK_SENT)  # a refusal, so the journey does not advance
    if not pending.get("proven"):
        if pending.get("otp_id"):
            if code:
                await _check_code(ctx, pending, code)
            elif resend:
                await _send_code(ctx, pending)
            else:
                raise ToolError(CODE_WAITING)
        elif confirm and pending["turn"] < ctx.caller_turns:
            await _send_code(ctx, pending)
        else:
            ctx.closing_line = read_back(ctx, details)
            raise ToolError(READ_BACK_SENT)

    patient_id = await _save(ctx, details)
    ctx.pending_registration = None
    if details.relation == SELF:
        await _link_number(ctx, patient_id, details.phone)
    # In this call the caller may act for the new patient and nobody else. The code proves the
    # phone, not a date of birth, so what the number could do before (its owner, linked family)
    # must not open.
    ctx.caller_verified, ctx.verify_attempts, ctx.pending_otp = True, 0, None
    ctx.patient_id = patient_id
    ctx.caller_patient_id = patient_id if details.relation == SELF else None
    ctx.can_book_for = frozenset({patient_id})
    ctx.reports_consent_for = frozenset()
    ctx.relations = {patient_id: details.relation}
    return {
        "registered": True,
        "patient_id": patient_id,
        "first_name": details.name.split()[0],
        "caller_relation": details.relation,
    }
