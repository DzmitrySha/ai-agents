"""Typed sub-agent runs: parent/child linkage, limits and API."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from tests.conftest import AUTH


def _wait(client: TestClient, run_id: str, targets: set[str], timeout: float = 8.0) -> str:
    deadline = time.time() + timeout
    status = "queued"
    while time.time() < deadline:
        response = client.get(f"/v1/runs/{run_id}", headers=AUTH)
        assert response.status_code == 200, response.text
        status = response.json()["status"]
        if status in targets:
            return status
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} stayed {status!r}")


def _agent(client: TestClient, slug: str, **extra) -> dict:
    created = client.post(
        "/v1/agents",
        json={"slug": slug, "name": slug, "system_prompt": "hi", **extra},
        headers=AUTH,
    )
    assert created.status_code == 201, created.text
    published = client.post(
        f"/v1/agents/{slug}/publish", json={"visibility": "shared"}, headers=AUTH
    )
    assert published.status_code == 200, published.text
    return published.json()


def _patch_stream(monkeypatch, calls: int = 1) -> None:
    from app.agents.events import AgentEvent
    from app.runtime import manager as manager_module

    async def fake_stream(agent, prompt, run_override, max_steps):
        if prompt == "parent":
            results = []
            for index in range(calls):
                if agent.subrun_hook is not None:
                    results.append(
                        await agent.subrun_hook("child-agent", f"child {index}")
                    )
            yield AgentEvent("message.delta", {"delta": "|".join(results)})
        else:
            yield AgentEvent("message.delta", {"delta": "child result"})

    monkeypatch.setattr(manager_module, "stream_agent", fake_stream)


def test_parent_calls_child_and_links_runs(client, monkeypatch):
    _agent(client, "child-agent")
    parent = _agent(client, "parent-agent", sub_agents=["child-agent"])
    assert parent["sub_agents"] == ["child-agent"]
    _patch_stream(monkeypatch)

    created = client.post(
        "/v1/runs", json={"agent_id": "parent-agent", "input": "parent"}, headers=AUTH
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["run_id"]
    assert _wait(client, parent_id, {"succeeded"}) == "succeeded"

    run = client.get(f"/v1/runs/{parent_id}", headers=AUTH).json()
    assert "child result" in (run["output"] or "")
    assert run["parent_run_id"] is None
    assert run["depth"] == 0

    children = client.get(
        f"/v1/runs?parent_run_id={parent_id}", headers=AUTH
    ).json()["items"]
    assert len(children) == 1
    child = children[0]
    assert child["agent_id"] == "child-agent"
    assert child["parent_run_id"] == parent_id
    assert child["depth"] == 1


def test_subrun_count_limit(client, settings, monkeypatch):
    settings.run_max_subruns_per_run = 1
    _agent(client, "child-agent")
    _agent(client, "parent-limit", sub_agents=["child-agent"])
    _patch_stream(monkeypatch, calls=2)

    run_id = client.post(
        "/v1/runs",
        json={"agent_id": "parent-limit", "input": "parent"},
        headers=AUTH,
    ).json()["run_id"]
    assert _wait(client, run_id, {"succeeded"}) == "succeeded"
    output = client.get(f"/v1/runs/{run_id}", headers=AUTH).json()["output"]
    assert "subrun count limit exceeded" in output
    children = client.get(
        f"/v1/runs?parent_run_id={run_id}", headers=AUTH
    ).json()["items"]
    assert len(children) == 1


def test_subrun_tool_rejects_unknown_agent():
    import asyncio

    from app.agents.execution import _build_subrun_tool

    async def hook(agent_slug, prompt):
        return f"called {agent_slug}"

    async def main() -> str:
        tool = _build_subrun_tool(["allowed"], hook)
        return await tool.ainvoke({"agent_slug": "other", "input": "hi"})

    assert "not allowed" in asyncio.run(main())


def test_subrun_tool_lists_allowed_agents():
    import asyncio

    from app.agents.execution import _build_subrun_tool

    async def hook(agent_slug, prompt):
        return "ok"

    tool = _build_subrun_tool(["zeta", "alpha"], hook)
    assert "alpha, zeta" in tool.description
    assert asyncio.run(tool.ainvoke({"agent_slug": "alpha", "input": "hi"})) == "ok"


def _patch_multi_stream(monkeypatch) -> None:
    from app.agents.events import AgentEvent
    from app.runtime import manager as manager_module

    async def fake_stream(agent, prompt, run_override, max_steps):
        if agent.sub_agents:
            results = []
            for slug in agent.sub_agents:
                results.append(await agent.subrun_hook(slug, slug))
            yield AgentEvent("message.delta", {"delta": "|".join(results)})
        else:
            yield AgentEvent("message.delta", {"delta": f"child:{prompt}"})

    monkeypatch.setattr(manager_module, "stream_agent", fake_stream)


def test_supervisor_accepts_multiple_leaf_subagents(client):
    _agent(client, "child-a")
    _agent(client, "child-b")
    parent = _agent(client, "multi-parent", sub_agents=["child-a", "child-b"])
    assert parent["sub_agents"] == ["child-a", "child-b"]


def test_supervisor_calls_multiple_children(client, monkeypatch):
    _agent(client, "child-a")
    _agent(client, "child-b")
    _agent(client, "multi-parent-run", sub_agents=["child-a", "child-b"])
    _patch_multi_stream(monkeypatch)

    created = client.post(
        "/v1/runs", json={"agent_id": "multi-parent-run", "input": "parent"}, headers=AUTH
    )
    assert created.status_code == 201, created.text
    parent_id = created.json()["run_id"]
    assert _wait(client, parent_id, {"succeeded"}) == "succeeded"

    output = client.get(f"/v1/runs/{parent_id}", headers=AUTH).json()["output"]
    assert "child:child-a" in output
    assert "child:child-b" in output
    children = client.get(
        f"/v1/runs?parent_run_id={parent_id}", headers=AUTH
    ).json()["items"]
    assert len(children) == 2
    assert {child["agent_id"] for child in children} == {"child-a", "child-b"}
    assert all(child["depth"] == 1 for child in children)


def test_subagent_must_not_be_supervisor(client):
    _agent(client, "leaf")
    _agent(client, "mid", sub_agents=["leaf"])
    response = client.post(
        "/v1/agents",
        json={
            "slug": "top",
            "name": "top",
            "system_prompt": "hi",
            "sub_agents": ["mid"],
        },
        headers=AUTH,
    )
    assert response.status_code == 422, response.text
    assert "only one level" in response.json()["detail"]


def test_agent_already_subagent_cannot_become_supervisor(client):
    _agent(client, "leaf")
    _agent(client, "other")
    _agent(client, "top", sub_agents=["leaf"])
    response = client.patch(
        "/v1/agents/leaf", json={"sub_agents": ["other"]}, headers=AUTH
    )
    assert response.status_code == 422, response.text
    assert "already a sub-agent" in response.json()["detail"]


def test_agent_cannot_reference_itself(client):
    response = client.post(
        "/v1/agents",
        json={
            "slug": "solo",
            "name": "solo",
            "system_prompt": "hi",
            "sub_agents": ["solo"],
        },
        headers=AUTH,
    )
    assert response.status_code == 422, response.text
    assert "its own sub-agent" in response.json()["detail"]


def test_archived_supervisor_does_not_block_promotion(client):
    _agent(client, "leaf")
    _agent(client, "other")
    _agent(client, "top", sub_agents=["leaf"])
    archived = client.delete("/v1/agents/top", headers=AUTH)
    assert archived.status_code == 200, archived.text

    promoted = client.patch(
        "/v1/agents/leaf", json={"sub_agents": ["other"]}, headers=AUTH
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["sub_agents"] == ["other"]


def test_archived_child_does_not_block_supervisor_edit(client):
    _agent(client, "child-x")
    _agent(client, "super-x", sub_agents=["child-x"])
    assert client.delete("/v1/agents/child-x", headers=AUTH).status_code == 200

    updated = client.patch("/v1/agents/super-x", json={"name": "renamed"}, headers=AUTH)
    assert updated.status_code == 200, updated.text
    assert updated.json()["sub_agents"] == ["child-x"]


def test_missing_child_blocks_supervisor_edit(client):
    _agent(client, "child-y")
    _agent(client, "super-y", sub_agents=["child-y"])
    assert client.delete("/v1/agents/child-y", headers=AUTH).status_code == 200
    purged = client.delete("/v1/agents/child-y", headers=AUTH)
    assert purged.status_code in (200, 204), purged.text

    updated = client.patch("/v1/agents/super-y", json={"name": "renamed"}, headers=AUTH)
    assert updated.status_code == 422, updated.text
    assert "not found" in updated.json()["detail"]


def test_sub_agent_of_exposed(client):
    _agent(client, "child-z")
    _agent(client, "super-z", sub_agents=["child-z"])

    child = client.get("/v1/agents/child-z", headers=AUTH).json()
    assert child["sub_agent_of"] == ["super-z"]
    parent = client.get("/v1/agents/super-z", headers=AUTH).json()
    assert parent["sub_agent_of"] == []


def test_rollback_restores_sub_agents(client):
    _agent(client, "rb-child")
    _agent(client, "rb-super", sub_agents=["rb-child"])
    cleared = client.patch("/v1/agents/rb-super", json={"sub_agents": []}, headers=AUTH)
    assert cleared.status_code == 200, cleared.text
    assert client.post(
        "/v1/agents/rb-super/publish", json={"visibility": "shared"}, headers=AUTH
    ).status_code == 200

    rolled = client.post("/v1/agents/rb-super/rollback", json={"version": 1}, headers=AUTH)
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["sub_agents"] == ["rb-child"]


def test_depth_limit_blocks_children(client, settings, monkeypatch):
    settings.run_max_subrun_depth = 0
    _agent(client, "depth-child")
    _agent(client, "depth-parent", sub_agents=["depth-child"])
    _patch_multi_stream(monkeypatch)

    run_id = client.post(
        "/v1/runs", json={"agent_id": "depth-parent", "input": "parent"}, headers=AUTH
    ).json()["run_id"]
    assert _wait(client, run_id, {"succeeded"}) == "succeeded"
    output = client.get(f"/v1/runs/{run_id}", headers=AUTH).json()["output"]
    assert "depth limit exceeded" in output
    assert client.get(f"/v1/runs?parent_run_id={run_id}", headers=AUTH).json()["items"] == []


def test_prompt_preview_lists_sub_agents(client):
    _agent(
        client,
        "preview-calc",
        name="Preview Calc",
        description="Evaluates arithmetic expressions.",
    )
    preview = client.post(
        "/v1/agents/prompt-preview",
        json={"sub_agents": ["preview-calc"]},
        headers=AUTH,
    )
    assert preview.status_code == 200, preview.text
    block = preview.json()["auto_prompt"]
    assert "# Sub-agents (available)" in block
    assert "- Preview Calc (preview-calc) — Evaluates arithmetic expressions." in block

    empty = client.post(
        "/v1/agents/prompt-preview", json={"sub_agents": []}, headers=AUTH
    )
    assert empty.status_code == 200, empty.text
    assert empty.json()["auto_prompt"] == ""


def test_harness_snapshot_includes_sub_agent_defs(client, monkeypatch):
    _agent(
        client,
        "harness-child",
        name="Harness Child",
        description="Child purpose.",
    )
    _agent(client, "harness-parent", sub_agents=["harness-child"])
    _patch_stream(monkeypatch)

    run_id = client.post(
        "/v1/runs",
        json={"agent_id": "harness-parent", "input": "parent"},
        headers=AUTH,
    ).json()["run_id"]
    assert _wait(client, run_id, {"succeeded"}) == "succeeded"

    harness = client.get(f"/v1/runs/{run_id}/harness", headers=AUTH).json()
    assert harness["snapshot"]["sub_agent_defs"] == [
        {
            "slug": "harness-child",
            "name": "Harness Child",
            "description": "Child purpose.",
        }
    ]
