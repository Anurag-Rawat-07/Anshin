"""Where the number of a call is kept while it matters. The database only ever has its hash.

The api writes it when the call arrives (WhatsApp, or the demo's "Calling from" picker). The
voice agent reads it, so that a new caller is registered with the phone they are calling from
and does not have to say ten digits.
"""

from __future__ import annotations

NUMBER_TTL_S = 2 * 3600


def number_key(room: str) -> str:
    """The Redis key, by LiveKit room name."""
    return f"anshin:caller-number:{room}"
