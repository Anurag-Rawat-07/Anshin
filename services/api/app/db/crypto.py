"""Encrypted columns. The database, its backups and anybody who can read them see only
``enc1:...``; the code sees the real value.

* AES-256-GCM with a key made from ``PII_KEY``. Without the key the value is stored as plain text,
  and ``/status`` says "Key not set: PII".
* The same value looks different every time, so SQL cannot compare or sort these columns; trying it
  raises an error here. Patients are searched with ``Patient.codes``: keyed hashes of the words of
  the name, the date of birth, and the phone and ABHA numbers.
* A value that cannot be opened (another key) reads as "?" and is logged. It never stops the api.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
from datetime import date
from typing import Any

from anshin_core.config import get_settings
from anshin_core.identity.hashing import private_key
from anshin_core.store import last_ten
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import ClauseElement, operators
from sqlalchemy.types import TypeDecorator

log = logging.getLogger("anshin.crypto")
MARK = "enc1"
PREFIX = MARK + ":"
UNREADABLE = "?"


def seal(text: str) -> str:
    key = private_key("encrypt")
    if key is None:
        return text
    nonce = secrets.token_bytes(12)
    box = nonce + AESGCM(key).encrypt(nonce, text.encode(), None)
    return PREFIX + base64.b64encode(box).decode()


def unseal(value: str) -> str | None:
    """The text, also of a value from before the key. ``None`` if the key is not the right one."""
    if not value.startswith(PREFIX):
        return value
    key = private_key("encrypt")
    try:
        if key is None:
            raise ValueError("PII_KEY is not set")
        box = base64.b64decode(value[len(PREFIX) :])
        return AESGCM(key).decrypt(box[:12], box[12:], None).decode()
    except (InvalidTag, ValueError) as exc:
        log.error("an encrypted value cannot be read: %s", str(exc) or "PII_KEY is another key")
        return None


class _NotInSql:
    """``== value``, ``like`` or ``desc()`` would quietly find nothing or sort at random."""

    def operate(self, op: Any, *other: Any, **kw: Any) -> Any:
        # SQLAlchemy looks its own columns up with ==, so column == column has to work
        columns = op is operators.eq and isinstance(other[0], ClauseElement)
        if columns or op in (operators.is_, operators.is_not):
            return super().operate(op, *other, **kw)  # type: ignore[misc]
        raise TypeError("This column is encrypted. Compare after loading, or use Patient.codes.")


class SealedText(TypeDecorator):
    impl = Text
    cache_ok = True

    class comparator_factory(_NotInSql, Text.Comparator):  # noqa: N801 (SQLAlchemy's name)
        pass

    def process_bind_param(self, value: str | None, dialect: Any) -> str | None:
        return None if value is None else seal(value)

    def process_result_value(self, value: str | None, dialect: Any) -> str | None:
        if value is None:
            return None
        text = unseal(value)
        return UNREADABLE if text is None else text


class SealedDate(SealedText):
    cache_ok = True

    def process_bind_param(self, value: date | None, dialect: Any) -> str | None:
        return None if value is None else seal(value.isoformat())

    def process_result_value(self, value: str | None, dialect: Any) -> date | None:
        text = unseal(value) if value else None
        return date.fromisoformat(text) if text else None


class SealedJSON(TypeDecorator):
    """In the same JSONB column: ``{"enc1": "enc1:..."}``."""

    impl = JSONB
    cache_ok = True

    class comparator_factory(_NotInSql, JSONB.Comparator):  # noqa: N801
        pass

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None or private_key("encrypt") is None:
            return value
        return {MARK: seal(json.dumps(value, ensure_ascii=False))}

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if not (isinstance(value, dict) and value.keys() == {MARK}):
            return value
        text = unseal(value[MARK])
        return {} if text is None else json.loads(text)


def key_id() -> str | None:
    """Says which key a hash was made with, and nothing about the key itself."""
    key = private_key("key-id")
    return key.hex()[:8] if key else None


def search_codes(
    *,
    name: str | None = None,
    dob: date | None = None,
    phone: str | None = None,
    abha_number: str | None = None,
) -> list[str]:
    """What a patient can be found by. A patient matches if they have all codes of the search."""
    found = [("name", word) for word in re.split(r"[\s.,'-]+", (name or "").casefold()) if word]
    if dob:
        found.append(("dob", dob.isoformat()))
    if phone and (digits := last_ten(phone)):
        found.append(("phone", digits))
    if abha_number and (digits := re.sub(r"\D", "", abha_number)):
        found.append(("abha", digits))
    key = private_key("search") or get_settings().identity_hash_salt.encode()
    codes = {hmac.new(key, f"{k}:{v}".encode(), hashlib.sha256).hexdigest()[:32] for k, v in found}
    return sorted(codes)
