"""Tool: escalate. Rule 3: people confirm. Safety HIGH calls this automatically."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="escalate",
    description=(
        "Hand the caller to a person now. target=duty_nurse for anything clinical, "
        "front_desk otherwise."
    ),
    parameters={
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": ["duty_nurse", "front_desk"]},
            "reason": {"type": "string"},
        },
        "required": ["target", "reason"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): build handoff.summary for the nurse, push to handoff.nurse_queue, page via
    /mock/paging, emit escalation.created; state machine moves to ESCALATED (apply_tool_result).
    """
    raise NotImplementedError("TODO(anurag): escalate")
