"""Quota threshold alerts (80% / 100%) and their delivery fan-out."""

from __future__ import annotations

from typing import Callable

from fastapi.testclient import TestClient

from tests.conftest import AUTH

PRESET = {
    "slug": "alert-agent",
    "name": "Alert agent",
    "system_prompt": "Ты калькулятор.",
    "tools": ["calculator"],
}
CHANNEL = {"name": "hook", "kind": "webhook", "url": "https://example.com/hook"}


def _publish(client: TestClient, slug: str = PRESET["slug"]) -> str:
    created = client.post("/v1/agents", json={**PRESET, "slug": slug}, headers=AUTH)
    assert created.status_code == 201, created.text
    published = client.post(
        f"/v1/agents/{slug}/publish", json={"visibility": "shared"}, headers=AUTH
    )
    assert published.status_code == 200, published.text
    return slug


def _key(client, admin: dict, **fields) -> dict:
    body = {
        "name": "alert-key",
        "scopes": ["agents:read", "runs:read", "runs:execute"],
        "agent_slugs": [PRESET["slug"]],
        **fields,
    }
    response = client.post("/api/admin/service-keys", json=body, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()


def _seed_runs(run_db: Callable, key_id: str, count: int) -> None:
    async def _insert() -> None:
        from app.db import get_session_factory
        from app.models import RunRow

        async with get_session_factory()() as session:
            session.add_all(
                [
                    RunRow(
                        agent_slug=PRESET["slug"],
                        status="succeeded",
                        input="seed",
                        principal_kind="service",
                        principal_id=key_id,
                        principal_label="alert-key",
                    )
                    for _ in range(count)
                ]
            )
            await session.commit()

    run_db(_insert)


def _alerts(run_db: Callable) -> list[tuple[int, int, int, int]]:
    async def _query():
        from sqlalchemy import select

        from app.db import get_session_factory
        from app.models import QuotaAlertDeliveryRow, QuotaAlertRow

        async with get_session_factory()() as session:
            alerts = list((await session.execute(select(QuotaAlertRow))).scalars())
            deliveries = list(
                (await session.execute(select(QuotaAlertDeliveryRow))).scalars()
            )
        return [
            (alert.threshold, alert.used, alert.limit_value, len(deliveries))
            for alert in alerts
        ], len(deliveries)

    return run_db(_query)


def test_threshold_alerts_fire_once_and_fan_out(client, fake_graph, login, run_db):
    fake_graph()
    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    assert (
        client.post(
            "/api/admin/notification-channels", json=CHANNEL, headers=admin
        ).status_code
        == 201
    )
    created = _key(client, admin, daily_runs=5)
    bearer = {"Authorization": f"Bearer {created['key']}"}
    _seed_runs(run_db, created["id"], 3)

    def _start():
        return client.post(
            "/v1/runs", json={"agent_id": slug, "input": "hi"}, headers=bearer
        )

    # 4th run reaches 80% (4/5).
    assert _start().status_code == 201
    alerts, deliveries = _alerts(run_db)
    assert alerts == [(80, 4, 5, 1)]
    assert deliveries == 1

    # 5th run reaches 100%; the 80% alert is not re-inserted.
    assert _start().status_code == 201
    alerts, deliveries = _alerts(run_db)
    assert sorted(item[0] for item in alerts) == [80, 100]
    assert deliveries == 2

    # 6th run is blocked and does not duplicate alerts.
    assert _start().status_code == 429
    alerts, deliveries = _alerts(run_db)
    assert len(alerts) == 2
    assert deliveries == 2

    listed = client.get("/api/admin/quota-alerts", headers=admin).json()
    assert {item["threshold"] for item in listed} == {80, 100}
    assert all(item["principal_id"] == created["id"] for item in listed)
    assert all(item["quota"] == "runs" for item in listed)
    assert all(
        delivery["status"] == "pending"
        for item in listed
        for delivery in item["deliveries"]
    )


def test_alert_queue_marks_delivery_sent(client, monkeypatch, login, run_db):
    from app.runtime import delivery

    slug = _publish(client)
    admin = login("root", is_superadmin=True)
    created = client.post(
        "/api/admin/service-keys",
        json={
            "name": "alert-key",
            "scopes": ["agents:read", "runs:read", "runs:execute"],
            "agent_slugs": [slug],
            "daily_runs": 2,
        },
        headers=admin,
    ).json()

    async def _seed() -> None:
        from app.db import get_session_factory
        from app.models import NotificationChannelRow, RunRow
        from app.repos import quota_alerts

        async with get_session_factory()() as session:
            session.add(
                NotificationChannelRow(
                    name="hook", kind="webhook", url="https://example.com/hook"
                )
            )
            session.add(
                RunRow(
                    agent_slug=slug,
                    status="succeeded",
                    input="seed",
                    principal_kind="service",
                    principal_id=created["id"],
                )
            )
            await session.commit()
            await quota_alerts.maybe_alert(
                session,
                _principal(created["id"]),
                used=2,
                limit=2,
                kind="runs",
            )
            await session.commit()

    run_db(_seed)

    async def _ok(channel, *, payload, text, settings):
        assert payload["kind"] == "quota"
        assert payload["threshold"] in (80, 100)
        assert payload["used"] == 2
        assert payload["limit"] == 2
        assert payload["principal_label"] == "alert-key"
        assert f"Quota {payload['threshold']}%" in text

    monkeypatch.setattr(delivery, "_deliver", _ok)

    async def _tick() -> int:
        from app.db import get_session_factory
        from app.settings import get_settings

        return await delivery.run_quota_alert_queue(
            get_session_factory(), get_settings()
        )

    # used=2 of limit=2 crosses both thresholds → one delivery each.
    assert client.portal.call(_tick) == 2
    listed = client.get("/api/admin/quota-alerts", headers=admin).json()
    assert {item["threshold"] for item in listed} == {80, 100}
    assert all(
        delivery["status"] == "sent"
        for item in listed
        for delivery in item["deliveries"]
    ), listed


def _principal(key_id: str):
    from app.auth.principal import Principal

    return Principal(kind="service", id=key_id, label="alert-key")
