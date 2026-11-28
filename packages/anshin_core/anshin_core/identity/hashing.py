"""Phone / WhatsApp / app login identifiers are stored hashed (channel_identity.value_hash)."""

from __future__ import annotations

import hashlib
import hmac
import re

from ..config import get_settings


def normalize_phone(raw: str, default_cc: str = "91") -> str:
    """'+91 98450 45567', '098450 45567', '9845045567' -> '919845045567'."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = default_cc + digits
    return digits


def hash_identity(kind: str, value: str, salt: str | None = None) -> str:
    """HMAC-SHA256 of ``kind:normalized_value``. ``kind`` in {phone, whatsapp, app}."""
    key = (salt or get_settings().identity_hash_salt).encode()
    norm = normalize_phone(value) if kind in ("phone", "whatsapp") else value.strip().lower()
    return hmac.new(key, f"{kind}:{norm}".encode(), hashlib.sha256).hexdigest()


def last4(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return digits[-4:]
