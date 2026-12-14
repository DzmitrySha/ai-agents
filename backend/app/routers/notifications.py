"""Admin API for notification channels and delivery log."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.auth.deps import SessionDep, require_csrf, require_scope
from app.auth.principal import Principal
from app.models import (
    NotificationChannelRow,
    QuotaAlertDeliveryRow,
    QuotaAlertRow,
    utcnow,
)
from app.repos import notifications as notifications_repo
from app.runtime.models import (
    DeliveryList,
    NotificationChannelCreate,
    NotificationChannelOut,
    NotificationChannelUpdate,
    QuotaAlertDeliveryOut,
    QuotaAlertOut,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["notifications"],
    dependencies=[Depends(require_csrf)],
)


def _validate(payload: NotificationChannelCreate) -> None:
    if payload.kind == "webhook" and not (payload.url or "").strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="webhook URL is required"
        )
    if payload.kind == "telegram" and not (payload.chat_id or "").strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="telegram chat_id is required"
        )


@router.get("/notification-channels", response_model=list[NotificationChannelOut])
async def list_channels(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> list[NotificationChannelOut]:
    return [
        notifications_repo.channel_out(row)
        for row in await notifications_repo.list_channels(session)
    ]


@router.post(
    "/notification-channels",
    response_model=NotificationChannelOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_channel(
    payload: NotificationChannelCreate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> NotificationChannelOut:
    _validate(payload)
    row = await notifications_repo.create_channel(
        session,
        name=payload.name,
        kind=payload.kind,
        url=payload.url,
        secret=payload.secret,
        chat_id=payload.chat_id,
        enabled=payload.enabled,
        created_by=principal.id,
    )
    return notifications_repo.channel_out(row)


@router.patch("/notification-channels/{channel_id}", response_model=NotificationChannelOut)
async def update_channel(
    channel_id: str,
    payload: NotificationChannelUpdate,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> NotificationChannelOut:
    row = await notifications_repo.get_channel(session, channel_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="channel not found")
    row = await notifications_repo.update_channel(
        session, row, **payload.model_dump(exclude_unset=True)
    )
    return notifications_repo.channel_out(row)


@router.delete(
    "/notification-channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_channel(
    channel_id: str,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> None:
    row = await notifications_repo.get_channel(session, channel_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="channel not found")
    await session.delete(row)
    await session.commit()


@router.get("/deliveries", response_model=DeliveryList)
async def list_deliveries(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
    limit: int = Query(default=50, ge=1, le=200),
) -> DeliveryList:
    rows = await notifications_repo.list_deliveries(session, limit=limit)
    return DeliveryList(
        items=[notifications_repo.delivery_out(row) for row in rows],
        total=len(rows),
    )


@router.get("/quota-alerts", response_model=list[QuotaAlertOut])
async def list_quota_alerts(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
    day: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[QuotaAlertOut]:
    """Quota threshold alerts of one UTC day with their delivery status."""
    if day:
        try:
            target = date.fromisoformat(day)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="day must be an ISO date (YYYY-MM-DD)",
            ) from exc
    else:
        target = utcnow().date()
    alerts = (
        await session.execute(
            select(QuotaAlertRow)
            .where(QuotaAlertRow.day == target)
            .order_by(QuotaAlertRow.created_at.desc())
            .limit(limit)
        )
    ).scalars()
    alerts = list(alerts)
    deliveries: dict[str, list[QuotaAlertDeliveryOut]] = {}
    if alerts:
        rows = (
            await session.execute(
                select(
                    QuotaAlertDeliveryRow.alert_id,
                    NotificationChannelRow.name,
                    QuotaAlertDeliveryRow.status,
                    QuotaAlertDeliveryRow.attempts,
                )
                .join(
                    NotificationChannelRow,
                    NotificationChannelRow.id == QuotaAlertDeliveryRow.channel_id,
                    isouter=True,
                )
                .where(
                    QuotaAlertDeliveryRow.alert_id.in_([alert.id for alert in alerts])
                )
            )
        ).all()
        for alert_id, channel, state, attempts in rows:
            deliveries.setdefault(str(alert_id), []).append(
                QuotaAlertDeliveryOut(
                    channel=str(channel or ""),
                    status=str(state or ""),
                    attempts=int(attempts or 0),
                )
            )
    return [
        QuotaAlertOut(
            id=alert.id,
            principal_kind=alert.principal_kind,
            principal_id=alert.principal_id,
            principal_label=alert.principal_label,
            quota=alert.kind,
            day=alert.day,
            threshold=alert.threshold,
            used=alert.used,
            limit=alert.limit_value,
            created_at=alert.created_at,
            deliveries=deliveries.get(alert.id, []),
        )
        for alert in alerts
    ]
