"""Two models for one answer (llm/backup.py)."""

from __future__ import annotations

import asyncio

import pytest
from anshin_core.config import Settings
from anshin_core.llm import LLMError, LLMMessage, get_llm
from anshin_core.llm.backup import WithBackup
from anshin_core.llm.base import LLMChunk
from anshin_core.llm.gemini import GeminiProvider

HELLO = [LLMMessage(role="user", content="hello")]


class Model:
    def __init__(self, name: str, wait_s: float = 0.0, error: LLMError | None = None):
        self.name = self.model = name
        self.wait_s, self.error = wait_s, error
        self.asked = self.stopped = 0

    async def stream(self, messages, tools=(), *, temperature=0.3):
        self.asked += 1
        try:
            await asyncio.sleep(self.wait_s)
            if self.error:
                raise self.error
            yield LLMChunk(kind="text", text=self.name)
            await asyncio.sleep(0)
            yield LLMChunk(kind="done")
        except (asyncio.CancelledError, GeneratorExit):
            self.stopped += 1
            raise

    async def aclose(self) -> None: ...


async def answer(first: Model, second: Model, after_ms: int = 20) -> str:
    chunks = [c async for c in WithBackup(first, second, after_ms).stream(HELLO)]
    assert [c.kind for c in chunks] == ["text", "done"]  # one answer, whole
    return chunks[0].text


async def test_a_quick_model_is_the_only_one_that_is_asked():
    first, second = Model("a"), Model("b")
    assert await answer(first, second) == "a" and second.asked == 0


async def test_the_backup_answers_when_the_first_is_slow():
    first, second = Model("a", 5), Model("b")
    assert await answer(first, second) == "b" and first.stopped == 1


async def test_the_first_still_wins_if_it_is_faster_than_the_backup():
    first, second = Model("a", 0.05), Model("b", 5)
    assert await answer(first, second) == "a" and second.stopped == 1


async def test_an_error_asks_the_backup_at_once():
    limit = LLMError("HTTP 429", status=429)
    assert await answer(Model("a", error=limit), Model("b"), after_ms=60_000) == "b"
    assert await answer(Model("a", 0.05), Model("b", error=limit)) == "a"


async def test_two_errors_are_the_error_of_the_first():
    first, second = Model("a", error=LLMError("first")), Model("b", error=LLMError("second"))
    with pytest.raises(LLMError, match="first"):
        await answer(first, second)


async def test_a_turn_that_is_given_up_stops_both_requests():
    first, second = Model("a", 5), Model("b", 5)
    stream = WithBackup(first, second, 10).stream(HELLO)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(anext(stream), 0.1)
    assert first.stopped == second.stopped == 1


def test_the_backup_is_a_setting():
    key = {"_env_file": None, "gemini_api_key": "k"}
    both = get_llm(Settings(**key))
    assert isinstance(both, WithBackup) and both.model != both.second.model
    assert isinstance(get_llm(Settings(**key, llm_backup_model="")), GeminiProvider)
    assert isinstance(get_llm(Settings(**key, llm_model="m", llm_backup_model="m")), GeminiProvider)
