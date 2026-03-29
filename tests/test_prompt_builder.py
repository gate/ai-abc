"""Tests for agenteval.core.prompt_builder — prompt section construction."""

import pytest
from unittest.mock import patch, MagicMock

from agenteval.core.prompt_builder import PromptBuilder
from agenteval.models import (
    ExecutionRecord,
    JudgeCriteriaDimension,
    Step,
    TestCase,
    ToolMatchResult,
    Turn,
    TurnExecution,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_case(**overrides) -> TestCase:
    defaults = dict(
        id="cex_001",
        dimension="cex",
        name="Test case",
        turns=[Turn(role="user", content="What is BTC price?")],
    )
    defaults.update(overrides)
    return TestCase(**defaults)


def _make_execution(case_id="cex_001") -> ExecutionRecord:
    return ExecutionRecord(
        case_id=case_id,
        dimension="cex",
        session_id="sess-1",
        status="success",
        turns=[
            TurnExecution(
                turn_index=0,
                user_message="What is BTC price?",
                agent_response="BTC is $100,000",
                duration_ms=500,
                steps=[
                    Step(type="action", name="get_price", content=""),
                    Step(type="observation", name="get_price", content="", result={"price": 100000}),
                    Step(type="final_answer", content="BTC is $100,000"),
                ],
            )
        ],
    )


def _mock_config(lang="en", save_prompt=False):
    """Return a mock config that avoids file I/O."""
    mock_cfg = MagicMock()
    mock_cfg.execution.prompt_language = lang
    mock_cfg.execution.save_prompt = save_prompt
    return mock_cfg


# =============================================================================
# _build_case_info
# =============================================================================


class TestBuildCaseInfo:
    def test_basic_info(self):
        builder = PromptBuilder("20260101_000000")
        # Access internal _s with English strings
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(name="Price Query", description="Check BTC price")
            text = builder._build_case_info(case)
            assert "Price Query" in text
            assert "Check BTC price" in text

    def test_no_description(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(name="Test", description=None)
            text = builder._build_case_info(case)
            assert "Test" in text


# =============================================================================
# _build_expected_outcome
# =============================================================================


class TestBuildExpectedOutcome:
    def test_with_outcome(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(expected_outcome="Should return BTC price")
            text = builder._build_expected_outcome(case)
            assert "Should return BTC price" in text

    def test_missing_outcome(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(expected_outcome=None)
            text = builder._build_expected_outcome(case)
            assert "No reference answer" in text


# =============================================================================
# _build_tool_match
# =============================================================================


class TestBuildToolMatch:
    def test_tool_match_section(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            match = ToolMatchResult(
                expected=["get_price"],
                actual=["get_price", "place_order"],
                matched=["get_price"],
                missing=[],
                unexpected=["place_order"],
            )
            text = builder._build_tool_match(match)
            assert "get_price" in text
            assert "place_order" in text
            assert "Missing" in text or "missing" in text.lower()


# =============================================================================
# _build_judge_criteria
# =============================================================================


class TestBuildJudgeCriteria:
    def test_with_criteria(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(
                judge_criteria=[
                    JudgeCriteriaDimension(
                        name="accuracy", weight=60, **{"pass": "Correct", "fail": "Wrong"}
                    ),
                    JudgeCriteriaDimension(
                        name="completeness",
                        weight=40,
                        partial="Partially complete",
                        **{"pass": "Full", "fail": "Missing"},
                    ),
                ]
            )
            text = builder._build_judge_criteria(case)
            assert "accuracy" in text
            assert "60%" in text
            assert "completeness" in text
            assert "Partially complete" in text

    def test_no_criteria(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(judge_criteria=None)
            text = builder._build_judge_criteria(case)
            assert "No scoring criteria" in text or "holistically" in text


# =============================================================================
# _build_execution_record
# =============================================================================


class TestBuildExecutionRecord:
    def test_contains_agent_response(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            record = _make_execution()
            text = builder._build_execution_record(record)
            assert "BTC is $100,000" in text
            assert "json" in text  # fenced code block

    def test_excluded_fields_not_in_output(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            record = _make_execution()
            text = builder._build_execution_record(record)
            assert "duration_ms" not in text


# =============================================================================
# _clean_turns
# =============================================================================


class TestCleanTurns:
    def test_removes_excluded_fields(self):
        builder = PromptBuilder("20260101_000000")
        record = _make_execution()
        cleaned = builder._clean_turns(record.turns)
        for turn in cleaned:
            assert "tool_calls" not in turn
            assert "duration_ms" not in turn
            for step in turn.get("steps", []):
                assert "timestamp" not in step


# =============================================================================
# _build_output_instructions
# =============================================================================


class TestBuildOutputInstructions:
    def test_with_criteria_generates_json_template(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(
                judge_criteria=[
                    JudgeCriteriaDimension(
                        name="accuracy", weight=100, **{"pass": "ok", "fail": "bad"}
                    )
                ]
            )
            text = builder._build_output_instructions(case)
            assert "accuracy" in text
            assert "dimensions" in text
            assert "json" in text.lower()

    def test_without_criteria(self):
        builder = PromptBuilder("20260101_000000")
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en")):
            case = _make_case(judge_criteria=None)
            text = builder._build_output_instructions(case)
            assert "holistically" in text or "score" in text.lower()


# =============================================================================
# build (integration — no file I/O)
# =============================================================================


class TestBuild:
    @pytest.mark.asyncio
    async def test_full_prompt_build(self):
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en", save_prompt=False)):
            builder = PromptBuilder("20260101_000000")
            case = _make_case(
                expected_outcome="Should return price",
                judge_criteria=[
                    JudgeCriteriaDimension(
                        name="accuracy", weight=100, **{"pass": "ok", "fail": "bad"}
                    )
                ],
            )
            record = _make_execution()
            prompt = await builder.build(case, record)

            assert "scoring expert" in prompt.system_message.lower() or "AgentEval" in prompt.system_message
            assert "accuracy" in prompt.user_message
            assert "Should return price" in prompt.user_message
            assert "BTC is $100,000" in prompt.user_message

    @pytest.mark.asyncio
    async def test_zh_language(self):
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("zh", save_prompt=False)):
            builder = PromptBuilder("20260101_000000")
            case = _make_case()
            record = _make_execution()
            prompt = await builder.build(case, record)
            assert "评分专家" in prompt.system_message

    @pytest.mark.asyncio
    async def test_with_tool_match(self):
        with patch("agenteval.core.prompt_builder.get_config", return_value=_mock_config("en", save_prompt=False)):
            builder = PromptBuilder("20260101_000000")
            case = _make_case()
            record = _make_execution()
            match = ToolMatchResult(
                expected=["get_price"],
                actual=["get_price"],
                matched=["get_price"],
                missing=[],
                unexpected=[],
            )
            prompt = await builder.build(case, record, tool_match=match)
            assert "get_price" in prompt.user_message
            assert "Tool Match" in prompt.user_message or "Tool" in prompt.user_message
