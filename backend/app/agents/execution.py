"""Preset/plugin execution: LangGraph ReAct agent and graph-event translation."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, ToolMessage, trim_messages
from langchain_core.messages.utils import count_tokens_approximately
from langchain_core.tools import BaseTool, StructuredTool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel, Field

from app.agents.approval import ApprovalTool
from app.agents.custom_http import build_tool
from app.agents.events import AgentEvent
from app.agents.mcp_client import build_mcp_tools
from app.agents.mcp_meta import build_mcp_meta_tools, mcp_meta_prompt_block
from app.agents.plan_executor import PlanError, execute_plan
from app.agents.tool_wrapper import wrap_for_model
from app.agents.plugins import get_plugin
from app.agents.tools import TOOLS
from app.runtime.llm_config import project_llm, request_headers
from app.runtime.models import LLMConfig
from app.runtime.tool_limits import tool_output_max_chars
from app.runtime.tool_result import ToolResultSplit, cap_event_payload, split_tool_result
from app.settings import Settings, get_settings


@dataclass(frozen=True)
class AgentConfig:
    kind: str
    plugin_name: str | None
    system_prompt: str
    tools: list[str]
    llm: dict[str, Any]
    limits: dict[str, Any]
    tool_defs: list[dict[str, Any]] = field(default_factory=list)
    skill_defs: list[dict[str, Any]] = field(default_factory=list)
    mcp_defs: list[dict[str, Any]] = field(default_factory=list)
    sub_agents: list[str] = field(default_factory=list)
    # Slug + display name + description for the automatic sub-agent block in the prompt.
    sub_agent_defs: list[dict[str, str]] = field(default_factory=list)
    subrun_hook: Any = None
    memory_enabled: bool = False
    memory_hook: Any = None
    approval_mode: str = "never"
    approval_hook: Any = None
    context_policy: str = "last"
    tools_binding_mode: str = "direct"
    plan_enabled: bool = False
    event_payload_max_chars: int = 500_000
    fragment_hook: Any = None


def resolve_llm(
    agent_llm: dict[str, Any], run_override: LLMConfig | None
) -> dict[str, Any]:
    """Effective LLM settings without secrets (safe for snapshots/logs)."""
    project = project_llm()
    override = run_override or LLMConfig()
    temperature = agent_llm.get("temperature")
    auth_type = override.auth_type or project.auth_type
    api_key = (override.api_key or project.api_key or "").strip()
    return {
        "model": override.model or agent_llm.get("model") or project.model,
        "base_url": override.base_url or agent_llm.get("base_url") or project.base_url,
        "temperature": temperature if isinstance(temperature, (int, float)) else 0.2,
        "auth_type": auth_type,
        "auth_header": override.auth_header or project.auth_header,
        "auth_prefix": (
            override.auth_prefix
            if override.auth_prefix is not None
            else project.auth_prefix
        ),
        "api_key_present": bool(
            api_key and api_key.lower() not in {"not-needed", "none"}
            and (auth_type or "bearer") != "none"
        ),
    }


def build_llm(agent_llm: dict[str, Any], run_override: LLMConfig | None) -> ChatOpenAI:
    resolved = resolve_llm(agent_llm, run_override)
    project = project_llm()
    override = run_override or LLMConfig()
    # Токен уходит ровно в тот заголовок/с префиксом, который настроен у провайдера;
    # `api_key` SDK — заглушка, реальный заголовок задаётся через default_headers.
    headers = request_headers(
        override.api_key or project.api_key,
        override.auth_type or project.auth_type,
        override.auth_header or project.auth_header,
        override.auth_prefix
        if override.auth_prefix is not None
        else project.auth_prefix,
        session_header=override.session_header or project.session_header,
    )
    return ChatOpenAI(
        model=resolved["model"],
        base_url=resolved["base_url"],
        api_key="not-needed",
        default_headers=headers or None,
        temperature=resolved["temperature"],
        streaming=True,
        stream_usage=True,
    )


def _text(content: Any) -> str:
    """Normalize LLM chunk content (str | list of content blocks) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "".join(parts)
    return ""


