"""Fixed-window rate limits in Redis, behind a small interface so tests use memory."""

import time
from typing import Protocol

from redis.asyncio import Redis

from lecture_assistant.core.errors import RateLimitedError


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_s: int) -> int | None:
        """Count one hit. Returns seconds to wait when over the limit, else None."""
        ...


class RedisRateLimiter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def hit(self, key: str, limit: int, window_s: int) -> int | None:
        window = int(time.time()) // window_s
        redis_key = f"ratelimit:{key}:{window}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_s + 1)
            count, _ = await pipe.execute()
        if int(count) > limit:
            return window_s - int(time.time()) % window_s
        return None


class MemoryRateLimiter:
    """Single-process limiter for tests and Redis-less local runs."""

    def __init__(self) -> None:
        self._counts: dict[str, int] = {}

    async def hit(self, key: str, limit: int, window_s: int) -> int | None:
        window = int(time.time()) // window_s
        redis_key = f"{key}:{window}"
        self._counts[redis_key] = self._counts.get(redis_key, 0) + 1
        if self._counts[redis_key] > limit:
            return window_s - int(time.time()) % window_s
        return None


async def enforce(limiter: RateLimiter, key: str, limit: int, window_s: int = 60) -> None:
    retry_after = await limiter.hit(key, limit, window_s)
    if retry_after is not None:
        raise RateLimitedError(max(retry_after, 1))
