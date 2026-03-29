"""Tests for agenteval.core.judge.clients — scoring, JSON extraction, weight calculation."""

import pytest

from agenteval.core.judge.clients import JudgeClient
from agenteval.models import JudgeCriteriaDimension


# =============================================================================
# _safe_parse_score
# =============================================================================


class TestSafeParseScore:
    """Test the defensive score parser."""

    @pytest.mark.parametrize(
        "raw, expected",
        [
            # Plain numbers
            (0.6, 0.6),
            (1.0, 1.0),
            (0, 0.0),
            (0.0, 0.0),
            (1, 1.0),
            # String numbers
            ("0.75", 0.75),
            ("1.0", 1.0),
            ("0", 0.0),
            # Whitespace
            ("  0.8  ", 0.8),
            # Parenthesized
            ("(0.6)", 0.6),
            ("(0.9)", 0.9),
            # Tagged values
            ("partial=0.6", 0.6),
            ("pass=1.0", 1.0),
            ("fail=0.0", 0.0),
            ("partial = 0.7", 0.7),
            # Parenthesized + tagged
            ("(partial=0.6)", 0.6),
        ],
    )
    def test_normal_values(self, raw, expected):
        assert JudgeClient._safe_parse_score(raw) == expected

    @pytest.mark.parametrize(
        "raw, expected",
        [
            (10.0, 1.0),
            (5, 1.0),
            (-0.5, 0.0),
            (-1, 0.0),
            ("10.0", 1.0),
            ("-0.3", 0.0),
        ],
    )
    def test_out_of_range_clamped(self, raw, expected):
        assert JudgeClient._safe_parse_score(raw) == expected

    def test_unparseable_returns_zero(self):
        assert JudgeClient._safe_parse_score("N/A") == 0.0
        assert JudgeClient._safe_parse_score("") == 0.0
        assert JudgeClient._safe_parse_score("no score") == 0.0

    def test_boundary_exact(self):
        assert JudgeClient._safe_parse_score(0.0) == 0.0
        assert JudgeClient._safe_parse_score(1.0) == 1.0


# =============================================================================
# _extract_json
# =============================================================================


class TestExtractJson:
    """Test JSON extraction from LLM responses."""

    def test_fenced_json_block(self):
        response = 'Here is the result:\n```json\n{"score": 0.8, "feedback": "good"}\n```\nDone.'
        data, raw = JudgeClient._extract_json(response)
        assert data == {"score": 0.8, "feedback": "good"}

    def test_fenced_block_without_lang_tag(self):
        response = 'Result:\n```\n{"score": 0.9}\n```'
        data, raw = JudgeClient._extract_json(response)
        assert data == {"score": 0.9}

    def test_raw_json(self):
        response = '{"score": 0.7, "feedback": "ok"}'
        data, raw = JudgeClient._extract_json(response)
        assert data["score"] == 0.7

    def test_json_with_surrounding_prose(self):
        response = 'I evaluated the result: {"score": 0.5} based on the criteria.'
        data, raw = JudgeClient._extract_json(response)
        assert data["score"] == 0.5

    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="No JSON found"):
            JudgeClient._extract_json("This response has no JSON at all.")

    def test_fenced_block_preferred_over_braces(self):
        """When both fenced and brace-extractable JSON exist, fenced wins."""
        response = (
            'Preamble with {stray braces}\n'
            '```json\n{"correct": true}\n```\n'
            'Postamble with {other braces}'
        )
        data, _ = JudgeClient._extract_json(response)
        assert data == {"correct": True}

    def test_invalid_fenced_falls_back_to_braces(self):
        """If the fenced block is not valid JSON, fall back to brace extraction."""
        response = '```json\nnot valid json\n```\nBut here: {"fallback": 1}'
        data, _ = JudgeClient._extract_json(response)
        assert data == {"fallback": 1}


# =============================================================================
# _calc_total_score
# =============================================================================


class TestCalcTotalScore:
    """Test weighted score calculation."""

    def test_basic_weighted_average(self):
        dims = [
            {"name": "accuracy", "score": 0.8, "weight": 60},
            {"name": "completeness", "score": 0.6, "weight": 40},
        ]
        score = JudgeClient._calc_total_score(dims)
        # (0.8*60 + 0.6*40) / 100 = 0.72
        assert score == 0.72

    def test_criteria_dims_override_weights(self):
        dims = [
            {"name": "accuracy", "score": 0.8, "weight": 50},
            {"name": "completeness", "score": 0.6, "weight": 50},
        ]
        criteria = [
            JudgeCriteriaDimension(
                name="accuracy", weight=70, **{"pass": "good", "fail": "bad"}
            ),
            JudgeCriteriaDimension(
                name="completeness", weight=30, **{"pass": "good", "fail": "bad"}
            ),
        ]
        score = JudgeClient._calc_total_score(dims, criteria)
        # (0.8*70 + 0.6*30) / 100 = 0.74
        assert score == 0.74

    def test_empty_dimensions_returns_zero(self):
        assert JudgeClient._calc_total_score([]) == 0.0

    def test_zero_total_weight_returns_zero(self):
        dims = [{"name": "a", "score": 0.5, "weight": 0}]
        assert JudgeClient._calc_total_score(dims) == 0.0

    def test_weight_written_back_as_round(self):
        dims = [{"name": "a", "score": 0.8, "weight": 33.6}]
        JudgeClient._calc_total_score(dims)
        assert dims[0]["weight"] == 34  # round(33.6) = 34

    def test_score_normalization_in_dims(self):
        """Score strings in dims should be parsed and written back as float."""
        dims = [{"name": "a", "score": "partial=0.7", "weight": 100}]
        score = JudgeClient._calc_total_score(dims)
        assert score == 0.7
        assert dims[0]["score"] == 0.7
