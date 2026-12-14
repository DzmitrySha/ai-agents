"""Per-key RPM: Redis token bucket, 429 headers, fail-open without Redis."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import AUTH

PRESET = {
    "slug": "rpm-agent",
    "name": "RPM agent",
    "system_prompt": "Ты калькулятор.",
    "tools": ["calculator"],
}


class _FakeBucket:
    """Minimal `redis.eval` stand-in: allow `limit` starts, then reject."""

    def __init__(self) -> None:
        self.calls: dict[str, int] = {}

    async def eval(self, _script, _numkeys, key, limit, _refill, _now):
        used = self.calls.get(key, 0)
        if used >= limit:
            return [0, 0]
        self.calls[key] = used + 1
        return [1, limit - used - 1]


def _publish(client: TestClient, slug: str = PRESET["slug"]) -> str:
    created = client.post("/v1/agents", json={**PRESET, "slug": slug}, headers=AUTH)
    assert created.status_code == 201, created.text
    published = client.post(
        f"/v1/agents/{slug}/publish", json={"visibility": "shared"}, headers=AUTH
    )
    assert published.status_code == 200, published.text
    return slug


def _key(client, admin_headers, **fields) -> dict:
    body = {
        "name": "rpm-key",
        "scopes": ["agents:read", "runs:read", "runs:execute"],
        "agent_slugs": [PRESET["slug"]],
        **fields,
    }
    response = client.post("/api/admin/service-keys", json=body, headers=admin_headers)
    assert response.status_code == 201, response.text
    return response.json()


def _start(client, headers: dict, slug: str = PRESET["slug"]):
    return client.post(
        "/v1/runs", json={"agent_id": slug, "input": "hi"}, headers=headers
    )


def test_rpm_limit_returns_429_with_retry_after(client, fake_graph, login, monkeypatch):
    from app.runtime import rate_limit

    fake_graph()
    slug = _publish(client)
    bucket = _FakeBucket()
    monkeypatch.setattr(rate_limit, "get_redis", lambda: bucket)

    admin = login("root", is_superadmin=True)
    created = _key(client, admin, runs_per_minute=2, daily_runs=50)
    bearer = {"Authorization": f"Bearer {created['key']}"}

    first = _start(client, bearer, slug)
    second = _start(client, bearer, slug)
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text

    blocked = _start(client, bearer, slug)
    assert blocked.status_code == 429, blocked.text
    assert "rate limit exceeded" in blocked.text
    assert blocked.headers["X-RateLimit-Limit"] == "2"
    assert int(blocked.headers["Retry-After"]) >= 1

    # Reads and streams are not rate limited.
    assert client.get(f"/v1/runs/{first.json()['run_id']}", headers=bearer).status_code == 200
    assert client.get("/v1/runs", headers=bearer).status_code == 200


def test_rpm_fails_open_when_redis_is_unavailable(client, fake_graph, login, monkeypatch):
    from app.runtime import rate_limit

    fake_graph()
    slug = _publish(client)

    def _boom():
        raise RuntimeError("redis is down")

    monkeypatch.setattr(rate_limit, "get_redis", _boom)
    admin = login("root", is_superadmin=True)
    created = _key(client, admin, runs_per_minute=1, daily_runs=50)
    bearer = {"Authorization": f"Bearer {created['key']}"}

    assert _start(client, bearer, slug).status_code == 201
    assert _start(client, bearer, slug).status_code == 201


def test_concurrency_limit_counts_active_runs(client, fake_graph, login):
    fake_graph()
    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    created = _key(client, admin, max_concurrent=1, daily_runs=50)
    bearer = {"Authorization": f"Bearer {created['key']}"}

    # Seed one active run for the same principal.
    async def _seed() -> None:
        from app.db import get_session_factory
        from app.models import RunRow

        async with get_session_factory()() as session:
            session.add(
                RunRow(
                    agent_slug=slug,
                    status="running",
                    input="seed",
                    principal_kind="service",
                    principal_id=created["id"],
                )
            )
            await session.commit()

    client.portal.call(_seed)

    blocked = _start(client, bearer, slug)
    assert blocked.status_code == 429, blocked.text
    assert "concurrency limit exceeded" in blocked.text
    assert blocked.headers["X-RateLimit-Limit"] == "1"
