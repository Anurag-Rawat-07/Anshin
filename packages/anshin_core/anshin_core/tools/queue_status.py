"""Tool: queue_status. Backed by the queue/token mock (/mock/queue)."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="queue_status",
    description="Visit day: the patient's token, how many are ahead, and when to leave home.",
    parameters={
        "type": "object",
        "properties": {"appointment_id": {"type": "string"}},
        "required": ["appointment_id"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): GET {queue_base_url}/tokens/{appointment_id}; return {token, now_serving,
    ahead, leave_by}.
    """
    raise NotImplementedError("TODO(anurag): queue_status")
