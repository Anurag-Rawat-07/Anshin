"""Default LLM: Google Gemini through its OpenAI-compatible endpoint."""

from __future__ import annotations

import httpx

from .openai_compatible import OpenAICompatibleProvider


class GeminiProvider(OpenAICompatibleProvider):
    """Same body and SSE format as OpenAI. Differences handled in the base parser:
    tool-call deltas may lack ``index`` and the stream may end with ``finish_reason="stop"``
    even when it contains tool calls; tool calls may carry ``extra_content``.
    """

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        timeout_s: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_s=timeout_s,
            transport=transport,
        )
