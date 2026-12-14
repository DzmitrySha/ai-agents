"""The editor remembers the last successful test inputs per tool."""

from __future__ import annotations

import socket

import httpx

from tests.conftest import AUTH

BASE = {
    "slug": "last-test",
    "name": "Last test",
    "description": "Test tool",
    "method": "GET",
    "url": "https://example.com/data",
    "headers": {},
    "query": {},
    "body_template": None,
    "parameters": [
        {"name": "city", "type": "string", "required": False},
        {"name": "count", "type": "integer", "required": False},
    ],
    "timeout_seconds": 5,
}


def _mock_http(monkeypatch) -> None:
    from app.agents import custom_http

    real_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return real_client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"ok": True})
            ),
            **kwargs,
        )

    monkeypatch.setattr(custom_http.httpx, "AsyncClient", factory)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0))
        ],
    )


def _create(client) -> None:
    created = client.post("/v1/tools", json=BASE, headers=AUTH)
    assert created.status_code == 201, created.text


def test_successful_test_remembers_params_and_keeps_updated_at(client, monkeypatch):
    _mock_http(monkeypatch)
    _create(client)
    before = client.get("/v1/tools/last-test", headers=AUTH).json()

    tested = client.post(
        "/v1/tools/last-test/test",
        json={"params": {"city": "Минск", "count": 2}, "query": {"lang": "ru"}},
        headers=AUTH,
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is True

    detail = client.get("/v1/tools/last-test", headers=AUTH).json()
    assert detail["last_test"]["params"] == {"city": "Минск", "count": 2}
    assert detail["last_test"]["query"] == {"lang": "ru"}
    assert detail["last_test"]["ran_at"]
    assert detail["updated_at"] == before["updated_at"]


def test_failed_test_keeps_previous_state(client, monkeypatch):
    _mock_http(monkeypatch)
    _create(client)
    ok = client.post(
        "/v1/tools/last-test/test",
        json={"params": {"count": 1}},
        headers=AUTH,
    )
    assert ok.json()["ok"] is True

    failed = client.post(
        "/v1/tools/last-test/test",
        json={"params": {"count": "not-a-number"}},
        headers=AUTH,
    )
    assert failed.json()["ok"] is False

    detail = client.get("/v1/tools/last-test", headers=AUTH).json()
    assert detail["last_test"]["params"] == {"count": 1}


def test_draft_test_with_ref_remembers_inputs(client, monkeypatch):
    _mock_http(monkeypatch)
    _create(client)

    tested = client.post(
        "/v1/tools/test-draft",
        json={
            "definition": BASE,
            "ref": "last-test",
            "params": {"city": "Гомель"},
            "query": {"page": "2"},
        },
        headers=AUTH,
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is True

    detail = client.get("/v1/tools/last-test", headers=AUTH).json()
    assert detail["last_test"]["params"] == {"city": "Гомель"}
    assert detail["last_test"]["query"] == {"page": "2"}


def test_ai_test_remembers_prompt_and_picked_params(client, monkeypatch):
    from app.routers import tools as tools_router

    async def fake_json(system: str, user: str, llm=None):
        return {"params": {"city": "Примерск", "count": 3}, "query": {}}

    async def fake_text(system: str, user: str, llm=None):
        return "Разбор ответа"

    monkeypatch.setattr(tools_router, "complete_json", fake_json)
    monkeypatch.setattr(tools_router, "complete_text", fake_text)
    _mock_http(monkeypatch)
    _create(client)

    tested = client.post(
        "/v1/tools/test-ai",
        json={
            "message": "Сколько записей за 3 дня в Примерске?",
            "definition": BASE,
            "ref": "last-test",
        },
        headers=AUTH,
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["ok"] is True

    detail = client.get("/v1/tools/last-test", headers=AUTH).json()
    assert detail["last_test"]["prompt"] == "Сколько записей за 3 дня в Примерске?"
    assert detail["last_test"]["params"] == {"city": "Примерск", "count": 3}
