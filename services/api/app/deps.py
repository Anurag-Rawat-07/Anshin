"""Shared singletons: settings and the Redis client."""

from __future__ import annotations

from datetime import timedelta, timezone

import redis.asyncio as aioredis
from anshin_core.config import get_settings

settings = get_settings()
HOSPITAL_ID = settings.hospital_id
# India has no DST; a fixed offset avoids depending on tzdata in slim images.
IST = timezone(timedelta(hours=5, minutes=30), "IST")

_redis: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis
