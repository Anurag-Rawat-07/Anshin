"""Is a test report ready? Only "ready" or "not ready", never what the report says (C-06).

The guard runs before the hospital is asked, so a caller who may not know about a report gets
the same answer whether there is one or not. Code says that answer (``ctx.closing_line``).
"""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from ..prompts import load_holding_line
from . import fhir
from .context import CallContext
from .guards import GuardResult, check_reports_for, check_verified

HOLDING_LINE = "one_moment"
MAX_REPORTS = 5
# FHIR DiagnosticReport.status. Anything else (registered, partial, preliminary) is not ready.
READY = {"final", "amended", "corrected", "appended"}
WITHDRAWN = {"cancelled", "entered-in-error"}

SPEC = ToolSpec(
    name="report_status",
    description=(
        "Whether a patient's test reports are ready. It never says what a report contains. "
        "Only for a caller who is verified in this call."
    ),
    parameters={
        "type": "object",
        "properties": {"patient_id": {"type": "string"}},
        "required": ["patient_id"],
    },
)

SAY_STATUS = (
    "Tell the caller only which test report is ready and which is not ready. You do not know "
    "what a report says and you must not guess: for that question open a callback with "
    "create_callback."
)
SAY_NONE = (
    "No report is on record for this patient. Say that, and offer a callback from the front "
    "desk if the caller expected one."
)


async def guard(ctx: CallContext, patient_id: str) -> GuardResult:
    verified = check_verified(ctx)
    if not verified.ok:
        return verified
    allowed = check_reports_for(ctx, patient_id)
    if not allowed.ok:
        ctx.closing_line = load_holding_line("report_private", ctx.lang)
    return allowed


async def handler(ctx: CallContext, patient_id: str) -> dict[str, Any]:
    reports = [
        {"test": r["test"], "status": "ready" if r["status"] in READY else "not ready"}
        for r in await fhir.diagnostic_reports(ctx, patient_id)
        if r["status"] not in WITHDRAWN
    ][:MAX_REPORTS]
    return {"reports": reports, "instruction": SAY_STATUS if reports else SAY_NONE}
