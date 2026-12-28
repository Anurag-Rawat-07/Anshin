"""How many LLM requests the lab has sent: in the last minute (Redis) and today (a file, so that it
survives a restart). Google's day starts at midnight in California, which is 13:30 in India in
winter and 12:30 in summer. Requests of others with the same key are not known here."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

GOOGLE = ZoneInfo("America/Los_Angeles")


def today() -> str:
    return f"{datetime.now(GOOGLE):%Y-%m-%d}"


def next_day() -> datetime:
    """When the day's limit opens again."""
    now = datetime.now(GOOGLE)
    return datetime(now.year, now.month, now.day, tzinfo=GOOGLE) + timedelta(days=1)


class Limits:
    def __init__(self, redis: Any, file: Path, model: str, per_day: int) -> None:
        self.redis, self.file, self.model, self.per_day = redis, file, model, per_day
        self.key = f"lab:requests:{model}"

    def _read(self) -> dict[str, dict[str, int]]:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def add(self, n: int) -> None:
        now = time.time()
        self.redis.zadd(self.key, {uuid.uuid4().hex: now for _ in range(n)})
        self.redis.expire(self.key, 120)
        used = self._read()
        day = used.setdefault(today(), {})
        day[self.model] = day.get(self.model, 0) + n
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        part.write_text(json.dumps(used, indent=1), encoding="utf-8")
        part.replace(self.file)

    def last_minute(self) -> int:
        return self.redis.zcount(self.key, time.time() - 60, "+inf")

    def used_today(self) -> int:
        return self._read().get(today(), {}).get(self.model, 0)

    def left_today(self) -> int:
        return max(0, self.per_day - self.used_today()) if self.per_day else 1_000_000
