"""Pick the LLM provider from config. Swapping providers is a config change."""

from __future__ import annotations

from ..config import Settings, get_settings
from .base import LLMProvider
from .gemini import GeminiProvider
from .openai_compatible import OpenAICompatibleProvider


def get_llm(settings: Settings | None = None) -> LLMProvider | None:
    """Return the configured provider, or ``None`` when its key is not set.

    Callers must treat ``None`` as "Key not set: LLM" and degrade, never crash.
    """
    s = settings or get_settings()
    if s.llm_provider == "openai_compatible":
        if not (s.openai_compatible_base_url and s.openai_compatible_api_key):
            return None
        return OpenAICompatibleProvider(
            s.openai_compatible_base_url, s.openai_compatible_api_key, s.llm_model
        )
    if not s.gemini_api_key:
        return None
    return GeminiProvider(s.gemini_api_key, s.llm_model, s.gemini_base_url)
