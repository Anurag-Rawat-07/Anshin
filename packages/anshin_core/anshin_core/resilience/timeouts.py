"""Every outbound call has a timeout."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable
from typing import TypeVar

T = TypeVar("T")


class StageTimeout(TimeoutError):
    def __init__(self, stage: str, ms: int):
        super().__init__(f"{stage} exceeded {ms} ms")
        self.stage = stage
        self.ms = ms


async def with_timeout(aw: Awaitable[T], ms: int, stage: str) -> T:
    try:
        return await asyncio.wait_for(aw, timeout=ms / 1000)
    except TimeoutError as exc:
        raise StageTimeout(stage, ms) from exc


async def first_item_within(it: AsyncIterator[T], ms: int, stage: str) -> AsyncIterator[T]:
    """Re-yield ``it`` but raise StageTimeout if the *first* item is later than ``ms``.

    Used for "LLM: no first token within LLM_FIRST_TOKEN_TIMEOUT_MS (3 s)".
    """
    try:
        first = await asyncio.wait_for(it.__anext__(), timeout=ms / 1000)
    except StopAsyncIteration:
        return
    except TimeoutError as exc:
        raise StageTimeout(stage, ms) from exc
    yield first
    async for item in it:
        yield item
