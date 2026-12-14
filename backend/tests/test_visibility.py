"""Visibility and ownership for custom tools and skills (#15)."""

from __future__ import annotations

TOOL = {
    "slug": "weather",
    "name": "Weather",
    "method": "GET",
    "url": "https://example.com/weather",
}

SKILL = {
    "name": "Brief",
    "slug": "brief",
    "description": "short",
    "content": "# Brief\nBe short.\n",
}


def _slugs(items: list[dict]) -> list[str]:
    return [item["slug"] for item in items]


def test_tool_visibility_publish_and_edit_rights(client, login):
    alice = login("alice", app_role="admin")
    created = client.post("/v1/tools", json=TOOL, headers=alice)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "draft"
    assert created.json()["visibility"] == "private"

    mine = client.get("/v1/tools/custom?scope=mine", headers=alice)
    assert mine.status_code == 200
    assert "weather" in _slugs(mine.json()["items"])

    bob = login("bob", app_role="admin")
    hidden = client.get("/v1/tools/weather", headers=bob)
    assert hidden.status_code == 404
    shared = client.get("/v1/tools/custom?scope=shared", headers=bob)
    assert "weather" not in _slugs(shared.json()["items"])
    assert client.patch(
        "/v1/tools/weather", json={"description": "x"}, headers=bob
    ).status_code == 404
    assert client.get("/v1/tools/custom?scope=all", headers=bob).status_code == 403

    alice = login("alice", app_role="admin")
    published = client.post("/v1/tools/weather/publish", headers=alice)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"

    bob = login("bob", app_role="admin")
    visible = client.get("/v1/tools/weather", headers=bob)
    assert visible.status_code == 200
    assert visible.json()["status"] == "published"
    assert client.patch(
        "/v1/tools/weather", json={"description": "x"}, headers=bob
    ).status_code == 403

    root = login("root", is_superadmin=True)
    all_tools = client.get("/v1/tools/custom?scope=all", headers=root)
    assert all_tools.status_code == 200
    assert "weather" in _slugs(all_tools.json()["items"])
    assert client.patch(
        "/v1/tools/weather", json={"description": "root edit"}, headers=root
    ).status_code == 200


def test_skill_visibility_publish_and_edit_rights(client, login):
    alice = login("alice", app_role="admin")
    created = client.post("/v1/skills", json=SKILL, headers=alice)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "draft"
    assert created.json()["owner_id"] == "alice"

    bob = login("bob", app_role="admin")
    assert client.get("/v1/skills/brief", headers=bob).status_code == 404
    shared = client.get("/v1/skills?scope=shared", headers=bob)
    assert "brief" not in _slugs(shared.json()["items"])
    assert client.patch(
        "/v1/skills/brief", json={"description": "x"}, headers=bob
    ).status_code == 404
    assert client.get("/v1/skills?scope=all", headers=bob).status_code == 403

    alice = login("alice", app_role="admin")
    published = client.post("/v1/skills/brief/publish", headers=alice)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"

    bob = login("bob", app_role="admin")
    visible = client.get("/v1/skills/brief", headers=bob)
    assert visible.status_code == 200
    assert client.patch(
        "/v1/skills/brief", json={"description": "x"}, headers=bob
    ).status_code == 403

    root = login("root", is_superadmin=True)
    assert client.get("/v1/skills/brief", headers=root).status_code == 200
    assert client.patch(
        "/v1/skills/brief", json={"description": "root edit"}, headers=root
    ).status_code == 200


def test_agent_cannot_attach_hidden_tool_or_skill(client, login):
    alice = login("alice", app_role="admin")
    assert client.post("/v1/tools", json=TOOL, headers=alice).status_code == 201
    assert client.post("/v1/skills", json=SKILL, headers=alice).status_code == 201

    bob = login("bob", app_role="admin")
    blocked = client.post(
        "/v1/agents",
        headers=bob,
        json={
            "slug": "uses-hidden",
            "name": "Uses hidden",
            "system_prompt": "p",
            "tools": ["weather"],
            "skills": ["brief"],
        },
    )
    assert blocked.status_code == 422, blocked.text

    alice = login("alice", app_role="admin")
    assert client.post("/v1/tools/weather/publish", headers=alice).status_code == 200
    assert client.post("/v1/skills/brief/publish", headers=alice).status_code == 200

    bob = login("bob", app_role="admin")
    allowed = client.post(
        "/v1/agents",
        headers=bob,
        json={
            "slug": "uses-published",
            "name": "Uses published",
            "system_prompt": "p",
            "tools": ["weather"],
            "skills": ["brief"],
        },
    )
    assert allowed.status_code == 201, allowed.text


def test_unpublish_hides_from_other_admins(client, login):
    alice = login("alice", app_role="admin")
    assert client.post("/v1/tools", json=TOOL, headers=alice).status_code == 201
    assert client.post("/v1/skills", json=SKILL, headers=alice).status_code == 201
    assert client.post("/v1/tools/weather/publish", headers=alice).status_code == 200
    assert client.post("/v1/skills/brief/publish", headers=alice).status_code == 200

    bob = login("bob", app_role="admin")
    assert client.get("/v1/tools/weather", headers=bob).status_code == 200
    assert client.get("/v1/skills/brief", headers=bob).status_code == 200

    alice = login("alice", app_role="admin")
    assert client.post("/v1/tools/weather/unpublish", headers=alice).status_code == 200
    assert client.post("/v1/skills/brief/unpublish", headers=alice).status_code == 200

    bob = login("bob", app_role="admin")
    assert client.get("/v1/tools/weather", headers=bob).status_code == 404
    assert client.get("/v1/skills/brief", headers=bob).status_code == 404
