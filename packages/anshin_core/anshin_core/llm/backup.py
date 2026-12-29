"""Two models for one answer. A hosted model sometimes needs 5 seconds for what it usually does
in one, and a caller hears that as silence. If the first model has said nothing after a moment, or
answers with an error, the second one gets the same question. The first answer counts and the other
request is stopped, so the caller hears one answer, and only the winner can propose a tool."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Sequence

from .base import LLMChunk, LLMError, LLMMessage, LLMProvider, ToolSpec

log = logging.getLogger("anshin.llm")


class WithBackup:
    def __init__(self, first: LLMProvider, second: LLMProvider, after_ms: int):
        self.first, self.second, self.after_s = first, second, after_ms / 1000
        self.name, self.model = first.name, first.model

    async def stream(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        temperature: float = 0.3,
    ) -> AsyncIterator[LLMChunk]:
        streams: list[AsyncIterator[LLMChunk]] = []
        waiting: dict[asyncio.Task, AsyncIterator[LLMChunk]] = {}
        errors: list[LLMError] = []

        def ask(llm: LLMProvider) -> None:
            streams.append(llm.stream(messages, tools, temperature=temperature))
            waiting[asyncio.ensure_future(anext(streams[-1]))] = streams[-1]

        try:
            ask(self.first)
            await asyncio.wait(waiting, timeout=self.after_s)
            while True:
                for task in [t for t in waiting if t.done()]:
                    stream = waiting.pop(task)
                    try:
                        chunk = task.result()
                    except LLMError as exc:
                        errors.append(exc)
                        continue
                    if stream is not streams[0]:
                        log.info(
                            "%s was slow or failed: %s answered", self.model, self.second.model
                        )
                    await self._stop(waiting, [s for s in streams if s is not stream])
                    yield chunk
                    async for chunk in stream:
                        yield chunk
                    return
                if len(streams) == 1:
                    ask(self.second)
                if not waiting:
                    raise errors[0]
                await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
        finally:
            await self._stop(waiting, streams)

    @staticmethod
    async def _stop(waiting: dict, streams: list) -> None:
        for task in waiting:
            task.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)
        waiting.clear()
        for stream in streams:
            with contextlib.suppress(Exception):
                await stream.aclose()

    async def aclose(self) -> None:
        await self.first.aclose()
        await self.second.aclose()
