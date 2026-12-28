"""Phone numbers, WhatsApp numbers, app logins and ABHA numbers are stored hashed
(``channel_identity.value_hash``), so the database can recognise somebody without the number.

The hash is made in two steps. The first uses a salt that is in this public repo, so on its own it
protects nothing: there are few enough phone numbers to try them all. The second uses a key made
from ``PII_KEY``. Because it starts from the first hash, a database from before the key can be
converted without knowing the numbers (``app/db/protect.py`` in the api).
"""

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


def private_key(purpose: str) -> bytes | None:
    """A 256-bit key for one purpose, made from ``PII_KEY``. ``None`` while it is not set."""
    settings = get_settings()
    if not settings.pii_key_set:
        return None
    label = f"anshin:{purpose}".encode()
    return hmac.new(settings.pii_key.encode(), label, hashlib.sha256).digest()


def with_private_key(first_hash: str) -> str:
    """The second step. Without a key the first hash stays as it is."""
    key = private_key("identity")
    return hmac.new(key, first_hash.encode(), hashlib.sha256).hexdigest() if key else first_hash


def hash_identity(kind: str, value: str) -> str:
    """``kind`` in {phone, whatsapp, app, abha}."""
    if kind in ("phone", "whatsapp"):
        norm = normalize_phone(value)
    elif kind == "abha":  # "91-1234-5678-9012" and "91123456789012" are the same
        norm = re.sub(r"\D", "", value)
    else:
        norm = value.strip().lower()
    salt = get_settings().identity_hash_salt.encode()
    return with_private_key(hmac.new(salt, f"{kind}:{norm}".encode(), hashlib.sha256).hexdigest())


def last4(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return digits[-4:]
