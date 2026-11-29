"""Failure toggles for live demos. The /dev page flips Redis flags; the engine reads them.

Key layout: ``anshin:chaos:<flag>`` = "1" when the failure is simulated.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

KEY_PREFIX = "anshin:chaos:"


class FailureFlag(StrEnum):
    STT = "stt"  # no transcript -> fallback STT, then keypad
    LLM = "llm"  # no first token -> holding line, one retry, then callback
    BOOKING = "booking"  # FHIR Appointment fails -> after 2: callback, never confirm
    WHATSAPP = "whatsapp"  # not delivered -> same update by SMS
    SAFETY_CLASSIFIER = "safety_classifier"  # down -> keyword rules alone, lower bar


FLAG_INFO: dict[FailureFlag, str] = {
    FailureFlag.STT: "Speech to text returns nothing (800 ms timeout)",
    FailureFlag.LLM: "LLM sends no first token (1.2 s holding line, 6 s limit)",
    FailureFlag.BOOKING: "FHIR booking fails every time",
    FailureFlag.WHATSAPP: "WhatsApp messages are not delivered",
    FailureFlag.SAFETY_CLASSIFIER: "Safety classifier is down",
}


async def is_failing(redis: Any, flag: FailureFlag | str) -> bool:
    """True if the failure is switched on. Redis errors count as 'not failing'."""
    try:
        return (await redis.get(KEY_PREFIX + str(flag))) in ("1", b"1")
    except Exception:  # noqa: BLE001
        return False


async def set_flag(redis: Any, flag: FailureFlag | str, enabled: bool) -> None:
    flag = FailureFlag(flag)
    if enabled:
        await redis.set(KEY_PREFIX + flag.value, "1")
    else:
        await redis.delete(KEY_PREFIX + flag.value)


async def all_flags(redis: Any) -> dict[str, bool]:
    return {f.value: await is_failing(redis, f) for f in FailureFlag}