def _tool_output_text(output: Any) -> str:
    content = getattr(output, "content", output)
    return content if isinstance(content, str) else _text(content)


def _as_nonnegative_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _usage_from_output(output: Any) -> dict[str, int] | None:
    """Extract token usage from LangChain's AIMessage or raw response metadata."""
    usage_metadata = getattr(output, "usage_metadata", None)
    response_metadata = getattr(output, "response_metadata", None) or {}
    prompt = completion = total = None
    if isinstance(usage_metadata, dict):
        prompt = _as_nonnegative_int(usage_metadata.get("input_tokens"))
        completion = _as_nonnegative_int(usage_metadata.get("output_tokens"))
        total = _as_nonnegative_int(usage_metadata.get("total_tokens"))
    if prompt is None and completion is None and total is None:
        token_usage = (
            response_metadata.get("token_usage")
            if isinstance(response_metadata, dict)
            else None
        )
        if not isinstance(token_usage, dict):
            return None
        prompt = _as_nonnegative_int(token_usage.get("prompt_tokens"))
        completion = _as_nonnegative_int(token_usage.get("completion_tokens"))
        total = _as_nonnegative_int(token_usage.get("total_tokens"))
    if prompt is None and completion is None and total is None:
        return None
    prompt = prompt or 0
    completion = completion or 0
    total = total or (prompt + completion)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
    }


def configure_langfuse(settings: Settings | None = None) -> None:
    """Register the Langfuse singleton once per process (v3 CallbackHandler needs it)."""
    settings = settings or get_settings()
    if not settings.langfuse_enabled:
        return
    os.environ["LANGFUSE_HOST"] = settings.langfuse_host
    os.environ["LANGFUSE_PUBLIC_KEY"] = settings.langfuse_public_key
    os.environ["LANGFUSE_SECRET_KEY"] = settings.langfuse_secret_key

    from langfuse import Langfuse

    Langfuse(
        host=settings.langfuse_host,
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key,
    )


def _langfuse_callback() -> Any:
    from langfuse.langchain import CallbackHandler

    return CallbackHandler(public_key=get_settings().langfuse_public_key)


def _agent_tools(
    names: list[str],
    definitions: list[dict[str, Any]] | None = None,
    *,
    approval_hook: Any = None,
    approval_mode: str = "never",
) -> list[BaseTool]:
    custom = {str(item["slug"]): item for item in definitions or []}
    tools: list[BaseTool] = []
    for name in names:
        if name.startswith("mcp:"):
            # External MCP tools are built by `build_mcp_tools` (needs a live session).
            continue
        tool_obj = TOOLS.get(name)
        definition = None
        if tool_obj is None:
            definition = custom.get(name)
            if definition is None:
                raise RuntimeError(f"unknown tool: {name}")
            tool_obj = build_tool(definition)
        mutating = bool(
            definition
            and str(definition.get("method") or "GET").upper()
            not in {"GET", "HEAD", "OPTIONS"}
        )
        if approval_hook is not None and (
            approval_mode == "all" or (approval_mode == "mutating" and mutating)
        ):
            tool_obj = ApprovalTool.wrap(tool_obj, approval_hook)
        tools.append(tool_obj)
    return tools


SKILL_HEADER = "# Skills (procedural knowledge)"
SUB_AGENTS_HEADER = "# Sub-agents (available)"
SUB_AGENT_DESCRIPTION_LIMIT = 300


class LoadSkillArgs(BaseModel):
    slug: str = Field(description="Skill slug from the skills index")


class CallAgentArgs(BaseModel):
    agent_slug: str = Field(description="Allowed sub-agent slug")
    input: str = Field(description="Prompt for the sub-agent")


class MemoryWriteArgs(BaseModel):
    key: str = Field(description="Stable memory key")
    content: str = Field(description="Text to remember")
    tags: list[str] = Field(default_factory=list, description="Optional tags")


