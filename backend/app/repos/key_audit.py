"""Audit journal for service keys and MCP servers."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import KeyAuditRow

TARGET_KINDS = ("service", "mcp")
ACTIONS = ("create", "update", "revoke", "delete", "rotate")


async def record(
    session: AsyncSession,
    *,
    actor: str,
    target_kind: str,
    target_id: str,
    action: str,
    changes: dict[str, Any] | None = None,
) -> None:
    session.add(
        KeyAuditRow(
            target_kind=target_kind,
            target_id=target_id,
            actor=(actor or "")[:200],
            action=action,
            changes=changes,
        )
    )
    await session.commit()


async def list_entries(
    session: AsyncSession,
    *,
    target_kind: str | None = None,
    target_id: str | None = None,
    limit: int = 50,
) -> list[KeyAuditRow]:
    stmt = select(KeyAuditRow)
    if target_kind:
        stmt = stmt.where(KeyAuditRow.target_kind == target_kind)
    if target_id:
        stmt = stmt.where(KeyAuditRow.target_id == target_id)
    stmt = stmt.order_by(KeyAuditRow.created_at.desc()).limit(max(1, min(limit, 500)))
    return list((await session.execute(stmt)).scalars())
