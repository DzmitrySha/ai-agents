"""Per-entity JSON export/import."""

from __future__ import annotations

import socket

import httpx

from tests.conftest import AUTH

TOOL = {
    "slug": "weather",
    "name": "Weather",
    "description": "Forecast",
    "method": "GET",
    "url": "https://example.com/weather",
    "headers": {"X-Key": "secret"},
    "query": {},
    "body_template": None,
    "parameters": [{"name": "city", "type": "string", "required": False}],
    "timeout_seconds": 5,
}


def _mock_http(monkeypatch) -> None:
    from app.agents import custom_http

    real_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return real_client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True})), **kwargs)

    monkeypatch.setattr(custom_http.httpx, "AsyncClient", factory)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0))],
    )


def test_tool_export_and_import(client, monkeypatch):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201

    exported = client.get("/v1/tools/weather/export", headers=AUTH)
    assert exported.status_code == 200, exported.text
    bundle = exported.json()
    assert bundle["format"] == "ai-agents.tool"
    assert bundle["version"] == 1
    assert bundle["secrets_included"] is False
    assert bundle["tool"]["headers"] is None
    assert bundle["tool"]["header_names"] == ["X-Key"]
    assert '\"X-Key\": \"secret\"' not in exported.text

    secret = client.get(
        "/v1/tools/weather/export?include_secrets=true", headers=AUTH
    )
    assert secret.status_code == 200, secret.text
    assert secret.json()["tool"]["headers"]["X-Key"] == "secret"

    bundle["tool"]["name"] = "Weather imported"
    imported = client.post("/v1/tools/import", json=bundle, headers=AUTH)
    assert imported.status_code == 200, imported.text
    assert imported.json() == {"slug": "weather", "action": "updated"}

    _mock_http(monkeypatch)
    tested = client.post(
        "/v1/tools/weather/test", headers=AUTH, json={"params": {}}
    )
    assert tested.status_code == 200
    assert tested.json()["ok"] is True

    fresh = imported.json()
    assert fresh["action"] == "updated"
    copied = {**bundle, "tool": {**bundle["tool"], "slug": "weather-copy", "name": "Copy"}}
    created = client.post("/v1/tools/import", json=copied, headers=AUTH)
    assert created.status_code == 200, created.text
    assert created.json() == {"slug": "weather-copy", "action": "created"}
    detail = client.get("/v1/tools/weather-copy", headers=AUTH).json()
    assert detail["status"] == "draft"
    assert detail["visibility"] == "private"


def test_agent_and_skill_export_import(client):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    agent = {
        "slug": "weather-agent",
        "name": "Weather agent",
        "system_prompt": "Use weather.",
        "tools": ["weather"],
        "limits": {"max_steps": 3},
    }
    assert client.post("/v1/agents", json=agent, headers=AUTH).status_code == 201

    exported = client.get("/v1/agents/weather-agent/export", headers=AUTH)
    assert exported.status_code == 200, exported.text
    bundle = exported.json()
    assert bundle["format"] == "ai-agents.agent"
    assert bundle["agent"]["system_prompt"] == "Use weather."
    assert bundle["agent"]["limits"]["max_steps"] == 3

    bundle["agent"]["system_prompt"] = "Updated prompt."
    imported = client.post("/v1/agents/import", json=bundle, headers=AUTH)
    assert imported.status_code == 200, imported.text
    assert imported.json() == {"slug": "weather-agent", "action": "updated"}
    detail = client.get("/v1/agents/weather-agent", headers=AUTH).json()
    assert detail["system_prompt"] == "Updated prompt."

    missing_ref = {
        "format": "ai-agents.agent",
        "version": 1,
        "agent": {**agent, "slug": "bad-agent", "tools": ["missing-tool"]},
    }
    conflict = client.post("/v1/agents/import", json=missing_ref, headers=AUTH)
    assert conflict.status_code == 409, conflict.text

    skill = client.post(
        "/v1/skills",
        json={"name": "Skill A", "slug": "skill-a", "content": "# Skill"},
        headers=AUTH,
    )
    assert skill.status_code == 201, skill.text
    skill_export = client.get("/v1/skills/skill-a/export", headers=AUTH)
    assert skill_export.status_code == 200, skill_export.text
    assert skill_export.json()["format"] == "ai-agents.skill"
    assert skill_export.json()["skill"]["content"] == "# Skill"

    bundle = skill_export.json()
    bundle["skill"]["content"] = "# Skill (imported)"
    updated = client.post("/v1/skills/import-bundle", json=bundle, headers=AUTH)
    assert updated.status_code == 200, updated.text
    assert updated.json() == {"slug": "skill-a", "action": "updated"}
    detail = client.get("/v1/skills/skill-a", headers=AUTH).json()
    assert detail["content"] == "# Skill (imported)"

    copied_skill = {
        **bundle,
        "skill": {
            **bundle["skill"],
            "slug": "skill-copy",
            "name": "Skill copy",
            "source_id": None,
        },
    }
    created_skill = client.post("/v1/skills/import-bundle", json=copied_skill, headers=AUTH)
    assert created_skill.status_code == 200, created_skill.text
    assert created_skill.json() == {"slug": "skill-copy", "action": "created"}
    copy_detail = client.get("/v1/skills/skill-copy", headers=AUTH).json()
    assert copy_detail["status"] == "draft"
    assert copy_detail["visibility"] == "private"


def test_import_requires_superadmin_for_overwrite(client, login):
    headers = login("plain", is_superadmin=False)
    assert client.post("/v1/tools", json=TOOL, headers=headers).status_code == 201
    bundle = client.get("/v1/tools/weather/export", headers=headers).json()
    response = client.post("/v1/tools/import", json=bundle, headers=headers)
    assert response.status_code == 403, response.text

    created_agent = client.post("/v1/agents", json={
        "slug": "plain-agent", "name": "Plain", "system_prompt": "Plain.", "tools": [],
    }, headers=headers)
    assert created_agent.status_code == 201, created_agent.text
    agent_bundle = client.get("/v1/agents/plain-agent/export", headers=headers).json()
    agent_response = client.post("/v1/agents/import", json=agent_bundle, headers=headers)
    assert agent_response.status_code == 403, agent_response.text

    created_skill = client.post(
        "/v1/skills",
        json={"name": "Plain skill", "slug": "plain-skill", "content": "# Plain"},
        headers=headers,
    )
    assert created_skill.status_code == 201, created_skill.text
    skill_bundle = client.get("/v1/skills/plain-skill/export", headers=headers).json()
    skill_response = client.post(
        "/v1/skills/import-bundle", json=skill_bundle, headers=headers
    )
    assert skill_response.status_code == 403, skill_response.text


def test_import_rejects_wrong_bundle_format(client):
    response = client.post(
        "/v1/tools/import",
        json={"format": "other", "version": 1, "tool": TOOL},
        headers=AUTH,
    )
    assert response.status_code == 422
