"""`/v1/stats`: usage analytics for runs, tools and API (chart-ready aggregates)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.deps import SessionDep, require_csrf, require_scope
from app.auth.principal import Principal
from app.models import utcnow
from app.repos import usage as usage_repo
from app.runtime.models import (
    StatsOverview,
    StatsPrincipalsOut,
    StatsQuotaOut,
    StatsUsageOut,
)

router = APIRouter(
    prefix="/v1/stats", tags=["stats"], dependencies=[Depends(require_csrf)]
)

DEFAULT_WINDOW_DAYS = 14


def _parse_date(value: str | None, field: str) -> date | None:
    if value is None or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field} must be an ISO date (YYYY-MM-DD)",
        ) from exc


def _window(date_from: str | None, date_to: str | None) -> tuple[datetime, datetime]:
    """Inclusive dates → [since, until) in UTC; default is the last 14 days."""
    today = utcnow().date()
    start = _parse_date(date_from, "from") or (
        today - timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    )
    end = _parse_date(date_to, "to") or today
    if end < start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="`to` must not be earlier than `from`",
        )
    since = datetime.combine(start, datetime.min.time()).replace(
        tzinfo=utcnow().tzinfo
    )
    until = datetime.combine(end + timedelta(days=1), datetime.min.time()).replace(
        tzinfo=utcnow().tzinfo
    )
    return since, until


@router.get("/overview", response_model=StatsOverview)
async def stats_overview(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("runs:read"))],
    days: int = Query(default=14, ge=1, le=90),
) -> StatsOverview:
    return await usage_repo.overview(session, days, principal)


@router.get("/usage", response_model=StatsUsageOut)
async def stats_usage(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("runs:read"))],
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    principal_kind: str | None = Query(default=None),
    principal_id: str | None = Query(default=None),
    agent: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    group_by: Literal["day", "principal", "agent", "principal_agent"] = Query(
        default="day"
    ),
) -> StatsUsageOut:
    since, until = _window(date_from, date_to)
    return await usage_repo.usage_breakdown(
        session,
        since=since,
        until=until,
        group_by=group_by,
        principal=principal,
        principal_kind=principal_kind,
        principal_id=principal_id,
        agent=agent,
        status=status_filter,
    )


@router.get("/principals", response_model=StatsPrincipalsOut)
async def stats_principals(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("runs:read"))],
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
) -> StatsPrincipalsOut:
    since, until = _window(date_from, date_to)
    return await usage_repo.principals_summary(
        session, since=since, until=until, principal=principal
    )


@router.get("/quota", response_model=StatsQuotaOut)
async def stats_quota(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("runs:read"))],
    day: str | None = Query(default=None),
) -> StatsQuotaOut:
    target = _parse_date(day, "day") or utcnow().date()
    since = datetime.combine(target, datetime.min.time()).replace(
        tzinfo=utcnow().tzinfo
    )
    return await usage_repo.quota_snapshot(session, since=since, principal=principal)
