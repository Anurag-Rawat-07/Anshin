"""Pick the LLM provider from config. Swapping providers is a config change."""

from __future__ import annotations

from ..config import Settings, get_settings, key_status
from .base import KeyNotSet, LLMProvider
from .gemini import GeminiProvider
from .openai_compatible import OpenAICompatibleProvider


def get_llm(settings: Settings | None = None) -> LLMProvider | KeyNotSet:
    """Return the configured provider, or a falsy ``KeyNotSet`` when its key is missing.

    Callers treat ``KeyNotSet`` as "Key not set: LLM" and degrade, never crash.
    """
    s = settings or get_settings()
    status = key_status(s)["LLM"]
    if not status.set:
        return KeyNotSet(name="LLM", env=status.env)
    timeout_s = s.llm_http_timeout_ms / 1000
    if s.llm_provider == "openai_compatible":
        return OpenAICompatibleProvider(
            s.openai_compatible_base_url,
            s.openai_compatible_api_key,
            s.llm_model,
            timeout_s=timeout_s,
        )
    return GeminiProvider(s.gemini_api_key, s.llm_model, s.gemini_base_url, timeout_s=timeout_s)
