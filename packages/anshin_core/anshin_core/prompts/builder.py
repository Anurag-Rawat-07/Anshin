"""Builds the system prompt for one LLM round (A1.4).

  rules (system.md, English for every language)
  + language and tone (language.<kn|hi|en>.md)
  + "Right now": date, channel, caller, verification, journey state, allowed tools
  + the goal for the current journey state (per_state/<STATE>.md)

Names are only given once the caller is verified; before that the model sees patient ids
and how the caller is related, so nothing personal is said to an unverified caller.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from ..journey.machine import allowed_tools
from ..journey.states import Channel
from . import DIR, load_holding_line, load_prompt, load_state_prompt

if TYPE_CHECKING:
    from ..tools.context import CallContext

CHANNEL_NOTE = {
    Channel.VOICE: (
        "This is a phone call. Your words are spoken aloud: no lists, no emoji, no "
        "markdown, no symbols. One or two short sentences per reply."
    ),
    Channel.WHATSAPP: (
        "This is a WhatsApp chat. Short messages. You may put each option on its own "
        "line. No markdown (no *, #, or tables)."
    ),
}


async def _caller_facts(ctx: CallContext) -> list[str]:
    lines = []
    if not ctx.caller_known:
        lines.append("The caller's number is not on record (unknown number).")
    else:
        others = {pid: rel for pid, rel in ctx.relations.items() if rel != "self"}
        lines.append("The caller's number is on record (a registered patient).")
        for pid, rel in others.items():
            can = "may book for them" if pid in ctx.can_book_for else "may NOT book for them"
            lines.append(f"Linked family member: the caller is their {rel}; {can}.")
        if not ctx.caller_verified:
            lines.append(
                "Names and ids are withheld until the caller is verified: do not guess a name."
            )
    if ctx.caller_verified and ctx.patient_id:
        who = "the patient"
        if ctx.store is not None and (p := await ctx.store.patient(ctx.patient_id)):
            age = f", {p.age(_today())} years" if p.dob else ""
            who = f"{p.first_name} ({p.gender or 'gender not recorded'}{age})"
        rel = ctx.relations.get(ctx.patient_id, "")
        caller = f"the caller is their {rel}" if rel and rel != "self" else "the caller"
        lines.append(
            f"Verified in this call. The patient is {who}; {caller}. Call them by first "
            f"name. Their patient_id `{ctx.patient_id}` is for tool calls only: never say it."
        )
        if ctx.caller_patient_id and ctx.caller_patient_id != ctx.patient_id:
            lines.append(
                f"The caller's own patient_id is `{ctx.caller_patient_id}`: use it only when they "
                "ask about their own test report. Never say it."
            )
        if ctx.calls_again:
            lines.append(
                "The last call stopped in the middle. In your first reply after the date of birth, "
                "say in one short sentence where you stopped (what the visit is for, the doctor). "
                "Do not ask for it again. If you had offered times, or they had said a day, call "
                "check_slots for the same again now and offer the times: they can have changed."
            )
        lines.extend(await _visits_facts(ctx, ctx.patient_id))
        if earlier := await _earlier_on_journey(ctx):
            lines.append(earlier)
    else:
        lines.append("Not verified yet in this call.")
        if ctx.calls_again:
            lines.append(
                f'The call opened with your words: "{load_holding_line("greeting_again", "en")}" '
                "Do not ask if they are new or were here before. Ask only for the date of birth "
                "and call `verify_caller`. If they say that they call about something else or "
                "are somebody else, help with that."
            )
        elif ctx.channel is Channel.VOICE:
            lines.append(
                "The call opened with your question: "
                f'"{load_holding_line("greeting", "en")}" The caller\'s first words may be the '
                "answer to it."
            )
        if ctx.caller_phone or ctx.caller_known:
            lines.append(
                "Phone number for a new patient: already known (the number the caller is using "
                "now). Do not ask for one, also not when they register a family member."
            )
        else:
            lines.append("Phone number for a new patient: not known. Ask for all ten digits.")
        if ctx.pending_registration:
            lines.append(_registration_fact(ctx.pending_registration))
    return lines


def _registration_fact(pending: dict[str, Any]) -> str:
    d = pending["details"]
    who = f"A new patient is NOT saved yet: {d['name']}, born {d['dob']}."
    if pending.get("otp_id"):
        return (
            f"{who} The caller agreed to these details, and a 6-digit code was sent to their "
            "phone. When they give the code, call register_patient with code and no other field. "
            "If it did not arrive, call it with resend true. If they correct a detail, call it "
            "with the corrected field."
        )
    return (
        f"{who} These details were read back to the caller. If the caller's last message says "
        "they are right, call register_patient with confirm true now. If it corrects a detail, "
        "call it with the corrected field. If it only talks about something else (a doctor, a "
        "time), that is not a yes: ask once more if the details are right."
    )


async def _visits_facts(ctx: CallContext, patient_id: str) -> list[str]:
    """Upcoming appointments and the last visit from FHIR, so rescheduling or a token question
    works in a new session or on another channel without asking again, and a patient who comes
    back is offered the doctor they know (ids for tool calls only)."""
    from ..tools import fhir
    from ..tools.common import spoken_label

    try:
        past, coming = fhir.split_by_now(await fhir.appointments(ctx, patient_id))
    except Exception:  # noqa: BLE001 - a fact we can't load is left out, never invented
        return ["Upcoming appointments: could not be loaded right now."]
    doctors = {d["id"]: d for d in await _doctors(ctx)}

    def visit(a: dict[str, Any]) -> str:
        d = doctors.get(a["practitioner_id"])
        who = f" with {d['name']}, {d['department']} (`{d['id']}`)" if d else ""
        return f"{spoken_label(a['start'], 'en')}{who}"

    if not coming:
        facts = ["Upcoming appointments: none booked."]
    else:
        items = "; ".join(f"`{a['id']}` {visit(a)}" for a in coming[:3])
        facts = [
            f"Upcoming appointments (appointment_id for tools only): {items}. To move one, call "
            "check_slots with its practitioner_id: the doctor stays the same."
        ]
    if past:
        facts.append(
            f"Last visit: {visit(past[-1])}. For a new visit, offer this doctor first and call "
            "check_slots with that practitioner_id if they agree."
        )
    return facts


HISTORY_LINES = 8
_DOCTORS: dict[str, tuple[float, list[dict[str, Any]]]] = {}  # FHIR base url -> (loaded at, them)
DOCTORS_TTL_S = 10  # short: a clinic can upload its own doctors


async def _earlier_on_journey(ctx: CallContext) -> str | None:
    """What was said on this journey in *other* calls and chats, so a caller who moves
    from a call to WhatsApp (or back) is not asked the same things again."""
    if ctx.store is None or not ctx.journey_persisted:
        return None
    try:
        lines = await ctx.store.journey_history(ctx.journey.journey_id, limit=30)
    except Exception:  # noqa: BLE001 - optional context
        return None
    here = {str(m.content).strip() for m in ctx.history if m.content}
    lines = [
        h for h in lines if not (ctx.call_id and h.call_id == ctx.call_id) and h.text not in here
    ][-HISTORY_LINES:]
    if not lines:
        return None
    from ..tools.common import now_ist

    tz = now_ist().tzinfo
    rows = [
        f"  - [{h.channel}, {h.ts.astimezone(tz):%d %b %H:%M}] {h.speaker}: {h.text[:200]}"
        for h in lines
    ]
    return (
        "Earlier on this journey, in other calls or chats (oldest first). Continue from "
        "here; do not ask again for what was already answered:\n" + "\n".join(rows)
    )


async def _doctors(ctx: CallContext) -> list[dict[str, Any]]:
    """The hospital's doctors from FHIR (cached). Empty if they cannot be loaded."""
    import time

    from ..config import get_settings
    from ..tools import fhir

    key = get_settings().fhir_base_url
    cached = _DOCTORS.get(key)
    if cached and time.monotonic() - cached[0] < DOCTORS_TTL_S:
        return cached[1]
    try:
        docs = await fhir.practitioners(ctx)
    except Exception:  # noqa: BLE001 - optional context
        return []
    if docs:
        _DOCTORS[key] = (time.monotonic(), docs)
    return docs


