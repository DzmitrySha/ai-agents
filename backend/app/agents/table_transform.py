"""Flatten arbitrary JSON into a compact table for the model.

Pure module: no FastAPI, DB, httpx or app-specific imports.  The same engine is
used by the custom-tool runtime, the editor preview and (later) other projects.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

AggOp = Literal["sum", "avg", "count", "min", "max"]
Column = str
_COLUMN_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
_INT_RE = re.compile(r"^-?\d+$")
MAX_NODES = 100_000


class TransformError(ValueError):
    """Invalid transform configuration or unshapeable payload."""


class LevelRule(BaseModel):
    array_key: str | None = None
    map_key_as: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    dict_fields: dict[str, str] = Field(default_factory=dict)
    recursive: bool = False
    children_key: str = "children"
    leaf_only: bool = False

    @model_validator(mode="after")
    def _validate_rule(self) -> "LevelRule":
        if self.children_key and not _COLUMN_RE.match(self.children_key):
            raise ValueError(f"invalid children_key: {self.children_key}")
        if self.leaf_only and not self.recursive:
            raise ValueError("leaf_only requires recursive=True")
        for name in (*self.fields, *self.dict_fields):
            if not _COLUMN_RE.match(name):
                raise ValueError(f"invalid column name: {name}")
        if self.map_key_as and not _COLUMN_RE.match(self.map_key_as):
            raise ValueError(f"invalid map_key_as: {self.map_key_as}")
        return self


class RagSpec(BaseModel):
    enabled: bool = False
    group_by: list[str] = Field(default_factory=list)
    top_k: int = Field(default=8, ge=1, le=30)
    max_chunks: int = Field(default=5000, ge=1, le=20_000)


class TransformConfig(BaseModel):
    mode: Literal["raw", "table"] = "raw"
    format: Literal["tsv", "csv"] = "tsv"
    levels: list[LevelRule] = Field(default_factory=list)
    max_rows: int = Field(default=2000, ge=1, le=10_000)
    max_chars: int = Field(default=40_000, ge=1000, le=500_000)
    dictionary: bool = True
    filter_columns: list[str] = Field(default_factory=list)
    agg_group_by: list[str] = Field(default_factory=list)
    agg_metrics: list[str] = Field(default_factory=list)
    cache_ttl_seconds: int = Field(default=300, ge=0, le=86_400)
    rag: RagSpec = Field(default_factory=RagSpec)

    @model_validator(mode="after")
    def _validate_config(self) -> "TransformConfig":
        if self.mode != "table":
            return self
        if not self.levels:
            raise ValueError("table mode requires at least one level")
        seen: set[str] = set()
        available: set[str] = set()
        for rule in self.levels:
            if rule.map_key_as:
                if rule.map_key_as in seen:
                    raise ValueError(f"duplicate column: {rule.map_key_as}")
                seen.add(rule.map_key_as)
                available.add(rule.map_key_as)
            for name in rule.fields:
                if name in seen:
                    raise ValueError(f"duplicate column: {name}")
                seen.add(name)
                available.add(name)
            missing = set(rule.dict_fields) - available
            if missing:
                raise ValueError(
                    f"dictionary columns are not defined: {', '.join(sorted(missing))}"
                )
        for name in (
            *self.filter_columns,
            *self.agg_group_by,
            *self.agg_metrics,
            *self.rag.group_by,
        ):
            if not _COLUMN_RE.match(name):
                raise ValueError(f"invalid column name: {name}")
            if name not in available:
                raise ValueError(f"unknown column: {name}")
        if self.rag.enabled:
            if not self.rag.group_by:
                raise ValueError("rag.group_by is required when rag is enabled")
        return self


@dataclass
class TableData:
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, str]] = field(default_factory=list)
    dictionary: dict[str, dict[str, str]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    aggregation: tuple[AggOp, list[str]] | None = None


@dataclass
class ShapeStats:
    rows: int
    total_rows: int
    chars: int
    est_tokens: int
    truncated: bool


@dataclass
class ViewArgs:
    filters: dict[str, str] = field(default_factory=dict)
    agg_group_by: list[str] = field(default_factory=list)
    agg_metric: str | None = None
    agg_op: AggOp | None = None
    rag_query: str | None = None


def _sanitize(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()


def _path(value: Any, path: str | None) -> Any:
    if not path:
        return value
    current = value
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def _config_columns(config: TransformConfig) -> list[str]:
    columns: list[str] = []
    for rule in config.levels:
        if rule.map_key_as:
            columns.append(rule.map_key_as)
        columns.extend(rule.fields)
    return columns


def _value_type(values: list[str]) -> str:
    nonempty = [value for value in values if value != ""]
    if not nonempty:
        return "str"
    if all(_INT_RE.match(value) for value in nonempty):
        return "int"
    try:
        for value in nonempty:
            float(value.replace(",", "."))
    except ValueError:
        return "str"
    return "float"


def flatten(raw: Any, config: TransformConfig) -> TableData:
    """Walk ``config.levels`` and produce flat rows plus a code dictionary."""
    columns = _config_columns(config)
    table = TableData(columns=columns)
    if config.mode != "table":
        return table
    if not isinstance(raw, (dict, list)):
        table.errors.append("response root is not a JSON object/array")
        return table

    nodes = 0

    def add_row(row: dict[str, str]) -> None:
        table.rows.append({column: row.get(column, "") for column in columns})

    def process_item(
        item: Any,
        rule: LevelRule,
        level_idx: int,
        inherited: dict[str, str],
        map_key: str | None,
    ) -> None:
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            table.errors.append(f"max nodes ({MAX_NODES}) reached")
            return
        if not isinstance(item, dict):
            table.errors.append(f"level {level_idx}: item is not an object")
            return
        current = dict(inherited)
        if map_key is not None and rule.map_key_as:
            current[rule.map_key_as] = _sanitize(map_key)
        for column, path in rule.fields.items():
            current[column] = _sanitize(_path(item, path))
        for code_column, desc_path in rule.dict_fields.items():
            code = current.get(code_column, "")
            description = _sanitize(_path(item, desc_path))
            if code and description:
                table.dictionary.setdefault(code_column, {})[code] = description

        children = item.get(rule.children_key) if rule.recursive else None
        if rule.recursive and isinstance(children, list) and children:
            if rule.leaf_only:
                for child in children:
                    process_item(child, rule, level_idx, current, None)
                return
            if level_idx + 1 < len(config.levels):
                walk(item, level_idx + 1, current)
            else:
                add_row(current)
            for child in children:
                process_item(child, rule, level_idx, current, None)
            return
        if level_idx + 1 < len(config.levels):
            walk(item, level_idx + 1, current)
        else:
            add_row(current)

    def walk(node: Any, level_idx: int, inherited: dict[str, str]) -> None:
        nonlocal nodes
        if level_idx >= len(config.levels):
            add_row(inherited)
            return
        rule = config.levels[level_idx]
        raw_items = node if rule.array_key is None else _path(node, rule.array_key)
        mapped: list[tuple[str | None, Any]] = []
        if isinstance(raw_items, dict):
            if rule.array_key is not None and not rule.map_key_as:
                table.errors.append(
                    f"level {level_idx}: object at {rule.array_key!r} needs map_key_as"
                )
                return
            if rule.array_key is None:
                mapped = [(None, raw_items)]
            else:
                mapped = [(str(key), value) for key, value in raw_items.items()]
        elif isinstance(raw_items, list):
            mapped = [(None, value) for value in raw_items]
        elif raw_items is None:
            mapped = []
        else:
            mapped = [(None, raw_items)]

        for map_key, item in mapped:
            process_item(item, rule, level_idx, inherited, map_key)

    walk(raw, 0, {})
    return table


def apply_filters(
    table: TableData, config: TransformConfig, filters: dict[str, str]
) -> TableData:
    selected = {
        key: str(value).strip()
        for key, value in filters.items()
        if key in config.filter_columns and value is not None and str(value).strip()
    }
    if not selected:
        return table
    rows = [
        row
        for row in table.rows
        if all(
            any(
                option.casefold() in str(row.get(key, "")).casefold()
                for option in (part.strip() for part in value.split("|"))
                if option
            )
            for key, value in selected.items()
        )
    ]
    used: dict[str, set[str]] = {}
    for row in rows:
        for column, mapping in table.dictionary.items():
            code = row.get(column)
            if code:
                used.setdefault(column, set()).add(code)
    dictionary = {
        column: {code: name for code, name in mapping.items() if code in used.get(column, set())}
        for column, mapping in table.dictionary.items()
    }
    dictionary = {column: mapping for column, mapping in dictionary.items() if mapping}
    return TableData(
        columns=table.columns,
        rows=rows,
        dictionary=dictionary,
        errors=table.errors,
        aggregation=table.aggregation,
    )


def _as_float(value: str) -> float | None:
    try:
        return float(value.replace(",", "."))
    except (TypeError, ValueError):
        return None


def apply_aggregation(
    table: TableData,
    config: TransformConfig,
    group_by: list[str],
    metric: str | None,
    op: AggOp,
) -> TableData:
    groups = [column for column in group_by if column]
    bad = [column for column in groups if column not in config.agg_group_by]
    if bad:
        raise TransformError(f"columns are not allowed for grouping: {', '.join(bad)}")
    if op != "count" and (not metric or metric not in config.agg_metrics):
        raise TransformError(f"metric is not allowed: {metric or '(empty)'}")
    result_column = "count" if op == "count" else f"{metric}_{op}"
    columns = [*groups, result_column]
    buckets: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for row in table.rows:
        key = tuple(row.get(column, "") for column in groups)
        buckets.setdefault(key, []).append(row)

    rows: list[dict[str, str]] = []
    used_codes: dict[str, set[str]] = {column: set() for column in groups}
    for key, bucket in buckets.items():
        if op == "count":
            value = len(bucket)
        else:
            numbers = [
                number
                for row in bucket
                if (number := _as_float(str(row.get(metric or "", "")))) is not None
            ]
            if not numbers:
                value = 0.0
            elif op == "sum":
                value = sum(numbers)
            elif op == "avg":
                value = sum(numbers) / len(numbers)
            elif op == "min":
                value = min(numbers)
            else:
                value = max(numbers)
        row = {column: code for column, code in zip(groups, key, strict=False)}
        row[result_column] = (
            str(value) if op == "count" else f"{float(value):.6g}"
        )
        rows.append(row)
        for column, code in row.items():
            if column in used_codes:
                used_codes[column].add(code)

    dictionary: dict[str, dict[str, str]] = {}
    for column, codes in used_codes.items():
        source = table.dictionary.get(column) or {}
        dictionary[column] = {code: source[code] for code in source if code in codes}
    return TableData(
        columns=columns,
        rows=rows,
        dictionary=dictionary,
        errors=table.errors,
        aggregation=(op, groups),
    )


def _render_rows(
    columns: list[str], rows: list[dict[str, str]], fmt: str
) -> list[str]:
    if not rows:
        return []
    output = io.StringIO()
    if fmt == "csv":
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(column, "") for column in columns])
    else:
        output.write("\t".join(columns) + "\n")
        for row in rows:
            output.write("\t".join(row.get(column, "") for column in columns) + "\n")
    return output.getvalue().rstrip("\n").split("\n")


def render_table(
    table: TableData, config: TransformConfig, *, total_rows: int
) -> tuple[str, ShapeStats]:
    """Render fixed blocks; truncate by rows and characters."""
    total = total_rows
    header_rows: list[str] = ["# SCHEMA"]
    types = [
        _value_type([row.get(column, "") for row in table.rows])
        for column in table.columns
    ]
    header_rows.append(
        "\t".join(f"{column}:{type_}" for column, type_ in zip(table.columns, types))
    )
    if config.dictionary and table.dictionary:
        header_rows.append("# DICTIONARY")
        for column, mapping in table.dictionary.items():
            if column not in table.columns or not mapping:
                continue
            header_rows.append(column)
            for code in sorted(mapping):
                header_rows.append(f"{code}\t{_sanitize(mapping[code])}")
    prefix = "\n".join(header_rows)
    data_lines = _render_rows(table.columns, table.rows, config.format)
    selected = 0
    body: list[str] = []
    current_len = len(prefix) + 1
    for line in data_lines[1:] if data_lines else []:
        candidate = current_len + len(line) + 1
        if selected >= config.max_rows:
            break
        if selected > 0 and candidate > config.max_chars:
            break
        body.append(line)
        selected += 1
        current_len = candidate
    header = (
        f"# AGGREGATED {table.aggregation[0]} by {', '.join(table.aggregation[1])}"
        if table.aggregation
        else "# DATA"
    )
    header_line = f"{header} {selected} of {total}"
    chunks = [prefix, header_line]
    if table.columns:
        if config.format == "csv":
            buffer = io.StringIO()
            csv.writer(buffer, lineterminator="\n").writerow(table.columns)
            chunks.append(buffer.getvalue().rstrip("\n"))
        else:
            chunks.append("\t".join(table.columns))
    chunks.extend(body)
    truncated = selected < total
    if truncated:
        chunks.append("# NOTE truncated by max_rows/max_chars")
    text = "\n".join(chunks)
    stats = ShapeStats(
        rows=selected,
        total_rows=total,
        chars=len(text),
        est_tokens=max(1, len(text) // 3),
        truncated=truncated,
    )
    return text, stats


def render_rag(
    results: list[tuple[float, str, dict[str, str]]],
    total: int,
    *,
    max_chars: int,
) -> tuple[str, ShapeStats]:
    lines = [f"# RAG top {len(results)} of {total} chunks"]
    selected = 0
    for score, text, metadata in results:
        line = f"# CHUNK score={score:.4f} " + " ".join(
            f"{key}={value}" for key, value in metadata.items()
        )
        candidate = "\n".join([*lines, line, text])
        if selected > 0 and len(candidate) > max_chars:
            break
        lines.extend([line, text])
        selected += 1
    output = "\n".join(lines)
    stats = ShapeStats(
        rows=selected,
        total_rows=total,
        chars=len(output),
        est_tokens=max(1, len(output) // 3),
        truncated=selected < total,
    )
    return output, stats


def view_arg_schema(config: TransformConfig) -> list[dict[str, Any]]:
    if config.mode != "table":
        return []
    result: list[dict[str, Any]] = []
    for column in config.filter_columns:
        result.append(
            {
                "name": f"filter_{column}",
                "type": "string",
                "description": f"Filter rows where {column} contains the value",
                "required": False,
            }
        )
    if config.agg_group_by or config.agg_metrics:
        result.append(
            {
                "name": "agg_group_by",
                "type": "string",
                "description": (
                    "Comma-separated group columns; allowed: "
                    + ", ".join(config.agg_group_by)
                ),
                "required": False,
            }
        )
        result.append(
            {
                "name": "agg_metric",
                "type": "string",
                "description": (
                    "Metric column to aggregate; allowed: "
                    + ", ".join(config.agg_metrics)
                ),
                "required": False,
                "enum": list(config.agg_metrics),
            }
        )
        result.append(
            {
                "name": "agg_op",
                "type": "string",
                "description": "Aggregation operation",
                "required": False,
                "enum": ["sum", "avg", "count", "min", "max"],
            }
        )
    if config.rag.enabled:
        result.append(
            {
                "name": "rag_query",
                "type": "string",
                "description": "Semantic search query over the table rows",
                "required": False,
            }
        )
    return result


def split_view_args(
    config: TransformConfig, values: dict[str, Any]
) -> tuple[dict[str, Any], ViewArgs]:
    allowed = {item["name"] for item in view_arg_schema(config)}
    if not allowed:
        return dict(values), ViewArgs()
    params: dict[str, Any] = {}
    view = ViewArgs()
    for key, value in values.items():
        if key not in allowed:
            params[key] = value
            continue
        if value is None or str(value).strip() == "":
            continue
        if key.startswith("filter_"):
            view.filters[key[len("filter_") :]] = str(value)
        elif key == "agg_group_by":
            view.agg_group_by = [
                item.strip() for item in str(value).split(",") if item.strip()
            ]
        elif key == "agg_metric":
            view.agg_metric = str(value).strip()
        elif key == "agg_op":
            candidate = str(value).strip()
            if candidate in {"sum", "avg", "count", "min", "max"}:
                view.agg_op = candidate  # type: ignore[assignment]
        elif key == "rag_query":
            view.rag_query = str(value).strip()
    return params, view


def describe_transform(config: TransformConfig) -> str:
    if config.mode != "table":
        return ""
    columns = ", ".join(_config_columns(config))
    lines = [
        f"Returns a {config.format.upper()} table. Columns: {columns}.",
        "The response has # SCHEMA, # DICTIONARY and # DATA blocks; use # DICTIONARY to decode codes.",
    ]
    if config.filter_columns:
        lines.append(
            "Optional filters: "
            + ", ".join(f"filter_{column}" for column in config.filter_columns)
            + "."
        )
    if config.agg_group_by or config.agg_metrics:
        lines.append(
            "Optional aggregation: agg_group_by ("
            + ", ".join(config.agg_group_by)
            + "), agg_metric ("
            + ", ".join(config.agg_metrics)
            + "), agg_op (sum/avg/count/min/max)."
        )
    if config.rag.enabled:
        lines.append("Use rag_query for semantic search over rows.")
    return "\n".join(lines)


def shape_response(
    raw: Any,
    config: TransformConfig,
    *,
    view: ViewArgs,
    request_info: dict[str, Any] | None = None,
) -> tuple[str, ShapeStats]:
    """Flatten, filter and render; RAG is handled by the caller."""
    table = flatten(raw, config)
    table = apply_filters(table, config, view.filters)
    if view.agg_op:
        table = apply_aggregation(
            table, config, view.agg_group_by, view.agg_metric, view.agg_op
        )
    total = len(table.rows)
    text, stats = render_table(table, config, total_rows=total)
    if request_info is not None:
        request_info["shape"] = {
            "rows": stats.rows,
            "total_rows": stats.total_rows,
            "chars": stats.chars,
            "est_tokens": stats.est_tokens,
            "truncated": stats.truncated,
        }
    return text, stats
