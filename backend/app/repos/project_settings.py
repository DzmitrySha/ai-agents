"""Project-wide runtime settings persisted in `app_settings` (single row)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.principal import Principal
from app.models import AppSetting, LLMProvider
from app.runtime.models import LLMConfig, LLMSettingsOut, LLMSettingsUpdate
from app.settings import get_settings

SETTINGS_ID = "default"
_NOT_A_KEY = frozenset({"", "not-needed", "none"})


def env_config() -> LLMConfig:
    settings = get_settings()
    return LLMConfig(
        base_url=settings.default_llm_base_url,
        model=settings.default_llm_model,
        api_key=settings.default_llm_api_key,
        auth_type="bearer",
        auth_header="Authorization",
        auth_prefix="Bearer ",
    )


async def get_row(session: AsyncSession) -> AppSetting | None:
    return await session.get(AppSetting, SETTINGS_ID)


async def egress_hosts(session: AsyncSession) -> list[str]:
    row = await get_row(session)
    return list((row.egress_allowed_hosts if row is not None else None) or [])


async def load_egress(session: AsyncSession) -> list[str]:
    """Install the DB allowlist into the SSRF guard; bad rows never block startup."""
    from app.agents.url_safety import set_runtime_allowed_hosts

    items = await egress_hosts(session)
    try:
        set_runtime_allowed_hosts(items)
    except ValueError:
        items = []
        set_runtime_allowed_hosts(())
    return items


async def save_egress(
    session: AsyncSession, principal: Principal, hosts: list[str]
) -> AppSetting:
    row = await get_row(session)
    if row is None:
        row = AppSetting(id=SETTINGS_ID, updated_by="")
        session.add(row)
    row.egress_allowed_hosts = list(hosts) or None
    row.updated_by = principal.email or f"{principal.kind}:{principal.id}"
    await session.commit()
    await session.refresh(row)
    await load_egress(session)
    return row


async def tool_output_limit(session: AsyncSession) -> int | None:
    row = await get_row(session)
    value = row.tool_output_max_chars if row is not None else None
    return value if value and value > 0 else None


async def load_tool_output(session: AsyncSession) -> int | None:
    """Install the DB tool-output budget into the runtime (None → env)."""
    from app.runtime.tool_limits import set_tool_output_max_chars

    value = await tool_output_limit(session)
    set_tool_output_max_chars(value)
    return value


async def save_tool_output(
    session: AsyncSession, principal: Principal, value: int | None
) -> AppSetting:
    row = await get_row(session)
    if row is None:
        row = AppSetting(id=SETTINGS_ID, updated_by="")
        session.add(row)
    row.tool_output_max_chars = value if value and value > 0 else None
    row.updated_by = principal.email or f"{principal.kind}:{principal.id}"
    await session.commit()
    await session.refresh(row)
    await load_tool_output(session)
    return row


async def run_limit_overrides(session: AsyncSession) -> dict[str, int]:
    from app.runtime import run_limits

    row = await get_row(session)
    return run_limits.normalize(row.run_limits if row is not None else None)


async def load_run_limits(session: AsyncSession) -> dict[str, int]:
    """Install DB overrides into the runtime (missing keys → env)."""
    from app.runtime import run_limits

    values = await run_limit_overrides(session)
    return run_limits.set_overrides(values)


async def save_run_limits(
    session: AsyncSession, principal: Principal, values: dict[str, int | None]
) -> AppSetting:
    from app.runtime import run_limits

    row = await get_row(session)
    if row is None:
        row = AppSetting(id=SETTINGS_ID, updated_by="")
        session.add(row)
    row.run_limits = run_limits.normalize(values) or None
    row.updated_by = principal.email or f"{principal.kind}:{principal.id}"
    await session.commit()
    await session.refresh(row)
    await load_run_limits(session)
    return row


async def resolve(
    session: AsyncSession,
) -> tuple[LLMConfig, str, AppSetting | None]:
    """Effective config: DB values override env field-by-field; source is 'env' if none set."""
    env = env_config()
    row = await get_row(session)
    if row is not None and row.active_llm_provider_id:
        provider = await session.get(LLMProvider, row.active_llm_provider_id)
        if provider is not None:
            # Провайдер перекрывает env по каждому полю: незаполненный ключ
            # берётся из DEFAULT_LLM_API_KEY (локальные LM Studio любят это).
            return (
                LLMConfig(
                    base_url=provider.base_url or env.base_url,
                    model=provider.model or env.model,
                    api_key=provider.api_key or env.api_key,
                    auth_type=provider.auth_type or "bearer",
                    auth_header=provider.auth_header or "Authorization",
                    auth_prefix=(
                        provider.auth_prefix
                        if provider.auth_prefix is not None
                        else "Bearer "
                    ),
                    models_url=provider.models_url or None,
                    session_header=provider.session_header or None,
                ),
                "provider",
                row,
            )
    if row is None:
        return env, "env", None
    if not any((row.llm_base_url, row.llm_model, row.llm_api_key)):
        return env, "env", row
    config = LLMConfig(
        base_url=row.llm_base_url or env.base_url,
        model=row.llm_model or env.model,
        api_key=row.llm_api_key or env.api_key,
        auth_type="bearer",
        auth_header="Authorization",
        auth_prefix="Bearer ",
    )
    return config, "db", row


def mask_key(api_key: str | None) -> tuple[bool, str | None]:
    """(is_set, hint) without leaking the secret."""
    value = (api_key or "").strip()
    if value.lower() in _NOT_A_KEY:
        return False, None
    hint = f"…{value[-4:]}" if len(value) > 4 else "…"
    return True, hint


def to_out(config: LLMConfig, source: str, row: AppSetting | None) -> LLMSettingsOut:
    is_set, hint = mask_key(config.api_key)
    return LLMSettingsOut(
        base_url=str(config.base_url or ""),
        model=str(config.model or ""),
        api_key_set=is_set,
        api_key_hint=hint,
        source=source if source in {"db", "env", "provider"} else "env",  # type: ignore[arg-type]
        auth_type=config.auth_type or "bearer",  # type: ignore[arg-type]
        auth_header=config.auth_header or "Authorization",
        auth_prefix=config.auth_prefix or "",
        models_url=config.models_url,
        session_header=config.session_header,
        updated_by=(row.updated_by or None) if row is not None else None,
        updated_at=getattr(row, "updated_at", None) if row is not None else None,
    )


async def save(
    session: AsyncSession, principal: Principal, data: LLMSettingsUpdate
) -> tuple[LLMConfig, AppSetting]:
    row = await get_row(session)
    if row is None:
        row = AppSetting(id=SETTINGS_ID, updated_by="")
        session.add(row)
    if data.base_url is not None:
        row.llm_base_url = data.base_url or None
    if data.model is not None:
        row.llm_model = data.model or None
    if data.clear_api_key:
        row.llm_api_key = None
    elif data.api_key:
        row.llm_api_key = data.api_key.strip() or None
    row.updated_by = principal.email or f"{principal.kind}:{principal.id}"
    await session.commit()
    await session.refresh(row)
    config, _source, _row = await resolve(session)
    return config, row
