"""Statistics scoping: admins see every principal, keys see only their own."""

from __future__ import annotations

from typing import Callable

from fastapi.testclient import TestClient


def _create_key(client: TestClient, admin: dict, name: str, scopes: list[str]) -> dict:
    response = client.post(
        "/api/admin/service-keys",
        json={"name": name, "scopes": scopes},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _seed(run_db: Callable, rows: list[dict]) -> None:
    async def _insert() -> None:
        from app.db import get_session_factory
        from app.models import RunRow

        async with get_session_factory()() as session:
            session.add_all([RunRow(**row) for row in rows])
            await session.commit()

    run_db(_insert)


def _row(key: dict, *, slug: str, status: str = "succeeded", tokens: int = 10) -> dict:
    return {
        "agent_slug": slug,
        "status": status,
        "input": "seed",
        "principal_kind": "service",
        "principal_id": key["id"],
        "principal_label": key["name"],
        "total_tokens": tokens,
    }


def test_service_key_sees_only_its_own_statistics(client, login, run_db):
    admin = login("root", is_superadmin=True)
    first = _create_key(client, admin, "losses-bot", ["runs:read"])
    second = _create_key(client, admin, "report-bot", ["runs:read"])
    _seed(
        run_db,
        [
            _row(first, slug="te-losses-analyzer", tokens=100),
            _row(first, slug="te-losses-analyzer", status="failed", tokens=0),
            _row(second, slug="report-builder", tokens=7),
        ],
    )
    bearer = {"Authorization": f"Bearer {first['key']}"}

    overview = client.get("/v1/stats/overview", headers=bearer)
    assert overview.status_code == 200, overview.text
    assert overview.json()["runs_total"] == 2
    assert overview.json()["tokens_total"] == 100

    admin_overview = client.get("/v1/stats/overview", headers=admin)
    assert admin_overview.json()["runs_total"] == 3

    principals = client.get("/v1/stats/principals", headers=bearer).json()
    assert [item["id"] for item in principals["items"]] == [first["id"]]
    assert principals["items"][0]["label"] == "losses-bot"

    admin_principals = client.get("/v1/stats/principals", headers=admin).json()
    assert {item["id"] for item in admin_principals["items"]} == {
        first["id"],
        second["id"],
    }


def test_usage_breakdown_groups_by_principal_and_agent(client, login, run_db):
    admin = login("root", is_superadmin=True)
    key = _create_key(client, admin, "losses-bot", ["runs:read"])
    _seed(
        run_db,
        [
            _row(key, slug="te-losses-analyzer", tokens=100),
            _row(key, slug="te-losses-analyzer"),
            _row(key, slug="other-agent", tokens=5),
        ],
    )
    bearer = {"Authorization": f"Bearer {key['key']}"}

    by_principal = client.get(
        "/v1/stats/usage?group_by=principal", headers=bearer
    ).json()
    assert by_principal["totals"]["runs"] == 3
    assert len(by_principal["buckets"]) == 1
    bucket = by_principal["buckets"][0]
    assert bucket["key"] == f"service:{key['id']}"
    assert bucket["label"] == "losses-bot"
    assert bucket["runs"] == 3

    by_pair = client.get(
        "/v1/stats/usage?group_by=principal_agent", headers=bearer
    ).json()
    keys = {item["key"] for item in by_pair["buckets"]}
    assert keys == {
        f"service:{key['id']}/te-losses-analyzer",
        f"service:{key['id']}/other-agent",
    }
    labelled = next(
        item
        for item in by_pair["buckets"]
        if item["key"].endswith("/te-losses-analyzer")
    )
    assert labelled["label"] == "losses-bot / te-losses-analyzer"
    assert labelled["runs"] == 2

    filtered = client.get(
        "/v1/stats/usage?group_by=agent&agent=other-agent", headers=bearer
    ).json()
    assert filtered["totals"]["runs"] == 1
    assert filtered["buckets"][0]["key"] == "other-agent"


def test_usage_rejects_bad_dates_and_groups(client, login):
    bearer = {"Authorization": "Bearer test-key"}
    assert client.get("/v1/stats/usage?from=not-a-date", headers=bearer).status_code == 422
    assert client.get("/v1/stats/usage?group_by=nope", headers=bearer).status_code == 422


def test_quota_snapshot_is_scoped_to_the_caller(client, login, run_db):
    admin = login("root", is_superadmin=True)
    mine = _create_key(client, admin, "losses-bot", ["runs:read"])
    other = _create_key(client, admin, "report-bot", ["runs:read"])
    _seed(run_db, [_row(mine, slug="te-losses-analyzer")])
    bearer = {"Authorization": f"Bearer {mine['key']}"}

    own = client.get("/v1/stats/quota", headers=bearer)
    assert own.status_code == 200, own.text
    assert [item["id"] for item in own.json()["items"]] == [mine["id"]]
    assert own.json()["items"][0]["runs_today"] == 1
    assert own.json()["items"][0]["reset_at"]

    admin_view = client.get("/v1/stats/quota", headers=admin).json()
    ids = {item["id"] for item in admin_view["items"]}
    assert {mine["id"], other["id"], "env"} <= ids
    bootstrap = next(item for item in admin_view["items"] if item["id"] == "env")
    assert bootstrap["label"] == "bootstrap:env"
    assert bootstrap["daily_runs"] == 1000
