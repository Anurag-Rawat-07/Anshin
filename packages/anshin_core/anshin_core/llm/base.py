"""LLM provider interface: streaming text + tool calling.

Rule 1: the LLM only *proposes*. A provider yields text deltas and tool-call proposals;
it never executes anything. The orchestrator hands proposals to tools/registry.py.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class LLMMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_call_id: str | None = None
    name: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class ToolSpec(BaseModel):
    """OpenAI-style function spec built from tools/registry.py."""

    name: str
    description: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class LLMChunk(BaseModel):
    kind: Literal["text", "tool_call", "done"]
    text: str = ""
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    first_token_ms: int | None = None
    # Provider-specific fields of a tool call that must be sent back unchanged with the
    # assistant message (e.g. Gemini's ``extra_content.google.thought_signature``).
    extra: dict[str, Any] | None = None
    finish_reason: str | None = None  # on the "done" chunk


class KeyNotSet(BaseModel):
    """Returned by ``get_llm`` instead of a provider when its key is missing.

    Falsy, so ``if not (llm := get_llm()):`` degrades to listen-only. Never raised.
    """

    name: str = "LLM"
    env: list[str] = Field(default_factory=list)

    @property
    def message(self) -> str:
        return f"Key not set: {self.name}"

    def __bool__(self) -> bool:
        return False


class LLMError(RuntimeError):
    """The endpoint answered with an error or a malformed stream. Never contains the key."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class LLMProvider(Protocol):
    name: str
    model: str

    def stream(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        temperature: float = 0.3,
    ) -> AsyncIterator[LLMChunk]:
        """Stream a reply. Must yield the first chunk fast; the caller enforces
        ``LLM_FIRST_TOKEN_TIMEOUT_MS`` (1.2 s, holding line) and ``LLM_HARD_TIMEOUT_MS``
        (6 s) via resilience.timeouts.first_item_with_holding.
        """
        ...

    async def aclose(self) -> None: ...
