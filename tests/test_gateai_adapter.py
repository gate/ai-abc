import pytest

from agenteval.adapters.sse.gateai_adapter import GateAIAdapter
from agenteval.config.config_loader import AgentConfig
from agenteval.core.agent_client import SseAgentClient
from agenteval.models import AgentResponse, SseEvent


def build_agent_config(extra_body=None) -> AgentConfig:
    return AgentConfig(
        url="https://example.com/chat",
        parser="gateai",
        api_key="secret",
        session_mode="body",
        session_field="conversation_id",
        extra_body=extra_body or {},
    )


def test_gateai_build_request_uses_query_only_when_extra_body_missing():
    adapter = GateAIAdapter()

    request = adapter.build_request(
        session_id="session-1",
        message="hello",
        config=build_agent_config(),
    )

    assert request.body == {"query": "hello"}


def test_gateai_build_request_merges_extra_body_and_ignores_reserved_keys():
    adapter = GateAIAdapter()
    config = build_agent_config(
        {
            "query": "should-be-ignored",
            "conversation_id": "should-also-be-ignored",
            "think_level": "low",
            "mode": "auto",
            "allowed_skills": ["spot-limit", "futures-place-order"],
        }
    )

    request = adapter.build_request(
        session_id="session-1",
        message="buy sol",
        config=config,
    )

    assert request.body == {
        "query": "buy sol",
        "think_level": "low",
        "mode": "auto",
        "allowed_skills": ["spot-limit", "futures-place-order"],
    }


@pytest.mark.asyncio
async def test_sse_agent_client_injects_session_id_into_body():
    adapter = GateAIAdapter()
    config = build_agent_config({"mode": "auto"})
    client = SseAgentClient(timeout=5)
    captured = {}

    async def fake_send_request(request, adapter):
        captured["request"] = request
        return AgentResponse(content="ok")

    client._client.send_request = fake_send_request

    response = await client.send_turn(
        adapter=adapter,
        config=config,
        run_session_id="session-123",
        message="hi",
        message_id="msg-1",
    )

    assert response.content == "ok"
    assert captured["request"].body == {
        "query": "hi",
        "mode": "auto",
        "conversation_id": "session-123",
    }


# =============================================================================
# on_event — SSE event parsing
# =============================================================================


@pytest.fixture
def adapter():
    a = GateAIAdapter()
    a.reset()
    return a


class TestOnEvent:
    def test_text_event_accumulates(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "Hello "}))
        adapter.on_event(SseEvent(event_type="text", data={"content": "world"}))
        assert adapter.text_buffer == "Hello world"

    def test_done_flushes_to_final_answer(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": "answer"}))
        adapter.on_event(SseEvent(event_type="done", data={}))
        assert any(s.type == "final_answer" for s in adapter.steps)
        assert adapter.text_buffer == ""

    def test_tool_call_recorded(self, adapter):
        adapter.on_event(SseEvent(
            event_type="tool_call",
            data={"tool": "get_price", "args": {"symbol": "BTC"}},
        ))
        assert len(adapter.tool_calls) == 1
        assert adapter.tool_calls[0].name == "get_price"
        assert adapter.tool_calls[0].arguments == {"symbol": "BTC"}

    def test_tool_result_updates_last_call(self, adapter):
        adapter.on_event(SseEvent(
            event_type="tool_call", data={"tool": "get_price", "args": {}},
        ))
        adapter.on_event(SseEvent(
            event_type="tool_result",
            data={"tool": "get_price", "result": {"price": 100}},
        ))
        assert adapter.tool_calls[0].result == {"price": 100}

    def test_reasoning_start_adds_thought(self, adapter):
        adapter.on_event(SseEvent(
            event_type="reasoning_start",
            data={"todos": ["step1", "step2"]},
        ))
        assert len(adapter.steps) == 1
        assert adapter.steps[0].type == "thought"
        assert "step1" in adapter.steps[0].content

    def test_card_event_appended(self, adapter):
        adapter.on_event(SseEvent(
            event_type="card",
            data={"card_type": "quote", "card_data": {"price": 99}},
        ))
        assert "quote" in adapter.card_text_buffer

    def test_text_empty_content_ignored(self, adapter):
        adapter.on_event(SseEvent(event_type="text", data={"content": ""}))
        assert adapter.text_buffer == ""


# =============================================================================
# build_response
# =============================================================================

class TestBuildResponse:
    def test_builds_from_steps(self):
        a = GateAIAdapter()
        a.reset()
        a.on_event(SseEvent(event_type="text", data={"content": "result"}))
        a.on_event(SseEvent(event_type="done", data={}))
        resp = a.build_response()
        assert resp.content == "result"
        assert resp.error is None

    def test_unflushed_buffer_still_included(self):
        """If done event was missed, build_response still flushes."""
        a = GateAIAdapter()
        a.reset()
        a.on_event(SseEvent(event_type="text", data={"content": "late"}))
        resp = a.build_response()
        assert resp.content == "late"


# =============================================================================
# reset
# =============================================================================

class TestAdapterReset:
    def test_reset_clears_all(self):
        a = GateAIAdapter()
        a.on_event(SseEvent(event_type="text", data={"content": "x"}))
        a.on_event(SseEvent(event_type="tool_call", data={"tool": "t", "args": {}}))
        a.reset()
        assert a.text_buffer == ""
        assert a.card_text_buffer == ""
        assert a.tool_calls == []
        assert a.steps == []
