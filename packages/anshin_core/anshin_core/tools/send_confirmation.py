"""Tool: send_confirmation. Goes through the outbox table so nothing is sent twice or lost."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="send_confirmation",
    description=(
        "Send a WhatsApp update (confirmation, prep instructions, token, reschedule "
        "link). Falls back to SMS."
    ),
    parameters={
        "type": "object",
        "properties": {
            "template": {
                "type": "string",
                "enum": [
                    "booking_confirmed",
                    "prep_instructions",
                    "token_update",
                    "reschedule_link",
                    "callback_created",
                ],
            },
            "appointment_id": {"type": "string"},
        },
        "required": ["template"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): insert an outbox row (events.outbox.enqueue) keyed by idempotency; the outbox
    worker delivers via WhatsApp (or simulator) and falls back to SMS when the chaos flag
    'whatsapp' is on or delivery fails. Return {outbox_id, channel}.
    """
    raise NotImplementedError("TODO(anurag): send_confirmation")
