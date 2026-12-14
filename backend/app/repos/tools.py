"""Custom (no-code) tool persistence and resolution."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.custom_http import definition_from_row, effective_parameters, invoke, json_schema
from app.agents.table_transform import TransformConfig, describe_transform, view_arg_schema
from app.agents.tools import TOOLS
from app.agents.url_safety import assert_public_http_url
from app.auth.principal import Principal
from app.models import Agent, AgentVersion, CustomTool, ToolVersion, UserIdentity, utcnow
from app.repos.errors import UnknownRefs
from app.runtime.models import (
    AgentOwner,
    ToolCreate,
    ToolOut,
    ToolParam,
    ToolTestResult,
    ToolTestState,
    ToolUpdate,
    ToolUsageOut,
    ToolUserAgent,
)


def _validate_tool_url(url: str) -> None:
    assert_public_http_url(url, resolve=False)


def can_edit_tool(tool: CustomTool, p: Principal) -> bool:
    return p.is_superadmin or (tool.owner_kind == p.kind and tool.owner_id == p.id)


def can_view_tool(tool: CustomTool, p: Principal) -> bool:
    return can_edit_tool(tool, p) or tool.status == "published"


async def _owner_email(session: AsyncSession, tool: CustomTool) -> str | None:
    if tool.owner_kind != "user" or not tool.owner_id:
        return None
    user = await session.get(UserIdentity, tool.owner_id)
    return user.email if user is not None else None


async def to_out(session: AsyncSession, tool: CustomTool) -> ToolOut:
    return ToolOut(
        id=tool.id,
        slug=tool.slug,
        name=tool.name,
        description=tool.description or "",
        kind=tool.kind,
        method=tool.method,
        url=tool.url,
        header_names=sorted(str(name) for name in (tool.headers or {})),
        query=dict(tool.query or {}),
        body_template=tool.body_template,
        content_type=tool.content_type,
        parameters=[ToolParam(**param) for param in tool.parameters or []],
        timeout_seconds=tool.timeout_seconds,
        max_output_chars=tool.max_output_chars,
        transform=TransformConfig(**tool.transform) if tool.transform else None,
        enabled=tool.enabled,
        visibility=tool.visibility or "private",
        status=tool.status or "draft",
        owner=AgentOwner(
            kind=tool.owner_kind,
            id=tool.owner_id,
            email=await _owner_email(session, tool),
        ),
        created_at=tool.created_at,
        updated_at=tool.updated_at,
        last_test=(
            ToolTestState(**tool.last_test) if tool.last_test else None
        ),
    )


async def get_tool(session: AsyncSession, ref: str) -> CustomTool | None:
    stmt = select(CustomTool).where(
        (CustomTool.id == ref) | (CustomTool.slug == ref)
    )
    return (await session.execute(stmt)).scalars().first()


async def get_visible_tool(
    session: AsyncSession, ref: str, p: Principal
) -> CustomTool | None:
    tool = await get_tool(session, ref)
    if tool is None or not can_view_tool(tool, p):
        return None
    return tool


async def list_tools(
    session: AsyncSession,
    *,
    q: str | None = None,
    include_disabled: bool = True,
    principal: Principal | None = None,
    scope: str | None = None,
    sort: str = "name",
    order: str = "asc",
    status: str = "all",
) -> list[CustomTool]:
    stmt = select(CustomTool)
    if principal is not None and principal.is_superadmin and scope is None:
        pass
    elif scope == "shared":
        stmt = stmt.where(CustomTool.status == "published")
    elif principal is not None:
        owned = and_(
            CustomTool.owner_kind == principal.kind,
            CustomTool.owner_id == principal.id,
        )
        if scope == "mine":
            stmt = stmt.where(owned)
        elif scope == "all":
            if not principal.is_superadmin:
                raise PermissionError("scope=all is superadmin only")
        else:
            stmt = stmt.where(or_(owned, CustomTool.status == "published"))
    if status != "all":
        stmt = stmt.where(CustomTool.status == status)
    if not include_disabled:
        stmt = stmt.where(CustomTool.enabled.is_(True))
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            (CustomTool.name.ilike(pattern)) | (CustomTool.slug.ilike(pattern))
        )
    column = {
        "created": CustomTool.created_at,
        "updated": CustomTool.updated_at,
        "name": CustomTool.name,
    }.get(sort, CustomTool.name)
    direction = column.asc() if order == "asc" else column.desc()
    stmt = stmt.order_by(direction, CustomTool.id)
    return list((await session.execute(stmt)).scalars())


async def create_tool(session: AsyncSession, p: Principal, data: ToolCreate) -> CustomTool:
    if data.slug in TOOLS:
        raise ValueError(f"slug {data.slug!r} is reserved by a builtin tool")
    _validate_tool_url(data.url)
    existing = (
        await session.execute(select(CustomTool.id).where(CustomTool.slug == data.slug))
    ).first()
    if existing is not None:
        raise ValueError("slug already exists")
    tool = CustomTool(
        slug=data.slug,
        name=data.name,
        description=data.description,
        kind="http",
        method=data.method,
        url=data.url,
        headers=dict(data.headers),
        query=dict(data.query),
        body_template=data.body_template,
        content_type=data.content_type,
        parameters=[param.model_dump() for param in data.parameters],
        timeout_seconds=data.timeout_seconds,
        max_output_chars=data.max_output_chars,
        transform=data.transform.model_dump() if data.transform else None,
        enabled=data.enabled,
        owner_kind=p.kind,
        owner_id=p.id,
        visibility="private",
        status="draft",
    )
    session.add(tool)
    await session.commit()
    await session.refresh(tool)
    return tool


async def clone_tool(
    session: AsyncSession, p: Principal, ref: str, *, slug: str | None = None
) -> CustomTool:
    source = await get_tool(session, ref)
    if source is None:
        raise KeyError("tool not found")
    if not can_edit_tool(source, p):
        raise PermissionError("cannot clone this tool")
    if slug:
        if slug in TOOLS:
            raise ValueError(f"slug {slug!r} is reserved by a builtin tool")
        exists = (
            await session.execute(
                select(CustomTool.id).where(CustomTool.slug == slug)
            )
        ).first()
        if exists is not None:
            raise ValueError("slug already exists")
    else:
        suffix = f"-copy-{uuid4().hex[:6]}"
        slug = f"{source.slug[: 64 - len(suffix)]}{suffix}"
    name = f"{source.name} (copy)"[:200]
    tool = CustomTool(
        slug=slug,
        name=name,
        description=source.description,
        kind=source.kind,
        method=source.method,
        url=source.url,
        headers=dict(source.headers or {}),
        query=dict(source.query or {}),
        body_template=source.body_template,
        content_type=source.content_type,
        parameters=list(source.parameters or []),
        timeout_seconds=source.timeout_seconds,
        max_output_chars=source.max_output_chars,
        transform=dict(source.transform) if source.transform else None,
        enabled=source.enabled,
        owner_kind=p.kind,
        owner_id=p.id,
        visibility="private",
        status="draft",
    )
    session.add(tool)
    await session.commit()
    await session.refresh(tool)
    return tool


async def update_tool(
    session: AsyncSession, p: Principal, ref: str, data: ToolUpdate
) -> CustomTool:
    tool = await get_tool(session, ref)
    if tool is None:
        raise KeyError("tool not found")
    if not can_edit_tool(tool, p):
        raise PermissionError("tool is read-only for this principal")
    provided = data.model_dump(exclude_unset=True)
    if "slug" in provided:
        new_slug = provided.pop("slug")
        if new_slug is not None and new_slug != tool.slug:
            if not p.is_superadmin:
                raise PermissionError("only a superadmin can change the tool slug")
            if new_slug in TOOLS:
                raise ValueError(f"slug {new_slug!r} is reserved by a builtin tool")
            exists = (
                await session.execute(
                    select(CustomTool.id).where(CustomTool.slug == new_slug)
                )
            ).first()
            if exists is not None:
                raise ValueError("slug already exists")
            tool.slug = new_slug
    if "url" in provided and provided["url"] is not None:
        _validate_tool_url(str(provided["url"]))
    if "parameters" in provided and provided["parameters"] is not None:
        provided["parameters"] = [
            param.model_dump() if hasattr(param, "model_dump") else param
            for param in provided["parameters"]
        ]
    for field, value in provided.items():
        if field == "headers" and value is not None:
            setattr(tool, field, dict(value))
        else:
            setattr(tool, field, value)
    tool.updated_at = utcnow()
    if tool.status == "published":
        await new_tool_version(session, tool, p.id)
    await session.commit()
    await session.refresh(tool)
    return tool


async def publish_tool(session: AsyncSession, p: Principal, ref: str) -> CustomTool:
    tool = await get_tool(session, ref)
    if tool is None:
        raise KeyError("tool not found")
    if not can_edit_tool(tool, p):
        raise PermissionError("tool is read-only for this principal")
    tool.status = "published"
    tool.visibility = "shared"
    tool.updated_at = utcnow()
    await new_tool_version(session, tool, p.id)
    await session.commit()
    await session.refresh(tool)
    return tool


async def unpublish_tool(session: AsyncSession, p: Principal, ref: str) -> CustomTool:
    tool = await get_tool(session, ref)
    if tool is None:
        raise KeyError("tool not found")
    if not can_edit_tool(tool, p):
        raise PermissionError("tool is read-only for this principal")
    tool.status = "draft"
    tool.visibility = "private"
    tool.updated_at = utcnow()
    if tool.status == "published":
        await new_tool_version(session, tool, p.id)
    await session.commit()
    await session.refresh(tool)
    return tool




def _tool_snapshot(tool: CustomTool) -> dict:
    """Config snapshot for version history (headers stay internal)."""
    return {
        "name": tool.name,
        "description": tool.description or "",
        "kind": tool.kind,
        "method": tool.method,
        "url": tool.url,
        "headers": dict(tool.headers or {}),
        "query": dict(tool.query or {}),
        "body_template": tool.body_template,
        "content_type": tool.content_type,
        "parameters": list(tool.parameters or []),
        "timeout_seconds": tool.timeout_seconds,
        "max_output_chars": tool.max_output_chars,
        "transform": tool.transform,
        "enabled": bool(tool.enabled),
    }


def public_tool_snapshot(snapshot: dict) -> dict:
    """Redact secret header values before returning a version to the API."""
    payload = dict(snapshot or {})
    payload["header_names"] = sorted(str(name) for name in (payload.pop("headers", {}) or {}))
    return payload


async def new_tool_version(
    session: AsyncSession, tool: CustomTool, created_by: str
) -> ToolVersion:
    current = (
        await session.execute(
            select(func.max(ToolVersion.version)).where(ToolVersion.tool_id == tool.id)
        )
    ).scalar_one_or_none() or 0
    version = ToolVersion(
        tool_id=tool.id,
        version=current + 1,
        snapshot=_tool_snapshot(tool),
        created_by=created_by,
    )
    session.add(version)
    await session.flush()
    await prune_tool_versions(session, tool)
    return version


async def prune_tool_versions(session: AsyncSession, tool: CustomTool) -> None:
    from app.settings import get_settings

    keep = get_settings().tool_versions_keep
    if keep <= 0:
        return
    rows = list(
        (
            await session.execute(
                select(ToolVersion.id)
                .where(ToolVersion.tool_id == tool.id)
                .order_by(ToolVersion.version.desc())
            )
        ).scalars()
    )
    stale = rows[keep:]
    if stale:
        await session.execute(delete(ToolVersion).where(ToolVersion.id.in_(stale)))


async def list_tool_versions(
    session: AsyncSession, p: Principal, ref: str
) -> list[ToolVersion]:
    tool = await get_visible_tool(session, ref, p)
    if tool is None:
        raise KeyError("tool not found")
    return list(
        (
            await session.execute(
                select(ToolVersion)
                .where(ToolVersion.tool_id == tool.id)
                .order_by(ToolVersion.version.desc())
            )
        ).scalars()
    )


async def rollback_tool(
    session: AsyncSession, p: Principal, ref: str, version_number: int
) -> CustomTool:
    tool = await get_visible_tool(session, ref, p)
    if tool is None:
        raise KeyError("tool not found")
    if not can_edit_tool(tool, p):
        raise PermissionError("tool is read-only for this principal")
    source = (
        await session.execute(
            select(ToolVersion).where(
                ToolVersion.tool_id == tool.id, ToolVersion.version == version_number
            )
        )
    ).scalars().first()
    if source is None:
        raise KeyError(f"version {version_number} not found")
    snapshot = dict(source.snapshot or {})
    tool.name = str(snapshot.get("name") or tool.name)
    tool.description = str(snapshot.get("description") or "")
    tool.kind = str(snapshot.get("kind") or tool.kind)
    tool.method = str(snapshot.get("method") or tool.method)
    tool.url = str(snapshot.get("url") or tool.url)
    _validate_tool_url(tool.url)
    tool.headers = dict(snapshot.get("headers") or {})
    tool.query = dict(snapshot.get("query") or {})
    tool.body_template = snapshot.get("body_template")
    tool.content_type = str(snapshot.get("content_type") or tool.content_type)
    tool.parameters = list(snapshot.get("parameters") or [])
    tool.timeout_seconds = int(snapshot.get("timeout_seconds") or tool.timeout_seconds)
    tool.max_output_chars = snapshot.get("max_output_chars", tool.max_output_chars)
    tool.transform = snapshot.get("transform")
    tool.enabled = bool(snapshot.get("enabled", tool.enabled))
    tool.updated_at = utcnow()
    await new_tool_version(session, tool, p.id)
    await session.commit()
    await session.refresh(tool)
    return tool


async def agents_using(session: AsyncSession, slug: str) -> list[Agent]:
    """Every agent whose current tool list references `slug` (draft or published)."""
    rows = list((await session.execute(select(Agent))).scalars())
    return [agent for agent in rows if slug in (agent.tools or [])]


async def tool_usage(session: AsyncSession, ref: str) -> ToolUsageOut | None:
    tool = await get_tool(session, ref)
    if tool is None:
        return None
    agents = sorted(await agents_using(session, tool.slug), key=lambda item: item.slug)
    version_ids = [agent.published_version_id for agent in agents if agent.published_version_id]
    numbers: dict[str, int] = {}
    if version_ids:
        rows = await session.execute(
            select(AgentVersion.id, AgentVersion.version).where(
                AgentVersion.id.in_(version_ids)
            )
        )
        numbers = {str(row[0]): int(row[1]) for row in rows}
    return ToolUsageOut(
        slug=tool.slug,
        total=len(agents),
        agents=[
            ToolUserAgent(
                slug=agent.slug,
                name=agent.name,
                status=agent.status,
                published_version=numbers.get(agent.published_version_id or ""),
            )
            for agent in agents
        ],
    )


async def delete_tool(session: AsyncSession, p: Principal, ref: str) -> list[str]:
    """Delete the tool and detach it from every agent that references it.

    Published versions keep their frozen snapshot (history), but runs resolve the
    current tool list, so detaching here is what actually removes the call.
    """
    tool = await get_tool(session, ref)
    if tool is None:
        raise KeyError("tool not found")
    if not can_edit_tool(tool, p):
        raise PermissionError("tool is read-only for this principal")
    affected = sorted(await agents_using(session, tool.slug), key=lambda item: item.slug)
    for agent in affected:
        remaining = [name for name in (agent.tools or []) if name != tool.slug]
        if remaining != (agent.tools or []):
            agent.tools = remaining
            agent.updated_at = utcnow()
    await session.delete(tool)
    await session.commit()
    return [agent.slug for agent in affected]


async def remember_test(
    session: AsyncSession,
    tool: CustomTool,
    *,
    params: dict,
    query: dict[str, str] | None,
    prompt: str | None = None,
) -> None:
    """Persist the editor test inputs that produced a successful response.

    `prompt` is the AI-test phrase; manual runs keep the previously stored one.
    `updated_at` is untouched so the catalog's "Обновлён" reflects edits, not tests.
    """
    state = dict(tool.last_test or {})
    state["params"] = dict(params or {})
    state["query"] = dict(query or {})
    state["ran_at"] = utcnow().isoformat()
    if prompt is not None:
        state["prompt"] = prompt
    await session.execute(
        update(CustomTool)
        .where(CustomTool.id == tool.id)
        .values(last_test=state, updated_at=tool.updated_at)
    )
    await session.commit()
    tool.last_test = state


async def test_tool(
    tool: CustomTool,
    params: dict,
    query: dict[str, str] | None = None,
    view: dict[str, str] | None = None,
) -> ToolTestResult:
    return await test_definition(definition_from_row(tool), params, query, view)


async def test_definition(
    definition: dict,
    params: dict,
    query: dict[str, str] | None = None,
    view: dict[str, str] | None = None,
) -> ToolTestResult:
    """Run a custom tool definition (saved or draft); full response, no LLM cap."""
    request_info: dict[str, Any] = {}
    output = await invoke(
        definition,
        {**params, **(view or {})},
        query_overrides=query,
        truncate=False,
        request_info=request_info,
    )
    ok = not output.startswith("error:")
    status: int | None = None
    if output.startswith("error: HTTP "):
        digits = "".join(ch for ch in output[len("error: HTTP ") :].split(":", 1)[0] if ch.isdigit())
        status = int(digits) if digits else None
    return ToolTestResult(
        ok=ok,
        status=status,
        output=output,
        request_method=request_info.get("method"),
        request_url=request_info.get("url"),
        shape=request_info.get("shape"),
    )


async def invoke_by_name(
    session: AsyncSession, name: str, params: dict
) -> ToolTestResult:
    """Execute builtin or enabled custom tool without starting an agent run."""
    from app.agents.tools import TOOLS

    if name in TOOLS:
        tool_obj = TOOLS[name]
        try:
            raw = await tool_obj.ainvoke(params or {})
        except Exception as exc:  # noqa: BLE001 - surface to caller as text
            return ToolTestResult(ok=False, status=None, output=f"error: {exc}")
        output = raw if isinstance(raw, str) else str(raw)
        return ToolTestResult(
            ok=not output.startswith("error:"), status=None, output=output
        )
    tool = await get_tool(session, name)
    if tool is None or not tool.enabled:
        raise KeyError("tool not found")
    return await test_tool(tool, params)


async def resolve_tool_refs(
    session: AsyncSession, names: list[str], p: Principal | None = None
) -> list[str]:
    """Return custom tool slugs referenced by the agent (builtins are validated later)."""
    custom_names = [
        name for name in names if name not in TOOLS and not name.startswith("mcp:")
    ]
    if not custom_names:
        return []
    stmt = select(CustomTool).where(CustomTool.slug.in_(custom_names))
    rows = {row.slug: row for row in (await session.execute(stmt)).scalars()}
    missing = [name for name in custom_names if name not in rows]
    if missing:
        raise UnknownRefs(f"unknown tools: {', '.join(sorted(missing))}")
    disabled = [name for name in custom_names if not rows[name].enabled]
    if disabled:
        raise UnknownRefs(f"tools are disabled: {', '.join(sorted(disabled))}")
    if p is not None:
        hidden = [name for name in custom_names if not can_view_tool(rows[name], p)]
        if hidden:
            raise UnknownRefs(f"tools are not available: {', '.join(sorted(hidden))}")
    return custom_names


async def definitions_for(session: AsyncSession, names: list[str]) -> list[dict]:
    """Current custom-tool definitions for the given tool names (resolved at run start)."""
    custom_names = [
        name for name in names if name not in TOOLS and not name.startswith("mcp:")
    ]
    if not custom_names:
        return []
    stmt = select(CustomTool).where(CustomTool.slug.in_(custom_names))
    rows = {row.slug: row for row in (await session.execute(stmt)).scalars()}
    missing = [name for name in custom_names if name not in rows]
    if missing:
        raise UnknownRefs(f"unknown tools: {', '.join(sorted(missing))}")
    disabled = [name for name in custom_names if not rows[name].enabled]
    if disabled:
        raise UnknownRefs(f"tools are disabled: {', '.join(sorted(disabled))}")
    return [definition_from_row(rows[name]) for name in custom_names]


async def tool_specs(
    session: AsyncSession, p: Principal | None = None, *, published_only: bool = False
) -> list[dict]:
    from app.agents.tools import TOOL_SPECS

    specs = [dict(spec, source="builtin") for spec in TOOL_SPECS]
    rows = await list_tools(
        session,
        include_disabled=False,
        principal=p,
        scope="shared" if published_only else None,
    )
    for tool in rows:
        parameters = effective_parameters(definition_from_row(tool))
        try:
            transform = (
                TransformConfig(**tool.transform) if tool.transform else TransformConfig()
            )
        except ValueError:
            transform = TransformConfig()
        declared = {str(param["name"]) for param in parameters}
        parameters.extend(
            item for item in view_arg_schema(transform) if item["name"] not in declared
        )
        description = tool.description or tool.name
        extra = describe_transform(transform)
        if extra:
            description = f"{description}\n\n{extra}"
        specs.append(
            {
                "name": tool.slug,
                "description": description,
                "parameters": json_schema(parameters),
                "source": "custom",
            }
        )
    return specs
