"""SSRF guard for outbound HTTP URLs."""

from __future__ import annotations

import ipaddress
import socket

import pytest

from app.agents.url_safety import (
    UnsafeUrlError,
    assert_public_http_url,
    normalize_allowed_hosts,
)
from tests.conftest import AUTH

TOOL = {
    "slug": "ssrf",
    "name": "SSRF",
    "description": "probe",
    "method": "GET",
    "url": "https://example.com/{q}",
    "headers": {},
    "query": {},
    "parameters": [{"name": "q", "type": "string", "required": True}],
    "timeout_seconds": 5,
}


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/secret",
        "https://localhost/x",
        "http://10.0.0.5/admin",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://user:pass@example.com/",
        "ftp://example.com/",
        "https://{host}/path",
    ],
)
def test_assert_rejects_unsafe_urls(url: str):
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url(url, resolve=False, allowed_hosts=[])


def test_assert_allows_public_shape_without_dns():
    assert assert_public_http_url("https://api.example.com/v1/{id}", resolve=False)


@pytest.mark.parametrize(
    "url,allowed",
    [
        ("http://host.docker.internal:8811/mcp", ["host.docker.internal"]),
        ("http://192.168.65.254:8811/mcp", ["192.168.65.0/24"]),
        ("http://mcp.corp.local/mcp", ["*.corp.local"]),
    ],
)
def test_assert_allows_allowlisted_private_targets(url: str, allowed: list[str]):
    assert assert_public_http_url(url, allowed_hosts=allowed)


def test_assert_allowlist_does_not_leak_to_other_hosts(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        del port, args, kwargs
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.9.9.9", 0))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UnsafeUrlError, match="non-public"):
        assert_public_http_url(
            "http://other.internal/mcp", allowed_hosts=["allowed.internal"]
        )


def test_assert_rejects_hostname_resolving_to_private(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        del port, args, kwargs
        assert host == "evil.internal"
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.1.2.3", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(UnsafeUrlError, match="non-public"):
        assert_public_http_url(
            "https://evil.internal/mcp", resolve=True, allowed_hosts=[]
        )


def test_assert_allows_hostname_resolving_to_public(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        del port, args, kwargs
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert assert_public_http_url("https://example.com/ok", resolve=True)
    # sanity: public IP helper
    assert not ipaddress.ip_address("93.184.216.34").is_private


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://10.0.0.1/x",
        "http://169.254.169.254/latest/meta-data/",
        "http://localhost/x",
    ],
)
def test_create_tool_rejects_ssrf_urls(client, url: str):
    response = client.post(
        "/v1/tools",
        json={**TOOL, "slug": "bad-ssrf", "url": url},
        headers=AUTH,
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/mcp",
        "http://169.254.169.254/mcp",
        "http://localhost/mcp",
    ],
)
def test_create_mcp_connection_rejects_ssrf_urls(client, url: str):
    response = client.post(
        "/v1/mcp-connections",
        json={
            "slug": "bad-mcp",
            "name": "Bad",
            "url": url,
            "headers": {},
            "timeout_seconds": 10,
            "enabled": True,
        },
        headers=AUTH,
    )
    assert response.status_code == 422, response.text


def test_create_mcp_connection_allows_egress_allowlist(client, monkeypatch):
    from app.settings import get_settings

    monkeypatch.setenv("MCP_EGRESS_ALLOWED_HOSTS", "192.168.65.0/24,*.corp.local")
    get_settings.cache_clear()
    try:
        for slug, url in [
            ("gw", "http://192.168.65.254:8811/mcp"),
            ("corp", "http://mcp.corp.local/mcp"),
        ]:
            response = client.post(
                "/v1/mcp-connections",
                json={
                    "slug": slug,
                    "name": slug,
                    "url": url,
                    "headers": {},
                    "timeout_seconds": 10,
                    "enabled": True,
                },
                headers=AUTH,
            )
            assert response.status_code == 201, response.text
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize(
    "value",
    [
        "losses.example.com",
        "*.example.com",
        "10.178.0.0/16",
        "FD00::/8",
        "10.178.0.145",
        "mcp_gateway.corp.local",
    ],
)
def test_normalize_allowed_hosts_accepts(value: str):
    assert normalize_allowed_hosts([value])


