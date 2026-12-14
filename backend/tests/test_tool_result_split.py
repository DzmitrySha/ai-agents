"""Tool result split and read_run_fragment integration."""

from __future__ import annotations

import json

import pytest

from app.runtime.tool_result import cap_event_payload, split_tool_result


def test_split_under_budget():
    split = split_tool_result("hello", 100)
    assert split.truncated_for_model is False
    assert split.full == "hello"
    assert split.preview == "hello"


def test_split_over_budget():
    text = "x" * 100
    split = split_tool_result(text, 20)
    assert split.truncated_for_model is True
    assert len(split.preview) > 20
    assert split.full == text


def test_cap_event_payload():
    assert cap_event_payload("abc", 10) == "abc"
    long = "y" * 50
    capped = cap_event_payload(long, 10)
    assert len(capped) == 10 + len("\n…(truncated)")
    assert capped.endswith("(truncated)")


def test_tool_result_event_shape():
    from app.agents.execution import _tool_result_event
    from app.runtime.tool_result import split_tool_result

    full = "a" * 100
    split = split_tool_result(full, 10)
    event = _tool_result_event("demo", split, event_cap=50_000, model_line=split.preview)
    assert event["output"] == full
    assert event["output_truncated_for_model"] is True
    assert event["output_chars_total"] == 100