"""Pick the LLM provider from config. Swapping providers is a config change."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from ..config import Settings, get_settings, key_status
from .backup import WithBackup
from .base import KeyNotSet, LLMProvider
from .gemini import GeminiProvider
from .openai_compatible import OpenAICompatibleProvider


def get_llm(
    settings: Settings | None = None,
    transport: Callable[[], httpx.AsyncBaseTransport | None] = lambda: None,
) -> LLMProvider | KeyNotSet:
    """Return the configured provider, or a falsy ``KeyNotSet`` when its key is missing.

    Callers treat ``KeyNotSet`` as "Key not set: LLM" and degrade, never crash. ``transport``
    makes the connection of each model (the voice agent keeps its own).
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
            transport=transport(),
        )

    def gemini(model: str) -> GeminiProvider:
        return GeminiProvider(s.gemini_api_key, model, s.gemini_base_url, timeout_s, transport())

    if s.llm_backup_model in ("", s.llm_model):
        return gemini(s.llm_model)
    return WithBackup(gemini(s.llm_model), gemini(s.llm_backup_model), s.llm_backup_after_ms)
