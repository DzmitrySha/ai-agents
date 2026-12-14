"""Embeddings provider settings and runtime cache."""

from __future__ import annotations

import httpx

from tests.conftest import AUTH

PROVIDER = {
    "name": "local-emb",
    "base_url": "http://emb.local:1234/v1",
    "model": "e5-large",
    "api_key": "sk-secret",
    "auth_type": "bearer",
    "auth_header": "Authorization",
    "auth_prefix": "Bearer ",
}


def _mock_embeddings(monkeypatch) -> None:
    from app.agents import embeddings

    real = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return real(transport=httpx.MockTransport(_handler), **kwargs)

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/embeddings")
        payload = __import__("json").loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [0.1, 0.2, 0.3]}
                    for index, _ in enumerate(payload["input"])
                ]
            },
        )

    monkeypatch.setattr(embeddings.httpx, "AsyncClient", factory)


def test_embeddings_provider_crud_active_and_test(client, login, monkeypatch):
    from app.agents import embeddings

    _mock_embeddings(monkeypatch)
    root = login("root", is_superadmin=True)

    created = client.post("/v1/settings/embeddings/providers", headers=root, json=PROVIDER)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["api_key_set"] is True
    assert "sk-secret" not in created.text
    provider_id = body["id"]

    listed = client.get("/v1/settings/embeddings/providers", headers=root).json()
    assert [item["name"] for item in listed["items"]] == ["local-emb"]
    assert listed["active_id"] is None

    activated = client.put(
        "/v1/settings/embeddings/active", headers=root, json={"provider_id": provider_id}
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["active_id"] == provider_id
    assert embeddings.get_config() is not None

    tested = client.post(
        "/v1/settings/embeddings/test",
        headers=root,
        json={**PROVIDER, "provider_id": provider_id, "api_key": None},
    )
    assert tested.status_code == 200, tested.text
    assert tested.json() == {"ok": True, "dimensions": 3, "model": "e5-large"}

    deleted = client.delete(
        f"/v1/settings/embeddings/providers/{provider_id}", headers=root
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["active_id"] is None
    assert embeddings.get_config() is None


def test_embeddings_settings_require_admin(client, login):
    plain = login("plain", is_superadmin=False)
    assert client.get("/v1/settings/embeddings/providers", headers=plain).status_code == 200
    assert (
        client.post(
            "/v1/settings/embeddings/providers", headers=plain, json=PROVIDER
        ).status_code
        == 403
    )


def test_embeddings_models_endpoint_uses_stored_key(client, login, monkeypatch):
    from app.routers import settings as settings_router

    captured: dict = {}

    async def fake_fetch_models(base_url, api_key, **kwargs):
        captured["base_url"] = base_url
        captured["api_key"] = api_key
        return ["e5-large", "e5-small"]

    monkeypatch.setattr(settings_router, "fetch_models", fake_fetch_models)
    root = login("root", is_superadmin=True)
    created = client.post("/v1/settings/embeddings/providers", headers=root, json=PROVIDER)
    assert created.status_code == 201, created.text
    provider_id = created.json()["id"]

    result = client.post(
        "/v1/settings/embeddings/models",
        headers=root,
        json={"provider_id": provider_id, "base_url": PROVIDER["base_url"], "model": ""},
    )
    assert result.status_code == 200, result.text
    assert result.json()["models"] == ["e5-large", "e5-small"]
    assert captured["base_url"] == PROVIDER["base_url"]
    assert captured["api_key"] == PROVIDER["api_key"]
