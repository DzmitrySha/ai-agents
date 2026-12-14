"""No-code custom HTTP tools: CRUD, templating, test-run, agent wiring."""

from __future__ import annotations

import json
import socket

import httpx

from tests.conftest import AUTH

TOOL = {
    "slug": "weather",
    "name": "Weather",
    "description": "Fetch a weather forecast",
    "method": "POST",
    "url": "https://example.com/geo/{city}",
    "headers": {"X-Key": "secret"},
    "query": {"q": "{q}"},
    "body_template": '{"city": "{city}", "days": {days}}',
    "parameters": [
        {"name": "city", "type": "string", "required": True},
        {"name": "q", "type": "string", "required": True},
        {"name": "days", "type": "integer", "required": False},
    ],
    "timeout_seconds": 5,
}


def _mock_http(monkeypatch, handler) -> None:
    from app.agents import custom_http

    real_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("follow_redirects", None)
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(custom_http.httpx, "AsyncClient", factory)

    def fake_getaddrinfo(host, port, *args, **kwargs):
        del port, args, kwargs
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)


def test_custom_tool_crud_and_registry(client):
    created = client.post("/v1/tools", json=TOOL, headers=AUTH)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["slug"] == "weather"
    assert body["owner"]["kind"] == "service"
    assert body["parameters"][0]["name"] == "city"
    assert body["header_names"] == ["X-Key"]
    assert "headers" not in body
    assert "secret" not in created.text

    listed = client.get("/v1/tools", headers=AUTH).json()
    weather = next(item for item in listed if item["name"] == "weather")
    assert weather["source"] == "custom"
    assert weather["parameters"]["properties"]["city"]["type"] == "string"
    assert set(weather["parameters"]["required"]) == {"city", "q"}

    detail = client.get("/v1/tools/weather", headers=AUTH)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["method"] == "POST"
    assert detail_body["header_names"] == ["X-Key"]
    assert "headers" not in detail_body
    assert "secret" not in detail.text

    custom = client.get("/v1/tools/custom", headers=AUTH).json()
    assert custom["total"] == 1
    assert custom["items"][0]["url"] == TOOL["url"]
    assert custom["items"][0]["header_names"] == ["X-Key"]
    assert "headers" not in custom["items"][0]


def test_custom_tool_patch_keeps_headers_when_omitted(client, monkeypatch):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    patched = client.patch(
        "/v1/tools/weather",
        json={"name": "Weather 2"},
        headers=AUTH,
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Weather 2"
    assert patched.json()["header_names"] == ["X-Key"]

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(request.headers)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tested = client.post(
        "/v1/tools/weather/test",
        headers=AUTH,
        json={"params": {"city": "Minsk", "q": "x", "days": 1}},
    )
    assert tested.status_code == 200
    assert captured["headers"]["x-key"] == "secret"


def test_reserved_and_duplicate_slugs(client):
    reserved = client.post("/v1/tools", json={**TOOL, "slug": "calculator"}, headers=AUTH)
    assert reserved.status_code == 409

    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    duplicate = client.post("/v1/tools", json=TOOL, headers=AUTH)
    assert duplicate.status_code == 409


def test_invalid_url_is_422(client):
    response = client.post(
        "/v1/tools", json={**TOOL, "slug": "bad", "url": "file:///etc/passwd"}, headers=AUTH
    )
    assert response.status_code == 422


def test_test_endpoint_renders_request(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"temp": 21})

    _mock_http(monkeypatch, handler)
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201

    result = client.post(
        "/v1/tools/weather/test",
        headers=AUTH,
        json={"params": {"city": "Minsk", "q": "a b", "days": 3}},
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True
    assert body["request_method"] == "POST"
    assert body["request_url"].endswith("/geo/Minsk?q=a+b")
    assert json.loads(body["output"]) == {"temp": 21}

    assert captured["method"] == "POST"
    assert captured["url"].endswith("/geo/Minsk?q=a+b")
    assert captured["headers"]["x-key"] == "secret"
    assert json.loads(captured["body"]) == {"city": "Minsk", "days": 3}


def test_test_endpoint_reports_errors(client, monkeypatch):
    _mock_http(monkeypatch, lambda request: httpx.Response(500, text="boom"))
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/weather/test",
        headers=AUTH,
        json={"params": {"city": "Minsk", "q": "x"}},
    ).json()
    assert result["ok"] is False
    assert result["status"] == 500
    assert result["output"].startswith("error: HTTP 500")

    missing = client.post(
        "/v1/tools/weather/test", headers=AUTH, json={"params": {"city": "Minsk"}}
    ).json()
    assert missing["ok"] is False
    assert "missing parameter" in missing["output"]


