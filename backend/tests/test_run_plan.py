"""JSON plan executor."""

from __future__ import annotations

import pytest

from app.agents.plan_executor import PlanError, execute_plan


@pytest.mark.asyncio
async def test_execute_plan_sequence():
    log: list[tuple[str, dict]] = []

    async def call_tool(name: str, args: dict) -> str:
        log.append((name, args))
        return f"{name}:{args.get('x')}"

    out2 = await execute_plan(
        {
            "steps": [
                {"op": "call", "tool": "a", "args": {"x": 1}, "as": "r1"},
                {"op": "return", "value": "$r1"},
            ],
        },
        call_tool=call_tool,
        max_steps=5,
    )
    assert out2 == "a:1"


@pytest.mark.asyncio
async def test_execute_plan_limit():
    async def call_tool(_name: str, _args: dict) -> str:
        return "ok"

    with pytest.raises(PlanError):
        await execute_plan(
            {"steps": [{"op": "call", "tool": "a", "args": {}}] * 3},
            call_tool=call_tool,
            max_steps=2,
        )