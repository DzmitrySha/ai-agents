"""Small async TTL cache for raw tool responses (Redis or in-process).

Redis is optional: without ``REDIS_URL`` the cache lives in the process and is
bounded.  Redis errors never break a tool call; the caller falls back locally.
"""

from __future__ import annotations

import hashlib
import time
from typing import Any

from app.logging_setup import logger
from app.runtime.redis_client import close_redis, get_redis

_MAX_LOCAL_ENTRIES = 256
_local: dict[str, tuple[float, dict[str, Any]]] = {}


def _valid(key: str) -> dict[str, Any] | None:
    entry = _local.get(key)
    if entry is None:
        return None
    expires_at, value = entry
    if expires_at <= time.monotonic():
        _local.pop(key, None)
        return None
    return value


async def get_json(key: str) -> dict[str, Any] | None:
    client = get_redis()
    if client is not None:
        try:
            raw = await client.get(key)
            if raw:
                import json

                value = json.loads(raw)
                return value if isinstance(value, dict) else None
        except Exception as exc:  # noqa: BLE001 - cache is best effort
            logger.warning("redis cache get failed: {}", exc)
    return _valid(key)


async def set_json(key: str, value: dict[str, Any], ttl: int) -> None:
    if ttl <= 0:
        return
    client = get_redis()
    if client is not None:
        try:
            import json

            await client.set(key, json.dumps(value, ensure_ascii=False), ex=ttl)
        except Exception as exc:  # noqa: BLE001
            logger.warning("redis cache set failed: {}", exc)
    if len(_local) >= _MAX_LOCAL_ENTRIES:
        oldest = min(_local, key=lambda item: _local[item][0])
        _local.pop(oldest, None)
    _local[key] = (time.monotonic() + ttl, value)


async def clear_for_tests() -> None:
    _local.clear()
    await close_redis()


def cache_key(
    tool_slug: str, method: str, full_url: str, headers: dict[str, str]
) -> str:
    fingerprint = "\n".join(
        [method.upper(), full_url, "\n".join(f"{k}={v}" for k, v in sorted(headers.items()))]
    )
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    return f"toolcache:{tool_slug}:{digest}"
