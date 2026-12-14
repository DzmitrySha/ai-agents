"""MCP server (public `/mcp` access keys) persistence + bearer lookup."""

from __future__ import annotations

import secrets
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import McpServer, utcnow
from app.repos.allowlists import (
    validate_agent_slugs,
    validate_skill_slugs,
    validate_tool_slugs,
)
from app.repos.service_keys import hash_key, normalize_limit

KEY_PREFIX = "mcp-ag-"
_LIMIT_FIELDS = ("daily_runs", "daily_tokens", "runs_per_minute", "max_concurrent")


def _new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


async def create_server(
    session: AsyncSession,
    *,
    created_by: str,
    slug: str,
    name: str,
    description: str = "",
    agent_slugs: list[str] | None = None,
    tool_slugs: list[str] | None = None,
    skill_slugs: list[str] | None = None,
    daily_runs: int | None = None,
    daily_tokens: int | None = None,
    runs_per_minute: int | None = None,
    max_concurrent: int | None = None,
    expires_at: datetime | None = None,
    limits_note: str | None = None,
) -> tuple[McpServer, str]:
    agents = await validate_agent_slugs(session, list(agent_slugs or []))
    tools = await validate_tool_slugs(session, list(tool_slugs or []))
    skills = await validate_skill_slugs(session, list(skill_slugs or []))
    raw = _new_key()
    row = McpServer(
        slug=slug,
        name=name,
        description=description,
        key_hash=hash_key(raw),
        agent_slugs=agents,
        tool_slugs=tools,
        skill_slugs=skills,
        created_by=created_by,
        daily_runs=normalize_limit(daily_runs),
        daily_tokens=normalize_limit(daily_tokens),
        runs_per_minute=normalize_limit(runs_per_minute),
        max_concurrent=normalize_limit(max_concurrent),
        expires_at=expires_at,
        limits_note=limits_note,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row, raw


async def list_servers(session: AsyncSession) -> list[McpServer]:
    stmt = select(McpServer).order_by(McpServer.created_at.desc())
    return list((await session.execute(stmt)).scalars())


async def get_server(session: AsyncSession, ref: str) -> McpServer | None:
    stmt = select(McpServer).where((McpServer.id == ref) | (McpServer.slug == ref))
    return (await session.execute(stmt)).scalars().first()


async def update_server(
    session: AsyncSession, ref: str, data, *, rotate_key: bool = False
) -> tuple[McpServer, str | None]:
    row = await get_server(session, ref)
    if row is None:
        raise KeyError("mcp server not found")
    provided = data.model_dump(exclude_unset=True) if hasattr(data, "model_dump") else dict(data)
    for field in ("name", "description", "enabled"):
        value = provided.get(field)
        if value is not None:
            setattr(row, field, value)
    if "agent_slugs" in provided and provided["agent_slugs"] is not None:
        row.agent_slugs = await validate_agent_slugs(
            session, list(provided["agent_slugs"] or [])
        )
    if "tool_slugs" in provided and provided["tool_slugs"] is not None:
        row.tool_slugs = await validate_tool_slugs(
            session, list(provided["tool_slugs"] or [])
        )
    if "skill_slugs" in provided and provided["skill_slugs"] is not None:
        row.skill_slugs = await validate_skill_slugs(
            session, list(provided["skill_slugs"] or [])
        )
    for field in _LIMIT_FIELDS:
        if field in provided:
            setattr(row, field, normalize_limit(provided[field]))
    if "expires_at" in provided:
        row.expires_at = provided["expires_at"]
    if "limits_note" in provided:
        row.limits_note = provided["limits_note"]
    raw: str | None = None
    if rotate_key:
        raw = _new_key()
        row.key_hash = hash_key(raw)
    row.updated_at = utcnow()
    await session.commit()
    await session.refresh(row)
    return row, raw


async def delete_server(session: AsyncSession, ref: str) -> bool:
    row = await get_server(session, ref)
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    return True


async def authenticate(session: AsyncSession, raw: str) -> McpServer | None:
    stmt = select(McpServer).where(
        McpServer.key_hash == hash_key(raw),
        McpServer.enabled.is_(True),
        or_(McpServer.expires_at.is_(None), McpServer.expires_at > utcnow()),
    )
    row = (await session.execute(stmt)).scalars().first()
    if row is None:
        return None
    row.last_used_at = utcnow()
    await session.commit()
    return row
