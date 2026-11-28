"""UI-level masking (no encryption; see docs/FUTURE_SCOPE.md). Reveal is audit-logged."""

from __future__ import annotations

import re
from datetime import date

BULLETS = "••••"


def mask_name(name: str | None) -> str:
    """'Lakshmi Murthy' -> 'L•••• M••••'."""
    if not name:
        return "—"
    return " ".join(f"{p[0]}{BULLETS}" for p in name.split() if p)


def mask_phone(phone: str | None) -> str:
    """'+91 98450 45567' -> '••••5567'."""
    if not phone:
        return "—"
    digits = re.sub(r"\D", "", phone)
    return f"{BULLETS}{digits[-4:]}"


def mask_dob(dob: date | None) -> str:
    return f"••/••/{dob.year}" if dob else "—"


def mask_abha(abha: str | None) -> str:
    return f"••-••••-••••-{abha[-4:]}" if abha else "—"


def age(dob: date | None, today: date | None = None) -> int | None:
    if not dob:
        return None
    t = today or date.today()
    return t.year - dob.year - ((t.month, t.day) < (dob.month, dob.day))
