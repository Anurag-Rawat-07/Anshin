"""Mock OTP: generated and stored in Redis; in the demo the code is shown on screen."""

from __future__ import annotations

import secrets
from typing import Any

OTP_TTL_S = 300


def _key(otp_id: str) -> str:
    return f"anshin:otp:{otp_id}"


async def issue_otp(redis: Any, subject: str) -> tuple[str, str]:
    """Return ``(otp_id, code)``. ``subject`` is a channel_identity id or hashed number."""
    otp_id = secrets.token_hex(8)
    code = f"{secrets.randbelow(1_000_000):06d}"
    await redis.set(_key(otp_id), f"{subject}|{code}", ex=OTP_TTL_S)
    return otp_id, code


async def verify_otp(redis: Any, otp_id: str, code: str) -> str | None:
    """Return the subject if the code matches (single use), else ``None``."""
    raw = await redis.get(_key(otp_id))
    if not raw:
        return None
    raw = raw.decode() if isinstance(raw, bytes) else raw
    subject, expected = raw.rsplit("|", 1)
    if not secrets.compare_digest(expected, code.strip()):
        return None
    await redis.delete(_key(otp_id))
    return subject
