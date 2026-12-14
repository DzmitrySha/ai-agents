"""`/v1/settings`: project-wide LLM endpoint, key and model list.

The saved row overrides env defaults (`DEFAULT_LLM_BASE_URL`/`_MODEL`/`_API_KEY`);
agents and the autofill helpers pick it up through `app.runtime.llm_config`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.agents import embeddings
from app.agents.url_safety import UnsafeUrlError, normalize_allowed_hosts
from app.auth.deps import SessionDep, require_csrf, require_scope, require_superadmin
from app.auth.principal import Principal
from app.repos import embedding_providers
from app.repos import llm_providers as providers_repo
from app.repos import project_settings
from app.runtime.llm_config import ModelsError, fetch_models, refresh
from app.runtime.models import (
    ActiveEmbeddingRequest,
    ActiveProviderRequest,
    EgressSettingsOut,
    EgressSettingsUpdate,
    EmbeddingProviderCreate,
    EmbeddingProviderOut,
    EmbeddingProvidersState,
    EmbeddingProviderUpdate,
    EmbeddingTestRequest,
    EmbeddingTestResult,
    LLMModelsOut,
    LLMModelsRequest,
    LLMProviderCreate,
    LLMProviderDeleted,
    LLMProviderOut,
    LLMProvidersOut,
    LLMProviderUpdate,
    LLMSettingsOut,
    LLMSettingsUpdate,
    RunLimitsOut,
    RunLimitsUpdate,
    ToolLimitsOut,
    ToolLimitsUpdate,
)
from app.runtime.tool_limits import env_tool_output_max_chars, tool_output_max_chars
from app.settings import get_settings

router = APIRouter(
    prefix="/v1/settings", tags=["settings"], dependencies=[Depends(require_csrf)]
)


@router.get("/llm", response_model=LLMSettingsOut)
async def get_llm_settings(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("agents:read"))],
) -> LLMSettingsOut:
    config, source, row = await project_settings.resolve(session)
    return project_settings.to_out(config, source, row)


@router.put("/llm", response_model=LLMSettingsOut)
async def put_llm_settings(
    payload: LLMSettingsUpdate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> LLMSettingsOut:
    config, row = await project_settings.save(session, principal, payload)
    await refresh(session)
    return project_settings.to_out(config, "db", row)


@router.get("/egress", response_model=EgressSettingsOut)
async def get_egress_settings(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_superadmin)],
) -> EgressSettingsOut:
    return await _egress_state(session)


@router.put("/egress", response_model=EgressSettingsOut)
async def put_egress_settings(
    payload: EgressSettingsUpdate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_superadmin)],
) -> EgressSettingsOut:
    try:
        items = normalize_allowed_hosts(payload.items)
    except UnsafeUrlError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    await project_settings.save_egress(session, principal, list(items))
    return await _egress_state(session)


async def _egress_state(session: SessionDep) -> EgressSettingsOut:
    row = await project_settings.get_row(session)
    return EgressSettingsOut(
        items=await project_settings.egress_hosts(session),
        env_items=list(get_settings().egress_allowlist),
        updated_by=(row.updated_by or None) if row is not None else None,
        updated_at=getattr(row, "updated_at", None) if row is not None else None,
    )


async def _limits_state(session: SessionDep) -> ToolLimitsOut:
    row = await project_settings.get_row(session)
    return ToolLimitsOut(
        tool_output_max_chars=await project_settings.tool_output_limit(session),
        env_tool_output_max_chars=env_tool_output_max_chars(),
        effective_tool_output_max_chars=tool_output_max_chars(),
        updated_by=(row.updated_by or None) if row is not None else None,
        updated_at=getattr(row, "updated_at", None) if row is not None else None,
    )


@router.get("/limits", response_model=ToolLimitsOut)
async def get_tool_limits(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_superadmin)],
) -> ToolLimitsOut:
    return await _limits_state(session)


@router.put("/limits", response_model=ToolLimitsOut)
async def put_tool_limits(
    payload: ToolLimitsUpdate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_superadmin)],
) -> ToolLimitsOut:
    await project_settings.save_tool_output(
        session, principal, payload.tool_output_max_chars
    )
    return await _limits_state(session)


async def _run_limits_state(session: SessionDep) -> RunLimitsOut:
    from app.runtime import run_limits

    row = await project_settings.get_row(session)
    stored = await project_settings.run_limit_overrides(session)
    env = get_settings()
    return RunLimitsOut(
        user_daily_run_limit=stored.get("user_daily_run_limit"),
        user_daily_token_limit=stored.get("user_daily_token_limit"),
        max_queued=stored.get("max_queued"),
        max_subruns_per_run=stored.get("max_subruns_per_run"),
        bootstrap_daily_run_limit=stored.get("bootstrap_daily_run_limit"),
        bootstrap_daily_token_limit=stored.get("bootstrap_daily_token_limit"),
        env_user_daily_run_limit=env.user_daily_run_limit,
        env_user_daily_token_limit=env.user_daily_token_limit,
        env_max_queued=env.run_max_queued,
        env_max_subruns_per_run=env.run_max_subruns_per_run,
        env_bootstrap_daily_run_limit=env.bootstrap_daily_run_limit,
        env_bootstrap_daily_token_limit=env.bootstrap_daily_token_limit,
        effective_user_daily_run_limit=run_limits.user_daily_run_limit(env),
        effective_user_daily_token_limit=run_limits.user_daily_token_limit(env),
        effective_max_queued=run_limits.max_queued(env),
        effective_max_subruns_per_run=run_limits.max_subruns_per_run(env),
        effective_bootstrap_daily_run_limit=run_limits.bootstrap_daily_run_limit(env),
        effective_bootstrap_daily_token_limit=run_limits.bootstrap_daily_token_limit(
            env
        ),
        updated_by=(row.updated_by or None) if row is not None else None,
        updated_at=getattr(row, "updated_at", None) if row is not None else None,
    )


@router.get("/run-limits", response_model=RunLimitsOut)
async def get_run_limits(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_superadmin)],
) -> RunLimitsOut:
    return await _run_limits_state(session)


@router.put("/run-limits", response_model=RunLimitsOut)
async def put_run_limits(
    payload: RunLimitsUpdate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_superadmin)],
) -> RunLimitsOut:
    await project_settings.save_run_limits(
        session, principal, payload.model_dump()
    )
    return await _run_limits_state(session)


async def _embeddings_state(session: SessionDep) -> EmbeddingProvidersState:
    rows = await embedding_providers.list_providers(session)
    return EmbeddingProvidersState(
        items=[embedding_providers.to_out(row) for row in rows],
        active_id=await embedding_providers.active_id(session),
    )


@router.get("/embeddings/providers", response_model=EmbeddingProvidersState)
async def list_embedding_providers(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("agents:read"))],
) -> EmbeddingProvidersState:
    return await _embeddings_state(session)


@router.post(
    "/embeddings/providers",
    response_model=EmbeddingProviderOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_embedding_provider(
    payload: EmbeddingProviderCreate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> EmbeddingProviderOut:
    try:
        provider = await embedding_providers.create_provider(session, principal, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return embedding_providers.to_out(provider)


@router.patch(
    "/embeddings/providers/{provider_id}", response_model=EmbeddingProviderOut
)
async def update_embedding_provider(
    provider_id: str,
    payload: EmbeddingProviderUpdate,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> EmbeddingProviderOut:
    provider = await embedding_providers.get_provider(session, provider_id)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="provider not found")
    try:
        updated = await embedding_providers.update_provider(session, provider, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return embedding_providers.to_out(updated)


@router.delete(
    "/embeddings/providers/{provider_id}", response_model=dict[str, bool | None]
)
async def delete_embedding_provider(
    provider_id: str,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> dict[str, bool | None]:
    provider = await embedding_providers.get_provider(session, provider_id)
    if provider is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="provider not found")
    await embedding_providers.delete_provider(session, provider)
    return {"deleted": True, "active_id": await embedding_providers.active_id(session)}


@router.put("/embeddings/active", response_model=EmbeddingProvidersState)
async def set_active_embedding_provider(
    payload: ActiveEmbeddingRequest,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> EmbeddingProvidersState:
    try:
        await embedding_providers.set_active(session, payload.provider_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return await _embeddings_state(session)


@router.post("/embeddings/test", response_model=EmbeddingTestResult)
async def test_embedding_provider(
    payload: EmbeddingTestRequest,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> EmbeddingTestResult:
    api_key = payload.api_key
    if payload.provider_id:
        provider = await embedding_providers.get_provider(session, payload.provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
            )
        if not api_key:
            api_key = provider.api_key
    config = embeddings.EmbeddingRuntimeConfig(
        base_url=payload.base_url.rstrip("/"),
        model=payload.model,
        api_key=api_key,
        auth_type=payload.auth_type,
        auth_header=payload.auth_header,
        auth_prefix=payload.auth_prefix,
    )
    try:
        dimensions = await embeddings.test_config(config)
    except embeddings.EmbeddingsError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return EmbeddingTestResult(ok=True, dimensions=dimensions, model=payload.model)


async def _providers_state(session: SessionDep) -> LLMProvidersOut:
    config, source, row = await project_settings.resolve(session)
    return LLMProvidersOut(
        items=[providers_repo.to_out(p) for p in await providers_repo.list_providers(session)],
        active_id=await providers_repo.active_id(session),
        effective=project_settings.to_out(config, source, row),
    )


@router.get("/llm/providers", response_model=LLMProvidersOut)
async def list_providers(
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("agents:read"))],
) -> LLMProvidersOut:
    return await _providers_state(session)


@router.post(
    "/llm/providers", response_model=LLMProviderOut, status_code=status.HTTP_201_CREATED
)
async def create_provider(
    payload: LLMProviderCreate,
    session: SessionDep,
    principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> LLMProviderOut:
    try:
        provider = await providers_repo.create_provider(session, principal, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await refresh(session)
    return providers_repo.to_out(provider)


@router.patch("/llm/providers/{provider_id}", response_model=LLMProviderOut)
async def update_provider(
    provider_id: str,
    payload: LLMProviderUpdate,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> LLMProviderOut:
    provider = await providers_repo.get_provider(session, provider_id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
        )
    try:
        updated = await providers_repo.update_provider(session, provider, payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await refresh(session)
    return providers_repo.to_out(updated)


@router.delete("/llm/providers/{provider_id}", response_model=LLMProviderDeleted)
async def delete_provider(
    provider_id: str,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> LLMProviderDeleted:
    provider = await providers_repo.get_provider(session, provider_id)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
        )
    await providers_repo.delete_provider(session, provider)
    await refresh(session)
    return LLMProviderDeleted(deleted=True, active_id=await providers_repo.active_id(session))


@router.put("/llm/active", response_model=LLMProvidersOut)
async def set_active_provider(
    payload: ActiveProviderRequest,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("admin"))],
) -> LLMProvidersOut:
    if payload.provider_id is not None:
        provider = await providers_repo.get_provider(session, payload.provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
            )
    await providers_repo.set_active(session, payload.provider_id)
    await refresh(session)
    return await _providers_state(session)


@router.post("/llm/models", response_model=LLMModelsOut)
async def list_llm_models(
    payload: LLMModelsRequest,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("agents:read"))],
) -> LLMModelsOut:
    config, _source, _row = await project_settings.resolve(session)
    provider = None
    if payload.provider_id:
        provider = await providers_repo.get_provider(session, payload.provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
            )
    base_url = (
        (provider.base_url if provider is not None else None)
        or payload.base_url
        or config.base_url
        or ""
    ).strip()
    api_key = (
        payload.api_key
        or (provider.api_key if provider is not None else None)
        or config.api_key
    )
    try:
        models = await fetch_models(
            base_url,
            api_key,
            models_url=(
                payload.models_url
                or (provider.models_url if provider is not None else None)
                or config.models_url
            ),
            auth_type=(
                payload.auth_type
                or (provider.auth_type if provider is not None else None)
                or config.auth_type
            ),
            auth_header=(
                payload.auth_header
                or (provider.auth_header if provider is not None else None)
                or config.auth_header
            ),
            auth_prefix=(
                payload.auth_prefix
                if payload.auth_prefix is not None
                else (
                    provider.auth_prefix
                    if provider is not None
                    else config.auth_prefix
                )
            ),
        )
    except ModelsError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return LLMModelsOut(base_url=base_url, models=models)


@router.post("/embeddings/models", response_model=LLMModelsOut)
async def list_embedding_models(
    payload: LLMModelsRequest,
    session: SessionDep,
    _principal: Annotated[Principal, Depends(require_scope("agents:read"))],
) -> LLMModelsOut:
    provider = None
    if payload.provider_id:
        provider = await embedding_providers.get_provider(session, payload.provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="provider not found"
            )
    base_url = (
        (provider.base_url if provider is not None else None)
        or payload.base_url
        or ""
    ).strip()
    if not base_url:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="base_url is required",
        )
    api_key = payload.api_key or (
        provider.api_key if provider is not None else None
    )
    try:
        models = await fetch_models(
            base_url,
            api_key,
            auth_type=payload.auth_type or (
                provider.auth_type if provider is not None else None
            ),
            auth_header=payload.auth_header or (
                provider.auth_header if provider is not None else None
            ),
            auth_prefix=payload.auth_prefix or (
                provider.auth_prefix if provider is not None else None
            ),
        )
    except ModelsError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return LLMModelsOut(base_url=base_url, models=models)
