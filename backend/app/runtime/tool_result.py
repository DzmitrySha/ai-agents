"""Split tool outputs: full payload for audit/SSE vs preview for the LLM."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

TRUNCATION_SUFFIX = "\n…(truncated)"


@dataclass(frozen=True)
class ToolResultSplit:
    full: str
    preview: str
    truncated_for_model: bool
    chars_total: int
    model_budget: int


def effective_tool_budget(
    *,
    global_budget: int,
    per_tool_override: Any = None,
) -> int | None:
    """Return char budget for model-facing tool text; ``None`` means unlimited."""
    if isinstance(per_tool_override, int) and not isinstance(per_tool_override, bool):
        if per_tool_override == -1:
            return None
        if per_tool_override > 0:
            return per_tool_override
    return global_budget if global_budget > 0 else None


def split_tool_result(
    full: str,
    budget: int | None,
    *,
    fragment_hint: str = "",
) -> ToolResultSplit:
    """Build model preview; ``full`` is preserved for events/UI."""
    text = full if isinstance(full, str) else str(full)
    chars_total = len(text)
    if budget is None or chars_total <= budget:
        preview = text
        if fragment_hint and chars_total > 0:
            preview = f"{text}\n\n{fragment_hint}"
        return ToolResultSplit(
            full=text,
            preview=preview,
            truncated_for_model=False,
            chars_total=chars_total,
            model_budget=budget or chars_total,
        )
    body = text[:budget] + TRUNCATION_SUFFIX
    hint = fragment_hint or (
        "Full result is stored for this run. "
        "Call read_run_fragment(tool, index) to load more."
    )
    preview = f"{body}\n\n{hint}"
    return ToolResultSplit(
        full=text,
        preview=preview,
        truncated_for_model=True,
        chars_total=chars_total,
        model_budget=budget,
    )


def cap_event_payload(text: str, cap: int) -> str:
    """Hard cap for persisted SSE/DB payload (separate from model budget)."""
    if cap <= 0 or len(text) <= cap:
        return text
    return text[:cap] + TRUNCATION_SUFFIX