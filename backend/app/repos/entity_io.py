"""Per-entity JSON export/import for agents, tools and skills."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.models import Agent, CustomTool, Skill
from app.repos import agents as agents_repo
from app.repos import skills as skills_repo
from app.repos import tools as tools_repo
from app.runtime.models import (
    AgentBundle,
    AgentUpdate,
    AgentUpsert,
    EntityImportResult,
    SkillBundle,
    SkillExportData,
    ToolBundle,
    ToolCreate,
    ToolExportData,
    ToolUpdate,
)


def agent_bundle(row: Agent) -> AgentBundle:
    return AgentBundle(
        agent=AgentUpsert(
            slug=row.slug,
            name=row.name,
            description=row.description or "",
            kind=row.kind,  # type: ignore[arg-type]
            plugin_name=row.plugin_name,
            system_prompt=row.system_prompt or "",
            tools=list(row.tools or []),
            skills=list(row.skills or []),
            sub_agents=list(row.sub_agents or []),
            memory_enabled=bool(row.memory_enabled),
            llm=dict(row.llm or {}),
            limits=dict(row.limits or {}),
        )
    )


def tool_bundle(row: CustomTool, *, include_secrets: bool) -> ToolBundle:
    return ToolBundle(
        secrets_included=include_secrets,
        tool=ToolExportData(
            slug=row.slug,
            name=row.name,
            description=row.description or "",
            method=row.method,  # type: ignore[arg-type]
            url=row.url,
            headers=dict(row.headers or {}) if include_secrets else None,
            header_names=sorted(str(name) for name in (row.headers or {})),
            query=dict(row.query or {}),
            body_template=row.body_template,
            content_type=row.content_type or "application/json",
            parameters=list(row.parameters or []),
            timeout_seconds=int(row.timeout_seconds or 20),
            max_output_chars=row.max_output_chars,
            transform=row.transform,
            enabled=bool(row.enabled),
        ),
    )


def skill_bundle(row: Skill) -> SkillBundle:
    return SkillBundle(
        skill=SkillExportData(
            slug=row.slug,
            name=row.name,
            description=row.description or "",
            source=row.source,
            source_id=row.source_id,
            source_url=row.source_url,
            hash=row.hash,
            content=row.content or "",
            files=list(row.files or []),
        )
    )


async def import_tool(
    session: AsyncSession, principal: Principal, bundle: ToolBundle
) -> EntityImportResult:
    data = bundle.tool
    existing = await tools_repo.get_tool(session, data.slug)
    if existing is not None:
        if not principal.is_superadmin:
            raise PermissionError("only a superadmin can overwrite an existing tool")
        fields = data.model_dump(exclude={"slug", "header_names"})
        if data.headers is None:
            fields.pop("headers", None)
        else:
            fields["headers"] = dict(data.headers)
        updated = await tools_repo.update_tool(
            session, principal, existing.slug, ToolUpdate(**fields)
        )
        return EntityImportResult(slug=updated.slug, action="updated")

    fields = data.model_dump(exclude={"header_names"})
    fields["headers"] = dict(data.headers or {})
    created = await tools_repo.create_tool(
        session, principal, ToolCreate(**fields)
    )
    return EntityImportResult(slug=created.slug, action="created")


async def import_agent(
    session: AsyncSession, principal: Principal, bundle: AgentBundle
) -> EntityImportResult:
    data = bundle.agent
    existing = await agents_repo._find(session, data.slug)
    if existing is not None:
        if not principal.is_superadmin:
            raise PermissionError("only a superadmin can overwrite an existing agent")
        updated = await agents_repo.update_agent(
            session,
            principal,
            existing.id,
            AgentUpdate(**data.model_dump(exclude={"slug"})),
        )
        return EntityImportResult(slug=updated.slug, action="updated")

    created = await agents_repo.create_agent(session, principal, data)
    return EntityImportResult(slug=created.slug, action="created")


async def import_skill(
    session: AsyncSession, principal: Principal, bundle: SkillBundle
) -> EntityImportResult:
    data = bundle.skill
    existing = await skills_repo.get_skill(session, data.slug)
    if existing is not None and not principal.is_superadmin:
        raise PermissionError("only a superadmin can overwrite an existing skill")
    skill, created = await skills_repo.import_bundle(
        session, data=data, principal=principal
    )
    return EntityImportResult(
        slug=skill.slug, action="created" if created else "updated"
    )
