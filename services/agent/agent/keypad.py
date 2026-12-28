"""Keypad fallback: DTMF (SIP, future) or LiveKit data messages from the browser keypad.

The browser call page sends data packets on topic ``dtmf`` with payload ``{"digit": "1"}``.
"0" means "a person, please" (safety human-request signal). While Anshin waits for a code from
an SMS, the digits belong to that code; ``"language": true`` marks a press of the page's
language buttons, which is never one of them.
"""

from __future__ import annotations

import json
import time

DTMF_TOPIC = "dtmf"
CODE_LENGTH = 6
CODE_PAUSE_S = 10.0  # no key for this long: the next digit starts a new code


def parse_keypad(data: bytes) -> tuple[str, bool] | None:
    """The key, and whether it came from a language button."""
    try:
        message = json.loads(data.decode())
        digit = str(message.get("digit", ""))
    except (ValueError, AttributeError):
        return None
    if digit not in set("0123456789*#"):
        return None
    return digit, message.get("language") is True


class CodeKeys:
    """Collects the digits of a code. ``*`` starts again."""

    def __init__(self) -> None:
        self._digits = ""
        self._last = 0.0

    def takes(self, key: str) -> bool:
        """No code starts with 0, so a 0 before any other digit still asks for a person."""
        typing = bool(self._digits) and time.monotonic() - self._last <= CODE_PAUSE_S
        return typing or key != "0"

    def press(self, key: str) -> str | None:
        """The whole code once its last digit was pressed."""
        now = time.monotonic()
        if key == "*" or now - self._last > CODE_PAUSE_S:
            self._digits = ""
        self._last = now
        if key.isdigit():
            self._digits += key
        if len(self._digits) < CODE_LENGTH:
            return None
        code, self._digits = self._digits, ""
        return code


# pipeline.CallPipeline listens on this topic: 1/2/3 switch the language, "0" goes to the
# front desk, and while a keypad prompt is open (STT failed) the digit answers it.
