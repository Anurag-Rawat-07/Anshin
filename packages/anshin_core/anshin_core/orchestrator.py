"""The one engine behind every channel (voice, WhatsApp, patient app, dashboard).

``handle_turn`` is called by the voice pipeline (services/agent) *and* by text channels
(services/api whatsapp_sim / patient_app). It streams reply sentences and events.

Per turn (rule 1 propose / rule 2 decide / rule 3 confirm):
  1. safety: keywords (always) + classifier (if available) -> UrgencyScorer (never down).
     HIGH -> stop, escalate to duty nurse, pause bookings. MEDIUM -> calm voice + offer.
  2. build messages: system prompt (lang) + state prompt + RAG passages + history.
  3. LLM streams (first token <= 1.2 s, else holding line, one retry, then callback).
  4. tool proposals -> tools.run_tool (guards + state). Reasons go back to the LLM.
     Successful results -> journey.apply_tool_result (state advances).
  5. every sentence -> safety.output_filter before it is spoken/sent.
  6. events (turn.*, tool.*, journey.*, urgency.*, stage.timing) -> events.publish.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Literal

from pydantic import BaseModel

from .config import Settings, get_settings, key_status
from .models import Event, Turn
from .tools.context import CallContext


class OrchestratorOutput(BaseModel):
    kind: Literal["sentence", "event", "stop_speaking", "holding_line"]
    text: str = ""
    voice_style: Literal["normal", "calm"] = "normal"
    event: Event | None = None


async def handle_turn(
    ctx: CallContext, turn: Turn, *, settings: Settings | None = None
) -> AsyncIterator[OrchestratorOutput]:
    """Process one caller turn and stream what to say.

    With no LLM key this yields a single clear "Key not set" sentence instead of raising,
    so text channels can show it and nothing crashes.
    """
    s = settings or get_settings()
    llm = key_status(s)["LLM"]
    if not llm.set:
        yield OrchestratorOutput(
            kind="sentence",
            text=f"Key not set: {', '.join(llm.env)}. Anshin can't reply yet.",
        )
        return
    # TODO(anurag): implement steps 1-6 above.
    raise NotImplementedError("TODO(anurag): orchestrator.handle_turn")
    yield  # pragma: no cover
