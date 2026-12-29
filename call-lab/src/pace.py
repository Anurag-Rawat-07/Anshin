"""Keeps the lab under the LLM's limits: requests a minute, and requests a day.

The api logs every request ("HTTP Request: POST .../chat/completions") and every failure, so the
log says how many requests the engine really sent. ``turn()`` waits before a caller's line until
there is room in the current minute. After an HTTP 429 the lab waits as long as Google asks and
makes the call again: the lab itself used up the limit. A used-up day stops the run: what is done
is saved, and the next run goes on from there. The lab also counts its own requests of the day
(``limits.py``) and stops before the day's limit. Every other LLM failure, such as a slow answer,
can happen to a real caller too, so that call counts as it is.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

# an answered request, or one that Gemini never answered: it counts for the limit too
REQUEST = re.compile(
    r"HTTP Request: POST \S*/chat/completions|LLM attempt \d+ failed: \S+ (?:Read|Connect)Timeout"
)
FAILED = re.compile(r"LLM attempt \d+ failed: ")
LIMIT = re.compile(r"LLM attempt \d+ failed: [^\n]*429")
RETRY_IN = re.compile(r"retry in ([\d.]+)\s*s|\"retryDelay\":\s*\"([\d.]+)s\"", re.IGNORECASE)
PER_DAY = re.compile(r"PerDay|per day", re.IGNORECASE)
RESERVE = 4  # what one caller's line can need: two or three tool rounds and the answer


class DayLimit(Exception):
    """No more LLM requests today."""


class Pace:
    def __init__(self, log: str | Path, *, per_minute: int = 15, limits: Any = None) -> None:
        """``limits``: remembers the requests outside this process (``limits.Limits``)."""
        self.log, self.per_minute, self.limits = Path(log), per_minute, limits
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
        here = sum(n for _, n in self._recent)
        # the batch before this one can have used some of this minute
        return max(here, self.limits.last_minute()) if self.limits else here

    def add(self, n: int) -> None:
        if n:
            self.used += n
            self._recent.append((time.monotonic(), n))
            if self.limits:
                self.limits.add(n)

    async def turn(self) -> None:
        """Waits until one more line of a caller fits into this minute."""
        reserve = min(RESERVE, self.per_minute)
        while self.per_minute and self.count() + reserve > self.per_minute:
            await asyncio.sleep(1)
        self.count()
        if self.limits and self.limits.left_today() < RESERVE:
            raise DayLimit(f"the lab has used its {self.limits.per_day} requests of today")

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
