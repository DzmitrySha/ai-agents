"""Pure table-transform engine tests (no HTTP/DB)."""

from __future__ import annotations

import pytest

from app.agents.table_transform import (
    TransformConfig,
    ViewArgs,
    apply_aggregation,
    apply_filters,
    flatten,
    render_table,
    shape_response,
    split_view_args,
)

RAW = [
    {
        "year": 2025,
        "tree": [
            {
                "code": "org-01",
                "name": "Родитель",
                "children": [
                    {
                        "code": "org-02",
                        "name": "Дитя\tс\nпереносом",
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

CONFIG = {
    "mode": "table",
    "format": "tsv",
    "dictionary": True,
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
    "filter_columns": ["year", "org_code", "indicator_code", "period"],
    "agg_group_by": ["year", "org_code", "indicator_code"],
    "agg_metrics": ["fact", "norm"],
}


def test_leaf_only_dict_periods_and_sanitize():
    config = TransformConfig(**CONFIG)
    table = flatten(RAW, config)
    assert [row["org_code"] for row in table.rows] == ["org-02", "org-02"]
    assert [row["period"] for row in table.rows] == ["1", "2"]
    assert table.rows[0]["fact"] == "10.5"
    assert table.dictionary["org_code"]["org-02"] == "Дитя с переносом"
    assert "\t" not in table.dictionary["org_code"]["org-02"]


def test_render_blocks_and_no_rows():
    config = TransformConfig(**CONFIG)
    table = flatten(RAW, config)
    text, stats = render_table(table, config, total_rows=len(table.rows))
    assert text.startswith("# SCHEMA\n")
    assert "# DICTIONARY" in text
    assert "# DATA 2 of 2" in text
    assert "org-02\tДитя с переносом" in text
    assert stats.rows == 2
    assert stats.est_tokens >= 1

    empty = flatten([], config)
    text, stats = render_table(empty, config, total_rows=0)
    assert "# DATA 0 of 0" in text
    assert stats.rows == 0


def test_filters_and_aggregation():
    config = TransformConfig(**CONFIG)
    table = flatten(RAW, config)
    filtered = apply_filters(table, config, {"org_code": "org-02", "period": "1"})
    assert len(filtered.rows) == 1
    assert filtered.dictionary.get("org_code") == {"org-02": "Дитя с переносом"}
    aggregated = apply_aggregation(filtered, config, ["org_code"], "fact", "sum")
    assert aggregated.rows == [{"org_code": "org-02", "fact_sum": "10.5"}]


def test_truncation():
    config = TransformConfig(**{**CONFIG, "max_rows": 1})
    table = flatten(RAW, config)
    text, stats = render_table(table, config, total_rows=len(table.rows))
    assert "# DATA 1 of 2" in text
    assert "# NOTE truncated" in text
    assert stats.truncated is True


def test_view_args_split():
    config = TransformConfig(**{**CONFIG, "rag": {"enabled": True, "group_by": ["org_code"]}})
    params, view = split_view_args(
        config,
        {
            "filter_org_code": "org-02",
            "agg_group_by": "org_code",
            "agg_metric": "fact",
            "agg_op": "sum",
            "rag_query": "потери",
            "declared": "keep",
        },
    )
    assert params == {"declared": "keep"}
    assert view.filters == {"org_code": "org-02"}
    assert view.agg_group_by == ["org_code"]
    assert view.agg_op == "sum"
    assert view.rag_query == "потери"


def test_shape_response_stats():
    config = TransformConfig(**CONFIG)
    text, stats = shape_response(
        RAW, config, view=ViewArgs(), request_info=None
    )
    assert "# DATA 2 of 2" in text
    assert stats.total_rows == 2


def test_invalid_config_rejects_duplicate_and_unknown_columns():
    with pytest.raises(ValueError, match="duplicate column"):
        TransformConfig(
            mode="table",
            levels=[
                {"fields": {"a": "a"}},
                {"fields": {"a": "b"}},
            ],
        )
    with pytest.raises(ValueError, match="unknown column"):
        TransformConfig(
            mode="table",
            levels=[{"fields": {"a": "a"}}],
            filter_columns=["missing"],
        )
    with pytest.raises(ValueError, match="rag.group_by"):
        TransformConfig(
            mode="table",
            levels=[{"fields": {"a": "a"}}],
            rag={"enabled": True, "group_by": []},
        )
