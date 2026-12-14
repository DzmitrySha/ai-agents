"""Version history + retention for agents, tools, and skills."""

from __future__ import annotations

from tests.conftest import AUTH

TOOL = {
    "slug": "weather",
    "name": "Weather",
    "method": "GET",
    "url": "https://example.com/weather",
    "headers": {"X-Key": "secret"},
}


def test_agent_versions_keep_last_ten_and_published(client):
    created = client.post(
        "/v1/agents",
        headers=AUTH,
        json={"slug": "versioned", "name": "Versioned", "system_prompt": "p"},
    )
    assert created.status_code == 201, created.text

    for _ in range(12):
        published = client.post(
            "/v1/agents/versioned/publish", headers=AUTH, json={"visibility": "shared"}
        )
        assert published.status_code == 200, published.text

    agent = client.get("/v1/agents/versioned", headers=AUTH).json()
    versions = client.get("/v1/agents/versioned/versions", headers=AUTH).json()
    assert len(versions) == 10
    assert agent["published_version"] in [item["version"] for item in versions]


def test_tool_versions_publish_update_rollback_and_retention(client):
    created = client.post("/v1/tools", json=TOOL, headers=AUTH)
    assert created.status_code == 201, created.text
    assert client.get("/v1/tools/weather/versions", headers=AUTH).json() == []

    assert client.post("/v1/tools/weather/publish", headers=AUTH).status_code == 200
    versions = client.get("/v1/tools/weather/versions", headers=AUTH).json()
    assert [item["version"] for item in versions] == [1]
    assert versions[0]["snapshot"]["header_names"] == ["X-Key"]
    assert "headers" not in versions[0]["snapshot"]

    patched = client.patch(
        "/v1/tools/weather",
        json={"name": "Weather v2", "description": "changed"},
        headers=AUTH,
    )
    assert patched.status_code == 200, patched.text
    assert len(client.get("/v1/tools/weather/versions", headers=AUTH).json()) == 2

    restored = client.post(
        "/v1/tools/weather/rollback", json={"version": 1}, headers=AUTH
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["name"] == "Weather"
    assert len(client.get("/v1/tools/weather/versions", headers=AUTH).json()) == 3

    for index in range(12):
        assert (
            client.patch(
                "/v1/tools/weather",
                json={"description": f"v{index}"},
                headers=AUTH,
            ).status_code
            == 200
        )
    assert len(client.get("/v1/tools/weather/versions", headers=AUTH).json()) == 10


def test_skill_versions_publish_update_rollback_and_retention(client):
    created = client.post(
        "/v1/skills",
        headers=AUTH,
        json={"name": "Brief", "slug": "brief", "content": "# Brief\nv1\n"},
    )
    assert created.status_code == 201, created.text
    assert client.get("/v1/skills/brief/versions", headers=AUTH).json() == []

    assert client.post("/v1/skills/brief/publish", headers=AUTH).status_code == 200
    assert len(client.get("/v1/skills/brief/versions", headers=AUTH).json()) == 1

    patched = client.patch(
        "/v1/skills/brief", json={"content": "# Brief\nv2\n"}, headers=AUTH
    )
    assert patched.status_code == 200, patched.text
    assert len(client.get("/v1/skills/brief/versions", headers=AUTH).json()) == 2

    restored = client.post(
        "/v1/skills/brief/rollback", json={"version": 1}, headers=AUTH
    )
    assert restored.status_code == 200, restored.text
    assert "v1" in restored.json()["content"]
    assert len(client.get("/v1/skills/brief/versions", headers=AUTH).json()) == 3

    for index in range(12):
        assert (
            client.patch(
                "/v1/skills/brief",
                json={"description": f"v{index}"},
                headers=AUTH,
            ).status_code
            == 200
        )
    assert len(client.get("/v1/skills/brief/versions", headers=AUTH).json()) == 10


def test_events_retention_default_is_14_days(settings):
    assert settings.run_events_retention_days == 14
