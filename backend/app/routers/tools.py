"""`/v1/tools`: builtin registry + no-code custom HTTP tools."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.agents.assist import (
    TOOL_ANALYZE_SYSTEM,
    TOOL_CALL_SYSTEM,
    AssistError,
    complete_json,
    complete_text,
    normalize_tool_call,
    tool_analyze_prompt,
    tool_call_prompt,
)
from app.agents.custom_http import effective_parameters
from app.agents.table_transform import TransformConfig, view_arg_schema
from app.agents.url_safety import UnsafeUrlError, assert_public_http_url
from app.auth.deps import SessionDep, require_any_scope, require_csrf, require_scope
from app.auth.principal import Principal, catalog_allowlist
from app.repos import entity_io
from app.repos import tools as repo
from app.runtime.models import (
    ToolAiCall,
    EntityImportResult,
    ToolAiTestRequest,
    ToolAiTestResult,
    ToolBundle,
    ToolCloneRequest,
    ToolCreate,
    ToolDeleteResult,
    ToolDraftTestRequest,
    ToolInvokeRequest,
    ToolInvokeResult,
    ToolList,
    ToolOut,
    ToolSpec,
    ToolTestRequest,
    ToolTestResult,
    ToolUpdate,
    ToolUsageOut,
    ToolVersionInfo,
    VersionRollbackRequest,
)

router = APIRouter(
    prefix="/v1/tools", tags=["tools"], dependencies=[Depends(require_csrf)]
)

# Сколько символов ответа API уходит в LLM-разбор в редакторе (raw output остаётся полным).
TOOL_AI_ANALYSIS_MAX_CHARS = 120_000


@router.get("", response_model=list[ToolSpec])
async def list_tools(
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
) -> list[ToolSpec]:
    return [ToolSpec(**spec) for spec in await repo.tool_specs(session, principal)]


@router.get("/custom", response_model=ToolList)
async def list_custom_tools(
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
    q: str | None = None,
    include_disabled: bool = Query(default=True),
    scope: str | None = Query(default=None, pattern="^(mine|shared|all)$"),
    sort: str = Query(default="name", pattern="^(name|created|updated)$"),
    order: str = Query(default="asc", pattern="^(asc|desc)$"),
    status_filter: str = Query(default="all", alias="status", pattern="^(all|published|draft)$"),
) -> ToolList:
    try:
        rows = await repo.list_tools(
            session,
            q=q,
            include_disabled=include_disabled,
            principal=principal,
            scope=scope,
            sort=sort,
            order=order,
            status=status_filter,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    return ToolList(
        items=[await repo.to_out(session, row) for row in rows], total=len(rows)
    )


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(
    payload: ToolCreate,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolOut:
    try:
        tool = await repo.create_tool(session, principal, payload)
    except UnsafeUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await repo.to_out(session, tool)


@router.get("/{ref}/export", response_model=ToolBundle)
async def export_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
    include_secrets: bool = Query(default=False),
) -> ToolBundle:
    tool = await repo.get_visible_tool(session, ref, principal)
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    if include_secrets and not principal.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only a superadmin can export secrets",
        )
    return entity_io.tool_bundle(tool, include_secrets=include_secrets)


@router.post("/import", response_model=EntityImportResult)
async def import_tool(
    payload: ToolBundle,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("tools:write"))],
) -> EntityImportResult:
    try:
        return await entity_io.import_tool(session, principal, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.get("/{ref}", response_model=ToolOut)
async def get_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
) -> ToolOut:
    tool = await repo.get_visible_tool(session, ref, principal)
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    return await repo.to_out(session, tool)


@router.post("/{ref}/clone", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def clone_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
    payload: ToolCloneRequest | None = None,
) -> ToolOut:
    try:
        tool = await repo.clone_tool(
            session, principal, ref, slug=payload.slug if payload else None
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return await repo.to_out(session, tool)


@router.get("/{ref}/usage", response_model=ToolUsageOut)
async def tool_usage(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
) -> ToolUsageOut:
    if await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    usage = await repo.tool_usage(session, ref)
    if usage is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    return usage


@router.patch("/{ref}", response_model=ToolOut)
async def update_tool(
    ref: str,
    payload: ToolUpdate,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolOut:
    if await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    try:
        tool = await repo.update_tool(session, principal, ref, payload)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (UnsafeUrlError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return await repo.to_out(session, tool)


@router.delete("/{ref}", response_model=ToolDeleteResult)
async def delete_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolDeleteResult:
    """Delete the tool and detach it from every agent that referenced it."""
    if await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    try:
        detached = await repo.delete_tool(session, principal, ref)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return ToolDeleteResult(slug=ref, detached_agents=detached)


@router.post("/{ref}/test", response_model=ToolTestResult)
async def test_tool(
    ref: str,
    payload: ToolTestRequest,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolTestResult:
    tool = await repo.get_visible_tool(session, ref, principal)
    if tool is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    result = await repo.test_tool(tool, payload.params, payload.query, payload.view)
    if result.ok:
        await repo.remember_test(
            session, tool, params=payload.params, query=payload.query
        )
    return result


async def _draft_definition(
    session: SessionDep,
    principal: Principal,
    payload: ToolDraftTestRequest | ToolAiTestRequest,
) -> dict:
    definition = payload.definition.model_dump()
    try:
        assert_public_http_url(definition["url"], resolve=False)
    except UnsafeUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if payload.ref and not definition.get("headers"):
        stored = await repo.get_visible_tool(session, payload.ref, principal)
        if stored is not None:
            definition["headers"] = dict(stored.headers or {})
    return definition


@router.post("/test-draft", response_model=ToolTestResult)
async def test_tool_draft(
    payload: ToolDraftTestRequest,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolTestResult:
    """Editor test without LLM: execute the current (possibly unsaved) form."""
    definition = await _draft_definition(session, principal, payload)
    result = await repo.test_definition(
        definition, payload.params, payload.query, payload.view
    )
    if result.ok and payload.ref:
        stored = await repo.get_visible_tool(session, payload.ref, principal)
        if stored is not None:
            await repo.remember_test(
                session, stored, params=payload.params, query=payload.query
            )
    return result


@router.post("/test-ai", response_model=ToolAiTestResult)
async def test_tool_ai(
    payload: ToolAiTestRequest,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolAiTestResult:
    """Editor test: the LLM fills call args for the current (possibly unsaved) form."""
    definition = await _draft_definition(session, principal, payload)
    calls: list[ToolAiCall] = []
    pick_prompt = tool_call_prompt(definition, payload.message)
    try:
        raw = await complete_json(TOOL_CALL_SYSTEM, pick_prompt, payload.llm)
    except AssistError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    calls.append(
        ToolAiCall(
            stage="pick_args",
            prompt=pick_prompt,
            response=json.dumps(raw, ensure_ascii=False),
        )
    )
    allowed = {str(param["name"]) for param in effective_parameters(definition)}
    view_args = view_arg_schema(
        TransformConfig(**definition["transform"])
        if definition.get("transform")
        else TransformConfig()
    )
    params, query, view = normalize_tool_call(
        raw, allowed_params=allowed, allowed_view={item["name"] for item in view_args}
    )
    params = {**params, **payload.params}
    query = {**query, **payload.query}
    view = {**view, **payload.view}
    result = await repo.test_definition(definition, params, query, view)
    if result.ok and payload.ref:
        stored = await repo.get_visible_tool(session, payload.ref, principal)
        if stored is not None:
            await repo.remember_test(
                session,
                stored,
                params=params,
                query=query,
                prompt=payload.message,
            )

    answer: str | None = None
    answer_error: str | None = None
    analysis_text = result.output
    if len(analysis_text) > TOOL_AI_ANALYSIS_MAX_CHARS:
        analysis_text = (
            analysis_text[:TOOL_AI_ANALYSIS_MAX_CHARS]
            + "\n…(ответ обрезан для анализа; полный ответ — в поле output)"
        )
    analysis_prompt = tool_analyze_prompt(
        definition,
        method=result.request_method or definition.get("method") or "GET",
        url=result.request_url or str(definition.get("url") or ""),
        params=params,
        query=query,
        output=analysis_text,
        message=payload.message,
    )
    try:
        answer = await complete_text(TOOL_ANALYZE_SYSTEM, analysis_prompt, payload.llm)
        calls.append(
            ToolAiCall(stage="analyze", prompt=analysis_prompt, response=answer)
        )
    except AssistError as exc:
        answer_error = str(exc)
        calls.append(
            ToolAiCall(stage="analyze", prompt=analysis_prompt, error=answer_error)
        )

    return ToolAiTestResult(
        ok=result.ok,
        status=result.status,
        output=result.output,
        params=params,
        query=query,
        view=view,
        answer=answer,
        answer_error=answer_error,
        llm_calls=calls,
    )


@router.get("/{ref}/versions", response_model=list[ToolVersionInfo])
async def list_tool_versions(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:read", "agents:read"))
    ],
) -> list[ToolVersionInfo]:
    try:
        rows = await repo.list_tool_versions(session, principal, ref)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    return [
        ToolVersionInfo(
            id=row.id,
            version=row.version,
            created_by=row.created_by,
            created_at=row.created_at,
            snapshot=repo.public_tool_snapshot(dict(row.snapshot or {})),
        )
        for row in rows
    ]


@router.post("/{ref}/rollback", response_model=ToolOut)
async def rollback_tool(
    ref: str,
    payload: VersionRollbackRequest,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolOut:
    try:
        tool = await repo.rollback_tool(session, principal, ref, payload.version)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (UnsafeUrlError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return await repo.to_out(session, tool)


@router.post("/{ref}/publish", response_model=ToolOut)
async def publish_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolOut:
    if await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    try:
        tool = await repo.publish_tool(session, principal, ref)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return await repo.to_out(session, tool)


@router.post("/{ref}/unpublish", response_model=ToolOut)
async def unpublish_tool(
    ref: str,
    session: SessionDep,
    principal: Annotated[
        Principal, Depends(require_any_scope("tools:write", "agents:write"))
    ],
) -> ToolOut:
    if await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    try:
        tool = await repo.unpublish_tool(session, principal, ref)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc.args[0])
        ) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return await repo.to_out(session, tool)


@router.post("/{ref}/invoke", response_model=ToolInvokeResult)
async def invoke_tool(
    ref: str,
    payload: ToolInvokeRequest,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("tools:execute"))],
) -> ToolInvokeResult:
    """Execute a tool without an agent run (factory / external orchestrators)."""
    allow = catalog_allowlist(principal, "tool")
    if allow is not None and ref not in allow:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    from app.agents.tools import TOOLS

    if ref not in TOOLS and await repo.get_visible_tool(session, ref, principal) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="tool not found")
    try:
        result = await repo.invoke_by_name(session, ref, payload.params)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="tool not found"
        ) from None
    return ToolInvokeResult(ok=result.ok, output=result.output)