class MemorySearchArgs(BaseModel):
    query: str = Field(description="Substring to search")
    limit: int = Field(default=5, ge=1, le=20)


class MemoryDeleteArgs(BaseModel):
    key: str = Field(description="Memory key to delete")


class ReadRunFragmentArgs(BaseModel):
    tool: str = Field(description="Tool name from a prior tool.result event")
    index: int = Field(
        default=0,
        ge=0,
        description="0 = latest result for this tool, 1 = previous, etc.",
    )
    offset: int = Field(default=0, ge=0)
    limit_chars: int = Field(default=8000, ge=100, le=200_000)


class RunPlanArgs(BaseModel):
    plan: dict[str, Any] = Field(description="JSON plan with steps array")


def _build_skill_tool(skill_defs: list[dict[str, Any]]) -> StructuredTool:
    skills = {
        str(item.get("slug")): item
        for item in skill_defs
        if str(item.get("slug") or "").strip()
    }

    async def _load(slug: str) -> str:
        skill = skills.get(slug)
        if skill is None:
            return f"error: unknown skill {slug!r}"
        body = str(skill.get("content") or "").strip()
        if not body:
            return f"error: empty skill body {slug!r}"
        title = str(skill.get("name") or slug)
        return f"## Skill: {title}\n\n{body}"

    return StructuredTool.from_function(
        coroutine=_load,
        name="load_skill",
        description=(
            "Load the full instructions for one skill listed in the skills index."
        ),
        args_schema=LoadSkillArgs,
    )


def _build_subrun_tool(sub_agents: list[str], hook: Any) -> StructuredTool:
    allowed = sorted({str(item) for item in sub_agents})

    async def _call(agent_slug: str, input: str) -> str:
        if agent_slug not in allowed:
            return f"error: sub-agent {agent_slug!r} is not allowed"
        return await hook(agent_slug, input)

    return StructuredTool.from_function(
        coroutine=_call,
        name="call_agent",
        description=(
            "Run one allowed sub-agent and return its output. "
            f"Allowed sub-agents: {', '.join(allowed)}."
        ),
        args_schema=CallAgentArgs,
    )


def _build_memory_tools(hook: Any) -> list[BaseTool]:
    async def write(key: str, content: str, tags: list[str] | None = None) -> str:
        return await hook("write", {"key": key, "content": content, "tags": tags or []})

    async def search(query: str, limit: int = 5) -> str:
        return await hook("search", {"query": query, "limit": limit})

    async def remove(key: str) -> str:
        return await hook("delete", {"key": key})

    return [
        StructuredTool.from_function(
            coroutine=write,
            name="memory_write",
            description="Store a durable note for this agent and user.",
            args_schema=MemoryWriteArgs,
        ),
        StructuredTool.from_function(
            coroutine=search,
            name="memory_search",
            description="Search durable notes for this agent and user.",
            args_schema=MemorySearchArgs,
        ),
        StructuredTool.from_function(
            coroutine=remove,
            name="memory_delete",
            description="Delete one durable note by key.",
            args_schema=MemoryDeleteArgs,
        ),
    ]


def compose_sub_agents_block(
    sub_agent_defs: list[dict[str, str]] | None,
) -> str:
    """Prompt block listing the configured sub-agents with slugs and purposes."""
    lines: list[str] = []
    for item in sub_agent_defs or []:
        slug = str(item.get("slug") or "").strip()
        if not slug:
            continue
        name = str(item.get("name") or "").strip().replace("\n", " ")
        description = (
            str(item.get("description") or "").strip().replace("\n", " ")
        )
        if len(description) > SUB_AGENT_DESCRIPTION_LIMIT:
            description = (
                description[:SUB_AGENT_DESCRIPTION_LIMIT].rstrip() + "…"
            )
        label = f"{name} ({slug})" if name and name != slug else slug
        suffix = f" — {description}" if description else ""
        lines.append(f"- {label}{suffix}")
    if not lines:
        return ""
    return (
        f"{SUB_AGENTS_HEADER}\n\n"
        "Use call_agent(agent_slug, input) to delegate to one of these sub-agents; "
        "use only the slugs listed here:\n"
        + "\n".join(lines)
    )


