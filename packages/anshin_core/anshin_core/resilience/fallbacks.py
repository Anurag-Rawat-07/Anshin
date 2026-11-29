"""The failure table as code. Pure functions so the behaviour is unit-tested.

| Service           | Detected by             | What Anshin does                         |
|-------------------|-------------------------|------------------------------------------|
| Speech to text    | no transcript in 800 ms | fallback STT provider, then keypad       |
| LLM               | no first token in 1.2 s | holding line, keep waiting (to 6 s)      |
| LLM               | error, or nothing by 6 s| one retry, then callback                 |
| Booking (FHIR)    | fails twice in a row    | keep details, callback, NEVER confirm    |
| WhatsApp          | not delivered           | same update by SMS (mock)                |
| Safety classifier | down or too slow        | keyword rules alone, lower bar           |
"""

from __future__ import annotations

from enum import StrEnum


class FallbackAction(StrEnum):
    USE_FALLBACK_STT = "use_fallback_stt"
    KEYPAD = "keypad"
    HOLDING_LINE_AND_RETRY = "holding_line_and_retry"
    RETRY = "retry"
    CREATE_CALLBACK = "create_callback"
    CALLBACK_NEVER_CONFIRM = "callback_never_confirm"
    SEND_SMS = "send_sms"
    RULES_ONLY_LOWER_BAR = "rules_only_lower_bar"


def on_stt_timeout(*, fallback_available: bool, fallback_already_tried: bool) -> FallbackAction:
    if fallback_available and not fallback_already_tried:
        return FallbackAction.USE_FALLBACK_STT
    return FallbackAction.KEYPAD


def on_llm_timeout(*, retries_done: int) -> FallbackAction:
    return (
        FallbackAction.HOLDING_LINE_AND_RETRY
        if retries_done < 1
        else FallbackAction.CREATE_CALLBACK
    )


def on_booking_failure(*, consecutive_failures: int, max_failures: int = 2) -> FallbackAction:
    if consecutive_failures >= max_failures:
        return FallbackAction.CALLBACK_NEVER_CONFIRM
    return FallbackAction.RETRY


def on_whatsapp_undelivered() -> FallbackAction:
    return FallbackAction.SEND_SMS


def on_safety_classifier_down() -> FallbackAction:
    return FallbackAction.RULES_ONLY_LOWER_BAR


HOLDING_KEYS = {
    FallbackAction.HOLDING_LINE_AND_RETRY: "one_moment",
    FallbackAction.CALLBACK_NEVER_CONFIRM: "front_desk_callback",
    FallbackAction.KEYPAD: "keypad_offer",
}
