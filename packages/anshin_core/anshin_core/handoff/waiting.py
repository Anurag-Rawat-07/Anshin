"""What a caller hears while they wait for a person (C-04).

Once a journey is ``ESCALATED`` the LLM is silent. Code answers every turn with a fixed,
approved line from ``prompts/holding_lines.yaml`` until staff take over or resolve the case.
"""

from __future__ import annotations

from ..journey.states import Channel, Urgency
from ..llm.base import LLMMessage
from ..prompts import load_holding_line
from ..tools.context import CallContext

WAITING_KEYS = tuple(
    f"{kind}_{n}"
    for kind in ("waiting_nurse_voice", "waiting_nurse_chat", "waiting_person")
    for n in (1, 2)
)


def next_waiting_line(ctx: CallContext) -> str:
    """The next fixed line, recorded in the history."""
    line = waiting_line(ctx)
    ctx.history.append(LLMMessage(role="assistant", content=line))
    return line


def waiting_line(ctx: CallContext) -> str:
    """The next fixed line. The two lines of a kind take turns, so the caller does not hear
    the same sentence twice in a row."""
    if ctx.journey.urgency is Urgency.HIGH:
        voice = ctx.channel is Channel.VOICE
        kind = "waiting_nurse_voice" if voice else "waiting_nurse_chat"
    else:
        kind = "waiting_person"
    first, second = (load_holding_line(f"{kind}_{n}", ctx.lang) for n in (1, 2))
    last = next((m.content for m in reversed(ctx.history) if m.role == "assistant"), None)
    return second if last == first else first
