from __future__ import annotations

from typing import Any

import httpx

from ..config import get_settings
from ..llm.base import ToolSpec
from .common import ToolError, http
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


async def handler(ctx: CallContext, appointment_id: str) -> dict[str, Any]:
    url = f"{get_settings().queue_base_url.rstrip('/')}/tokens/{appointment_id}"
    try:
        async with http(ctx) as client:
            r = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"The queue system did not respond ({type(exc).__name__}).") from exc
    if r.status_code == 404:
        raise ToolError("No appointment with that id. Ask which appointment they mean.")
    if r.status_code != 200:
        raise ToolError(f"The queue system returned HTTP {r.status_code}.")
    q = r.json()
    return {k: q[k] for k in ("token", "now_serving", "ahead", "leave_by")}