def compose_prompt(
    system_prompt: str,
    skill_defs: list[dict[str, Any]] | None,
    sub_agent_defs: list[dict[str, str]] | None = None,
    *,
    mcp_meta: bool = False,
) -> str:
    """Base prompt + skills index + automatic sub-agent list."""
    base = system_prompt.strip()
    blocks: list[str] = []
    lines: list[str] = []
    for skill in skill_defs or []:
        slug = str(skill.get("slug") or "").strip()
        if not slug:
            continue
        description = str(skill.get("description") or "").strip().replace("\n", " ")
        if len(description) > 300:
            description = description[:300].rstrip() + "…"
        suffix = f" — {description}" if description else ""
        lines.append(
            f"- {slug}{suffix}. Call load_skill(\"{slug}\") for full instructions."
        )
    if lines:
        blocks.append(f"{SKILL_HEADER}\n\n" + "\n".join(lines))
    sub_agents = compose_sub_agents_block(sub_agent_defs)
    if sub_agents:
        blocks.append(sub_agents)
    if mcp_meta:
        blocks.append(mcp_meta_prompt_block())
    if not blocks:
        return base
    parts = ([base] if base else []) + blocks
    return "\n\n".join(parts)


def _shrink_old_tool_messages(messages: list[BaseMessage], *, keep_recent: int = 8) -> list[BaseMessage]:
    tool_idxs = [index for index, msg in enumerate(messages) if isinstance(msg, ToolMessage)]
    if len(tool_idxs) <= keep_recent:
        return messages
    shrink = set(tool_idxs[: max(0, len(tool_idxs) - keep_recent)])
    out: list[BaseMessage] = []
    for index, msg in enumerate(messages):
        if index not in shrink or not isinstance(msg, ToolMessage):
            out.append(msg)
            continue
        content = msg.content if isinstance(msg.content, str) else str(msg.content)
        if len(content) <= 160:
            out.append(msg)
            continue
        compact = ToolMessage(
            content=content[:120] + "… [collapsed; use read_run_fragment]",
            tool_call_id=msg.tool_call_id,
            name=msg.name,
            status=msg.status,
        )
        out.append(compact)
    return out


def context_hook(
    max_tokens: int,
    *,
    policy: str = "last",
    on_compacted: Any = None,
):
    """Trim chat history before each model call without touching persisted state."""

    def compact(state: dict[str, Any]) -> dict[str, Any]:
        messages = state.get("messages") or []
        if not isinstance(messages, list) or not messages:
            return {}
        working = list(messages)
        if policy == "preserve_tool_pairs":
            working = _shrink_old_tool_messages(working)
        trimmed: list[BaseMessage] = trim_messages(
            working,
            max_tokens=max_tokens,
            token_counter=count_tokens_approximately,
            strategy="last",
            allow_partial=False,
            start_on="human",
            include_system=True,
        )
        if on_compacted is not None and len(trimmed) < len(working):
            on_compacted()
        return {"llm_input_messages": trimmed}

    return compact


def _per_tool_override(
    tool_name: str, tool_defs: list[dict[str, Any]]
) -> Any:
    for item in tool_defs:
        if str(item.get("slug")) == tool_name:
            return item.get("max_output_chars")
    return None


def _build_fragment_tool(hook: Any) -> StructuredTool:
    async def _read(
        tool: str, index: int = 0, offset: int = 0, limit_chars: int = 8000
    ) -> str:
        return await hook(tool=tool, index=index, offset=offset, limit_chars=limit_chars)

    return StructuredTool.from_function(
        coroutine=_read,
        name="read_run_fragment",
        description=(
            "Read a slice of a prior tool result stored for this run "
            "(use after truncated tool output)."
        ),
        args_schema=ReadRunFragmentArgs,
    )


