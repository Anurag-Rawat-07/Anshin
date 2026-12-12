"""Shared bits of the Sarvam REST clients (https://docs.sarvam.ai, checked 2026-12-12)."""

from __future__ import annotations

import httpx

#: our language codes -> Sarvam's BCP-47 codes
LANG_CODE = {"kn": "kn-IN", "hi": "hi-IN", "en": "en-IN"}


def lang_code(lang: str) -> str:
    return LANG_CODE.get(lang, "unknown")


def short_lang(code: str | None, default: str) -> str:
    """``kn-IN`` -> ``kn``. ``None`` (nothing detected) -> ``default``."""
    return code.split("-")[0].lower() if code else default


def error_text(r: httpx.Response) -> str:
    """Sarvam errors are ``{"error": {"message", "code", "request_id"}}``. Never the key."""
    try:
        err = r.json().get("error") or {}
        return f"HTTP {r.status_code} {err.get('code', '')}: {err.get('message', '')}"[:300]
    except Exception:  # noqa: BLE001
        return f"HTTP {r.status_code}"