@pytest.mark.parametrize(
    "value",
    ["*", "http://10.0.0.1/x", "10.0.0.1:8080", "*.", "a/b", "host name"],
)
def test_normalize_allowed_hosts_rejects(value: str):
    with pytest.raises(UnsafeUrlError):
        normalize_allowed_hosts([value])


def test_egress_settings_superadmin_only(client, login):
    headers = login("plain", is_superadmin=False)
    assert client.get("/v1/settings/egress", headers=headers).status_code == 403
    response = client.put(
        "/v1/settings/egress", json={"items": ["10.0.0.0/8"]}, headers=headers
    )
    assert response.status_code == 403


def test_superadmin_egress_list_applies_immediately(client, login):
    from app.agents.url_safety import set_runtime_allowed_hosts

    headers = login("root", is_superadmin=True)
    try:
        response = client.put(
            "/v1/settings/egress",
            json={"items": ["losses.example.com", "10.0.0.0/8"]},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["items"] == ["losses.example.com", "10.0.0.0/8"]

        # Literal private IP and the admin host are no longer SSRF-blocked.
        assert assert_public_http_url("http://10.178.0.145/api", resolve=False)
        assert assert_public_http_url("https://losses.example.com/api")

        created = client.post(
            "/v1/tools",
            json={**TOOL, "slug": "internal", "url": "http://10.178.0.145/api"},
            headers=AUTH,
        )
        assert created.status_code == 201, created.text

        bad = client.put(
            "/v1/settings/egress",
            json={"items": ["http://10.0.0.1/x"]},
            headers=headers,
        )
        assert bad.status_code == 422, bad.text
    finally:
        client.put("/v1/settings/egress", json={"items": []}, headers=headers)
        set_runtime_allowed_hosts(())


def test_custom_tool_invoke_allows_admin_egress_host(client, login, monkeypatch):
    import asyncio

    from app.agents import custom_http
    from app.agents.url_safety import set_runtime_allowed_hosts

    headers = login("root", is_superadmin=True)
    response = client.put(
        "/v1/settings/egress",
        json={"items": ["losses.example.com"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    seen: dict[str, object] = {}

    def fake_getaddrinfo(host, port, *args, **kwargs):
        del port, args, kwargs
        assert host == "losses.example.com"
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("10.178.0.145", 0))]

    class FakeResponse:
        status_code = 200
        text = '[{"year": 2025}]'

    class FakeClient:
        def __init__(self, *args, **kwargs):
            del args
            seen["verify"] = kwargs.get("verify")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def request(self, method, url, **kwargs):
            seen["method"] = method
            seen["url"] = url
            seen["params"] = kwargs.get("params")
            return FakeResponse()

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(custom_http.httpx, "AsyncClient", FakeClient)
    definition = {
        "slug": "get-te-losses",
        "name": "TE losses",
        "description": "probe",
        "method": "GET",
        "url": "https://losses.example.com/api/public/campaigns",
        "headers": {},
        "query": {"years": "{years}"},
        "body_template": None,
        "content_type": "application/json",
        "parameters": [{"name": "years", "type": "string", "required": True}],
        "timeout_seconds": 5,
    }
    try:
        output = asyncio.run(custom_http.invoke(definition, {"years": "2024,2025"}))
    finally:
        client.put("/v1/settings/egress", json={"items": []}, headers=headers)
        set_runtime_allowed_hosts(())

    assert output == '[{"year": 2025}]'
    assert seen == {
        "method": "GET",
        "url": "https://losses.example.com/api/public/campaigns?years=2024%2C2025",
        "params": None,
        "verify": True,
    }


def test_egress_verify_combines_corp_ca_with_system_cas():
    import ssl

    import certifi

    from app.settings import Settings

    assert Settings(_env_file=None).egress_verify is True
    assert (
        Settings(_env_file=None, EGRESS_CA_BUNDLE="/certs/missing-ca.crt").egress_verify
        is True
    )
    context = Settings(
        _env_file=None, EGRESS_CA_BUNDLE=certifi.where()
    ).egress_verify
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert (
        Settings(
            _env_file=None,
            EGRESS_CA_BUNDLE=certifi.where(),
            EGRESS_SSL_VERIFY="false",
        ).egress_verify
        is False
    )
