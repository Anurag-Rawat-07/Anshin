from __future__ import annotations

import logging
from typing import Any

import httpx

from ..config import get_settings
from ..handoff.summary import build_summary, mask_name
from ..journey.states import Urgency
from ..llm.base import ToolSpec
from .common import ToolError, http, now_ist
from .context import CallContext

log = logging.getLogger("anshin.tools.escalate")

SPEC = ToolSpec(
    name="escalate",
    description=(
        "Hand the caller to a person now. target=duty_nurse for anything urgent, if you are "
        "not sure whether a symptom is urgent, or if the caller wants a nurse. front_desk "
        "otherwise. Not for a caller who is only afraid, sad, lonely or angry, or who asks which "
        "illness it is or which medicine to take: ask if they want a person, wait for their yes."
    ),
    parameters={
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": ["duty_nurse", "front_desk"]},
            "reason": {"type": "string"},
        },
        "required": ["target", "reason"],
    },
)


async def _patient_label(ctx: CallContext) -> str:
    pid = ctx.patient_id or ctx.caller_patient_id
    if not pid or ctx.store is None:
        return "unidentified caller"
    p = await ctx.store.patient(pid)
    if p is None:
        return "unidentified caller"
    age = p.age(now_ist().date())
    sex = (p.gender or "")[:1].upper()
    return f"{mask_name(p.name)}, {age or '?'} {sex}".strip()


async def handler(ctx: CallContext, target: str, reason: str) -> dict[str, Any]:
    """Nurse / front-desk handoff: escalation row with a summary, plus a staff page.

    A caller who is not identified yet gets a row too, without a journey. The page goes out
    even if the row cannot be written, so a person is always alerted.
    """
    if target not in ("duty_nurse", "front_desk"):
        raise ToolError("target must be 'duty_nurse' or 'front_desk'.")
    # A nurse is only called for something clinical, so that is urgent whoever noticed it: the
    # safety rules (they raised the journey already) or the LLM (the orchestrator raises it).
    urgency = Urgency.HIGH if target == "duty_nurse" else ctx.journey.urgency
    pid = ctx.patient_id or ctx.caller_patient_id
    # Safety escalates the journey before this runs: describe what Anshin was doing then.
    doing = ctx.journey.previous_state or ctx.journey.state
    summary = build_summary(
        last_utterances=[m.content for m in ctx.history if m.role == "user"],
        state=doing.value,
        urgency=urgency.value,
        reason=reason,
        lang=ctx.lang,
        patient_label=await _patient_label(ctx),
        caller_relation=ctx.relations.get(pid, "unknown") if pid else "unknown",
    )
    escalation_id = None
    if ctx.store is not None:
        try:
            escalation_id = await ctx.store.create_escalation(
                ctx.hospital_id,
                ctx.journey.journey_id if ctx.journey_persisted else None,
                ctx.call_id,
                urgency.value,
                target,
                reason,
                summary.model_dump(),
                phone=ctx.caller_phone,  # kept only for a caller who is not on record
            )
            ctx.case_id = escalation_id
        except Exception as exc:  # noqa: BLE001 - still page staff
            log.error("the case could not be saved: %r", exc)
    paged = False
    try:
        async with http(ctx) as client:
            r = await client.post(
                f"{get_settings().paging_base_url.rstrip('/')}/page",
                json={
                    "target": target,
                    "message": f"{summary.patient_label}: {reason}",
                    "journey_id": ctx.journey.journey_id if ctx.journey_persisted else None,
                    "urgency": urgency.value,
                    # the ladder's first ring has the same ref, so it is one page (B-07)
                    "ref": f"{escalation_id}:{target}:1" if escalation_id else None,
                },
            )
            paged = r.status_code == 200
    except httpx.HTTPError as exc:
        log.warning("paging failed: %s", exc)
    if escalation_id is None and not paged:
        raise ToolError("Could not reach staff. Say a person will call back and create_callback.")
    return {
        "escalation_id": escalation_id,
        "target": target,
        "paged": paged,
        "summary": summary.model_dump(),
    }
