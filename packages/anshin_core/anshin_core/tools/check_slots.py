from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from ..llm.base import ToolSpec
from . import fhir
from .common import IST, ToolError, now_ist, parse_day, spoken_label
from .context import CallContext

HOLDING_LINE = "checking_timings"
MAX_OPTIONS = 3
DEFAULT_DAYS = 7
PART_OF_DAY = {"morning": (0, 12), "afternoon": (12, 16), "evening": (16, 24), "any": (0, 24)}

SPEC = ToolSpec(
    name="check_slots",
    description=(
        "Find free appointment slots. Give a department (e.g. 'General Medicine', "
        "'Cardiology') or a practitioner_id, and optionally dates and part of the day. "
        "Returns up to 3 options with slot_id; offer them to the caller in plain speech."
    ),
    parameters={
        "type": "object",
        "properties": {
            "department": {"type": "string"},
            "practitioner_id": {"type": "string"},
            "date_from": {"type": "string", "description": "YYYY-MM-DD, 'today' or 'tomorrow'"},
            "date_to": {"type": "string", "description": "YYYY-MM-DD (inclusive)"},
            "part_of_day": {"type": "string", "enum": list(PART_OF_DAY)},
        },
    },
)


def _matches(dept_query: str, p: dict[str, Any]) -> bool:
    q = dept_query.lower().replace("opd", "").strip()
    hay = f"{p['department']} {p['name']}".lower()
    return bool(q) and (q in hay or any(w in hay for w in q.split() if len(w) > 3))


async def handler(
    ctx: CallContext,
    department: str | None = None,
    practitioner_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    part_of_day: str | None = "any",
) -> dict[str, Any]:
    """Free FHIR slots, filtered by department/doctor, dates (IST) and part of the day."""
    pracs = await fhir.practitioners(ctx)
    if practitioner_id:
        chosen = [p for p in pracs if p["id"] == practitioner_id]
    elif department:
        chosen = [p for p in pracs if _matches(department, p)]
    else:
        chosen = pracs
    if not chosen:
        depts = sorted({p["department"] for p in pracs})
        raise ToolError(
            f"No department or doctor matches '{department or practitioner_id}'. "
            f"Departments: {', '.join(depts)}. Ask which one the caller needs."
        )
    now = now_ist()
    first = parse_day(date_from, now.date())
    last = parse_day(date_to, first + timedelta(days=DEFAULT_DAYS - 1))
    if last < first:
        first, last = last, first
    lo_h, hi_h = PART_OF_DAY.get(part_of_day or "any", PART_OF_DAY["any"])
    start_ge = datetime.combine(first, time(0), IST)
    start_lt = datetime.combine(last + timedelta(days=1), time(0), IST)

    by_id = {p["id"]: p for p in chosen}
    found = []
    for p in chosen:
        for s in await fhir.free_slots(ctx, p["id"], start_ge, start_lt):
            local = s["start"].astimezone(IST)
            if s["start"] > now and lo_h <= local.hour < hi_h:
                found.append(s)
    found.sort(key=lambda s: s["start"])
    options = [
        {
            "slot_id": s["id"],
            "practitioner_id": s["practitioner_id"],
            "doctor": by_id[s["practitioner_id"]]["name"],
            "department": by_id[s["practitioner_id"]]["department"],
            "start": s["start"].isoformat(),
            "label": spoken_label(s["start"], ctx.lang),
        }
        for s in found[:MAX_OPTIONS]
    ]
    result: dict[str, Any] = {
        "options": options,
        "searched": {"from": first.isoformat(), "to": last.isoformat(), "part_of_day": part_of_day},
    }
    if not options:
        result["note"] = "No free slots in that range. Offer another day or part of the day."
    return result
