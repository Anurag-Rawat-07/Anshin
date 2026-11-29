from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..config import get_settings
from ..events.outbox import OutboxMessage, enqueue
from ..llm.base import ToolSpec
from ..prompts import DIR as PROMPTS_DIR
from . import fhir
from .common import ToolError, spoken_label, store_of
from .context import CallContext
from .idempotency import idempotency_key
from .queue_status import handler as queue_status

TEMPLATES = (
    "booking_confirmed",
    "prep_instructions",
    "token_update",
    "reschedule_link",
    "callback_created",
)
#: written by code only (journey follow-ups, A5.1): the LLM cannot propose these
SYSTEM_TEMPLATES = ("visit_reminder", "visit_notes", "medicine_reminder")
PREP_DOC = "bp_checkup_prep"

SPEC = ToolSpec(
    name="send_confirmation",
    description=(
        "Send a WhatsApp update to the caller (confirmation, prep instructions, token, "
        "reschedule link, callback notice). Queued in the outbox; falls back to SMS."
    ),
    parameters={
        "type": "object",
        "properties": {
            "template": {"type": "string", "enum": list(TEMPLATES)},
            "appointment_id": {"type": "string"},
        },
        "required": ["template"],
    },
)


@lru_cache
def _templates() -> dict[str, dict[str, str]]:
    return yaml.safe_load((PROMPTS_DIR / "messages.yaml").read_text(encoding="utf-8"))


def _approved_doc(doc_id: str, lang: str) -> str | None:
    root = Path(get_settings().data_dir) / "approved_docs"
    for code in (lang, "en"):
        path = root / code / f"{doc_id}.md"
        if path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
            return "\n".join(ln for ln in lines if not ln.startswith("#")).strip()
    return None


async def _fields(ctx: CallContext, template: str, appointment_id: str | None) -> dict[str, Any]:
    if template == "callback_created":
        return {"within": 60}
    if template in ("visit_notes", "medicine_reminder"):
        return {}  # the caller (journey follow-ups) passes every field
    if not appointment_id:
        raise ToolError(f"{template} needs the appointment_id from book_slot.")
    appt = await fhir.appointment(ctx, appointment_id)
    if appt is None:
        raise ToolError("No appointment with that id.")
    fields: dict[str, Any] = {"when": spoken_label(appt["start"], ctx.lang)}
    if template in ("booking_confirmed", "visit_reminder"):
        doc = await fhir.practitioner(ctx, appt["practitioner_id"])
        p = await store_of(ctx).patient(appt["patient_id"])
        fields |= {
            "patient": p.first_name if p else "",
            "doctor": doc["name"] if doc else "",
            "department": doc["department"] if doc else "",
        }
    elif template == "prep_instructions":
        text = _approved_doc(PREP_DOC, ctx.lang)
        if text is None:
            raise ToolError("No approved preparation document. Offer a callback instead.")
        fields["doc"] = text
    elif template == "token_update":
        fields |= await queue_status(ctx, appointment_id)
    return fields


async def handler(
    ctx: CallContext, template: str, appointment_id: str | None = None
) -> dict[str, Any]:
    """Queue the message in the outbox (idempotent: the same update is never sent twice).
    The outbox dispatcher (J4.2) delivers it, with SMS as the fallback."""
    if template not in TEMPLATES:
        raise ToolError(f"Unknown template. Use one of: {', '.join(TEMPLATES)}.")
    return await queue_message(ctx, template, appointment_id)


async def queue_message(
    ctx: CallContext,
    template: str,
    appointment_id: str | None = None,
    *,
    fields: dict[str, Any] | None = None,
    key_parts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a template and queue it in the outbox, once per idempotency key. Used by the
    tool above and by code (journey follow-ups), which may pass extra ``fields`` and
    ``key_parts`` (e.g. the date and time of a medicine reminder)."""
    recipient = ctx.caller_patient_id or ctx.patient_id
    if recipient is None:
        raise ToolError("The caller is not identified, so there is no number to message.")
    fields = (await _fields(ctx, template, appointment_id)) | (fields or {})
    lines = _templates()[template]
    body = (lines.get(ctx.lang) or lines["en"]).format(**fields)
    parts = {"template": template, "appointment_id": appointment_id, "to": recipient}
    if template == "token_update":  # a new update each time the queue moves
        parts["now_serving"] = fields.get("now_serving")
    key = idempotency_key(ctx.journey.journey_id, "send_confirmation", parts | (key_parts or {}))
    outbox_id, created = await enqueue(
        store_of(ctx),
        OutboxMessage(
            hospital_id=ctx.hospital_id,
            journey_id=ctx.journey.journey_id if ctx.journey_persisted else None,
            patient_id=recipient,
            channel="whatsapp",
            template=template,
            body=body,
            idempotency_key=key,
        ),
    )
    return {"outbox_id": outbox_id, "channel": "whatsapp", "queued": created, "body": body}
