"""`/v1/me`: what the calling principal may still do today."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth.deps import SessionDep, require_csrf, require_principal
from app.auth.principal import Principal
from app.models import McpServer, ServiceKey, utcnow
from app.repos.runs import count_runs_since, tokens_since
from app.runtime.models import MyLimitsOut
from app.runtime.principal_limits import effective_limits
from app.settings import get_settings

router = APIRouter(
    prefix="/v1/me", tags=["me"], dependencies=[Depends(require_csrf)]
)


@router.get("/limits", response_model=MyLimitsOut)
async def my_limits(
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_principal)],
) -> MyLimitsOut:
    limits = effective_limits(principal, get_settings())
    since = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    runs_today = await count_runs_since(
        session,
        principal_kind=principal.kind,
        principal_id=principal.id,
        since=since,
    )
    tokens_today = await tokens_since(
        session,
        principal_kind=principal.kind,
        principal_id=principal.id,
        since=since,
    )
    expires_at = None
    if principal.kind == "service" and principal.id != "env":
        key = await session.get(ServiceKey, principal.id)
        expires_at = key.expires_at if key is not None else None
    elif principal.kind == "mcp":
        server = await session.get(McpServer, principal.id)
        expires_at = server.expires_at if server is not None else None
    return MyLimitsOut(
        kind=principal.kind,
        id=principal.id,
        label=principal.label or principal.email or principal.id,
        daily_runs=limits.daily_runs,
        daily_tokens=limits.daily_tokens,
        runs_per_minute=limits.runs_per_minute,
        max_concurrent=limits.max_concurrent,
        expires_at=expires_at,
        runs_today=runs_today,
        tokens_today=tokens_today,
        reset_at=since + timedelta(days=1),
    )
