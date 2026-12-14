"""Runtime cap for a single tool result placed into the model context.

The DB value (superadmin, `/admin/llm`) overrides env `RUN_TOOL_OUTPUT_MAX_CHARS`.
Tool **test** endpoints bypass this cap: humans can see the full response.
"""

from __future__ import annotations

from app.settings import get_settings

_override: int | None = None


def set_tool_output_max_chars(value: int | None) -> None:
    """Install the DB override; None → fall back to env."""
    global _override
    _override = value if value and value > 0 else None


def tool_output_max_chars() -> int:
    """Effective per-tool-result character budget for agent runs."""
    if _override is not None:
        return _override
    return get_settings().run_tool_output_max_chars


def env_tool_output_max_chars() -> int:
    return get_settings().run_tool_output_max_chars
