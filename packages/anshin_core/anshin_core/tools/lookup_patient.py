from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from ..store import PatientRecord
from .common import ToolError, now_ist, parse_date, store_of
from .context import CallContext

MAX_MATCHES = 3

SPEC = ToolSpec(
    name="lookup_patient",
    description=(
        "Find patient records. With no arguments: the caller (known number) and the family "
        "members they are linked to. Otherwise search by name and/or date of birth or ABHA "
        "number. Returns patient_id, first name and age only."
    ),
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "dob": {"type": "string", "description": "YYYY-MM-DD"},
            "abha_number": {"type": "string"},
        },
    },
)


def _brief(p: PatientRecord, relation: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "patient_id": p.id,
        "first_name": p.first_name,
        "age": p.age(now_ist().date()),
    }
    if relation:
        out["caller_relation"] = relation
    return out


async def handler(
    ctx: CallContext,
    name: str | None = None,
    dob: str | None = None,
    abha_number: str | None = None,
) -> dict[str, Any]:
    """Never returns unmasked PII to the LLM beyond the first name, and the linked
    family's names only once the caller is verified in this call."""
    store = store_of(ctx)
    if not (name or dob or abha_number):
        if not ctx.caller_known:
            raise ToolError(
                "This number is not on record. Ask for the patient's name and date of birth."
            )
        people = []
        for pid, relation in ctx.relations.items():
            if p := await store.patient(pid):
                brief = _brief(p, relation) | {"caller_can_book": pid in ctx.can_book_for}
                if not ctx.caller_verified:  # holding the phone is not proof of identity
                    brief.pop("first_name")
                    brief.pop("patient_id")
                people.append(brief)
        out: dict[str, Any] = {"patients": people}
        if not ctx.caller_verified:
            out["note"] = "Names are shared after verification. Ask who the appointment is for."
        return out
    birth = parse_date(dob) if dob else None
    if dob and birth is None:
        raise ToolError("Could not read that date of birth. Ask for day, month and year.")
    matches = await store.find_patients(
        ctx.hospital_id, name=name, dob=birth, abha_number=abha_number
    )
    if not matches:
        return {
            "patients": [],
            "note": (
                "No match. If the patient is new here, call register_patient with these details "
                "now. Otherwise ask the caller to spell the name or check the date."
            ),
        }
    return {
        "patients": [_brief(p, ctx.relations.get(p.id)) for p in matches[:MAX_MATCHES]],
        "more": max(0, len(matches) - MAX_MATCHES),
    }
