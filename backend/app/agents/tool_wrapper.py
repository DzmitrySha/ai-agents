"""Wrap tools so the LLM sees a preview while full text is logged in run events."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from app.runtime.tool_result import effective_tool_budget, split_tool_result


def wrap_for_model(
    tool: BaseTool,
    *,
    global_budget: int,
    per_tool_override: Any = None,
    on_full_result: Any = None,
) -> BaseTool:
    if on_full_result is None:
        return tool

    async def _wrapped(**kwargs: Any) -> str:
        if hasattr(tool, "_arun"):
            full = await tool._arun(**kwargs)
        else:
            full = await tool.ainvoke(kwargs)
        if not isinstance(full, str):
            full = str(full)
        budget = effective_tool_budget(
            global_budget=global_budget,
            per_tool_override=per_tool_override,
        )
        split = split_tool_result(full, budget)
        await on_full_result(tool.name, split)
        return split.preview

    schema = getattr(tool, "args_schema", None)
    return StructuredTool.from_function(
        coroutine=_wrapped,
        name=tool.name,
        description=tool.description or "",
        args_schema=schema,
    )