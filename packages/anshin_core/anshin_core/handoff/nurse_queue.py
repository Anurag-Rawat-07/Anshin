"""Duty-nurse escalation queue (``escalation`` table + live event).

The ``escalate`` tool writes the row through ``EngineStore.create_escalation`` and pages
staff; the orchestrator publishes ``escalation.created``. The dashboard nurse page
(J3.1) lists open rows and lets the nurse accept / close them.
"""

from __future__ import annotations

from .summary import HandoffSummary


async def enqueue(
    store,
    hospital_id: str,
    journey_id: str | None,
    call_id: str | None,
    summary: HandoffSummary,
    target: str = "duty_nurse",
) -> str:
    """Insert an open escalation row; returns its id."""
    return await store.create_escalation(
        hospital_id,
        journey_id,
        call_id,
        summary.urgency,
        target,
        summary.reason,
        summary.model_dump(),
    )
