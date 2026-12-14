"""No-code HTTP tools: schema builder, templating, LangChain bridge."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any
from urllib.parse import quote

import httpx
from langchain_core.tools import StructuredTool

from app.agents.http_cache import cache_key, get_json, set_json
from app.agents.table_transform import (
    TransformConfig,
    ViewArgs,
    apply_aggregation,
    apply_filters,
    describe_transform,
    flatten,
    render_table,
    shape_response,
    split_view_args,
    view_arg_schema,
)
from app.agents.url_safety import UnsafeUrlError, assert_public_http_url
from app.logging_setup import logger
from app.runtime.tool_limits import tool_output_max_chars
from app.settings import get_settings

PARAM_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_HTTP_METHODS_WITH_BODY = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def json_schema(parameters: list[dict[str, Any]]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in parameters:
        name = str(param["name"])
        kind = str(param.get("type") or "string")
        entry: dict[str, Any] = {
            "title": name,
            "type": "boolean" if kind == "boolean" else "string",
        }
        if kind == "date":
            entry["format"] = "date"
        if param.get("description"):
            entry["description"] = param["description"]
        if param.get("enum"):
            entry["enum"] = list(param["enum"])
        properties[name] = entry
        if param.get("required", True):
            required.append(name)
    return {"type": "object", "properties": properties, "required": required}


def _coerce(param: dict[str, Any], value: Any) -> Any:
    if value is None:
        return None
    kind = str(param.get("type") or "string")
    try:
        if kind == "integer":
            return int(value)
        if kind == "number":
            return float(value)
        if kind == "date":
            return date.fromisoformat(str(value).strip()).isoformat()
        if kind == "boolean":
            if isinstance(value, bool):
                return value
            return str(value).strip().lower() in {"1", "true", "yes", "on"}
    except (TypeError, ValueError) as exc:
        if kind == "date":
            raise ValueError(
                f"parameter {param['name']!r} expects date YYYY-MM-DD"
            ) from exc
        raise ValueError(f"parameter {param['name']!r} expects {kind}") from exc
    return str(value)


def _render(
    template: str,
    params: dict[str, Any],
    *,
    mode: str,
    param_types: dict[str, str] | None = None,
) -> str:
    types = param_types or {}

    def _replace(match: re.Match[str]) -> str:
        name = match.group(1)
        value = params.get(name, "")
        if mode == "url":
            return quote(str(value), safe="")
        if mode == "json":
            # Строковые параметры подставляются внутрь кавычек JSON-строки,
            # числовые/булевы — как сырое JSON-значение (без кавычек в шаблоне).
            if types.get(name, "string") == "string":
                return json.dumps(str(value), ensure_ascii=False)[1:-1]
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    return PARAM_PLACEHOLDER.sub(_replace, template)


def _validate(parameters: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
    resolved: dict[str, Any] = {}
    for param in parameters:
        name = str(param["name"])
        raw = values.get(name)
        if raw is None or raw == "":
            if param.get("required", True):
                raise ValueError(f"missing parameter {name!r}")
            continue
        value = _coerce(param, raw)
        allowed = param.get("enum")
        if allowed and str(value) not in [str(item) for item in allowed]:
            raise ValueError(f"parameter {name!r} must be one of {allowed}")
        resolved[name] = value
    unknown = set(values) - {str(param["name"]) for param in parameters}
    if unknown:
        raise ValueError(f"unknown parameters: {', '.join(sorted(unknown))}")
    if (
        "date_from" in resolved
        and "date_to" in resolved
        and resolved["date_from"] > resolved["date_to"]
    ):
        raise ValueError("date_from must be on or before date_to")
    return resolved


def _referenced_params(definition: dict[str, Any]) -> set[str]:
    """Parameter names used in URL/headers/query/body templates."""
    texts = [str(definition.get("url") or "")]
    for source in ("headers", "query"):
        texts.extend(str(value) for value in (definition.get(source) or {}).values())
    template = definition.get("body_template")
    if template:
        texts.append(str(template))
    names: set[str] = set()
    for text in texts:
        names.update(PARAM_PLACEHOLDER.findall(text))
    return names


def implicit_parameters(definition: dict[str, Any]) -> list[dict[str, Any]]:
    """Parameters used by templates but not declared in the tool config.

    Keeps old tools working when the editor omitted the parameter list (e.g.
    query ``years: {years}``): the model gets a string argument, and validation
    accepts it instead of rejecting as unknown.
    """
    declared = {str(param["name"]) for param in definition.get("parameters") or []}
    return [
        {
            "name": name,
            "type": "string",
            "required": True,
            "description": "Inferred from URL/query/body template",
        }
        for name in sorted(_referenced_params(definition) - declared)
    ]


def effective_parameters(definition: dict[str, Any]) -> list[dict[str, Any]]:
    return [*(definition.get("parameters") or []), *implicit_parameters(definition)]


def definition_from_row(row: Any) -> dict[str, Any]:
    """Freeze a custom tool config into an agent version snapshot."""
    return {
        "slug": row.slug,
        "name": row.name,
        "description": row.description or "",
        "method": row.method,
        "url": row.url,
        "headers": dict(row.headers or {}),
        "query": dict(row.query or {}),
        "body_template": row.body_template,
        "content_type": row.content_type or "application/json",
        "parameters": list(row.parameters or []),
        "timeout_seconds": int(row.timeout_seconds or 20),
        "max_output_chars": row.max_output_chars,
        "transform": row.transform,
    }


async def invoke(
    definition: dict[str, Any],
    values: dict[str, Any],
    *,
    query_overrides: dict[str, str] | None = None,
    truncate: bool = True,
    request_info: dict[str, Any] | None = None,
) -> str:
    """Execute the templated HTTP call; returns text (errors are text, not exceptions).

    ``query_overrides`` adds/replaces rendered query values (editor test only).
    ``truncate=False`` returns the full response (human-facing test endpoints).
    ``request_info`` receives the final method/url and shaping stats.
    ``values`` may also contain generated view args (filter_*, agg_*, rag_query).
    """
    raw_transform = definition.get("transform")
    try:
        transform = (
            TransformConfig(**raw_transform) if raw_transform else TransformConfig()
        )
    except ValueError as exc:
        return f"error: invalid transform: {exc}"
    params, view = split_view_args(transform, values)
    declared_names = {str(param["name"]) for param in definition.get("parameters") or []}
    if "rag_query" not in declared_names and not transform.rag.enabled:
        params.pop("rag_query", None)
    # Editor test: a query override with the parameter's name can stand in for
    # a missing required template parameter (e.g. query `years: {years}`).
    for name in (query_overrides or {}):
        if name not in params and name in {
            str(param["name"]) for param in effective_parameters(definition)
        }:
            params[name] = (query_overrides or {})[name]
    try:
        params = _validate(effective_parameters(definition), params)
    except ValueError as exc:
        logger.warning(
            "custom tool {} rejected input keys={}: {}",
            definition.get("slug"),
            sorted(params),
            exc,
        )
        return f"error: {exc}"

    method = str(definition.get("method") or "GET").upper()
    param_types = {
        str(param["name"]): str(param.get("type") or "string")
        for param in definition.get("parameters") or []
    }
    url = _render(str(definition.get("url") or ""), params, mode="url")
    try:
        assert_public_http_url(url)
    except UnsafeUrlError as exc:
        return f"error: {exc}"
    headers = {
        str(key): _render(str(value), params, mode="raw")
        for key, value in (definition.get("headers") or {}).items()
    }
    # Query values are encoded by httpx; pre-quoting would double-encode.
    query: dict[str, str] = {}
    declared = {
        str(param["name"]): param for param in effective_parameters(definition)
    }
    for key, value in (definition.get("query") or {}).items():
        template = str(value)
        rendered = _render(template, params, mode="raw")
        placeholders = PARAM_PLACEHOLDER.findall(template)
        optional_missing = placeholders and all(
            name not in params and not declared.get(name, {}).get("required", True)
            for name in placeholders
        )
        if rendered == "" and optional_missing:
            continue
        query[str(key)] = rendered
    # Declared parameters that are not referenced in URL/query/headers/body
    # become query params: GET filters work without duplicating `name: {name}`.
    referenced = _referenced_params(definition)
    for name, value in params.items():
        if name in referenced or name in query or value is None:
            continue
        if isinstance(value, bool):
            query[name] = "true" if value else "false"
        else:
            query[name] = str(value)
    for key, value in (query_overrides or {}).items():
        query[str(key)] = str(value)
    body_text: str | None = None
    template = definition.get("body_template")
    if template and (method in _HTTP_METHODS_WITH_BODY or template.strip()):
        body_text = _render(str(template), params, mode="json", param_types=param_types)
        headers.setdefault("Content-Type", str(definition.get("content_type") or "application/json"))

    timeout = float(definition.get("timeout_seconds") or 20)
    full_url = httpx.URL(url, params=query or None)
    if request_info is not None:
        request_info["method"] = method
        request_info["url"] = str(full_url)
    logger.info("custom tool request: {} {}", method, full_url)

    ttl = int(transform.cache_ttl_seconds or 0)
    use_cache = method in {"GET", "HEAD"} and ttl > 0
    key = cache_key(str(definition.get("slug") or ""), method, str(full_url), headers)
    status: int
    text: str
    cached = await get_json(key) if use_cache else None
    if cached is not None:
        status = int(cached.get("status") or 200)
        text = str(cached.get("text") or "")
    else:
        try:
            # No automatic redirects: Location could point at private IPs (SSRF).
            async with httpx.AsyncClient(
                timeout=timeout,
                follow_redirects=False,
                verify=get_settings().egress_verify,
            ) as client:
                response = await client.request(
                    method,
                    full_url,
                    headers=headers or None,
                    content=body_text,
                )
        except Exception as exc:  # noqa: BLE001 - report as tool output
            return f"error: {type(exc).__name__}: {exc}"
        status = response.status_code
        text = response.text or ""
        if use_cache and status == 200 and len(text) <= 5_000_000:
            await set_json(key, {"status": status, "text": text}, ttl)
    if request_info is not None:
        request_info["raw_chars"] = len(text)

    if status >= 400:
        return f"error: HTTP {status}: {text[:1000]}"
    if transform.mode != "table":
        result_text = text
        if truncate:
            result_text = _truncate(result_text, definition)
        return result_text

    try:
        raw = json.loads(text)
    except (TypeError, ValueError) as exc:
        return f"error: response is not JSON: {exc}"
    if view.rag_query:
        return await _shape_rag(
            definition,
            transform,
            view,
            raw,
            text,
            request_info=request_info,
            truncate=truncate,
        )
    try:
        shaped, _stats = shape_response(
            raw, transform, view=view, request_info=request_info
        )
    except (ValueError, TypeError) as exc:
        return f"error: transform failed: {exc}"
    if truncate:
        shaped = _truncate(shaped, definition)
    return shaped


def _truncate(text: str, definition: dict[str, Any]) -> str:
    override = definition.get("max_output_chars")
    limit: int | None = tool_output_max_chars()
    if isinstance(override, int) and not isinstance(override, bool):
        if override == -1:
            limit = None
        elif override > 0:
            limit = override
    if limit is not None and len(text) > limit:
        return text[:limit] + "\n…(truncated)"
    return text


async def _shape_rag(
    definition: dict[str, Any],
    transform: TransformConfig,
    view: ViewArgs,
    raw: Any,
    raw_text: str,
    *,
    request_info: dict[str, Any] | None,
    truncate: bool,
) -> str:
    # Imported lazily to keep the pure transform module independent of embeddings.
    from app.agents.embeddings import EmbeddingsError, retrieve

    table = flatten(raw, transform)
    table = apply_filters(table, transform, view.filters)
    if view.agg_op:
        table = apply_aggregation(
            table, transform, view.agg_group_by, view.agg_metric, view.agg_op
        )
    groups: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for row in table.rows[: transform.rag.max_chunks]:
        groups.setdefault(tuple(row.get(c, "") for c in transform.rag.group_by), []).append(row)
    chunks: list[str] = []
    metadata: list[dict[str, str]] = []
    for key, rows in groups.items():
        meta = dict(zip(transform.rag.group_by, key, strict=False))
        metadata.append(meta)
        header = "\t".join(table.columns)
        body = "\n".join(
            "\t".join(row.get(column, "") for column in table.columns) for row in rows
        )
        dict_block = "\n".join(
            f"{column}: {code}={table.dictionary.get(column, {}).get(code, '')}"
            for column in transform.rag.group_by
            for code in [meta.get(column, "")]
            if code
        )
        chunks.append("\n".join(part for part in (dict_block, header, body) if part))
    try:
        results = await retrieve(
            chunks,
            view.rag_query or "",
            cache_key=f"rag:{definition.get('slug') or ''}:{hashlib.sha256(raw_text.encode('utf-8')).hexdigest()}",
            top_k=transform.rag.top_k,
            max_chunks=transform.rag.max_chunks,
            ttl=transform.cache_ttl_seconds,
        )
    except EmbeddingsError as exc:
        return f"error: embeddings: {exc}"
    # Import here to avoid a cycle with table_transform's renderer.
    from app.agents.table_transform import render_rag

    output, stats = render_rag(
        [(score, chunks[index], metadata[index]) for index, score in results],
        total=len(chunks),
        max_chars=transform.max_chars,
    )
    if request_info is not None:
        request_info["shape"] = {
            "rows": stats.rows,
            "total_rows": stats.total_rows,
            "chars": stats.chars,
            "est_tokens": stats.est_tokens,
            "truncated": stats.truncated,
        }
    return output


def build_tool(definition: dict[str, Any]) -> StructuredTool:
    slug = str(definition["slug"])
    parameters = effective_parameters(definition)
    try:
        transform = (
            TransformConfig(**definition["transform"])
            if definition.get("transform")
            else TransformConfig()
        )
    except ValueError:
        transform = TransformConfig()
    declared = {str(param["name"]) for param in parameters}
    parameters.extend(
        item for item in view_arg_schema(transform) if item["name"] not in declared
    )
    description = str(definition.get("description") or definition.get("name") or slug)
    extra = describe_transform(transform)
    if extra:
        description = f"{description}\n\n{extra}"

    async def _run(**kwargs: Any) -> str:
        return await invoke(definition, kwargs, truncate=False)

    # JSON Schema (not a Pydantic model): a field literally named ``from`` is
    # absent from the generated Python __init__ signature, and LangChain would
    # silently drop it from the schema shown to the LLM. A raw dict schema is
    # passed through as-is; ``_run(**kwargs)`` still receives the values.
    return StructuredTool.from_function(
        coroutine=_run,
        name=slug,
        description=description,
        args_schema=json_schema(parameters),
    )
