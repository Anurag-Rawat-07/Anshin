"""Append-only audit log (simple rows, no hash chain; see docs/FUTURE_SCOPE.md)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AuditEntry(BaseModel):
    hospital_id: str
    actor: str  # "staff:front-desk-1", "agent", "system"
    action: str  # "reveal_field", "escalation.accept", ...
    target_type: str  # "patient", "journey", ...
    target_id: str
    detail: dict[str, Any] = {}
