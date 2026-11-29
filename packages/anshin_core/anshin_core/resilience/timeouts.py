"""Every outbound call has a timeout."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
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

    Used for the STT/LLM stages that must fail fast.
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


async def first_item_with_holding(
    it: AsyncIterator[T],
    holding_ms: int,
    hard_ms: int,
    on_holding: Callable[[], Awaitable[None]],
    stage: str,
) -> AsyncIterator[T]:
    """Re-yield ``it``. If the first item is later than ``holding_ms``, call ``on_holding``
    (say "one moment") and *keep waiting* on the same stream; only after ``hard_ms`` in
    total raise StageTimeout. DECISIONS #27: the LLM's first token, 1.2 s / 6 s."""
    first_call = asyncio.ensure_future(it.__anext__())
    try:
        done, _ = await asyncio.wait({first_call}, timeout=holding_ms / 1000)
        if not done:
            await on_holding()
            remaining = max(hard_ms - holding_ms, 0) / 1000
            done, _ = await asyncio.wait({first_call}, timeout=remaining)
        if not done:
            raise StageTimeout(stage, hard_ms)
        first = first_call.result()
    except StopAsyncIteration:
        return
    finally:
        if not first_call.done():
            first_call.cancel()
    yield first
    async for item in it:
        yield item
