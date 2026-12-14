"""Per-key daily run quota: DB keys, idempotent replays, admin bypass, bootstrap cap."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import AUTH

PRESET = {
    "slug": "quota-agent",
    "name": "Quota agent",
    "system_prompt": "Ты калькулятор.",
    "tools": ["calculator"],
}


def _publish(client: TestClient, slug: str = PRESET["slug"]) -> str:
    created = client.post("/v1/agents", json={**PRESET, "slug": slug}, headers=AUTH)
    assert created.status_code == 201, created.text
    published = client.post(
        f"/v1/agents/{slug}/publish", json={"visibility": "shared"}, headers=AUTH
    )
    assert published.status_code == 200, published.text
    return slug


def _create_key(client, admin_headers, **fields) -> dict:
    body = {
        "name": fields.pop("name", "quota-key"),
        "scopes": fields.pop("scopes", ["agents:read", "runs:read", "runs:execute"]),
        "agent_slugs": fields.pop("agent_slugs", [PRESET["slug"]]),
        **fields,
    }
    response = client.post("/api/admin/service-keys", json=body, headers=admin_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _bearer(created: dict) -> dict:
    return {"Authorization": f"Bearer {created['key']}"}


def _start(client, headers: dict, *, slug: str = PRESET["slug"]):
    return client.post(
        "/v1/runs", json={"agent_id": slug, "input": "hi"}, headers=headers
    )


def test_db_key_daily_limit_is_429_with_headers(client, fake_graph, login):
    fake_graph()
    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    created = _create_key(client, admin, daily_runs=2)
    bearer = _bearer(created)

    assert _start(client, bearer, slug=slug).status_code == 201
    assert _start(client, bearer, slug=slug).status_code == 201

    blocked = _start(client, bearer, slug=slug)
    assert blocked.status_code == 429, blocked.text
    assert "daily run limit exceeded" in blocked.text
    assert blocked.headers["X-RateLimit-Limit"] == "2"
    assert blocked.headers["X-RateLimit-Remaining"] == "0"
    assert int(blocked.headers["Retry-After"]) >= 1
    assert int(blocked.headers["X-RateLimit-Reset"]) > 0

    # Usage is visible per key and attributed with its label.
    listed = client.get("/api/admin/service-keys", headers=admin).json()
    row = next(item for item in listed if item["id"] == created["id"])
    assert row["daily_runs"] == 2
    assert row["usage_today"]["runs"] == 2
    assert row["usage_today"]["reset_at"]

    limits = client.get("/v1/me/limits", headers=bearer)
    assert limits.status_code == 200, limits.text
    body = limits.json()
    assert body["kind"] == "service"
    assert body["id"] == created["id"]
    assert body["label"] == "quota-key"
    assert body["daily_runs"] == 2
    assert body["runs_today"] == 2


def test_idempotent_replay_does_not_consume_quota(client, fake_graph, login):
    fake_graph()
    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    bearer = _bearer(_create_key(client, admin, daily_runs=2))
    replay_headers = {**bearer, "Idempotency-Key": "integration-1"}

    first = _start(client, replay_headers, slug=slug)
    assert first.status_code == 201, first.text
    replay = _start(client, replay_headers, slug=slug)
    assert replay.status_code == 200, replay.text
    assert replay.json()["run_id"] == first.json()["run_id"]

    assert _start(client, bearer, slug=slug).status_code == 201
    assert _start(client, bearer, slug=slug).status_code == 429


def test_admin_scope_key_ignores_its_limits(client, fake_graph, login):
    fake_graph()
    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    bearer = _bearer(
        _create_key(client, admin, daily_runs=1, scopes=["admin", "runs:execute"])
    )
    assert _start(client, bearer, slug=slug).status_code == 201
    assert _start(client, bearer, slug=slug).status_code == 201


def test_bootstrap_key_is_capped_by_env_quota(db, monkeypatch):
    """SERVICE_API_KEYS (`id="env"`) used to be unlimited; now it has a daily cap."""
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.settings import Settings, get_settings

    monkeypatch.setenv("BOOTSTRAP_DAILY_RUN_LIMIT", "2")
    get_settings.cache_clear()
    app_settings = Settings(_env_file=None)
    with TestClient(create_app(app_settings)) as client:
        slug = _publish(client)
        assert _start(client, AUTH, slug=slug).status_code == 201
        assert _start(client, AUTH, slug=slug).status_code == 201
        blocked = _start(client, AUTH, slug=slug)
        assert blocked.status_code == 429, blocked.text
        assert "daily run limit exceeded" in blocked.text
        assert blocked.headers["X-RateLimit-Limit"] == "2"
    get_settings.cache_clear()
