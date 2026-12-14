"""Effective per-run context / binding options from agent limits and env."""

from __future__ import annotations

from typing import Any

from app.settings import Settings, get_settings


def _mode(agent_limits: dict[str, Any], key: str, default: str) -> str:
    raw = str(agent_limits.get(key) or default).strip().lower()
    return raw or default


def resolve_context_policy(agent_limits: dict[str, Any], settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    mode = _mode(agent_limits, "context_policy", settings.run_context_policy)
    if mode in {"last", "preserve_tool_pairs"}:
        return mode
    return "last"


def resolve_tools_binding_mode(
    agent_limits: dict[str, Any],
    live_tools: list[str],
    settings: Settings | None = None,
) -> str:
    settings = settings or get_settings()
    explicit = str(agent_limits.get("tools_binding_mode") or "").strip().lower()
    if explicit in {"direct", "mcp_meta"}:
        return explicit
    mcp_count = sum(1 for name in live_tools if name.startswith("mcp:"))
    if mcp_count >= settings.mcp_meta_tools_threshold:
        return "mcp_meta"
    return "direct"


def resolve_subrun_return_mode(agent_limits: dict[str, Any]) -> str:
    mode = _mode(agent_limits, "subrun_return_mode", "output")
    if mode in {"output", "summary_only"}:
        return mode
    return "output"


def resolve_plan_enabled(agent_limits: dict[str, Any], settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    if not settings.run_plan_enabled:
        return False
    raw = agent_limits.get("plan_enabled")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return False


def subrun_summary_chars(agent_limits: dict[str, Any], settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    try:
        override = int(agent_limits.get("subrun_summary_chars"))
        if override > 0:
            return override
    except (TypeError, ValueError):
        pass
    return settings.run_subrun_summary_chars