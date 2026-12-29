"""What happens now, for the page: the queue of calls, the stage, and the lines of the call that
is running. Kept in the lab's Redis, because the runner and the web server are two processes."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import redis

QUEUE, STATE, LIVE = "lab:queue", "lab:state", "lab:live"


def connect() -> redis.Redis:
    url = os.environ["REDIS_URL"].rsplit("/", 1)[0] + "/9"  # not the database that Anshin uses
    return redis.Redis.from_url(url, decode_responses=True)


class Board:
    def __init__(self, r: redis.Redis) -> None:
        self.r = r

    # --- the stage: idle, starting, running, waiting, scoring, error
    def stage(self, stage: str, detail: str = "", **more: Any) -> None:
        self.r.set(STATE, json.dumps(self.state() | {"stage": stage, "detail": detail} | more))

    def state(self) -> dict[str, Any]:
        return json.loads(self.r.get(STATE) or '{"stage": "idle", "detail": ""}')

    # --- the queue
    def queue(self) -> list[str]:
        return self.r.lrange(QUEUE, 0, -1)

    def add(self, keys: list[str]) -> int:
        waiting = set(self.queue())
        new = [k for k in dict.fromkeys(keys) if k not in waiting]
        if new:
            self.r.rpush(QUEUE, *new)
        return len(new)

    def next(self) -> str | None:
        return self.r.lindex(QUEUE, 0)

    def done(self, key: str) -> None:
        self.r.lrem(QUEUE, 1, key)

    def clear(self) -> None:
        self.r.delete(QUEUE, LIVE)

    # --- the call that is running
    def call(self, key: str | None) -> None:
        if key is None:
            self.r.delete(LIVE)
        else:
            self.r.set(LIVE, json.dumps({"key": key, "began": time.time(), "lines": []}))

    def line(self, said: str, reply: str | None, seconds: float | None) -> None:
        live = self.live()
        if live is None:
            return
        if reply is not None:  # the same line again, now with the answer
            live["lines"].pop()
        live["lines"].append([said, reply, seconds])
        self.r.set(LIVE, json.dumps(live))

    def live(self) -> dict[str, Any] | None:
        raw = self.r.get(LIVE)
        return json.loads(raw) if raw else None
