"""Default LLM: Google Gemini through its OpenAI-compatible endpoint."""

from __future__ import annotations

from .openai_compatible import OpenAICompatibleProvider


class GeminiProvider(OpenAICompatibleProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, base_url: str):
        # Gemini's OpenAI-compatible surface accepts the same body and SSE format.
        super().__init__(base_url=base_url, api_key=api_key, model=model)
