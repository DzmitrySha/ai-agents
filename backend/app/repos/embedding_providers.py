"""OpenAI-compatible embeddings providers (runtime RAG is in agents.embeddings)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import embeddings
from app.auth.principal import Principal
from app.models import AppSetting, EmbeddingProvider, utcnow
from app.repos import project_settings
from app.runtime.models import (
    EmbeddingProviderCreate,
    EmbeddingProviderOut,
    EmbeddingProviderUpdate,
)

SETTINGS_ID = "default"


def to_out(provider: EmbeddingProvider) -> EmbeddingProviderOut:
    is_set, hint = project_settings.mask_key(provider.api_key)
    return EmbeddingProviderOut(
        id=provider.id,
        name=provider.name,
        base_url=provider.base_url,
        model=provider.model,
        api_key_set=is_set,
        api_key_hint=hint,
        auth_type=provider.auth_type or "bearer",
        auth_header=provider.auth_header or "Authorization",
        auth_prefix=(
            provider.auth_prefix if provider.auth_prefix is not None else "Bearer "
        ),
        created_by=provider.created_by or None,
        created_at=provider.created_at,
        updated_at=provider.updated_at,
    )


async def list_providers(session: AsyncSession) -> list[EmbeddingProvider]:
    stmt = select(EmbeddingProvider).order_by(EmbeddingProvider.name)
    return list((await session.execute(stmt)).scalars())


async def get_provider(
    session: AsyncSession, provider_id: str
) -> EmbeddingProvider | None:
    return await session.get(EmbeddingProvider, provider_id)


async def _name_taken(
    session: AsyncSession, name: str, *, exclude_id: str | None = None
) -> bool:
    stmt = select(EmbeddingProvider.id).where(EmbeddingProvider.name == name)
    if exclude_id:
        stmt = stmt.where(EmbeddingProvider.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def active_id(session: AsyncSession) -> str | None:
    row = await project_settings.get_row(session)
    return row.active_embedding_provider_id if row is not None else None


async def refresh(session: AsyncSession) -> None:
    try:
        current = await active_id(session)
        provider = await session.get(EmbeddingProvider, current) if current else None
    except Exception as exc:  # noqa: BLE001 - optional feature must not block startup
        from app.logging_setup import logger

        logger.warning("embeddings provider unavailable: {}", exc)
        embeddings.set_config(None)
        return
    if provider is None:
        embeddings.set_config(None)
        return
    embeddings.set_config(
        embeddings.EmbeddingRuntimeConfig(
            base_url=provider.base_url,
            model=provider.model,
            api_key=provider.api_key,
            auth_type=provider.auth_type or "bearer",
            auth_header=provider.auth_header or "Authorization",
            auth_prefix=(
                provider.auth_prefix
                if provider.auth_prefix is not None
                else "Bearer "
            ),
        )
    )


async def _set_active(session: AsyncSession, provider_id: str | None) -> None:
    row = await project_settings.get_row(session)
    if row is None:
        row = AppSetting(id=SETTINGS_ID, updated_by="")
        session.add(row)
    row.active_embedding_provider_id = provider_id
    await session.commit()
    await refresh(session)


async def create_provider(
    session: AsyncSession, principal: Principal, data: EmbeddingProviderCreate
) -> EmbeddingProvider:
    name = data.name.strip()
    if await _name_taken(session, name):
        raise ValueError("провайдер с таким именем уже есть")
    provider = EmbeddingProvider(
        name=name,
        base_url=data.base_url.rstrip("/"),
        model=data.model.strip(),
        api_key=(data.api_key or "").strip() or None,
        auth_type=data.auth_type,
        auth_header=data.auth_header,
        auth_prefix=data.auth_prefix,
        created_by=principal.email or f"{principal.kind}:{principal.id}",
    )
    session.add(provider)
    await session.commit()
    await session.refresh(provider)
    await refresh(session)
    return provider


async def update_provider(
    session: AsyncSession, provider: EmbeddingProvider, data: EmbeddingProviderUpdate
) -> EmbeddingProvider:
    if data.name is not None:
        name = data.name.strip()
        if await _name_taken(session, name, exclude_id=provider.id):
            raise ValueError("провайдер с таким именем уже есть")
        provider.name = name
    if data.base_url is not None:
        provider.base_url = data.base_url.strip().rstrip("/")
    if data.model is not None:
        provider.model = data.model.strip()
    if data.auth_type is not None:
        provider.auth_type = data.auth_type
    if data.auth_header is not None:
        provider.auth_header = data.auth_header
    if data.auth_prefix is not None:
        provider.auth_prefix = data.auth_prefix
    if data.clear_api_key:
        provider.api_key = None
    elif data.api_key:
        provider.api_key = data.api_key.strip() or None
    provider.updated_at = utcnow()
    await session.commit()
    await session.refresh(provider)
    await refresh(session)
    return provider


async def delete_provider(
    session: AsyncSession, provider: EmbeddingProvider
) -> None:
    if await active_id(session) == provider.id:
        await _set_active(session, None)
    await session.delete(provider)
    await session.commit()
    await refresh(session)


async def set_active(session: AsyncSession, provider_id: str | None) -> None:
    if provider_id is not None and await get_provider(session, provider_id) is None:
        raise KeyError("provider not found")
    await _set_active(session, provider_id)
