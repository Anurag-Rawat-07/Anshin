"""One-time codes by SMS: they prove that the caller has the phone (verify_caller,
register_patient). In the demo ``SMS_BASE_URL`` is the mock, and the dashboard shows the code."""

from __future__ import annotations

import unicodedata

import httpx

from ..config import get_settings
from ..identity.otp import issue_otp, verify_otp
from .common import ToolError, http
from .context import CallContext

NOT_AVAILABLE = "Codes by SMS are not available right now. Offer a callback."


async def send_code(ctx: CallContext, phone: str, subject: str) -> str:
    """Send a new code to ``phone``. Returns the id to check it with."""
    if ctx.redis is None:
        raise ToolError(NOT_AVAILABLE)
    otp_id, code = await issue_otp(ctx.redis, subject)
    text = f"Anshin verification code: {code}"
    sms = {"to": phone, "body": text, "ref": otp_id, "call_id": ctx.call_id}
    try:
        async with http(ctx) as client:
            r = await client.post(f"{get_settings().sms_base_url.rstrip('/')}/send", json=sms)
        why = "" if r.status_code < 400 else f"HTTP {r.status_code}"
    except httpx.HTTPError as exc:
        why = type(exc).__name__
    if why:
        raise ToolError(f"Could not send the OTP ({why}). Offer a callback.")
    return otp_id


async def check_code(ctx: CallContext, otp_id: str, value: str) -> str | None:
    """The subject if the code is right (it works once), else ``None``."""
    if ctx.redis is None:
        raise ToolError(NOT_AVAILABLE)
    # Speech to text may write Kannada or Devanagari digits.
    digits = "".join(str(unicodedata.digit(ch)) for ch in value if ch.isdigit())
    return await verify_otp(ctx.redis, otp_id, digits)
