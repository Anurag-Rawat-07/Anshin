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
from typing import TYPE_CHECKING

from ..journey.machine import allowed_tools
from ..journey.states import Channel
from . import DIR, load_prompt, load_state_prompt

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
    else:
        lines.append("Not verified yet in this call.")
    return lines


def _today():
    from ..tools.common import now_ist

    return now_ist().date()


async def build_system_prompt(ctx: CallContext) -> str:
    from ..tools.common import now_ist

    hospital = "the hospital"
    if ctx.store is not None:
        hospital = await ctx.store.hospital_name(ctx.hospital_id)
    now = now_ist()
    tomorrow = now + timedelta(days=1)
    state = ctx.journey.state
    facts = [
        f"Now: {now:%A %d %B %Y, %H:%M} hospital time (IST). Today is {now:%Y-%m-%d}; "
        f"tomorrow is {tomorrow:%A} {tomorrow:%Y-%m-%d}.",
        CHANNEL_NOTE.get(ctx.channel, CHANNEL_NOTE[Channel.WHATSAPP]),
        *await _caller_facts(ctx),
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
