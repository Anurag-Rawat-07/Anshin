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


# pipeline.CallPipeline listens on this topic: 1/2/3 switch the language, "0" goes to the
# front desk, and while a keypad prompt is open (STT failed) the digit answers it.
