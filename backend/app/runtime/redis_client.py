"""Lazy shared async Redis client for rate limits and the tool cache.

Redis is optional: without ``REDIS_URL`` every caller degrades to a no-op and
logs a warning instead of failing the request.
"""

from __future__ import annotations

from typing import Any

from app.logging_setup import logger
from app.settings import get_settings

_client: Any = None
_url: str | None = None


def get_redis() -> Any:
    """Return the shared client, re-created when ``REDIS_URL`` changes."""
    global _client, _url
    url = (get_settings().redis_url or "").strip()
    if not url:
        return None
    if _client is None or _url != url:
        try:
            import redis.asyncio as redis_async

            _client = redis_async.Redis.from_url(url, decode_responses=True)
            _url = url
        except Exception as exc:  # noqa: BLE001 - optional dependency/runtime
            logger.warning("redis unavailable: {}", exc)
            _client = None
    return _client


async def close_redis() -> None:
    global _client, _url
    if _client is not None:
        try:
            await _client.aclose()
        except Exception:  # noqa: BLE001 - best effort shutdown
            pass
    _client = None
    _url = None
