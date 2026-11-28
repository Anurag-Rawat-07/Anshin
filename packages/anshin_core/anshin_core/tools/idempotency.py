"""Idempotency keys: a repeated booking/message must not happen twice."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol


def idempotency_key(journey_id: str, tool: str, args: dict[str, Any]) -> str:
    """Deterministic key for (journey, tool, args). Same proposal twice -> same key."""
    canonical = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(f"{journey_id}|{tool}|{canonical}".encode()).hexdigest()[:32]
    return f"idem:{tool}:{digest}"


class IdempotencyStore(Protocol):
    async def get(self, key: str) -> dict[str, Any] | None: ...
    async def put(self, key: str, result: dict[str, Any], ttl_s: int = 86400) -> None: ...


class InMemoryIdempotencyStore:
    """For tests and single-process use."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    async def get(self, key: str) -> dict[str, Any] | None:
        return self._data.get(key)

    async def put(self, key: str, result: dict[str, Any], ttl_s: int = 86400) -> None:
        self._data[key] = result


class RedisIdempotencyStore:
    """Redis-backed store shared by the agent and api processes."""

    def __init__(self, redis: Any, prefix: str = "anshin:") -> None:
        self.redis = redis
        self.prefix = prefix

    async def get(self, key: str) -> dict[str, Any] | None:
        raw = await self.redis.get(self.prefix + key)
        return json.loads(raw) if raw else None

    async def put(self, key: str, result: dict[str, Any], ttl_s: int = 86400) -> None:
        await self.redis.set(self.prefix + key, json.dumps(result, default=str), ex=ttl_s)
