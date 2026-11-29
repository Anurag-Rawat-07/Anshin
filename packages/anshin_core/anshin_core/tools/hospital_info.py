"""Answer hospital facts (timings, preparation, visiting rules) from approved documents.

Every spoken or sent fact needs a source (A3.4). No approved passage -> the tool opens a
callback ticket itself and tells the LLM to say "I don't know, a person will call you".
"""

from __future__ import annotations

from typing import Any

from ..config import get_settings
from ..llm.base import ToolSpec
from ..rag.retrieve import DocsNotReady
from .common import ToolError, store_of
from .context import CallContext
from .create_callback import open_ticket

SPEC = ToolSpec(
    name="hospital_info",
    description=(
        "Look up a hospital fact in the approved documents (OPD and doctors' timings, "
        "visiting rules, preparation before a visit, what to bring). Call it before stating "
        "any such fact and answer only from the passages it returns."
    ),
    parameters={
        "type": "object",
        "properties": {"question": {"type": "string", "description": "the caller's question"}},
        "required": ["question"],
    },
)

NO_SOURCE = (
    "No approved document answers this, and a callback ticket has been opened. Tell the "
    "caller you don't know, and that a person from the hospital will call them back. Do "
    "not guess."
)


async def handler(ctx: CallContext, question: str) -> dict[str, Any]:
    s = get_settings()
    try:
        passages = await store_of(ctx).search_docs(
            ctx.hospital_id, question, ctx.lang, k=2, min_score=s.rag_min_score
        )
    except DocsNotReady:
        passages = []
    if not passages:
        try:
            await open_ticket(ctx, "question without an approved source", question, 60)
        except ToolError:
            pass
        raise ToolError(NO_SOURCE)
    sources = [p.doc_id for p in passages]
    ctx.turn_sources = list(dict.fromkeys([*ctx.turn_sources, *sources]))
    return {
        "passages": [{"source": p.doc_id, "text": p.text} for p in passages],
        "instruction": "Answer only from these passages, briefly, in the caller's language.",
    }
