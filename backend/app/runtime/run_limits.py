"""Project-wide run limits: DB overrides replace env defaults at runtime.

The values live in `app_settings.run_limits` and are installed into this module
at startup and after each save, so hot paths (run creation, queue check,
sub-runs, scheduler) read them without a DB round-trip.
"""

from __future__ import annotations

from typing import Any

from app.settings import Settings

KEYS = (
    "user_daily_run_limit",
    "user_daily_token_limit",
    "max_queued",
    "max_subruns_per_run",
    "bootstrap_daily_run_limit",
    "bootstrap_daily_token_limit",
)
_MINIMUM = {
    "user_daily_run_limit": 0,
    "user_daily_token_limit": 0,
    "max_queued": 1,
    "max_subruns_per_run": 1,
    "bootstrap_daily_run_limit": 0,
    "bootstrap_daily_token_limit": 0,
}

_overrides: dict[str, int] = {}


def normalize(values: dict[str, Any] | None) -> dict[str, int]:
    """Keep only known keys with int values above their minimum."""
    clean: dict[str, int] = {}
    for key in KEYS:
        value = (values or {}).get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        if value >= _MINIMUM[key]:
            clean[key] = value
    return clean


def set_overrides(values: dict[str, Any] | None) -> dict[str, int]:
    _overrides.clear()
    _overrides.update(normalize(values))
    return dict(_overrides)


def overrides() -> dict[str, int]:
    return dict(_overrides)


def user_daily_run_limit(settings: Settings) -> int:
    return _overrides.get("user_daily_run_limit", settings.user_daily_run_limit)


def user_daily_token_limit(settings: Settings) -> int:
    return _overrides.get("user_daily_token_limit", settings.user_daily_token_limit)


def max_queued(settings: Settings) -> int:
    return max(1, _overrides.get("max_queued", settings.run_max_queued))


def max_subruns_per_run(settings: Settings) -> int:
    return max(
        1, _overrides.get("max_subruns_per_run", settings.run_max_subruns_per_run)
    )


def bootstrap_daily_run_limit(settings: Settings) -> int:
    return _overrides.get(
        "bootstrap_daily_run_limit", settings.bootstrap_daily_run_limit
    )


def bootstrap_daily_token_limit(settings: Settings) -> int:
    return _overrides.get(
        "bootstrap_daily_token_limit", settings.bootstrap_daily_token_limit
    )
