"""Journey follow-ups (A5.1): /dev "run now" steps and the doctor's visit notes.

The rules are in ``anshin_core.followups``; ``app.journey_jobs`` finds the journeys and
runs them (the same code the scheduler runs on the clock).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from anshin_core.followups import NotNow
from anshin_core.models import MedicineTime, VisitNotes
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import journey_jobs
from ..deps import IST

router = APIRouter(tags=["journey follow-ups"])


class StepRequest(BaseModel):
    patient_id: str = Field(description="Run the step for this patient's active journey")
    step: journey_jobs.Step
    time: MedicineTime | None = Field(
        None, description="medicine_reminders only: which dose time (default: due now)"
    )


@router.post("/api/dev/journey-step")
async def journey_step(body: StepRequest) -> dict[str, Any]:
    """Dev: run one follow-up step now, whatever the clock says (night-before reminder,
    visit day + token, or medicine reminders). Messages are queued once per idempotency
    key: running a step again sends only what changed (e.g. a moved queue)."""
    results = await journey_jobs.run_step(
        body.step, datetime.now(IST), patient_id=body.patient_id, force=True, time=body.time
    )
    if not results:
        raise HTTPException(404, "no active journey for that patient")
    return results[0]


@router.post("/api/dashboard/journeys/{journey_id}/visit-notes")
async def visit_notes(journey_id: str, notes: VisitNotes) -> dict[str, Any]:
    """The doctor's notes after the visit. The journey moves to FOLLOW_UP (through
    QUEUE_VISIT_DAY if needed), a summary goes to the patient on WhatsApp, the patient
    app shows the new medicines, and reminders follow at each time for the given days.
    409 if the journey cannot take notes now (e.g. ESCALATED: staff resolve it first)."""
    try:
        return await journey_jobs.visit_notes(journey_id, notes, datetime.now(IST).date())
    except NotNow as exc:
        raise HTTPException(409, str(exc)) from exc