async def _doctors_fact(ctx: CallContext) -> str | None:
    """So 'Dr Patil' maps to the right department instead of a guess."""
    docs = await _doctors(ctx)
    if not docs:
        return None
    return (
        "Doctors (practitioner_id for tools): "
        + "; ".join(f"{d['name']}, {d['department']} (`{d['id']}`)" for d in docs)
        + "."
    )


def _today():
    from ..tools.common import now_ist

    return now_ist().date()


RELATIVE_DAYS = {0: "today", 1: "tomorrow", 2: "day after tomorrow"}


def calendar_line(today, days: int = 8) -> str:
    """The next days with their dates, written by code so the model never does date
    arithmetic ("day after tomorrow", "this Friday" -> look the date up here)."""
    parts = []
    for i in range(days):
        d = today + timedelta(days=i)
        rel = f" ({RELATIVE_DAYS[i]})" if i in RELATIVE_DAYS else ""
        parts.append(f"{d:%a} {d:%Y-%m-%d}{rel}")
    return "Calendar (use these dates, never work them out yourself): " + "; ".join(parts) + "."


async def build_system_prompt(ctx: CallContext) -> str:
    from ..tools.common import now_ist

    hospital = "the hospital"
    if ctx.store is not None:
        hospital = await ctx.store.hospital_name(ctx.hospital_id)
    now = now_ist()
    state = ctx.journey.state
    facts = [
        f"Now: {now:%A %d %B %Y, %H:%M} hospital time (IST).",
        calendar_line(now.date()),
        CHANNEL_NOTE.get(ctx.channel, CHANNEL_NOTE[Channel.WHATSAPP]),
        *await _caller_facts(ctx),
        *([d] if (d := await _doctors_fact(ctx)) else []),
        f"Journey state: {state.value}. Tools you may use now: "
        f"{', '.join(sorted(allowed_tools(state)))}.",
    ]
    if ctx.journey.urgency.value != "LOW":
        facts.append(
            f"Urgency is {ctx.journey.urgency.value}: speak slowly and calmly, offer a person."
        )
    rules = (DIR / "system.md").read_text(encoding="utf-8").format(hospital_name=hospital)
    return "\n\n".join(
        [
            rules.strip(),
            load_prompt("language", ctx.lang).strip(),
            "## Right now\n" + "\n".join(f"- {f}" for f in facts),
            "## Goal in this step\n" + load_state_prompt(state.value).strip(),
        ]
    )
