"""Tests for agenteval.core.session_manager — adapter setup and case execution."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from agenteval.config.config_loader import AgentConfig, ConfigManager
from agenteval.core.session_manager import SessionManager
from agenteval.models import AgentResponse, Step, TestCase, ToolCall, Turn


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_config_manager(parser="gateai", session_mode="body", timeout=120) -> ConfigManager:
    """Build a ConfigManager with the agent section populated."""
    ConfigManager._instance = None
    mgr = ConfigManager()
    mgr.agent = AgentConfig(
        url="http://localhost:8000/chat",
        parser=parser,
        api_key="test-key",
        session_mode=session_mode,
        session_field="conversation_id",
        timeout=timeout,
    )
    mgr.execution = MagicMock()
    mgr.execution.timeout_per_case = 300
    mgr.execution.save_execution = False  # skip file I/O in tests
    return mgr


def _make_case(turns=None) -> TestCase:
    if turns is None:
        turns = [Turn(role="user", content="What is BTC price?")]
    return TestCase(
        id="cex_001",
        dimension="cex",
        name="Test case",
        turns=turns,
    )


@pytest.fixture(autouse=True)
def reset_singleton():
    ConfigManager._instance = None
    yield
    ConfigManager._instance = None


# =============================================================================
# _setup_adapter
# =============================================================================


class TestSetupAdapter:
    def test_gateai_adapter_loaded(self):
        mgr = _make_config_manager(parser="gateai")
        sm = SessionManager(mgr, "20260101_000000")
        assert sm.adapter is not None
        assert sm.client is not None
        assert "GateAI" in type(sm.adapter).__name__

    def test_gate_dex_adapter_loaded(self):
        mgr = _make_config_manager(parser="gate_dex")
        sm = SessionManager(mgr, "20260101_000000")
        assert "GateDex" in type(sm.adapter).__name__

    def test_unknown_adapter_raises(self):
        mgr = _make_config_manager(parser="nonexistent_adapter")
        with pytest.raises(ValueError, match="Unknown adapter"):
            SessionManager(mgr, "20260101_000000")

    def test_ws_adapter_requires_ws_path_mode(self):
        mgr = _make_config_manager(parser="gateclaw_ws", session_mode="body")
        # gateclaw_ws is a WS adapter, but session_mode is "body" → should raise
        # First it needs the module to be importable
        with pytest.raises(ValueError):
            SessionManager(mgr, "20260101_000000")


# =============================================================================
# execute_case — with mocked client
# =============================================================================


class TestExecuteCase:
    @pytest.mark.asyncio
    async def test_successful_execution(self):
        mgr = _make_config_manager()
        sm = SessionManager(mgr, "20260101_000000")

        # Mock adapter.get_session_id
        sm.adapter.get_session_id = AsyncMock(return_value="sess-123")

        # Mock client.send_turn
        sm.client.send_turn = AsyncMock(return_value=AgentResponse(
            content="BTC is $100k",
            latency_ms=200,
            tool_calls=[ToolCall(name="get_price", arguments={"symbol": "BTC"})],
            intermediate_steps=[
                Step(type="action", name="get_price", content=""),
                Step(type="final_answer", content="BTC is $100k"),
            ],
        ))

        case = _make_case()
        record = await sm.execute_case(case)

        assert record.status == "success"
        assert record.session_id == "sess-123"
        assert len(record.turns) == 1
        assert record.turns[0].agent_response == "BTC is $100k"
        assert len(record.all_tool_calls) == 1
        assert record.all_tool_calls[0].name == "get_price"

    @pytest.mark.asyncio
    async def test_multi_turn_execution(self):
        mgr = _make_config_manager()
        sm = SessionManager(mgr, "20260101_000000")
        sm.adapter.get_session_id = AsyncMock(return_value="sess-456")

        responses = [
            AgentResponse(content="BTC is $100k", latency_ms=100),
            AgentResponse(content="ETH is $3k", latency_ms=150),
        ]
        sm.client.send_turn = AsyncMock(side_effect=responses)

        case = _make_case(turns=[
            Turn(role="user", content="What is BTC price?"),
            Turn(role="user", content="What is ETH price?"),
        ])
        record = await sm.execute_case(case)

        assert record.status == "success"
        assert len(record.turns) == 2
        assert record.turns[0].agent_response == "BTC is $100k"
        assert record.turns[1].agent_response == "ETH is $3k"

    @pytest.mark.asyncio
    async def test_agent_error_propagates(self):
        mgr = _make_config_manager()
        sm = SessionManager(mgr, "20260101_000000")
        sm.adapter.get_session_id = AsyncMock(return_value="sess-err")

        # Agent returns an error
        sm.client.send_turn = AsyncMock(return_value=AgentResponse(
            content="", error="Connection refused", latency_ms=50,
        ))

        case = _make_case()
        record = await sm.execute_case(case)

        # The exception from _execute_turn is caught and recorded as error
        assert record.status == "error"
        assert "Connection refused" in record.error_info

    @pytest.mark.asyncio
    async def test_timeout_recorded(self):
        mgr = _make_config_manager()
        mgr.execution.timeout_per_case = 0  # immediate timeout

        sm = SessionManager(mgr, "20260101_000000")
        sm.adapter.get_session_id = AsyncMock(return_value="sess-timeout")

        # Simulate a slow response
        async def slow_turn(*args, **kwargs):
            import asyncio
            await asyncio.sleep(10)
            return AgentResponse(content="late", latency_ms=10000)

        sm.client.send_turn = slow_turn

        case = _make_case()
        record = await sm.execute_case(case)

        assert record.status == "error"
        assert "timed out" in record.error_info

    @pytest.mark.asyncio
    async def test_close_delegates_to_client(self):
        mgr = _make_config_manager()
        sm = SessionManager(mgr, "20260101_000000")
        sm.client.close = AsyncMock()
        await sm.close()
        sm.client.close.assert_awaited_once()
