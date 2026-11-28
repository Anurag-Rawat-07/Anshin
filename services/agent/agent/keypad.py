"""Keypad fallback: DTMF (SIP, future) or LiveKit data messages from the browser keypad.

The browser call page sends data packets on topic ``dtmf`` with payload ``{"digit": "1"}``.
"0" always means "a person, please" (safety human-request signal).
"""

from __future__ import annotations

import json

DTMF_TOPIC = "dtmf"


def parse_keypad(data: bytes) -> str | None:
    try:
        digit = str(json.loads(data.decode()).get("digit", ""))
    except (ValueError, AttributeError):
        return None
    return digit if digit in set("0123456789*#") else None


# pipeline.CallPipeline listens on this topic. "0" is handled (front desk); TODO(anurag,
# A4.1): route other digits to the orchestrator as Turn(keypad=digit), e.g. "Press 1 if
# Friday at 11 works".
