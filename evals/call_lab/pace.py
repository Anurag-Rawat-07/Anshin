"""Keeps the lab under the LLM's limits.

The api logs every request ("HTTP Request: POST .../chat/completions") and every failure, so the
log says how many requests the engine really sent. ``turn()`` waits before a caller's line until
there is room in the current minute. After an HTTP 429 the lab waits as long as Google asks and
makes the call again: the lab itself used up the limit. A used-up day stops the run: what is done
is saved, and the next run goes on from there. Every other LLM failure, such as a slow answer, can
happen to a real caller too, so that call counts as it is.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from pathlib import Path

REQUEST = re.compile(r"HTTP Request: POST \S*/chat/completions")
FAILED = re.compile(r"LLM attempt \d+ failed: ")
LIMIT = re.compile(r"LLM attempt \d+ failed: [^\n]*429")
RETRY_IN = re.compile(r"retry in ([\d.]+)\s*s|\"retryDelay\":\s*\"([\d.]+)s\"", re.IGNORECASE)
PER_DAY = re.compile(r"PerDay|per day", re.IGNORECASE)
RESERVE = 4  # what one caller's line can need: two or three tool rounds and the answer


class DayLimit(Exception):
    """No more LLM requests today, or MAX_REQUESTS is reached."""


class Pace:
    def __init__(self, log: str | Path, *, per_minute: int = 15, max_requests: int = 0) -> None:
        self.log, self.per_minute, self.max_requests = Path(log), per_minute, max_requests
        self.used = 0
        self._recent: deque[tuple[float, int]] = deque()
        self._offset = self.size()

    def size(self) -> int:
        return self.log.stat().st_size if self.log.exists() else 0

    def text_since(self, offset: int) -> str:
        if not self.log.exists():
            return ""
        with open(self.log, "rb") as f:
            f.seek(offset)
            return f.read().decode("utf-8", "replace")

    def count(self) -> int:
        """Requests in the last minute."""
        text = self.text_since(self._offset)
        self._offset += len(text.encode("utf-8", "replace"))
        self.add(len(REQUEST.findall(text)))
        now = time.monotonic()
        while self._recent and now - self._recent[0][0] > 60:
            self._recent.popleft()
        return sum(n for _, n in self._recent)

    def add(self, n: int) -> None:
        if n:
            self.used += n
            self._recent.append((time.monotonic(), n))

    async def turn(self) -> None:
        while self.per_minute and self.count() + RESERVE > self.per_minute:
            await asyncio.sleep(1)
        self.count()
        if self.max_requests and self.used + RESERVE > self.max_requests:
            raise DayLimit(f"MAX_REQUESTS={self.max_requests} is reached ({self.used} used)")

    def failures(self, offset: int) -> tuple[int, float]:
        """(failed LLM attempts since ``offset``, seconds to wait before the same call is made
        again; 0 = keep the call)."""
        text = self.text_since(offset)
        failed = len(FAILED.findall(text))
        if not LIMIT.search(text):
            return failed, 0.0
        if PER_DAY.search(text):
            raise DayLimit("the LLM's daily limit is used up")
        waits = [float(a or b) for a, b in RETRY_IN.findall(text)]
        return failed, max(waits, default=60.0) + 1
