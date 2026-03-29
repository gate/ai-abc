"""Tests for agenteval.adapters.sse.gate_dex_adapter — DEX event parsing & unwrapping."""

import pytest

from agenteval.adapters.sse.gate_dex_adapter import GateDexAdapter
from agenteval.models import SseEvent


@pytest.fixture
def adapter():
    a = GateDexAdapter()
    a.reset()
    return a


# =============================================================================
# _unwrap_event
# =============================================================================

class TestUnwrapEvent:
    def test_nested_data_envelope(self, adapter):
        """Standard GateDex envelope: data.data.event."""
        raw = SseEvent(
            event_type="message",
            data={"data": {"event": "text", "content": "hello"}},
        )
        result = adapter._unwrap_event(raw)
        assert result.event_type == "text"
        assert result.data == {"content": "hello"}

    def test_flat_event_field(self, adapter):
        """Flat shape: data.event."""
        raw = SseEvent(
            event_type="message",
            data={"event": "done", "extra": 1},
        )
        result = adapter._unwrap_event(raw)
        assert result.event_type == "done"
        assert result.data == {"extra": 1}

    def test_no_event_field_passthrough(self, adapter):
        """If no event field found, pass through unchanged."""
        raw = SseEvent(event_type="message", data={"foo": "bar"})
        result = adapter._unwrap_event(raw)
        assert result.event_type == "message"
        assert result.data == {"foo": "bar"}


# =============================================================================
# on_event
# =============================================================================

class TestOnEvent:
    def test_text_event(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "hi"}))
        assert adapter.text_buffer == "hi"

    def test_message_event_with_answer(self, adapter):
        adapter.on_event(SseEvent(event_type="message", data={"answer": "resp"}))
        assert adapter.text_buffer == "resp"

    def test_think_event(self, adapter):
        adapter.on_event(SseEvent(event_type="think", data={"message": "thinking..."}))
        assert len(adapter.steps) == 1
        assert adapter.steps[0].type == "thought"

    def test_tool_call_event(self, adapter):
        adapter.on_event(SseEvent(
            event_type="tool_call",
            data={"tool_name": "swap", "tool_args": {"amount": 1}},
        ))
        assert len(adapter.tool_calls) == 1
        assert adapter.tool_calls[0].name == "swap"
        assert adapter.tool_calls[0].arguments == {"amount": 1}

    def test_tool_call_alt_field_names(self, adapter):
        """Supports both tool_name/tool_args and tool/args."""
        adapter.on_event(SseEvent(
            event_type="tool_call",
            data={"tool": "get_price", "args": {"sym": "ETH"}},
        ))
        assert adapter.tool_calls[0].name == "get_price"

    def test_tool_result_updates_last_call(self, adapter):
        adapter.on_event(SseEvent(
            event_type="tool_call", data={"tool": "get_price", "args": {}},
        ))
        adapter.on_event(SseEvent(
            event_type="tool_result",
            data={"tool": "get_price", "result": {"price": 50}},
        ))
        assert adapter.tool_calls[0].result == {"price": 50}

    def test_tool_result_list_takes_first(self, adapter):
        adapter.on_event(SseEvent(
            event_type="tool_call", data={"tool": "search", "args": {}},
        ))
        adapter.on_event(SseEvent(
            event_type="tool_result",
            data={"tool": "search", "results": [{"a": 1}, {"b": 2}]},
        ))
        assert adapter.tool_calls[0].result == {"a": 1}

    def test_done_flushes(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "ans"}))
        adapter.on_event(SseEvent(event_type="done", data={}))
        final = [s for s in adapter.steps if s.type == "final_answer"]
        assert len(final) == 1
        assert final[0].content == "ans"

    def test_workflow_finished_also_flushes(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "x"}))
        adapter.on_event(SseEvent(event_type="workflow_finished", data={}))
        final = [s for s in adapter.steps if s.type == "final_answer"]
        assert len(final) == 1

    def test_debug_tool_call(self, adapter):
        adapter.on_event(SseEvent(
            event_type="debug",
            data={"debug_type": "tool_call", "debug_data": {"tool": "swap", "args": {"a": 1}}},
        ))
        assert len(adapter.tool_calls) == 1
        assert adapter.tool_calls[0].name == "swap"

    def test_debug_tool_result(self, adapter):
        adapter.on_event(SseEvent(
            event_type="debug",
            data={"debug_type": "tool_call", "debug_data": {"tool": "swap", "args": {}}},
        ))
        adapter.on_event(SseEvent(
            event_type="debug",
            data={"debug_type": "tool_result", "debug_data": {"tool": "swap", "result": {"ok": True}}},
        ))
        assert adapter.tool_calls[0].result == {"ok": True}

    def test_error_event(self, adapter):
        adapter.on_event(SseEvent(event_type="error", data={"message": "bad request"}))
        assert any("Error" in s.content for s in adapter.steps)


# =============================================================================
# _summarize_tool_result
# =============================================================================

class TestSummarizeToolResult:
    def test_skill_content_summarized(self, adapter):
        result = adapter._summarize_tool_result({
            "skill_content": "---\nname: swap_token\n---\nSome doc",
        })
        assert result == {"skill_name": "swap_token"}

    def test_card_type_summarized(self, adapter):
        result = adapter._summarize_tool_result({
            "type": "card",
            "card_type": "quote",
            "card_summary": "BTC quote",
            "card_data": {"lots": "of", "data": "here"},
        })
        assert result["type"] == "card"
        assert "card_data" not in result

    def test_api_data_list_summarized(self, adapter):
        result = adapter._summarize_tool_result({
            "type": "chain_list",
            "api_data": [{"id": 1}, {"id": 2}, {"id": 3}],
        })
        assert "3 items" in result["note"]

    def test_api_data_dict_with_tokens(self, adapter):
        result = adapter._summarize_tool_result({
            "type": "search",
            "api_data": {"tokens": [{"name": "BTC"}, {"name": "ETH"}]},
        })
        assert "2 token" in result["note"]

    def test_passthrough_for_simple_result(self, adapter):
        result = adapter._summarize_tool_result({"price": 100})
        assert result == {"price": 100}

    def test_non_dict_passthrough(self, adapter):
        assert adapter._summarize_tool_result("simple") == "simple"
        assert adapter._summarize_tool_result(42) == 42


# =============================================================================
# build_response / reset
# =============================================================================

class TestBuildAndReset:
    def test_build_response(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "ok"}))
        adapter.on_event(SseEvent(event_type="done", data={}))
        resp = adapter.build_response()
        assert resp.content == "ok"

    def test_reset(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "x"}))
        adapter.on_event(SseEvent(
            event_type="tool_call", data={"tool": "t", "args": {}},
        ))
        adapter.reset()
        assert adapter.text_buffer == ""
        assert adapter.tool_calls == []
        assert adapter.steps == []
