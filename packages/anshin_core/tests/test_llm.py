"""A0.1: OpenAI-compatible / Gemini streaming adapter, against httpx.MockTransport."""

from __future__ import annotations

import json

import httpx
import pytest
from anshin_core.config import Settings
from anshin_core.llm import KeyNotSet, LLMError, LLMMessage, ToolSpec, get_llm
from anshin_core.llm.gemini import GeminiProvider
from anshin_core.llm.openai_compatible import OpenAICompatibleProvider

HELLO = [LLMMessage(role="user", content="hi")]
TOOL = ToolSpec(name="check_slots", description="slots", parameters={"type": "object"})


def sse(*events: dict | str) -> bytes:
    lines = [f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events]
    return "".join(lines).encode()


def delta(finish: str | None = None, **d) -> dict:
    return {"choices": [{"index": 0, "delta": d, "finish_reason": finish}]}


def provider(body: bytes, status: int = 200, seen: list | None = None, cls=GeminiProvider):
    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(req)
        return httpx.Response(status, content=body, headers={"content-type": "text/event-stream"})

    kw = dict(api_key="test-key", model="m", base_url="https://llm.test/v1/")
    if cls is OpenAICompatibleProvider:
        transport = httpx.MockTransport(handler)
        return cls(kw["base_url"], kw["api_key"], kw["model"], transport=transport)
    return cls(**kw, transport=httpx.MockTransport(handler))


async def collect(p, messages=HELLO, tools=()):
    return [c async for c in p.stream(messages, tools)]


# --------------------------------------------------------------------- key not set


def test_key_not_set_for_gemini() -> None:
    r = get_llm(Settings(_env_file=None, gemini_api_key=""))
    assert isinstance(r, KeyNotSet) and not r
    assert r.message == "Key not set: LLM"
    assert r.env == ["GEMINI_API_KEY"]


def test_key_not_set_for_openai_compatible_needs_url_and_key() -> None:
    s = Settings(_env_file=None, llm_provider="openai_compatible", openai_compatible_api_key="k")
    r = get_llm(s)
    assert isinstance(r, KeyNotSet)
    assert "OPENAI_COMPATIBLE_BASE_URL" in r.env


def test_key_set_returns_provider_with_config_timeout() -> None:
    p = get_llm(
        Settings(_env_file=None, gemini_api_key="k", llm_http_timeout_ms=4000, llm_backup_model="")
    )
    assert isinstance(p, GeminiProvider) and p
    assert p._client.timeout.read == 4.0


# ------------------------------------------------------------------------ streaming


async def test_streams_text_then_done_with_first_token_ms() -> None:
    seen: list[httpx.Request] = []
    body = sse(delta(content="ನಮ"), delta(content="ಸ್ಕಾರ"), delta("stop"), "[DONE]")
    chunks = await collect(provider(body, seen=seen))
    assert [c.kind for c in chunks] == ["text", "text", "done"]
    assert "".join(c.text for c in chunks) == "ನಮಸ್ಕಾರ"
    assert chunks[0].first_token_ms is not None and chunks[1].first_token_ms is None
    assert chunks[-1].finish_reason == "stop"
    req = seen[0]
    assert req.url.path == "/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer test-key"
    sent = json.loads(req.content)
    assert sent["stream"] is True and "tools" not in sent
    assert sent["messages"] == [{"role": "user", "content": "hi"}]  # None fields dropped


async def test_tool_call_assembled_from_openai_style_deltas() -> None:
    body = sse(
        delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "check_"}}]),
        delta(tool_calls=[{"index": 0, "function": {"name": "slots", "arguments": '{"date": '}}]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": '"2026-12-01"}'}}]),
        delta(tool_calls=[{"index": 1, "id": "c2", "function": {"name": "queue_status"}}]),
        delta("tool_calls"),
        "[DONE]",
    )
    seen: list[httpx.Request] = []
    chunks = await collect(provider(body, seen=seen, cls=OpenAICompatibleProvider), tools=[TOOL])
    calls = [c for c in chunks if c.kind == "tool_call"]
    assert [(c.tool_call_id, c.tool_name, c.tool_args) for c in calls] == [
        ("c1", "check_slots", {"date": "2026-12-01"}),
        ("c2", "queue_status", {}),
    ]
    assert chunks[-1].kind == "done" and chunks[-1].finish_reason == "tool_calls"
    tools = json.loads(seen[0].content)["tools"]
    assert tools == [{"type": "function", "function": TOOL.model_dump()}]


async def test_gemini_style_tool_calls_without_index_and_stop_finish() -> None:
    sig = {"google": {"thought_signature": "abc"}}
    body = sse(
        delta(
            "stop",
            tool_calls=[
                {
                    "id": "g1",
                    "type": "function",
                    "extra_content": sig,
                    "function": {"name": "check_slots", "arguments": '{"department": "Medicine"}'},
                },
                {
                    "id": "g2",
                    "type": "function",
                    "function": {"name": "queue_status", "arguments": "{}"},
                },
            ],
        ),
        "[DONE]",
    )
    chunks = await collect(provider(body), tools=[TOOL])
    calls = [c for c in chunks if c.kind == "tool_call"]
    assert [c.tool_name for c in calls] == ["check_slots", "queue_status"]
    assert calls[0].tool_args == {"department": "Medicine"}
    assert calls[0].extra == {"extra_content": sig}
    assert calls[0].first_token_ms is not None  # first yielded chunk


async def test_http_error_raises_llm_error_without_key() -> None:
    with pytest.raises(LLMError) as exc:
        await collect(provider(b'{"error": "API key not valid"}', status=400))
    assert exc.value.status == 400
    assert "test-key" not in str(exc.value)


async def test_invalid_tool_arguments_raise() -> None:
    bad = {"index": 0, "id": "x", "function": {"name": "t", "arguments": "{oops"}}
    body = sse(delta("tool_calls", tool_calls=[bad]))
    with pytest.raises(LLMError):
        await collect(provider(body))


async def test_ignores_keepalives_and_stream_without_done_marker() -> None:
    body = b": keep-alive\n\n" + sse(delta(content="ok"), delta("stop"))
    chunks = await collect(provider(body))
    assert [c.kind for c in chunks] == ["text", "done"]


async def test_transport_error_becomes_llm_error() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    p = GeminiProvider("k", "m", "https://llm.test/", transport=httpx.MockTransport(boom))
    with pytest.raises(LLMError):
        await collect(p)
