"""Key audit journal: create/update/revoke/delete service keys and MCP servers."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _create(client: TestClient, admin: dict, name: str = "audited") -> dict:
    response = client.post(
        "/api/admin/service-keys",
        json={"name": name, "scopes": ["runs:read"], "daily_runs": 10},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _audit(client: TestClient, admin: dict, key_id: str) -> list[dict]:
    response = client.get(
        f"/api/admin/key-audit?target_kind=service&target_id={key_id}&limit=20",
        headers=admin,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_service_key_lifecycle_is_audited(client, login):
    admin = login("root", is_superadmin=True, email="root@example.test")
    created = _create(client, admin)

    patched = client.patch(
        f"/api/admin/service-keys/{created['id']}",
        json={"daily_runs": 25, "limits_note": "integration"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["daily_runs"] == 25

    assert (
        client.post(
            f"/api/admin/service-keys/{created['id']}/revoke", headers=admin
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/admin/service-keys/{created['id']}", headers=admin
        ).status_code
        == 204
    )

    entries = _audit(client, admin, created["id"])
    assert [entry["action"] for entry in entries] == [
        "delete",
        "revoke",
        "update",
        "create",
    ]
    assert all(entry["actor"] == "root@example.test" for entry in entries)
    update = next(entry for entry in entries if entry["action"] == "update")
    assert update["changes"]["daily_runs"] == 25
    create = next(entry for entry in entries if entry["action"] == "create")
    assert create["changes"]["daily_runs"] == 10
    assert "key_hash" not in create["changes"]


def test_mcp_server_lifecycle_is_audited(client, login):
    admin = login("root", is_superadmin=True, email="root@example.test")
    created = client.post(
        "/api/admin/mcp-servers",
        json={"slug": "cursor", "name": "Cursor", "daily_runs": 5},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    server = created.json()

    assert (
        client.patch(
            f"/api/admin/mcp-servers/{server['slug']}",
            json={"rotate_key": True},
            headers=admin,
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/admin/mcp-servers/{server['slug']}", headers=admin
        ).status_code
        == 204
    )

    response = client.get(
        f"/api/admin/key-audit?target_kind=mcp&target_id={server['id']}",
        headers=admin,
    )
    assert response.status_code == 200, response.text
    actions = [entry["action"] for entry in response.json()]
    assert actions == ["delete", "rotate", "update", "create"]


def test_key_audit_requires_superadmin(client, login):
    assert client.get("/api/admin/key-audit", headers=login("plain")).status_code == 403


def test_service_key_rotation_reissues_secret_for_same_account(client, login, run_db):
    admin = login("root", is_superadmin=True, email="root@example.test")
    created = _create(client, admin)
    key_id = created["id"]
    old_bearer = {"Authorization": f"Bearer {created['key']}"}
    assert client.get("/v1/runs", headers=old_bearer).status_code == 200

    # Run history must stay attributed to the same principal after rotation.
    async def _seed_run() -> None:
        from app.db import get_session_factory
        from app.models import RunRow

        async with get_session_factory()() as session:
            session.add(
                RunRow(
                    agent_slug="rotated-agent",
                    status="succeeded",
                    input="seed",
                    principal_kind="service",
                    principal_id=key_id,
                    principal_label=created["name"],
                )
            )
            await session.commit()

    run_db(_seed_run)

    rotated = client.post(
        f"/api/admin/service-keys/{key_id}/rotate", headers=admin
    )
    assert rotated.status_code == 200, rotated.text
    body = rotated.json()
    assert body["id"] == key_id
    assert body["name"] == created["name"]
    assert body["daily_runs"] == created["daily_runs"]
    assert body["usage_today"]["runs"] == 1
    assert body["key"].startswith("sk-ag-")
    assert body["key"] != created["key"]

    assert client.get("/v1/runs", headers=old_bearer).status_code == 401
    new_bearer = {"Authorization": f"Bearer {body['key']}"}
    assert client.get("/v1/runs", headers=new_bearer).status_code == 200
    assert client.get("/v1/me/limits", headers=new_bearer).json()["runs_today"] == 1

    entries = _audit(client, admin, key_id)
    assert entries[0]["action"] == "rotate"
    assert entries[0]["actor"] == "root@example.test"
    assert "key" not in (entries[0]["changes"] or {})


def test_service_key_rotation_rejects_unknown_id(client, login):
    admin = login("root", is_superadmin=True)
    assert (
        client.post("/api/admin/service-keys/missing/rotate", headers=admin).status_code
        == 404
    )
