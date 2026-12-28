"""Adapter for any OpenAI-compatible Chat Completions endpoint (Groq, OpenAI, Gemini, ...)."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from .base import LLMChunk, LLMError, LLMMessage, ToolSpec


class _PendingCall:
    """A tool call assembled from streamed deltas (name and argument JSON arrive in pieces)."""

    def __init__(self) -> None:
        self.id: str | None = None
        self.name = ""
        self.args = ""
        self.extra: dict[str, Any] | None = None

    def add(self, delta: dict[str, Any]) -> None:
        self.id = delta.get("id") or self.id
        fn = delta.get("function") or {}
        self.name += fn.get("name") or ""
        self.args += fn.get("arguments") or ""
        if delta.get("extra_content"):
            self.extra = {"extra_content": delta["extra_content"]}

    def chunk(self, position: int) -> LLMChunk:
        try:
            args = json.loads(self.args) if self.args.strip() else {}
        except json.JSONDecodeError as exc:
            raise LLMError(f"tool call {self.name!r} has invalid JSON arguments") from exc
        if not isinstance(args, dict):
            raise LLMError(f"tool call {self.name!r} arguments are not an object")
        return LLMChunk(
            kind="tool_call",
            tool_call_id=self.id or f"call_{position}",
            tool_name=self.name,
            tool_args=args,
            extra=self.extra,
        )


class OpenAICompatibleProvider:
    name = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_s: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/") + "/"
        self.model = model
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout_s,
            transport=transport,
        )

    def _body(
        self, messages: Sequence[LLMMessage], tools: Sequence[ToolSpec], temperature: float
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [m.model_dump(exclude_none=True) for m in messages],
            "temperature": temperature,
            "stream": True,
        }
        if tools:
            body["tools"] = [{"type": "function", "function": t.model_dump()} for t in tools]
        return body

    async def stream(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        temperature: float = 0.3,
    ) -> AsyncIterator[LLMChunk]:
        """POST ``chat/completions`` with ``stream=true`` and yield chunks.

        Text deltas are yielded as they arrive. Tool-call deltas are accumulated (by
        ``index``, or ``id``/order when a provider omits it) and yielded whole, once the
        stream finishes. The first yielded chunk carries ``first_token_ms``; the last one
        is ``kind="done"``. HTTP or stream errors raise ``LLMError``.
        """
        t0 = time.perf_counter()
        first = True
        calls: dict[Any, _PendingCall] = {}
        finish: str | None = None

        def stamp(chunk: LLMChunk) -> LLMChunk:
            nonlocal first
            if first:
                chunk.first_token_ms = int((time.perf_counter() - t0) * 1000)
                first = False
            return chunk

        try:
            async with self._client.stream(
                "POST", "chat/completions", json=self._body(messages, tools, temperature)
            ) as resp:
                if resp.status_code >= 400:
                    # long enough for the part that says how long to wait after a 429
                    detail = (await resp.aread()).decode("utf-8", "replace")[:2000]
                    raise LLMError(
                        f"{self.name} {self.model}: HTTP {resp.status_code}: {detail}",
                        status=resp.status_code,
                    )
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue  # blank keep-alives, ": comments", "event:" lines
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError as exc:
                        raise LLMError(f"{self.name}: malformed stream line") from exc
                    if event.get("error"):
                        raise LLMError(f"{self.name}: {event['error']}"[:300])
                    for choice in event.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield stamp(LLMChunk(kind="text", text=delta["content"]))
                        for i, tc in enumerate(delta.get("tool_calls") or []):
                            key = tc.get("index", tc.get("id") or len(calls) + i)
                            calls.setdefault(key, _PendingCall()).add(tc)
                        finish = choice.get("finish_reason") or finish
        except httpx.HTTPError as exc:
            raise LLMError(f"{self.name}: {type(exc).__name__}: {exc}") from exc

        for position, call in enumerate(calls.values()):
            yield stamp(call.chunk(position))
        yield stamp(LLMChunk(kind="done", finish_reason=finish))

    async def aclose(self) -> None:
        await self._client.aclose()
