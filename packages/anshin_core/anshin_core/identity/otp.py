"""Mock OTP: generated and stored in Redis; in the demo the code is shown on screen."""

from __future__ import annotations

import secrets
from typing import Any

OTP_TTL_S = 300


def _key(otp_id: str) -> str:
    return f"anshin:otp:{otp_id}"


async def issue_otp(redis: Any, subject: str) -> tuple[str, str]:
    """Return ``(otp_id, code)``. ``subject`` is a channel_identity id or hashed number.
    The code never starts with 0: on the keypad that key means "a person, please"."""
    otp_id = secrets.token_hex(8)
    code = str(100_000 + secrets.randbelow(900_000))
    await redis.set(_key(otp_id), f"{subject}|{code}", ex=OTP_TTL_S)
    return otp_id, code


async def otp_works(redis: Any, otp_id: str) -> bool:
    """Not used yet, and not too old."""
    return bool(await redis.exists(_key(otp_id)))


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