def test_agent_requires_existing_enabled_tool(client):
    agent = {
        "slug": "weather-agent",
        "name": "Weather agent",
        "system_prompt": "Use weather.",
        "tools": ["weather"],
    }
    unknown = client.post("/v1/agents", json=agent, headers=AUTH)
    assert unknown.status_code == 422
    assert "unknown tools" in unknown.json()["detail"]

    tool = client.post("/v1/tools", json=TOOL, headers=AUTH).json()
    ok = client.post("/v1/agents", json=agent, headers=AUTH)
    assert ok.status_code == 201, ok.text

    disabled = client.patch(
        f"/v1/tools/{tool['slug']}", json={"enabled": False}, headers=AUTH
    )
    assert disabled.status_code == 200
    blocked = client.patch(
        "/v1/agents/weather-agent", json={"name": "renamed"}, headers=AUTH
    )
    assert blocked.status_code == 422
    assert "disabled" in blocked.json()["detail"]


def test_tool_update_and_delete(client):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    patched = client.patch(
        "/v1/tools/weather",
        json={"description": "updated", "timeout_seconds": 9},
        headers=AUTH,
    )
    assert patched.status_code == 200
    assert patched.json()["description"] == "updated"
    assert patched.json()["timeout_seconds"] == 9

    deleted = client.delete("/v1/tools/weather", headers=AUTH)
    assert deleted.status_code == 200
    assert deleted.json() == {"slug": "weather", "detached_agents": []}
    assert client.get("/v1/tools/weather", headers=AUTH).status_code == 404


async def test_langchain_bridge_invokes_http(monkeypatch):
    from app.agents.custom_http import build_tool

    _mock_http(monkeypatch, lambda request: httpx.Response(200, text="42"))
    tool = build_tool(
        {
            "slug": "weather",
            "name": "Weather",
            "description": "forecast",
            "method": "GET",
            "url": "https://example.com/{city}",
            "headers": {},
            "query": {},
            "body_template": None,
            "content_type": "application/json",
            "parameters": [{"name": "city", "type": "string", "required": True}],
            "timeout_seconds": 5,
        }
    )
    assert tool.name == "weather"
    assert await tool.ainvoke({"city": "Minsk"}) == "42"


async def test_langchain_bridge_keeps_reserved_param_names(monkeypatch):
    from app.agents.custom_http import build_tool

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, text="ok")

    _mock_http(monkeypatch, handler)
    tool = build_tool(
        {
            "slug": "period",
            "name": "Period",
            "description": "Period query",
            "method": "GET",
            "url": "https://example.com/period",
            "headers": {},
            "query": {"from": "{from}", "to": "{to}"},
            "body_template": None,
            "content_type": "application/json",
            "parameters": [
                {"name": "from", "type": "string", "required": True},
                {"name": "to", "type": "string", "required": True},
            ],
            "timeout_seconds": 5,
        }
    )

    schema = tool.tool_call_schema
    assert isinstance(schema, dict)
    assert set(schema["properties"]) == {"from", "to"}
    assert set(schema["required"]) == {"from", "to"}

    assert await tool.ainvoke({"from": "1.2026", "to": "12.2026"}) == "ok"
    assert "from=1.2026" in captured["url"]
    assert "to=12.2026" in captured["url"]


