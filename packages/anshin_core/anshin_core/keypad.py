"""Keypad fallback when speech to text fails (failure table row 1, A4.1).

When speech to text times out or fails (Sarvam, one STT path), the caller hears a keypad
prompt built from what Anshin last offered: "Press 1 if Friday at 11 works, or 2 for
another time". Code builds the prompt and moves through the offered slots; pressing 1
becomes an ordinary caller turn for the LLM, which still has to *propose* ``book_slot``
(guards decide, as always). With nothing offered yet, the prompt asks the caller to try
again or press 0 for a person. An escalated caller is never offered a slot: they hear the
fixed waiting line instead (C-04).
"""

from __future__ import annotations

from typing import Any

from .handoff.waiting import next_waiting_line
from .journey.states import JourneyState
from .prompts import load_holding_line
from .tools.context import CallContext


def current_offer(ctx: CallContext) -> dict[str, Any] | None:
    if 0 <= ctx.offer_index < len(ctx.offered):
        return ctx.offered[ctx.offer_index]
    return None


def remember_offers(ctx: CallContext, result: dict[str, Any] | None) -> None:
    """Keep the options of a successful check_slots so the keypad can offer them."""
    options = (result or {}).get("options") or []
    if options:
        ctx.offered = list(options)
        ctx.offer_index = 0


def keypad_prompt(ctx: CallContext) -> str:
    """The line to speak after STT failed. Opens the keypad for digits 1 and 2."""
    if ctx.journey.state is JourneyState.ESCALATED:
        ctx.keypad_open = False
        return next_waiting_line(ctx)
    if ctx.code_pending and ctx.keypad:
        return load_holding_line("keypad_code", ctx.lang)
    ctx.keypad_open = True
    offer = current_offer(ctx)
    if offer is None:
        return load_holding_line("keypad_person", ctx.lang)
    option = offer["label"]
    if offer.get("doctor"):
        option = f"{option}, {offer['doctor']}"
    return load_holding_line("keypad_offer", ctx.lang).format(option=option)


def typed_code_text(digits: str) -> str:
    """A code typed on the keypad, written as the caller's turn for the LLM."""
    return f"(The caller typed the code from the SMS on the keypad: {digits})"


def keypad_accept_text(ctx: CallContext) -> str | None:
    """What pressing 1 means, written as the caller's turn for the LLM."""
    offer = current_offer(ctx)
    if offer is None:
        return None
    return (
        f"(The caller cannot be heard and pressed 1 on the keypad: yes, {offer['label']} "
        f"with {offer.get('doctor') or 'the doctor'} works, slot_id {offer['slot_id']}. "
        "Go ahead with it (book, or move the appointment there) if everything is in place, "
        "and keep the reply short.)"
    )
