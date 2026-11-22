"""Redis-backed atomic rate limiter and progressive login lockout."""

import hashlib
import hmac
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import cast

from redis.asyncio import Redis

from app.core.config import Settings

_FIXED_WINDOW_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
end
local ttl = redis.call("TTL", KEYS[1])
if ttl < 0 then
    ttl = tonumber(ARGV[1])
    redis.call("EXPIRE", KEYS[1], ttl)
end
return {current, ttl}
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of a rate-limit or lockout check."""

    allowed: bool
    retry_after_seconds: int
    current_count: int


def create_redis_client(settings: Settings, *, db: int = 1) -> Redis:
    """Create an async Redis client authenticated from Docker secret."""
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        db=db,
        password=settings.redis_password.get_secret_value(),
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=3,
    )


def _hash_identifier(value: str, *, salt: str) -> str:
    normalized = value.strip().lower().encode("utf-8")
    return hmac.new(salt.encode("utf-8"), normalized, hashlib.sha256).hexdigest()


class AuthRateLimiter:
    """Atomic Redis rate limiter and progressive login lockout controller."""

    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._settings = settings
        self._salt = settings.jwt_secret.get_secret_value()

    def _key(self, namespace: str, identifier: str) -> str:
        hashed = _hash_identifier(identifier, salt=self._salt)
        return f"aidetector:rl:{namespace}:{hashed}"

    async def _eval_window(self, key: str, window_seconds: int) -> tuple[int, int]:
        raw_call = self._redis.eval(_FIXED_WINDOW_LUA, 1, key, str(window_seconds))
        result = await cast(Awaitable[list[int]], raw_call)
        return int(result[0]), max(int(result[1]), 1)

    async def check_rate_limit(
        self,
        *,
        namespace: str,
        identifier: str,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Atomically increment counter and return whether request is permitted."""
        key = self._key(namespace, identifier)
        count, ttl = await self._eval_window(key, window_seconds)
        return RateLimitResult(
            allowed=count <= limit,
            retry_after_seconds=0 if count <= limit else ttl,
            current_count=count,
        )

    async def get_login_lockout_ttl(self, *, email: str) -> int:
        """Return remaining lockout seconds for an email, or 0 if not locked."""
        lock_key = self._key("login_lock", email)
        ttl = int(await self._redis.ttl(lock_key))
        return ttl if ttl > 0 else 0

    async def record_login_failure(self, *, email: str) -> int:
        """Increment failure counter and apply progressive lockout when threshold reached."""
        fail_key = self._key("login_fail", email)
        window = self._settings.auth_login_window_seconds
        failures, _ = await self._eval_window(fail_key, window)

        threshold = self._settings.auth_lockout_threshold
        base = self._settings.auth_lockout_base_seconds
        if failures >= threshold * 3:
            lock_seconds = base * 12
        elif failures >= threshold * 2:
            lock_seconds = base * 3
        elif failures >= threshold:
            lock_seconds = base
        else:
            return 0

        lock_key = self._key("login_lock", email)
        await self._redis.set(lock_key, "1", ex=lock_seconds)
        return lock_seconds

    async def reset_login_failures(self, *, email: str) -> None:
        """Clear login failure and lockout keys after a successful login."""
        fail_key = self._key("login_fail", email)
        lock_key = self._key("login_lock", email)
        await self._redis.delete(fail_key, lock_key)
