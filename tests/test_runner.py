"""Tests for agenteval.core.runner — _generate_result logic."""

import pytest
from unittest.mock import MagicMock

from agenteval.config.config_loader import AgentConfig, ConfigManager
from agenteval.core.aggregator import Aggregator
from agenteval.core.runner import Runner
from agenteval.models import JudgeResult, ModelJudgeResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_config_manager() -> ConfigManager:
    ConfigManager._instance = None
    mgr = ConfigManager()
    mgr.agent = AgentConfig(
        url="http://test",
        parser="gateai",
        api_key="key",
        session_mode="body",
        session_field="cid",
        agent_name="TestAgent",
        version_tag="v1",
        model="gpt-test",
    )
    mgr.cases = MagicMock()
    mgr.judge = MagicMock()
    mgr.judge.models = [MagicMock()]
    mgr.execution = MagicMock()
    mgr.execution.timeout_per_case = 300
    return mgr


def _judge_result(score: float) -> JudgeResult:
    return JudgeResult(
        model_results=[ModelJudgeResult(model="m", score=score, feedback="ok")],
        mean_score=score,
        median_score=score,
    )


@pytest.fixture(autouse=True)
def reset_singletons():
    ConfigManager._instance = None
    Aggregator._instance = None
    Aggregator._lock = None
    yield
    ConfigManager._instance = None
    Aggregator._instance = None
    Aggregator._lock = None


# =============================================================================
# _generate_result
# =============================================================================


class TestGenerateResult:
    @pytest.mark.asyncio
    async def test_empty_results(self):
        mgr = _make_config_manager()
        runner = Runner(mgr, max_concurrent=2)
        result = runner._generate_result()

        assert result.agent_name == "TestAgent"
        assert result.version_tag == "v1"
        assert result.model == "gpt-test"
        assert result.overall_score == 0.0
        assert result.summary.total_cases == 0

    @pytest.mark.asyncio
    async def test_with_scored_cases(self):
        mgr = _make_config_manager()
        runner = Runner(mgr, max_concurrent=2)

        # Add results directly to the aggregator
        await runner.aggregator.add_result(
            case_id="c1", dimension="cex", case_name="t1",
            judge_result=_judge_result(0.8), difficulty="L1",
        )
        await runner.aggregator.add_result(
            case_id="c2", dimension="dex", case_name="t2",
            judge_result=_judge_result(0.6), difficulty="L2",
        )

        result = runner._generate_result()

        assert result.summary.total_cases == 2
        assert result.summary.scored_cases == 2
        assert "cex" in result.dimension_scores
        assert "dex" in result.dimension_scores
        # Overall = (0.8 + 0.6) / 2 = 0.7
        assert abs(result.overall_score - 0.7) < 0.01

    @pytest.mark.asyncio
    async def test_with_errors(self):
        mgr = _make_config_manager()
        runner = Runner(mgr, max_concurrent=2)

        await runner.aggregator.add_error(
            case_id="c1", dimension="cex", case_name="fail",
            error_type="execution_error", error_detail="boom",
        )

        result = runner._generate_result()

        assert result.summary.total_cases == 1
        assert result.summary.error_cases == 1
        assert result.errors_summary == {"execution_error": 1}
        assert result.overall_score == 0.0

    @pytest.mark.asyncio
    async def test_mixed_scored_and_errors(self):
        mgr = _make_config_manager()
        runner = Runner(mgr, max_concurrent=2)

        await runner.aggregator.add_result(
            case_id="c1", dimension="cex", case_name="ok",
            judge_result=_judge_result(0.9),
        )
        await runner.aggregator.add_error(
            case_id="c2", dimension="cex", case_name="fail",
            error_type="judge_error", error_detail="timeout",
        )

        result = runner._generate_result()

        assert result.summary.total_cases == 2
        assert result.summary.scored_cases == 1
        assert result.summary.error_cases == 1
        assert result.dimension_scores["cex"].scored_count == 1
        assert result.dimension_scores["cex"].error_count == 1

    @pytest.mark.asyncio
    async def test_missing_agent_fields_default_to_unknown(self):
        mgr = _make_config_manager()
        mgr.agent.agent_name = ""
        mgr.agent.version_tag = ""
        mgr.agent.model = ""
        runner = Runner(mgr, max_concurrent=2)
        result = runner._generate_result()

        # Empty strings are falsy, so they should fall through to "unknown"
        # But the actual check is: `self.config.agent.agent_name if ... else "unknown"`
        # An empty string is falsy, so it goes to "unknown"
        assert result.agent_name == "unknown"
        assert result.version_tag == "unknown"
        assert result.model == "unknown"
