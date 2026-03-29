"""Tests for agenteval.core.aggregator — result aggregation and statistics."""

import pytest

from agenteval.core.aggregator import Aggregator
from agenteval.models import JudgeResult, ModelJudgeResult


@pytest.fixture(autouse=True)
def reset_singleton():
    """Reset the Aggregator singleton before each test."""
    agg = Aggregator()
    agg.reset()
    # Also reset the singleton so tests are isolated
    Aggregator._instance = None
    Aggregator._lock = None
    yield
    Aggregator._instance = None
    Aggregator._lock = None


def _judge_result(score: float) -> JudgeResult:
    return JudgeResult(
        model_results=[
            ModelJudgeResult(model="test-model", score=score, feedback="ok")
        ],
        mean_score=score,
        median_score=score,
    )


class TestAggregator:
    @pytest.mark.asyncio
    async def test_add_result_and_get_results(self):
        agg = Aggregator()
        await agg.add_result(
            case_id="c1",
            dimension="cex",
            case_name="test",
            judge_result=_judge_result(0.8),
            difficulty="L1",
        )
        results = agg.get_results()
        assert len(results) == 1
        assert results[0].id == "c1"
        assert results[0].status == "scored"
        assert results[0].median_score == 0.8

    @pytest.mark.asyncio
    async def test_add_error(self):
        agg = Aggregator()
        await agg.add_error(
            case_id="c2",
            dimension="dex",
            case_name="fail case",
            error_type="execution_error",
            error_detail="timeout",
            difficulty="L2",
        )
        results = agg.get_results()
        assert len(results) == 1
        assert results[0].status == "error"
        assert results[0].error_type == "execution_error"

    @pytest.mark.asyncio
    async def test_calculate_dimension_scores(self):
        agg = Aggregator()
        for score in [0.8, 0.6]:
            await agg.add_result(
                case_id=f"c{score}",
                dimension="cex",
                case_name="test",
                judge_result=_judge_result(score),
            )
        scores = agg.calculate_dimension_scores()
        assert "cex" in scores
        assert scores["cex"].scored_count == 2
        assert scores["cex"].score == 0.7  # mean of 0.8 and 0.6
        assert scores["cex"].min_score == 0.6
        assert scores["cex"].max_score == 0.8

    @pytest.mark.asyncio
    async def test_dimension_scores_with_errors(self):
        agg = Aggregator()
        await agg.add_result(
            case_id="c1",
            dimension="cex",
            case_name="ok",
            judge_result=_judge_result(0.9),
        )
        await agg.add_error(
            case_id="c2",
            dimension="cex",
            case_name="fail",
            error_type="judge_error",
            error_detail="rate limit",
        )
        scores = agg.calculate_dimension_scores()
        assert scores["cex"].scored_count == 1
        assert scores["cex"].error_count == 1

    @pytest.mark.asyncio
    async def test_generate_summary(self):
        agg = Aggregator()
        # 2 scored (one passes >= 0.6, one fails)
        await agg.add_result(
            case_id="c1",
            dimension="cex",
            case_name="pass",
            judge_result=_judge_result(0.8),
            difficulty="L1",
        )
        await agg.add_result(
            case_id="c2",
            dimension="cex",
            case_name="fail",
            judge_result=_judge_result(0.3),
            difficulty="L2",
        )
        await agg.add_error(
            case_id="c3",
            dimension="dex",
            case_name="err",
            error_type="execution_error",
            error_detail="boom",
            difficulty="L1",
        )

        summary = agg.generate_summary()
        assert summary.total_cases == 3
        assert summary.scored_cases == 2
        assert summary.error_cases == 1
        assert summary.pass_rate == 0.5  # 1 out of 2 scored passes

    @pytest.mark.asyncio
    async def test_generate_summary_errors_by_type(self):
        agg = Aggregator()
        await agg.add_error(
            case_id="c1", dimension="cex", case_name="e1",
            error_type="execution_error", error_detail="a",
        )
        await agg.add_error(
            case_id="c2", dimension="cex", case_name="e2",
            error_type="execution_error", error_detail="b",
        )
        await agg.add_error(
            case_id="c3", dimension="cex", case_name="e3",
            error_type="judge_error", error_detail="c",
        )
        summary = agg.generate_summary()
        assert summary.errors_by_type == {"execution_error": 2, "judge_error": 1}

    @pytest.mark.asyncio
    async def test_reset_clears_state(self):
        agg = Aggregator()
        await agg.add_result(
            case_id="c1",
            dimension="cex",
            case_name="test",
            judge_result=_judge_result(0.8),
        )
        agg.reset()
        assert agg.get_results() == []

    @pytest.mark.asyncio
    async def test_get_cases_by_dimension(self):
        agg = Aggregator()
        await agg.add_result(
            case_id="c1", dimension="cex", case_name="a",
            judge_result=_judge_result(0.8),
        )
        await agg.add_result(
            case_id="c2", dimension="dex", case_name="b",
            judge_result=_judge_result(0.7),
        )
        by_dim = agg.get_cases_by_dimension()
        assert set(by_dim.keys()) == {"cex", "dex"}
        assert len(by_dim["cex"]) == 1
        assert len(by_dim["dex"]) == 1

    @pytest.mark.asyncio
    async def test_all_errors_dimension_score_zero(self):
        agg = Aggregator()
        await agg.add_error(
            case_id="c1", dimension="cex", case_name="err",
            error_type="timeout", error_detail="slow",
        )
        scores = agg.calculate_dimension_scores()
        assert scores["cex"].score == 0.0
        assert scores["cex"].scored_count == 0
        assert scores["cex"].error_count == 1