def _build_plan_tool(
    call_tool: Any,
    *,
    max_steps: int,
) -> StructuredTool:
    async def _run(plan: dict[str, Any]) -> str:
        try:
            return await execute_plan(plan, call_tool=call_tool, max_steps=max_steps)
        except PlanError as exc:
            return f"error: {exc}"

    return StructuredTool.from_function(
        coroutine=_run,
        name="run_plan",
        description="Execute a JSON plan of tool calls (op: call | return).",
        args_schema=RunPlanArgs,
    )


def _tool_result_event(
    tool_name: str | None,
    split: ToolResultSplit,
    *,
    event_cap: int,
    model_line: str,
) -> dict[str, Any]:
    full = cap_event_payload(split.full, event_cap)
    return {
        "tool": tool_name,
        "output": full,
        "model_output": model_line,
        "output_preview": split.preview,
        "output_truncated_for_model": split.truncated_for_model,
        "output_chars_total": split.chars_total,
    }


async def stream_agent(
    agent: AgentConfig,
    prompt: str,
    run_override: LLMConfig | None,
    max_steps: int,
) -> AsyncIterator[AgentEvent]:
    """Stream runtime events for one agent run. Timeouts are enforced by RunManager."""
    if agent.kind == "plugin":
        plugin = get_plugin(agent.plugin_name or "")
        async for event in plugin(prompt, run_override, max_steps):
            yield event
        return

    settings = get_settings()
    inputs = {"messages": [{"role": "user", "content": prompt}]}
    config: dict[str, Any] = {"recursion_limit": max(4, max_steps * 2 + 2)}
    if settings.langfuse_enabled:
        config["callbacks"] = [_langfuse_callback()]

    budget = tool_output_max_chars()
    event_cap = agent.event_payload_max_chars
    custom_by_slug = {str(item["slug"]): item for item in agent.tool_defs}
    last_splits: dict[str, ToolResultSplit] = {}
    compacted = {"fired": False}

    async def on_full_result(tool_name: str, split: ToolResultSplit) -> None:
        last_splits[tool_name] = split

    def on_compacted() -> None:
        compacted["fired"] = True

    # MCP sessions live exactly as long as this run (closed on exit of the stack).
    async with AsyncExitStack() as stack:
        tools = _agent_tools(
            agent.tools,
            agent.tool_defs,
            approval_hook=agent.approval_hook,
            approval_mode=agent.approval_mode,
        )
        mcp_invoke_index: dict[str, BaseTool] = {}
        mcp_meta = agent.tools_binding_mode == "mcp_meta"
        if agent.mcp_defs:
            mcp_tools = await build_mcp_tools(agent.mcp_defs, stack)
            if agent.approval_hook is not None and agent.approval_mode in {
                "all",
                "mutating",
            }:
                mcp_tools = [
                    ApprovalTool.wrap(tool, agent.approval_hook)
                    for tool in mcp_tools
                ]
            for tool in mcp_tools:
                conn = getattr(tool, "connection_slug", "")
                remote = getattr(tool, "remote_name", "")
                if conn and remote:
                    mcp_invoke_index[f"{conn}:{remote}"] = tool
            if mcp_meta:
                catalog = []
                for item in agent.mcp_defs:
                    key = f"{item['connection']}:{item['tool']}"
                    bound = mcp_invoke_index.get(key)
                    catalog.append(
                        {
                            "connection": item["connection"],
                            "tool": item["tool"],
                            "description": getattr(bound, "description", None) or "",
                            "input_schema": getattr(bound, "args_schema", None) or {},
                        }
                    )

                async def _mcp_invoke(
                    connection: str, tool: str, arguments: dict[str, Any] | None = None
                ) -> str:
                    hit = mcp_invoke_index.get(f"{connection}:{tool}")
                    if hit is None:
                        return f"error: unknown mcp tool {connection}:{tool}"
                    if hasattr(hit, "_arun"):
                        return await hit._arun(**(arguments or {}))
                    return await hit.ainvoke(arguments or {})

                tools.extend(build_mcp_meta_tools(catalog, _mcp_invoke))
            else:
                tools.extend(mcp_tools)
        if agent.skill_defs and not any(tool.name == "load_skill" for tool in tools):
            tools.append(_build_skill_tool(agent.skill_defs))
        if (
            agent.sub_agents
            and agent.subrun_hook is not None
            and not any(tool.name == "call_agent" for tool in tools)
        ):
            tools.append(
                _build_subrun_tool(agent.sub_agents, agent.subrun_hook)
            )
        if agent.memory_enabled and agent.memory_hook is not None:
            existing = {tool.name for tool in tools}
            tools.extend(
                tool
                for tool in _build_memory_tools(agent.memory_hook)
                if tool.name not in existing
            )
        if agent.fragment_hook is not None and not any(
            tool.name == "read_run_fragment" for tool in tools
        ):
            tools.append(_build_fragment_tool(agent.fragment_hook))

        plan_by_name = {tool.name: tool for tool in tools}

        async def _plan_call_tool(name: str, args: dict[str, Any]) -> str:
            target = plan_by_name.get(name)
            if target is None:
                return f"error: unknown tool {name!r}"
            if hasattr(target, "_arun"):
                return await target._arun(**args)
            return await target.ainvoke(args)

        if agent.plan_enabled and settings.run_plan_enabled:
            tools.append(
                _build_plan_tool(
                    _plan_call_tool, max_steps=settings.run_plan_max_steps
                )
            )
            plan_by_name["run_plan"] = tools[-1]

        wrapped: list[BaseTool] = []
        for tool in tools:
            if tool.name in {"read_run_fragment", "run_plan"}:
                wrapped.append(tool)
                continue
            wrapped.append(
                wrap_for_model(
                    tool,
                    global_budget=budget,
                    per_tool_override=_per_tool_override(tool.name, agent.tool_defs),
                    on_full_result=on_full_result,
                )
            )
        tools = wrapped

        hook = (
            context_hook(
                settings.run_context_max_tokens,
                policy=agent.context_policy,
                on_compacted=on_compacted,
            )
            if settings.run_context_max_tokens > 0
            else None
        )
        graph = create_react_agent(
            build_llm(agent.llm, run_override),
            tools=tools,
            prompt=compose_prompt(
                agent.system_prompt,
                agent.skill_defs,
                agent.sub_agent_defs,
                mcp_meta=mcp_meta,
            ),
            pre_model_hook=hook,
        )
        async for event in graph.astream_events(inputs, version="v2", config=config):
            kind = event["event"]
            if kind == "on_chat_model_stream":
                delta = _text(event["data"]["chunk"].content)
                if delta:
                    yield AgentEvent("message.delta", {"delta": delta})
            elif kind == "on_tool_start":
                yield AgentEvent(
                    "tool.call",
                    {"tool": event.get("name"), "input": event["data"].get("input")},
                )
            elif kind == "on_tool_end":
                tool_name = event.get("name")
                model_line = _tool_output_text(event["data"].get("output"))
                split = last_splits.pop(str(tool_name or ""), None)
                if split is None:
                    split = split_tool_result(model_line, budget)
                yield AgentEvent(
                    "tool.result",
                    _tool_result_event(
                        tool_name,
                        split,
                        event_cap=event_cap,
                        model_line=model_line,
                    ),
                )
            elif kind == "on_chat_model_end":
                if compacted["fired"]:
                    compacted["fired"] = False
                    yield AgentEvent("context.compacted", {"policy": agent.context_policy})
                yield AgentEvent("agent.step", {"node": event.get("name")})
                output = event["data"].get("output")
                usage = _usage_from_output(output)
                if usage is not None:
                    response_metadata = getattr(output, "response_metadata", None) or {}
                    yield AgentEvent(
                        "token.usage",
                        {
                            **usage,
                            "model": response_metadata.get("model_name"),
                        },
                    )
