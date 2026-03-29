"""Tests for agenteval.core.tool_checker — tool matching logic."""

from agenteval.core.tool_checker import ToolChecker
from agenteval.models import ExecutionRecord, TestCase, ToolCall, Turn


def _make_case(expected_tools=None) -> TestCase:
    return TestCase(
        id="test_001",
        dimension="test",
        name="test case",
        turns=[Turn(role="user", content="hi")],
        expected_tools=expected_tools,
    )


def _make_record(tool_names: list) -> ExecutionRecord:
    return ExecutionRecord(
        case_id="test_001",
        dimension="test",
        session_id="sess-1",
        status="success",
        all_tool_calls=[ToolCall(name=n, arguments={}) for n in tool_names],
    )


class TestToolChecker:
    def test_no_expected_tools_returns_none(self):
        case = _make_case(expected_tools=None)
        record = _make_record(["get_price"])
        assert ToolChecker.check(case, record) is None

    def test_empty_expected_tools_returns_none(self):
        case = _make_case(expected_tools=[])
        record = _make_record(["get_price"])
        assert ToolChecker.check(case, record) is None

    def test_all_matched(self):
        case = _make_case(expected_tools=["get_price", "place_order"])
        record = _make_record(["get_price", "place_order"])
        result = ToolChecker.check(case, record)
        assert set(result.matched) == {"get_price", "place_order"}
        assert result.missing == []
        assert result.unexpected == []

    def test_some_missing(self):
        case = _make_case(expected_tools=["get_price", "place_order"])
        record = _make_record(["get_price"])
        result = ToolChecker.check(case, record)
        assert set(result.matched) == {"get_price"}
        assert result.missing == ["place_order"]

    def test_unexpected_tools(self):
        case = _make_case(expected_tools=["get_price"])
        record = _make_record(["get_price", "cancel_order"])
        result = ToolChecker.check(case, record)
        assert set(result.matched) == {"get_price"}
        assert result.unexpected == ["cancel_order"]

    def test_no_overlap(self):
        case = _make_case(expected_tools=["get_price"])
        record = _make_record(["place_order"])
        result = ToolChecker.check(case, record)
        assert result.matched == []
        assert result.missing == ["get_price"]
        assert result.unexpected == ["place_order"]

    def test_actual_empty(self):
        case = _make_case(expected_tools=["get_price"])
        record = _make_record([])
        result = ToolChecker.check(case, record)
        assert result.matched == []
        assert result.missing == ["get_price"]
        assert result.unexpected == []

    def test_preserves_original_lists(self):
        """expected and actual in result should reflect original input lists."""
        case = _make_case(expected_tools=["a", "b"])
        record = _make_record(["b", "c"])
        result = ToolChecker.check(case, record)
        assert result.expected == ["a", "b"]
        assert result.actual == ["b", "c"]
