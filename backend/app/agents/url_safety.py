"""Block SSRF targets for outbound HTTP (custom tools, MCP connections)."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Iterable
from urllib.parse import urlparse

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.google",
        "kubernetes.default",
        "kubernetes.default.svc",
    }
)
_LABEL_RE = re.compile(r"^[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?$")

# Superadmin-managed list from `app_settings`, pushed by the settings API/startup.
_runtime_allowed_hosts: tuple[str, ...] = ()


class UnsafeUrlError(ValueError):
    """URL points at a non-public / disallowed target."""


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _allowlist(patterns: Iterable[str]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            part.strip().lower() for part in patterns if part and part.strip()
        )
    )


def _host_pattern(value: str, raw: object) -> str:
    if len(value) > 253:
        raise UnsafeUrlError(f"egress pattern too long: {raw}")
    labels = value.split(".")
    if not labels or any(not _LABEL_RE.match(label) for label in labels):
        raise UnsafeUrlError(
            f"invalid egress pattern: {raw} (host, *.suffix, IP or CIDR expected)"
        )
    return value


def normalize_allowed_hosts(patterns: Iterable[str]) -> tuple[str, ...]:
    """Normalize/validate the egress allowlist edited by a superadmin.

    Accepted: ``host.example``, ``*.example``, ``10.0.0.0/8``, ``fd00::/8``,
    IPv4/IPv6 literals. Duplicates are dropped; order is preserved.
    """
    result: list[str] = []
    for raw in patterns:
        value = str(raw or "").strip().lower().rstrip(".")
        if not value:
            continue
        if "/" in value:
            try:
                network = ipaddress.ip_network(value, strict=False)
            except ValueError as exc:
                raise UnsafeUrlError(f"invalid egress pattern: {raw}") from exc
            value = str(network)
        elif value.startswith("*."):
            suffix = value[2:]
            if "*" in suffix or not suffix:
                raise UnsafeUrlError(f"invalid egress pattern: {raw}")
            value = "*." + _host_pattern(suffix, raw)
        elif "*" in value:
            raise UnsafeUrlError(
                f"invalid egress pattern: {raw} (wildcard only as *.suffix)"
            )
        else:
            try:
                value = str(ipaddress.ip_address(value))
            except ValueError:
                for char in " \t,;\\?#@:":
                    if char in value:
                        raise UnsafeUrlError(
                            f"invalid egress pattern: {raw}"
                        ) from None
                value = _host_pattern(value, raw)
        if value not in result:
            result.append(value)
    return tuple(result)


def set_runtime_allowed_hosts(patterns: Iterable[str]) -> None:
    """Install the DB-managed allowlist (called on startup and after admin edits)."""
    global _runtime_allowed_hosts
    _runtime_allowed_hosts = normalize_allowed_hosts(patterns)


def effective_allowed_hosts() -> tuple[str, ...]:
    """Env allowlist (`EGRESS_ALLOWED_HOSTS`/legacy MCP var) + admin list."""
    from app.settings import get_settings

    return _allowlist((*get_settings().egress_allowlist, *_runtime_allowed_hosts))


def _host_allowlisted(host: str, patterns: tuple[str, ...]) -> bool:
    return any(
        host == pattern
        or (pattern.startswith("*.") and host.endswith(pattern[1:]))
        for pattern in patterns
    )


def _ip_allowlisted(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address, patterns: tuple[str, ...]
) -> bool:
    for pattern in patterns:
        try:
            network = ipaddress.ip_network(pattern, strict=False)
        except ValueError:
            continue
        if ip.version == network.version and ip in network:
            return True
    return False


def _check_hostname(
    hostname: str, *, resolve: bool, allowed_hosts: tuple[str, ...] = ()
) -> None:
    host = hostname.strip(".").lower()
    if not host:
        raise UnsafeUrlError("url host is empty")
    if "{" in host or "}" in host:
        raise UnsafeUrlError("url host must not contain template placeholders")
    if _host_allowlisted(host, allowed_hosts):
        return
    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        raise UnsafeUrlError(f"url host is not allowed: {hostname}")

    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_blocked_ip(literal) and not _ip_allowlisted(literal, allowed_hosts):
            raise UnsafeUrlError(f"url targets a non-public address: {hostname}")
        return

    if not resolve:
        return

    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"url host cannot be resolved: {hostname}") from exc
    if not infos:
        raise UnsafeUrlError(f"url host cannot be resolved: {hostname}")
    for info in infos:
        sockaddr = info[4]
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        if _is_blocked_ip(ip) and not _ip_allowlisted(ip, allowed_hosts):
            raise UnsafeUrlError(
                f"url resolves to a non-public address: {hostname} → {ip}"
            )


def assert_public_http_url(
    url: str, *, resolve: bool = True, allowed_hosts: Iterable[str] | None = None
) -> str:
    """Validate that `url` is http(s) and does not target private/metadata hosts.

    ``resolve=False`` — только схема/denylist/IP-литералы (для create/update offline).
    ``resolve=True`` — ещё и DNS → проверка всех адресов (invoke / MCP probe).
    ``allowed_hosts=None`` — действующий allowlist: env `EGRESS_ALLOWED_HOSTS`
    (плюс legacy `MCP_EGRESS_ALLOWED_HOSTS`) + список суперадмина из
    `app_settings`. Явный аргумент используется в тестах и заменяет его.

    Returns the stripped URL on success; raises ``UnsafeUrlError`` otherwise.
    """
    text = (url or "").strip()
    if not text:
        raise UnsafeUrlError("url is empty")
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeUrlError("url must start with http:// or https://")
    if not parsed.hostname:
        raise UnsafeUrlError("url host is empty")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("url must not contain credentials")
    patterns = (
        effective_allowed_hosts() if allowed_hosts is None else _allowlist(allowed_hosts)
    )
    _check_hostname(parsed.hostname, resolve=resolve, allowed_hosts=patterns)
    return text
