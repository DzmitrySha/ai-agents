"""JSON plan executor (Code-as-plan lite) for agent runs."""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

ToolCaller = Callable[[str, dict[str, Any]], Awaitable[str]]


class PlanError(Exception):
    pass


async def execute_plan(
    plan: dict[str, Any],
    *,
    call_tool: ToolCaller,
    max_steps: int,
) -> str:
    """Run a JSON plan: ``{ \"steps\": [ ... ] }``."""
    steps = plan.get("steps")
    if not isinstance(steps, list):
        raise PlanError("plan must contain a steps array")
    outputs: list[str] = []
    used = 0
    for raw in steps:
        if used >= max_steps:
            raise PlanError(f"plan step limit exceeded ({max_steps})")
        if not isinstance(raw, dict):
            raise PlanError("each step must be an object")
        op = str(raw.get("op") or "").strip().lower()
        used += 1
        if op == "call":
            name = str(raw.get("tool") or "").strip()
            if not name:
                raise PlanError("call step requires tool")
            args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
            result = await call_tool(name, args)
            outputs.append(str(result))
            var = raw.get("as")
            if isinstance(var, str) and var.strip():
                plan.setdefault("_vars", {})[var.strip()] = result
        elif op == "return":
            value = raw.get("value")
            if isinstance(value, str) and value.startswith("$"):
                var = value[1:].strip()
                stored = (plan.get("_vars") or {}).get(var)
                return str(stored) if stored is not None else ""
            return json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
        else:
            raise PlanError(f"unknown step op: {op!r}")
    return outputs[-1] if outputs else ""