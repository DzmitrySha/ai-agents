"""Effective per-principal limits: admins unlimited, keys from their row, users from policy.

Single source of truth for run creation, the scheduler, preflight and
`GET /v1/me/limits`, so the same principal never gets two different answers.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.auth.principal import Principal
from app.runtime import run_limits
from app.settings import Settings

_KEY_KINDS = ("service", "mcp")


@dataclass(frozen=True)
class EffectiveLimits:
    daily_runs: int | None = None
    daily_tokens: int | None = None
    runs_per_minute: int | None = None
    max_concurrent: int | None = None


def _positive(value: int | None) -> int | None:
    """0/None → без лимита."""
    return value or None


def effective_limits(p: Principal, settings: Settings) -> EffectiveLimits:
    # Bootstrap env keys are superadmins by scope, but stay capped and visible.
    if p.kind in _KEY_KINDS and p.id == "env":
        return EffectiveLimits(
            daily_runs=_positive(run_limits.bootstrap_daily_run_limit(settings)),
            daily_tokens=_positive(run_limits.bootstrap_daily_token_limit(settings)),
        )
    if p.is_superadmin or p.app_role == "admin":
        return EffectiveLimits()
    if p.kind in _KEY_KINDS:
        return EffectiveLimits(
            daily_runs=_positive(p.daily_run_limit),
            daily_tokens=_positive(p.daily_token_limit),
            runs_per_minute=_positive(p.runs_per_minute),
            max_concurrent=_positive(p.max_concurrent),
        )
    # Humans: individual limit → project setting → env; token budget is global.
    return EffectiveLimits(
        daily_runs=_positive(p.daily_run_limit)
        or _positive(run_limits.user_daily_run_limit(settings)),
        daily_tokens=_positive(run_limits.user_daily_token_limit(settings)),
    )
