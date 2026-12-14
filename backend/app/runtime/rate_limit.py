"""Per-principal RPM and concurrency limits.

RPM uses a Redis token bucket; without Redis (or on any Redis error) it degrades
to a no-op so a cache outage never blocks runs. Concurrency and daily quotas stay
database-enforced.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.logging_setup import logger
from app.models import RunRow
from app.runtime.redis_client import get_redis

# KEYS[1]=bucket key; ARGV: capacity, refill_per_second, now_ms
# Returns {allowed(0|1), tokens_left}
TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil or ts == nil then
  tokens = capacity
  ts = now
end
local elapsed = math.max(0, now - ts) / 1000
tokens = math.min(capacity, tokens + elapsed * refill)
local allowed = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, 120)
return {allowed, math.floor(tokens)}
"""

ACTIVE_STATUSES = ("queued", "running", "waiting_approval")


class RateLimited(Exception):
    """Too many top-level run starts for this principal within a minute."""

    def __init__(self, limit: int, retry_after: int = 1) -> None:
        self.limit = limit
        self.retry_after = max(1, retry_after)
        super().__init__(
            f"rate limit exceeded ({limit} runs per minute, retry in {self.retry_after}s)"
        )


class ConcurrencyLimitExceeded(Exception):
    """Too many unfinished top-level runs for this principal."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"concurrency limit exceeded ({limit} parallel runs)")


async def check_rpm(p: Principal, limit: int | None) -> None:
    if limit is None or p.is_superadmin:
        return
    key = f"rl:{p.kind}:{p.id}"
    try:
        import time

        client = get_redis()
        if client is None:
            return
        allowed, _left = await client.eval(
            TOKEN_BUCKET_LUA, 1, key, limit, limit / 60.0, int(time.time() * 1000)
        )
    except Exception as exc:  # noqa: BLE001 - fail-open on cache outage
        logger.warning("rate limit degraded: {}", exc)
        return
    if int(allowed) != 1:
        raise RateLimited(limit, retry_after=_retry_after(limit))


def _retry_after(limit: int) -> int:
    """A full bucket refills in 60s; one token takes 60/limit seconds."""
    return max(1, round(60 / max(1, limit)))


async def check_concurrency(
    session: AsyncSession, p: Principal, limit: int | None
) -> None:
    if limit is None or p.is_superadmin:
        return
    stmt = (
        select(func.count())
        .select_from(RunRow)
        .where(
            RunRow.principal_kind == p.kind,
            RunRow.principal_id == p.id,
            RunRow.depth == 0,
            RunRow.status.in_(ACTIVE_STATUSES),
        )
    )
    active = int((await session.execute(stmt)).scalar_one() or 0)
    if active >= limit:
        raise ConcurrencyLimitExceeded(limit)