def test_clone_custom_tool(client):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    cloned = client.post("/v1/tools/weather/clone", headers=AUTH)
    assert cloned.status_code == 201, cloned.text
    body = cloned.json()
    assert body["slug"].startswith("weather-copy-")
    assert body["name"] == "Weather (copy)"
    assert body["status"] == "draft"
    assert body["visibility"] == "private"
    assert body["header_names"] == ["X-Key"]

    listed = client.get("/v1/tools/custom", headers=AUTH).json()
    assert listed["total"] == 2


def test_test_endpoint_merges_query_overrides(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "losses",
        "url": "https://example.com/campaigns",
        "query": {"years": ""},
        "parameters": [],
        "body_template": None,
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201

    result = client.post(
        "/v1/tools/losses/test",
        headers=AUTH,
        json={"params": {}, "query": {"years": "2024,2025"}},
    )
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True
    assert result.json()["request_url"].endswith("/campaigns?years=2024%2C2025")
    assert captured["url"].endswith("/campaigns?years=2024%2C2025")


def test_test_ai_endpoint_filters_llm_args_and_runs(client, monkeypatch):
    from app.routers import tools as tools_router

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json=[{"year": 2025}])

    async def fake_complete_json(system, user, llm=None):
        assert "years" in user
        return {
            "params": {"unknown": "x", "years": "2025"},
            "query": {"years": "2025", "bad key": "x"},
        }

    async def fake_complete_text(system, user, llm=None):
        assert "Ответ API" in user
        assert "2025" in user
        return "Итог: данные за 2025 получены."

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(tools_router, "complete_json", fake_complete_json)
    monkeypatch.setattr(tools_router, "complete_text", fake_complete_text)
    draft = {
        **TOOL,
        "slug": "losses-ai",
        "name": "Losses",
        "method": "GET",
        "url": "https://example.com/campaigns",
        "query": {"years": ""},
        "parameters": [{"name": "years", "type": "string", "required": True}],
        "body_template": None,
        "headers": {},
    }

    result = client.post(
        "/v1/tools/test-ai",
        headers=AUTH,
        json={"message": "потери за 2025", "definition": draft},
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True
    assert body["params"] == {"years": "2025"}
    assert body["query"] == {"years": "2025"}
    assert body["answer"] == "Итог: данные за 2025 получены."
    assert [call["stage"] for call in body["llm_calls"]] == ["pick_args", "analyze"]
    assert "потери за 2025" in body["llm_calls"][0]["prompt"]
    assert "Ответ API" in body["llm_calls"][1]["prompt"]
    assert captured["url"].endswith("/campaigns?years=2025")


def test_test_endpoint_returns_full_output(client, monkeypatch):
    payload = "x" * 50_000
    _mock_http(monkeypatch, lambda request: httpx.Response(200, text=payload))
    tool = {
        **TOOL,
        "slug": "big",
        "url": "https://example.com/big",
        "query": {},
        "parameters": [],
        "body_template": None,
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201

    result = client.post("/v1/tools/big/test", headers=AUTH, json={"params": {}})
    assert result.status_code == 200, result.text
    assert len(result.json()["output"]) == len(payload)


async def test_per_tool_output_budget(monkeypatch):
    from app.agents.custom_http import invoke

    payload = "y" * 20_000
    _mock_http(monkeypatch, lambda request: httpx.Response(200, text=payload))
    definition = {
        "slug": "budget",
        "name": "Budget",
        "description": "",
        "method": "GET",
        "url": "https://example.com/budget",
        "headers": {},
        "query": {},
        "body_template": None,
        "content_type": "application/json",
        "parameters": [],
        "timeout_seconds": 5,
        "max_output_chars": 100,
    }
    truncated = await invoke(definition, {})
    assert truncated == "y" * 100 + "\n…(truncated)"

    unlimited = await invoke({**definition, "max_output_chars": -1}, {})
    assert unlimited == payload

    inherited = await invoke({**definition, "max_output_chars": None}, {})
    assert len(inherited) == 8000 + len("\n…(truncated)")


def test_tool_limits_superadmin_only(client, login):
    headers = login("plain", is_superadmin=False)
    assert client.get("/v1/settings/limits", headers=headers).status_code == 403
    assert (
        client.put(
            "/v1/settings/limits", json={"tool_output_max_chars": 5000}, headers=headers
        ).status_code
        == 403
    )


def test_tool_limits_apply_immediately(client, login):
    from app.runtime.tool_limits import set_tool_output_max_chars, tool_output_max_chars

    headers = login("root", is_superadmin=True)
    try:
        response = client.put(
            "/v1/settings/limits",
            json={"tool_output_max_chars": 12345},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tool_output_max_chars"] == 12345
        assert body["effective_tool_output_max_chars"] == 12345
        assert tool_output_max_chars() == 12345
    finally:
        client.put("/v1/settings/limits", json={"tool_output_max_chars": None}, headers=headers)
        set_tool_output_max_chars(None)


def test_declared_parameters_are_added_to_query(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json=[])

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "losses-params",
        "name": "Losses",
        "method": "GET",
        "url": "https://example.com/campaigns",
        "query": {},
        "parameters": [{"name": "years", "type": "string", "required": True}],
        "body_template": None,
        "headers": {},
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201

    result = client.post(
        "/v1/tools/losses-params/test",
        headers=AUTH,
        json={"params": {"years": "2024,2025"}},
    )
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True
    assert result.json()["request_url"].endswith("/campaigns?years=2024%2C2025")
    assert captured["url"].endswith("/campaigns?years=2024%2C2025")


def test_draft_test_endpoint_runs_unsaved_form(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    draft = {
        **TOOL,
        "slug": "unsaved",
        "name": "Unsaved",
        "method": "GET",
        "url": "https://example.com/items/{item}",
        "query": {"years": "{years}"},
        "parameters": [
            {"name": "item", "type": "string", "required": True},
            {"name": "years", "type": "string", "required": True},
        ],
        "body_template": None,
        "headers": {},
    }
    result = client.post(
        "/v1/tools/test-draft",
        headers=AUTH,
        json={
            "definition": draft,
            "params": {"item": "a b", "years": "2025"},
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True
    assert body["request_method"] == "GET"
    assert body["request_url"] == "https://example.com/items/a%20b?years=2025"
    assert captured["url"] == "https://example.com/items/a%20b?years=2025"


TRANSFORM_TOOL = {
    "slug": "losses-shaped",
    "name": "Losses shaped",
    "description": "Nested losses",
    "method": "GET",
    "url": "https://example.com/campaigns",
    "headers": {},
    "query": {},
    "body_template": None,
    "content_type": "application/json",
    "parameters": [],
    "timeout_seconds": 5,
    "max_output_chars": 50000,
    "transform": {
        "mode": "table",
        "format": "tsv",
        "max_rows": 200,
        "max_chars": 40000,
        "dictionary": True,
        "cache_ttl_seconds": 300,
        "levels": [
            {"array_key": None, "fields": {"year": "year"}},
            {
                "array_key": "tree",
                "recursive": True,
                "children_key": "children",
                "leaf_only": True,
                "fields": {"org_code": "code"},
                "dict_fields": {"org_code": "name"},
            },
            {
                "array_key": "indicators",
                "fields": {"indicator_code": "code", "unit": "unit"},
                "dict_fields": {"indicator_code": "name"},
            },
            {
                "array_key": "periods",
                "map_key_as": "period",
                "fields": {"fact": "fact", "norm": "norm"},
            },
        ],
        "filter_columns": ["org_code", "period"],
        "agg_group_by": ["org_code"],
        "agg_metrics": ["fact"],
        "rag": {"enabled": False, "group_by": ["org_code"], "top_k": 8, "max_chunks": 5000},
    },
    "enabled": True,
}

PAYLOAD = [
    {
        "year": 2025,
        "tree": [
            {
                "code": "org-01",
                "name": "Родитель",
                "children": [
                    {
                        "code": "org-02",
                        "name": "Дитя",
                        "indicators": [
                            {
                                "code": "loss.total",
                                "name": "Потери",
                                "unit": "тыс.Гкал",
                                "periods": {
                                    "1": {"fact": "10.5", "norm": "9"},
                                    "2": {"fact": "11", "norm": "9"},
                                },
                            }
                        ],
                    }
                ],
            }
        ],
    }
]


def test_transform_tool_returns_table_and_stats(client, monkeypatch):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(200, json=PAYLOAD)

    _mock_http(monkeypatch, handler)
    created = client.post("/v1/tools", json=TRANSFORM_TOOL, headers=AUTH)
    assert created.status_code == 201, created.text
    assert created.json()["transform"]["mode"] == "table"

    result = client.post(
        "/v1/tools/losses-shaped/test", headers=AUTH, json={"params": {}}
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True
    assert "# DICTIONARY" in body["output"]
    assert "# DATA 2 of 2" in body["output"]
    assert '"year"' not in body["output"]
    assert body["shape"] == {
        "rows": 2,
        "total_rows": 2,
        "chars": body["shape"]["chars"],
        "est_tokens": body["shape"]["est_tokens"],
        "truncated": False,
    }
    assert calls["count"] == 1

    filtered = client.post(
        "/v1/tools/losses-shaped/test",
        headers=AUTH,
        json={"params": {}, "view": {"filter_org_code": "org-02", "filter_period": "1"}},
    )
    assert filtered.status_code == 200, filtered.text
    assert "# DATA 1 of 1" in filtered.json()["output"]
    assert calls["count"] == 1


def test_transform_tool_aggregation_view(client, monkeypatch):
    _mock_http(monkeypatch, lambda request: httpx.Response(200, json=PAYLOAD))
    assert client.post("/v1/tools", json=TRANSFORM_TOOL, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/losses-shaped/test",
        headers=AUTH,
        json={
            "params": {},
            "view": {
                "agg_group_by": "org_code",
                "agg_metric": "fact",
                "agg_op": "sum",
            },
        },
    )
    assert result.status_code == 200, result.text
    output = result.json()["output"]
    assert "# AGGREGATED sum by org_code" in output
    assert "org-02\t21.5" in output


async def test_transform_rag_uses_in_memory_index(client, monkeypatch):
    from app.agents import embeddings

    _mock_http(monkeypatch, lambda request: httpx.Response(200, json=PAYLOAD))
    embeddings.set_config(
        embeddings.EmbeddingRuntimeConfig(base_url="http://emb.local/v1", model="e5")
    )

    async def fake_embed(texts, config=None):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    tool = {
        **TRANSFORM_TOOL,
        "slug": "losses-rag",
        "transform": {
            **TRANSFORM_TOOL["transform"],
            "rag": {
                "enabled": True,
                "group_by": ["org_code"],
                "top_k": 2,
                "max_chunks": 10,
            },
        },
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/losses-rag/test",
        headers=AUTH,
        json={"params": {}, "view": {"rag_query": "потери"}},
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["output"].startswith("# RAG top")
    assert "# CHUNK" in body["output"]
    assert body["shape"]["total_rows"] == 1
    embeddings.set_config(None)


def test_implicit_template_parameters_are_accepted(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "implicit",
        "method": "GET",
        "url": "https://example.com/campaigns",
        "query": {"years": "{years}"},
        "parameters": [],
        "body_template": None,
        "headers": {},
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/implicit/test",
        headers=AUTH,
        json={"params": {"years": "2024"}},
    )
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True
    assert captured["url"].endswith("/campaigns?years=2024")


def test_query_override_satisfies_template_parameter(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "template-param",
        "method": "GET",
        "url": "https://example.com/campaigns",
        "query": {"years": "{years}"},
        "parameters": [],
        "body_template": None,
        "headers": {},
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/template-param/test",
        headers=AUTH,
        json={"params": {}, "query": {"years": "2025"}},
    )
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True
    assert captured["url"].endswith("/campaigns?years=2025")


def test_optional_query_parameter_is_omitted_when_empty(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "optional-query",
        "method": "GET",
        "url": "https://example.com/campaigns",
        "query": {"years": "{years}", "orgCode": "{orgCode}"},
        "parameters": [
            {"name": "years", "type": "string", "required": True},
            {"name": "orgCode", "type": "string", "required": False},
        ],
        "body_template": None,
        "headers": {},
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201
    result = client.post(
        "/v1/tools/optional-query/test",
        headers=AUTH,
        json={"params": {"years": "2025"}},
    )
    assert result.status_code == 200, result.text
    assert captured["url"].endswith("/campaigns?years=2025")

    result = client.post(
        "/v1/tools/optional-query/test",
        headers=AUTH,
        json={"params": {"years": "2025", "orgCode": "301210"}},
    )
    assert result.status_code == 200, result.text
    assert captured["url"].endswith("/campaigns?years=2025&orgCode=301210")


def test_clone_custom_tool_with_explicit_slug(client):
    assert client.post("/v1/tools", json=TOOL, headers=AUTH).status_code == 201
    cloned = client.post(
        "/v1/tools/weather/clone",
        headers=AUTH,
        json={"slug": "weather-personal"},
    )
    assert cloned.status_code == 201, cloned.text
    assert cloned.json()["slug"] == "weather-personal"
    assert cloned.json()["name"] == "Weather (copy)"

    duplicate = client.post(
        "/v1/tools/weather/clone",
        headers=AUTH,
        json={"slug": "weather-personal"},
    )
    assert duplicate.status_code == 409, duplicate.text

    invalid = client.post(
        "/v1/tools/weather/clone",
        headers=AUTH,
        json={"slug": "Bad Slug"},
    )
    assert invalid.status_code == 422, invalid.text


def test_slug_change_is_superadmin_only(client, login):
    root = login("root", is_superadmin=True)
    created = client.post(
        "/v1/tools", json={**TOOL, "slug": "slug-a"}, headers=root
    )
    assert created.status_code == 201, created.text

    changed = client.patch(
        "/v1/tools/slug-a", headers=root, json={"slug": "slug-b"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["slug"] == "slug-b"

    duplicate = client.post("/v1/tools", json={**TOOL, "slug": "slug-c"}, headers=root)
    assert duplicate.status_code == 201
    conflict = client.patch(
        "/v1/tools/slug-b", headers=root, json={"slug": "slug-c"}
    )
    assert conflict.status_code == 422, conflict.text

    plain = login("plain", is_superadmin=False)
    own = client.post(
        "/v1/tools",
        json={**TOOL, "slug": "slug-own"},
        headers=plain,
    )
    assert own.status_code == 201, own.text
    forbidden = client.patch(
        "/v1/tools/slug-own", headers=plain, json={"slug": "slug-renamed"}
    )
    assert forbidden.status_code == 403, forbidden.text


def test_date_params_are_validated_and_sent_as_query(client, monkeypatch):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    _mock_http(monkeypatch, handler)
    tool = {
        **TOOL,
        "slug": "dated",
        "url": "https://example.com/report",
        "query": {},
        "body_template": None,
        "parameters": [
            {"name": "date_from", "type": "date", "required": False},
            {"name": "date_to", "type": "date", "required": False},
        ],
    }
    assert client.post("/v1/tools", json=tool, headers=AUTH).status_code == 201

    result = client.post(
        "/v1/tools/dated/test",
        headers=AUTH,
        json={"params": {"date_from": "2025-08-01", "date_to": "2025-12-31"}},
    )
    assert result.status_code == 200, result.text
    assert result.json()["ok"] is True
    assert "date_from=2025-08-01" in result.json()["request_url"]
    assert "date_to=2025-12-31" in captured["url"]

    bad = client.post(
        "/v1/tools/dated/test",
        headers=AUTH,
        json={"params": {"date_from": "2025-13-01"}},
    ).json()
    assert bad["ok"] is False
    assert "expects date YYYY-MM-DD" in bad["output"]

    reversed_range = client.post(
        "/v1/tools/dated/test",
        headers=AUTH,
        json={"params": {"date_from": "2025-12-31", "date_to": "2025-08-01"}},
    ).json()
    assert reversed_range["ok"] is False
    assert "date_from must be on or before date_to" in reversed_range["output"]

    spec = next(
        item for item in client.get("/v1/tools", headers=AUTH).json()
        if item["name"] == "dated"
    )
    assert spec["parameters"]["properties"]["date_from"]["format"] == "date"
