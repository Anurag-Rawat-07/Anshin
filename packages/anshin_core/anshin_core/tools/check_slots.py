from __future__ import annotations

from datetime import datetime, time, timedelta
from functools import lru_cache
from typing import Any

from ..journey.states import JourneyState, Urgency
from ..llm.base import ToolSpec
from ..safety.keywords import KeywordRules
from ..visit_reason import GENERAL_MEDICINE, department_for, only_a_check_up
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
        "Find free appointment slots. Give the reason of the visit: it decides the department. "
        "Give a practitioner_id for a doctor the caller saw before or asked for. Dates and part "
        "of the day are optional. Returns up to 3 options with slot_id; offer them to the caller "
        "in plain speech."
    ),
    parameters={
        "type": "object",
        "properties": {
            "reason": {
                "type": "string",
                "description": (
                    "what the visit is for, in a few English words as the caller said it, for "
                    "example 'knee pain' or 'sugar check-up'"
                ),
            },
            "department": {
                "type": "string",
                "description": "only if the caller named a department; then without reason",
            },
            "practitioner_id": {"type": "string"},
            "date_from": {"type": "string", "description": "YYYY-MM-DD, 'today' or 'tomorrow'"},
            "date_to": {"type": "string", "description": "YYYY-MM-DD (inclusive)"},
            "part_of_day": {"type": "string", "enum": list(PART_OF_DAY)},
        },
    },
)


@lru_cache
def _rules() -> KeywordRules:
    return KeywordRules.load()


def _matches(dept_query: str, p: dict[str, Any]) -> bool:
    q = dept_query.lower().replace("opd", "").strip()
    hay = f"{p['department']} {p['name']}".lower()
    return bool(q) and (q in hay or any(w in hay for w in q.split() if len(w) > 3))


def _refuse_if_urgent(reason: str) -> None:
    """The safety rules checked what the caller said. This is the LLM's English for it: a
    second look, for words the speech recognition or the lists got wrong."""
    if any(s.source == "keyword" and s.urgency is Urgency.HIGH for s in _rules().match(reason)):
        raise ToolError(
            "That sounds urgent, so no visit is booked for it. Call escalate with target "
            "duty_nurse now."
        )


def _department(
    pracs: list[dict[str, Any]], reason: str, asked: str | None, before: str | None
) -> str:
    """Code picks the department: from the reason, else the one the caller named, else (for "a
    routine check-up") the one of the last search, else General Medicine."""
    here = {p["department"] for p in pracs}
    if dept := department_for(reason, here):
        return dept
    if asked and any(_matches(asked, p) for p in pracs):
        return asked
    return before if before and only_a_check_up(reason) else GENERAL_MEDICINE


async def _doctor_of_the_visit(ctx: CallContext) -> str | None:
    """While a visit is being moved: its doctor, whatever department the LLM searches in."""
    if ctx.journey.state is not JourneyState.REMIND_RESCHEDULE or not ctx.patient_id:
        return None
    visits = await fhir.upcoming_appointments(ctx, ctx.patient_id)
    return visits[0]["practitioner_id"] if len(visits) == 1 else None


async def handler(
    ctx: CallContext,
    reason: str | None = None,
    department: str | None = None,
    practitioner_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    part_of_day: str | None = "any",
) -> dict[str, Any]:
    """Free FHIR slots for the reason of the visit or a doctor, by date (IST) and part of the
    day. Another search in the same conversation keeps the department."""
    if reason:
        _refuse_if_urgent(reason)
    pracs = await fhir.practitioners(ctx)
    practitioner_id = practitioner_id or await _doctor_of_the_visit(ctx)
    if practitioner_id:
        chosen = [p for p in pracs if p["id"] == practitioner_id]
    else:
        if reason:
            department = _department(pracs, reason, department, ctx.visit_department)
        department = department or ctx.visit_department
        if not department:
            raise ToolError("Ask the caller what the visit is for, and pass it as reason.")
        chosen = [p for p in pracs if _matches(department, p)]
    if not chosen:
        depts = sorted({p["department"] for p in pracs})
        raise ToolError(
            f"No department or doctor matches '{department or practitioner_id}'. "
            f"Departments: {', '.join(depts)}. Ask which one the caller needs."
        )
    if len({p["department"] for p in chosen}) == 1:
        ctx.visit_department = chosen[0]["department"]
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
    for o in options:  # the caller can choose one from their next turn on (guards.py)
        ctx.slots_heard.setdefault(o["slot_id"], ctx.caller_turns)
    result: dict[str, Any] = {
        "options": options,
        "searched": {"from": first.isoformat(), "to": last.isoformat(), "part_of_day": part_of_day},
    }
    if not options:
        result["note"] = "No free slots in that range. Offer another day or part of the day."
    return result
