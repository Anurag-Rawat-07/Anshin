"""Tool: lookup_patient. Uses identity.resolver, the FHIR Patient mock and the ABHA mock."""

from __future__ import annotations

from typing import Any

from ..llm.base import ToolSpec
from .context import CallContext

SPEC = ToolSpec(
    name="lookup_patient",
    description=(
        "Find the patient record (and family links) for this caller, or by name + date of" " birth."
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


async def handler(ctx: CallContext, **args: Any) -> dict[str, Any]:
    """TODO(anurag): resolve via identity.resolver; return {patient_id, display_name_masked, age,
    family: [{patient_id, relation, can_book}]}. Never return unmasked PII to the LLM beyond
    first name.
    """
    raise NotImplementedError("TODO(anurag): lookup_patient")
