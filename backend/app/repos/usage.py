"""Usage analytics: append-only events plus in-process aggregation for charts.

Aggregation happens in Python so the same code works on PostgreSQL (prod) and
SQLite (tests); the control plane's volumes are small enough for that.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal, sees_all_stats
from app.logging_setup import logger
from app.models import McpServer, RunRow, ServiceKey, UsageEvent
from app.repos.auth import aware
from app.runtime import run_limits
from app.runtime.models import (
    AgentUsage,
    ApiDailyPoint,
    EndpointUsage,
    LatencyStats,
    RunsDailyPoint,
    StatsOverview,
    StatsPrincipalRow,
    StatsPrincipalsOut,
    StatsQuotaItem,
    StatsQuotaOut,
    StatsUsageBucket,
    StatsUsageOut,
    StatsUsageTotals,
    ToolDailyPoint,
    ToolUsage,
    utcnow,
)
from app.settings import get_settings

TRANSIENT_STATUSES = frozenset({"queued", "running"})
ERROR_STATUS = 400
RETENTION_DAYS = 180
TOP_LIMIT = 10


def _percentile(values: list[int], ratio: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(ratio * len(ordered)) - 1))
    return int(ordered[index])


def _day(value: datetime) -> str:
    return aware(value).date().isoformat()


async def record(
    session_factory,
    *,
    kind: str,
    agent_slug: str | None = None,
    tool_slug: str | None = None,
    run_id: str | None = None,
    principal_kind: str = "",
    principal_id: str = "",
    principal_label: str = "",
    key_fingerprint: str | None = None,
    method: str | None = None,
    path: str | None = None,
    status_code: int | None = None,
    duration_ms: int | None = None,
) -> None:
    """Best-effort insert: analytics must never break the request/run it measures."""
    try:
        async with session_factory() as session:
            session.add(
                UsageEvent(
                    kind=kind,
                    agent_slug=agent_slug,
                    tool_slug=tool_slug,
                    run_id=run_id,
                    principal_kind=principal_kind,
                    principal_id=principal_id,
                    principal_label=(principal_label or "")[:200],
                    key_fingerprint=key_fingerprint,
                    method=method,
                    path=(path or "")[:200] or None,
                    status_code=status_code,
                    duration_ms=duration_ms,
                )
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - swallow, log once per failure
        logger.warning("usage record failed ({}): {}", kind, exc)


async def purge(session: AsyncSession, days: int = RETENTION_DAYS) -> int:
    cutoff = utcnow() - timedelta(days=days)
    result = await session.execute(delete(UsageEvent).where(UsageEvent.ts < cutoff))
    await session.commit()
    return int(result.rowcount or 0)


async def overview(
    session: AsyncSession, days: int, principal: Principal | None = None
) -> StatsOverview:
    days = max(1, min(int(days), 90))
    today = utcnow().date()
    since = datetime.combine(today - timedelta(days=days - 1), datetime.min.time())
    dates = [(today - timedelta(days=days - 1 - offset)).isoformat() for offset in range(days)]
    scoped = principal is not None and not sees_all_stats(principal)

    runs_daily = {date: RunsDailyPoint(date=date) for date in dates}
    agents: dict[str, dict[str, Any]] = {}
    runs_total = runs_succeeded = 0
    tokens_total = 0

    runs_stmt = select(
        RunRow.created_at,
        RunRow.status,
        RunRow.agent_slug,
        RunRow.started_at,
        RunRow.finished_at,
        RunRow.total_tokens,
    ).where(RunRow.created_at >= since)
    if scoped:
        runs_stmt = runs_stmt.where(
            RunRow.principal_kind == principal.kind,
            RunRow.principal_id == principal.id,
        )
    run_rows = (await session.execute(runs_stmt)).all()
    for created_at, status, agent_slug, started_at, finished_at, total_tokens in run_rows:
        runs_total += 1
        tokens = int(total_tokens or 0)
        tokens_total += tokens
        point = runs_daily.get(_day(created_at))
        state = str(status)
        if point is not None:
            if state == "succeeded":
                point.succeeded += 1
            elif state == "failed":
                point.failed += 1
            elif state == "cancelled":
                point.cancelled += 1
            else:
                point.other += 1
        if state == "succeeded":
            runs_succeeded += 1
        slug = str(agent_slug or "")
        bucket = agents.setdefault(
            slug, {"runs": 0, "succeeded": 0, "failed": 0, "durations": [], "tokens": 0}
        )
        bucket["runs"] += 1
        bucket["tokens"] += tokens
        if state == "succeeded":
            bucket["succeeded"] += 1
        elif state == "failed":
            bucket["failed"] += 1
        if started_at is not None and finished_at is not None:
            elapsed = (aware(finished_at) - aware(started_at)).total_seconds() * 1000
            if elapsed >= 0:
                bucket["durations"].append(elapsed)

    queued_stmt = select(func.count(), func.min(RunRow.created_at)).where(
        RunRow.status == "queued"
    )
    if scoped:
        queued_stmt = queued_stmt.where(
            RunRow.principal_kind == principal.kind,
            RunRow.principal_id == principal.id,
        )
    queued_row = (await session.execute(queued_stmt)).one()
    queued_runs = int(queued_row[0] or 0)
    oldest_queued = queued_row[1]
    oldest_queued_seconds = (
        max(0, int((utcnow() - aware(oldest_queued)).total_seconds()))
        if oldest_queued is not None
        else None
    )

    tools_daily = {date: ToolDailyPoint(date=date) for date in dates}
    tools: dict[str, int] = {}
    tool_calls = 0
    tool_stmt = select(UsageEvent.ts, UsageEvent.tool_slug).where(
        UsageEvent.kind == "tool", UsageEvent.ts >= since
    )
    if scoped:
        tool_stmt = tool_stmt.where(
            UsageEvent.principal_kind == principal.kind,
            UsageEvent.principal_id == principal.id,
        )
    tool_rows = (await session.execute(tool_stmt)).all()
    for ts, tool_slug in tool_rows:
        tool_calls += 1
        point = tools_daily.get(_day(ts))
        if point is not None:
            point.calls += 1
        key = str(tool_slug or "")
        tools[key] = tools.get(key, 0) + 1

    api_daily = {date: ApiDailyPoint(date=date) for date in dates}
    api_total = api_errors = 0
    latencies: list[int] = []
    endpoints: dict[tuple[str, str], dict[str, Any]] = {}
    api_stmt = select(
        UsageEvent.ts,
        UsageEvent.method,
        UsageEvent.path,
        UsageEvent.status_code,
        UsageEvent.duration_ms,
    ).where(UsageEvent.kind == "api", UsageEvent.ts >= since)
    if scoped:
        api_stmt = api_stmt.where(
            UsageEvent.principal_kind == principal.kind,
            UsageEvent.principal_id == principal.id,
        )
    api_rows = (await session.execute(api_stmt)).all()
    for ts, method, path, status_code, duration_ms in api_rows:
        api_total += 1
        failed = status_code is not None and status_code >= ERROR_STATUS
        if failed:
            api_errors += 1
        point = api_daily.get(_day(ts))
        if point is not None:
            point.calls += 1
            if failed:
                point.errors += 1
        if duration_ms is not None:
            latencies.append(int(duration_ms))
        key = (str(method or ""), str(path or ""))
        bucket = endpoints.setdefault(key, {"calls": 0, "errors": 0, "durations": []})
        bucket["calls"] += 1
        if failed:
            bucket["errors"] += 1
        if duration_ms is not None:
            bucket["durations"].append(int(duration_ms))

    top_agents: list[AgentUsage] = []
    for slug, bucket in sorted(
        agents.items(), key=lambda item: item[1]["runs"], reverse=True
    )[:TOP_LIMIT]:
        durations = bucket["durations"]
        top_agents.append(
            AgentUsage(
                slug=slug,
                runs=bucket["runs"],
                succeeded=bucket["succeeded"],
                failed=bucket["failed"],
                success_rate=round(bucket["succeeded"] / bucket["runs"], 3)
                if bucket["runs"]
                else 0.0,
                avg_duration_ms=int(sum(durations) / len(durations)) if durations else None,
                tokens=bucket["tokens"],
            )
        )

    top_tools = [
        ToolUsage(slug=slug, calls=calls)
        for slug, calls in sorted(tools.items(), key=lambda item: item[1], reverse=True)[
            :TOP_LIMIT
        ]
    ]

    top_endpoints: list[EndpointUsage] = []
    for (method, path), bucket in sorted(
        endpoints.items(), key=lambda item: item[1]["calls"], reverse=True
    )[:TOP_LIMIT]:
        top_endpoints.append(
            EndpointUsage(
                method=method,
                path=path,
                calls=bucket["calls"],
                errors=bucket["errors"],
                p95_ms=_percentile(bucket["durations"], 0.95),
            )
        )

    return StatsOverview(
        days=days,
        since=since,
        runs_total=runs_total,
        runs_succeeded=runs_succeeded,
        success_rate=round(runs_succeeded / runs_total, 3) if runs_total else 0.0,
        runs_daily=[runs_daily[date] for date in dates],
        tokens_total=tokens_total,
        queued_runs=queued_runs,
        oldest_queued_seconds=oldest_queued_seconds,
        tools_total=tool_calls,
        tools_daily=[tools_daily[date] for date in dates],
        api_total=api_total,
        api_errors=api_errors,
        api_latency=LatencyStats(
            p50_ms=_percentile(latencies, 0.5), p95_ms=_percentile(latencies, 0.95)
        ),
        api_daily=[api_daily[date] for date in dates],
        top_agents=top_agents,
        top_tools=top_tools,
        top_endpoints=top_endpoints,
    )


GROUP_BY = ("day", "principal", "agent", "principal_agent")


def _bucket_key_label(row) -> tuple[str, str, str | None, str | None, str | None]:
    """(key, label, principal_kind, principal_id, agent_slug) for one run."""
    kind = str(row.principal_kind or "")
    pid = str(row.principal_id or "")
    label = str(row.principal_label or "") or pid
    slug = str(row.agent_slug or "")
    return f"{kind}:{pid}", label, kind or None, pid or None, slug or None


async def usage_breakdown(
    session: AsyncSession,
    *,
    since: datetime,
    until: datetime,
    group_by: str = "day",
    principal: Principal | None = None,
    principal_kind: str | None = None,
    principal_id: str | None = None,
    agent: str | None = None,
    status: str | None = None,
) -> StatsUsageOut:
    """Runs/tokens split by day, principal, agent or principal+agent."""
    if group_by not in GROUP_BY:
        raise ValueError(f"unknown group_by: {group_by}")
    stmt = select(
        RunRow.created_at,
        RunRow.status,
        RunRow.agent_slug,
        RunRow.principal_kind,
        RunRow.principal_id,
        RunRow.principal_label,
        RunRow.started_at,
        RunRow.finished_at,
        RunRow.total_tokens,
    ).where(RunRow.created_at >= since, RunRow.created_at < until)
    if principal is not None and not sees_all_stats(principal):
        stmt = stmt.where(
            RunRow.principal_kind == principal.kind,
            RunRow.principal_id == principal.id,
        )
    if principal_kind:
        stmt = stmt.where(RunRow.principal_kind == principal_kind)
    if principal_id:
        stmt = stmt.where(RunRow.principal_id == principal_id)
    if agent:
        stmt = stmt.where(RunRow.agent_slug == agent)
    if status:
        stmt = stmt.where(RunRow.status == status)
    rows = (await session.execute(stmt)).all()

    buckets: dict[str, dict[str, Any]] = {}
    totals: dict[str, Any] = {
        "runs": 0,
        "succeeded": 0,
        "failed": 0,
        "cancelled": 0,
        "tokens": 0,
        "durations": [],
    }
    for row in rows:
        (
            principal_key,
            principal_label,
            kind,
            pid,
            slug,
        ) = _bucket_key_label(row)
        if group_by == "day":
            iso = _day(row.created_at)
            key, label = iso, iso
            bucket_kind = bucket_pid = bucket_agent = None
        elif group_by == "principal":
            key, label = principal_key, principal_label
            bucket_kind, bucket_pid, bucket_agent = kind, pid, None
        elif group_by == "agent":
            key, label = slug or "", slug or ""
            bucket_kind = bucket_pid = None
            bucket_agent = slug or None
        else:
            key = f"{principal_key}/{slug}"
            label = f"{principal_label} / {slug}"
            bucket_kind, bucket_pid, bucket_agent = kind, pid, slug or None
        bucket = buckets.setdefault(
            key,
            {
                "label": label,
                "principal_kind": bucket_kind,
                "principal_id": bucket_pid,
                "agent_slug": bucket_agent,
                "runs": 0,
                "succeeded": 0,
                "failed": 0,
                "cancelled": 0,
                "tokens": 0,
                "durations": [],
            },
        )
        state = str(row.status)
        tokens = int(row.total_tokens or 0)
        for target in (bucket, totals):
            target["runs"] += 1
            target["tokens"] += tokens
            if state == "succeeded":
                target["succeeded"] += 1
            elif state == "failed":
                target["failed"] += 1
            elif state == "cancelled":
                target["cancelled"] += 1
        if row.started_at is not None and row.finished_at is not None:
            elapsed = (aware(row.finished_at) - aware(row.started_at)).total_seconds() * 1000
            if elapsed >= 0:
                bucket["durations"].append(elapsed)
                totals["durations"].append(elapsed)

    def _avg(values: list[float]) -> int | None:
        return int(sum(values) / len(values)) if values else None

    ordered = sorted(buckets.items(), key=lambda item: item[1]["runs"], reverse=True)
    return StatsUsageOut(
        from_date=aware(since).date(),
        to_date=aware(until).date() - timedelta(days=1),
        group_by=group_by,
        totals=StatsUsageTotals(
            runs=totals["runs"],
            succeeded=totals["succeeded"],
            failed=totals["failed"],
            cancelled=totals["cancelled"],
            tokens=totals["tokens"],
            avg_duration_ms=_avg(totals["durations"]),
        ),
        buckets=[
            StatsUsageBucket(
                key=key,
                label=bucket["label"],
                principal_kind=bucket["principal_kind"],
                principal_id=bucket["principal_id"],
                agent_slug=bucket["agent_slug"],
                runs=bucket["runs"],
                succeeded=bucket["succeeded"],
                failed=bucket["failed"],
                cancelled=bucket["cancelled"],
                tokens=bucket["tokens"],
                avg_duration_ms=_avg(bucket["durations"]),
            )
            for key, bucket in ordered
        ],
    )


async def principals_summary(
    session: AsyncSession,
    *,
    since: datetime,
    until: datetime,
    principal: Principal | None = None,
) -> StatsPrincipalsOut:
    """Who ran what in the window: one row per (principal_kind, principal_id)."""
    stmt = (
        select(
            RunRow.principal_kind,
            RunRow.principal_id,
            func.max(RunRow.principal_label),
            func.count(),
            func.coalesce(func.sum(RunRow.total_tokens), 0),
            func.coalesce(
                func.sum(case((RunRow.status == "failed", 1), else_=0)), 0
            ),
            func.max(RunRow.created_at),
        )
        .where(RunRow.created_at >= since, RunRow.created_at < until)
        .group_by(RunRow.principal_kind, RunRow.principal_id)
    )
    if principal is not None and not sees_all_stats(principal):
        stmt = stmt.where(
            RunRow.principal_kind == principal.kind,
            RunRow.principal_id == principal.id,
        )
    rows = (await session.execute(stmt)).all()
    items = [
        StatsPrincipalRow(
            kind=str(kind or ""),
            id=str(pid or ""),
            label=str(label or "") or str(pid or ""),
            runs=int(runs or 0),
            tokens=int(tokens or 0),
            failed=int(failed or 0),
            last_run_at=last_run_at,
        )
        for kind, pid, label, runs, tokens, failed, last_run_at in rows
    ]
    items.sort(key=lambda row: row.runs, reverse=True)
    return StatsPrincipalsOut(items=items, total=len(items))


async def quota_snapshot(
    session: AsyncSession, *, since: datetime, principal: Principal | None = None
) -> StatsQuotaOut:
    """Today's usage against the configured limit for every visible key."""
    reset_at = since + timedelta(days=1)
    usage_stmt = (
        select(
            RunRow.principal_kind,
            RunRow.principal_id,
            func.count(),
            func.coalesce(func.sum(RunRow.total_tokens), 0),
        )
        .where(RunRow.created_at >= since, RunRow.created_at < reset_at)
        .group_by(RunRow.principal_kind, RunRow.principal_id)
    )
    usage = {
        (str(kind or ""), str(pid or "")): (int(runs or 0), int(tokens or 0))
        for kind, pid, runs, tokens in (await session.execute(usage_stmt)).all()
    }

    settings = get_settings()
    every = principal is None or sees_all_stats(principal)
    items: list[StatsQuotaItem] = []

    def _item(
        kind: str,
        key_id: str,
        label: str,
        *,
        enabled: bool,
        expires_at: datetime | None,
        daily_runs: int | None,
        daily_tokens: int | None,
        runs_per_minute: int | None,
        max_concurrent: int | None,
    ) -> StatsQuotaItem:
        runs_today, tokens_today = usage.get((kind, key_id), (0, 0))
        return StatsQuotaItem(
            kind=kind,
            id=key_id,
            label=label,
            enabled=enabled,
            expires_at=expires_at,
            daily_runs=daily_runs,
            daily_tokens=daily_tokens,
            runs_per_minute=runs_per_minute,
            max_concurrent=max_concurrent,
            runs_today=runs_today,
            tokens_today=tokens_today,
            remaining_runs=(
                max(0, daily_runs - runs_today) if daily_runs is not None else None
            ),
            remaining_tokens=(
                max(0, daily_tokens - tokens_today)
                if daily_tokens is not None
                else None
            ),
            reset_at=reset_at,
        )

    if every:
        # Bootstrap env keys are only visible in the admin-wide view.
        items.append(
            _item(
                "service",
                "env",
                "bootstrap:env",
                enabled=bool(settings.service_key_set),
                expires_at=None,
                daily_runs=run_limits.bootstrap_daily_run_limit(settings) or None,
                daily_tokens=run_limits.bootstrap_daily_token_limit(settings) or None,
                runs_per_minute=None,
                max_concurrent=None,
            )
        )

    key_stmt = select(ServiceKey)
    if not every:
        key_stmt = key_stmt.where(ServiceKey.id == principal.id)
    for row in (await session.execute(key_stmt)).scalars():
        items.append(
            _item(
                "service",
                row.id,
                row.name,
                enabled=bool(
                    row.enabled
                    and (row.expires_at is None or aware(row.expires_at) > utcnow())
                ),
                expires_at=row.expires_at,
                daily_runs=row.daily_runs,
                daily_tokens=row.daily_tokens,
                runs_per_minute=row.runs_per_minute,
                max_concurrent=row.max_concurrent,
            )
        )

    mcp_stmt = select(McpServer)
    if not every:
        mcp_stmt = mcp_stmt.where(McpServer.id == principal.id)
    for row in (await session.execute(mcp_stmt)).scalars():
        items.append(
            _item(
                "mcp",
                row.id,
                row.name,
                enabled=bool(
                    row.enabled
                    and (row.expires_at is None or aware(row.expires_at) > utcnow())
                ),
                expires_at=row.expires_at,
                daily_runs=row.daily_runs,
                daily_tokens=row.daily_tokens,
                runs_per_minute=row.runs_per_minute,
                max_concurrent=row.max_concurrent,
            )
        )
    return StatsQuotaOut(
        day=aware(since).date(), items=items
    )


_TASKS: set[Any] = set()


def spawn(session_factory, **fields: Any) -> None:
    """Fire-and-forget recording so hot paths (SSE, tool calls) never wait on it."""
    import asyncio

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(record(session_factory, **fields))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
