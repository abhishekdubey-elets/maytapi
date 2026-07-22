"""Shared async Redis client + small helpers (cache, locks, rate-limit, idempotency)."""

from __future__ import annotations

from typing import Any

import redis.asyncio as aioredis

from app.core.config import settings

_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    """Return a lazily-created, pooled Redis client (singleton)."""
    global _client
    if _client is None:
        _client = aioredis.from_url(
            str(settings.redis_url), encoding="utf-8", decode_responses=True, health_check_interval=30
        )
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def ping() -> bool:
    try:
        return bool(await get_redis().ping())
    except Exception:  # noqa: BLE001
        return False


# --- Token-bucket rate limiter (atomic via Lua) --------------------------------------------------
_RATE_LIMIT_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local current = redis.call('INCR', key)
if current == 1 then
  redis.call('EXPIRE', key, window)
end
local ttl = redis.call('TTL', key)
return {current, ttl}
"""


async def rate_limit(key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
    """Fixed-window counter. Returns ``(allowed, remaining, reset_seconds)``."""
    redis = get_redis()
    current, ttl = await redis.eval(_RATE_LIMIT_LUA, 1, f"rl:{key}", limit, window_seconds)
    remaining = max(0, limit - int(current))
    return int(current) <= limit, remaining, int(ttl)


# --- Idempotency ---------------------------------------------------------------------------------
async def idempotency_get(key: str) -> str | None:
    return await get_redis().get(f"idem:{key}")


async def idempotency_set(key: str, value: str, ttl_seconds: int = 86_400) -> bool:
    """Set only if absent. Returns True if this caller won the key."""
    return bool(await get_redis().set(f"idem:{key}", value, nx=True, ex=ttl_seconds))


async def publish(channel: str, payload: str) -> None:
    await get_redis().publish(channel, payload)


async def cache_get_json(key: str) -> Any | None:
    import orjson

    raw = await get_redis().get(key)
    return orjson.loads(raw) if raw else None


async def cache_set_json(key: str, value: Any, ttl_seconds: int = 60) -> None:
    import orjson

    await get_redis().set(key, orjson.dumps(value).decode(), ex=ttl_seconds)
