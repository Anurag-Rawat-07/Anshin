"""Tool: verify_caller. Unknown numbers and report requests get an OTP."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="verify_caller",
    description=(
        "Verify the person on the line: known number + date of birth, or an OTP (mocked, "
        "shown on screen)."
    ),
    parameters={
        "type": "object",
        "properties": {
            "method": {"type": "string", "enum": ["dob", "otp"]},
            "value": {"type": "string"},
            "patient_id": {"type": "string"},
        },
        "required": ["method", "value"],
    },
)


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): check DOB against patient (lookup by hashed caller identity) or verify the OTP
    via identity.otp; on success set ctx.caller_verified=True, ctx.caller_patient_id /
    ctx.can_book_for from family_link, update channel_identity.verified_at.
    """
    raise NotImplementedError("TODO(anurag): verify_caller")
