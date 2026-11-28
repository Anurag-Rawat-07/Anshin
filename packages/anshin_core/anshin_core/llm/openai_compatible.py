"""Adapter for any OpenAI-compatible Chat Completions endpoint (Groq, OpenAI, Gemini, ...)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import httpx

from .base import LLMChunk, LLMMessage, ToolSpec


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(self, base_url: str, api_key: str, model: str, timeout_s: float = 30.0):
        self.base_url = base_url.rstrip("/") + "/"
        self.api_key = api_key
        self.model = model
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
        )

    async def stream(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        temperature: float = 0.3,
    ) -> AsyncIterator[LLMChunk]:
        """POST ``chat/completions`` with ``stream=true`` and yield chunks.

        TODO(anurag):
          * build body: model, messages (exclude None fields), temperature, stream=True,
            tools=[{"type": "function", "function": spec}] when tools are given;
          * parse SSE ``data:`` lines; accumulate ``delta.tool_calls`` by index until
            ``finish_reason == "tool_calls"`` then yield one ``tool_call`` chunk each
            (args JSON-decoded); yield ``text`` chunks for ``delta.content``;
          * stamp ``first_token_ms`` on the first yielded chunk;
          * finish with ``LLMChunk(kind="done")``.
        """
        raise NotImplementedError("TODO(anurag): OpenAI-compatible streaming")
        yield  # pragma: no cover  (makes this an async generator)

    async def aclose(self) -> None:
        await self._client.aclose()
