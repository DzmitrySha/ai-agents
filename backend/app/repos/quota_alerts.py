"""Quota threshold alerts: journal rows + fan-out to notification channels."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.logging_setup import logger
from app.models import (
    NotificationChannelRow,
    QuotaAlertDeliveryRow,
    QuotaAlertRow,
    utcnow,
)

THRESHOLDS = (80, 100)


async def maybe_alert(
    session: AsyncSession,
    p: Principal,
    *,
    used: int,
    limit: int | None,
    kind: str = "runs",
) -> None:
    """Write one alert per crossed threshold (idempotent per principal/day).

    `kind` is informational for the caller ("runs" | "tokens"); the unique key is
    (principal, day, threshold) so a threshold fires at most once a day.
    """
    if not limit or limit <= 0:
        return
    percent = used * 100 / limit
    crossed = [t for t in THRESHOLDS if percent >= t]
    if not crossed:
        return
    day = utcnow().date()
    channels: list[str] | None = None
    for threshold in crossed:
        row = QuotaAlertRow(
            principal_kind=p.kind,
            principal_id=p.id,
            principal_label=(p.label or p.email or p.id)[:200],
            day=day,
            kind=kind,
            threshold=threshold,
            used=used,
            limit_value=limit,
            created_at=utcnow(),
        )
        try:
            async with session.begin_nested():
                session.add(row)
        except IntegrityError:
            # Already alerted for this principal/day/threshold.
            continue
        if channels is None:
            stmt = select(NotificationChannelRow.id).where(
                NotificationChannelRow.enabled.is_(True)
            )
            channels = [str(cid) for cid in (await session.execute(stmt)).scalars()]
        for channel_id in channels:
            session.add(
                QuotaAlertDeliveryRow(
                    alert_id=row.id,
                    channel_id=channel_id,
                    status="pending",
                    attempts=0,
                    next_attempt_at=utcnow(),
                )
            )
    logger.info(
        "quota alert {}: {}:{} used {}/{}", kind, p.kind, p.id, used, limit
    )


async def alerts_for_day(
    session: AsyncSession, *, day
) -> list[QuotaAlertRow]:
    stmt = (
        select(QuotaAlertRow)
        .where(QuotaAlertRow.day == day)
        .order_by(QuotaAlertRow.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars())
