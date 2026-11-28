"""Duty-nurse escalation queue (``escalation`` table + live event)."""

from __future__ import annotations

from .summary import HandoffSummary


async def enqueue(
    session,
    hospital_id: str,
    journey_id: str,
    call_id: str | None,
    summary: HandoffSummary,
    target: str = "duty_nurse",
) -> str:
    """TODO(anurag): insert escalation row (status=open), page staff via /mock/paging,
    publish ``escalation.created``. Return escalation id. The dashboard nurse page
    (TODO(jiten)) lists open rows and lets the nurse accept/close.
    """
    raise NotImplementedError("TODO(anurag): nurse queue")
