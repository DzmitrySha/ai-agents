"""MCP progressive disclosure: list / describe / invoke instead of N bound schemas."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field


class McpListArgs(BaseModel):
    connection: str | None = Field(
        default=None, description="Optional MCP connection slug; omit to list all"
    )


class McpDescribeArgs(BaseModel):
    connection: str = Field(description="MCP connection slug")
    tool: str = Field(description="Remote MCP tool name")


class McpInvokeArgs(BaseModel):
    connection: str = Field(description="MCP connection slug")
    tool: str = Field(description="Remote MCP tool name")
    arguments: dict[str, Any] = Field(
        default_factory=dict, description="Arguments matching the tool input schema"
    )


def build_mcp_meta_tools(
    catalog: list[dict[str, Any]],
    invoke_callable: Any,
) -> list[StructuredTool]:
    """``catalog`` entries: connection, tool, description, input_schema."""

    async def _list(connection: str | None = None) -> str:
        items = catalog
        if connection:
            conn = connection.strip()
            items = [item for item in catalog if item.get("connection") == conn]
            if not items:
                return f"error: unknown connection {conn!r}"
        lines = [
            f"{item['connection']}:{item['tool']} — {(item.get('description') or '')[:200]}"
            for item in items
        ]
        return "\n".join(lines) if lines else "(no mcp tools configured)"

    async def _describe(connection: str, tool: str) -> str:
        for item in catalog:
            if item.get("connection") == connection and item.get("tool") == tool:
                payload = {
                    "connection": connection,
                    "tool": tool,
                    "description": item.get("description") or "",
                    "input_schema": item.get("input_schema") or {},
                }
                return json.dumps(payload, ensure_ascii=False, indent=2)
        return f"error: tool not found: {connection}:{tool}"

    async def _invoke(
        connection: str, tool: str, arguments: dict[str, Any] | None = None
    ) -> str:
        return await invoke_callable(connection, tool, arguments or {})

    return [
        StructuredTool.from_function(
            coroutine=_list,
            name="mcp_list_tools",
            description="List MCP tools available to this agent (connection:tool).",
            args_schema=McpListArgs,
        ),
        StructuredTool.from_function(
            coroutine=_describe,
            name="mcp_describe_tool",
            description="Return JSON schema and description for one MCP tool.",
            args_schema=McpDescribeArgs,
        ),
        StructuredTool.from_function(
            coroutine=_invoke,
            name="mcp_invoke_tool",
            description="Call a remote MCP tool by connection slug and tool name.",
            args_schema=McpInvokeArgs,
        ),
    ]


def mcp_meta_prompt_block() -> str:
    return (
        "# MCP tools (on demand)\n\n"
        "Remote MCP tools are not bound individually. "
        "Use mcp_list_tools, mcp_describe_tool, then mcp_invoke_tool."
    )