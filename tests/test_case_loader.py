"""Tests for agenteval.core.case_loader — case loading, validation, streaming."""

import pytest

from agenteval.core.case_loader import CaseLoader
from pathlib import Path


VALID_CASE_YAML = """\
cases:
  - id: cex_001
    dimension: cex
    name: "Test case 1"
    difficulty: L1
    turns:
      - role: user
        content: "What is BTC price?"
    expected_outcome: "Should return BTC price"
    expected_tools:
      - get_price
"""

VALID_CASE_WITH_CRITERIA = """\
cases:
  - id: cex_002
    dimension: cex
    name: "Test with criteria"
    difficulty: L2
    turns:
      - role: user
        content: "Buy 1 BTC"
    judge_criteria:
      - name: accuracy
        weight: 60
        pass: "Correct"
        fail: "Wrong"
      - name: completeness
        weight: 40
        pass: "Complete"
        fail: "Incomplete"
"""


# =============================================================================
# Directory mode
# =============================================================================


class TestDirectoryMode:
    @pytest.mark.asyncio
    async def test_load_yaml_files(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        (dim_dir / "cases.yaml").write_text(VALID_CASE_YAML)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 1
        assert cases[0].id == "cex_001"
        assert cases[0].dimension == "cex"

    @pytest.mark.asyncio
    async def test_load_yml_extension(self, tmp_path: Path):
        """Directory mode should also load .yml files."""
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        (dim_dir / "cases.yml").write_text(VALID_CASE_YAML)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 1

    @pytest.mark.asyncio
    async def test_both_yaml_and_yml(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        (dim_dir / "a.yaml").write_text(VALID_CASE_YAML)
        yaml2 = VALID_CASE_YAML.replace("cex_001", "cex_002")
        (dim_dir / "b.yml").write_text(yaml2)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 2

    @pytest.mark.asyncio
    async def test_dimension_filter(self, tmp_path: Path):
        for dim in ("cex", "dex"):
            d = tmp_path / dim
            d.mkdir()
            yaml_content = VALID_CASE_YAML.replace("cex_001", f"{dim}_001").replace(
                "dimension: cex", f"dimension: {dim}"
            )
            (d / "cases.yaml").write_text(yaml_content)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming(dimensions=["cex"])]
        assert len(cases) == 1
        assert cases[0].dimension == "cex"

    @pytest.mark.asyncio
    async def test_missing_directory_raises(self, tmp_path: Path):
        loader = CaseLoader(tmp_path / "nonexistent")
        with pytest.raises(FileNotFoundError):
            async for _ in loader.load_cases_streaming():
                pass

    @pytest.mark.asyncio
    async def test_malformed_yaml_skipped(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        (dim_dir / "bad.yaml").write_text("not: a: valid: yaml: [[[")
        (dim_dir / "good.yaml").write_text(VALID_CASE_YAML)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        # Bad file skipped, good file loaded
        assert len(cases) == 1


# =============================================================================
# Case validation
# =============================================================================


class TestCaseValidation:
    @pytest.mark.asyncio
    async def test_invalid_id_format_skipped(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        bad_id = VALID_CASE_YAML.replace("cex_001", "INVALID")
        (dim_dir / "cases.yaml").write_text(bad_id)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 0

    @pytest.mark.asyncio
    async def test_empty_turns_skipped(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        no_turns = """\
cases:
  - id: cex_001
    dimension: cex
    name: "No turns"
    turns: []
"""
        (dim_dir / "cases.yaml").write_text(no_turns)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 0

    @pytest.mark.asyncio
    async def test_invalid_difficulty_skipped(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        bad_diff = VALID_CASE_YAML.replace("difficulty: L1", "difficulty: X99")
        (dim_dir / "cases.yaml").write_text(bad_diff)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 0

    @pytest.mark.asyncio
    async def test_judge_criteria_weight_not_100_skipped(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        bad_weight = VALID_CASE_WITH_CRITERIA.replace("weight: 40", "weight: 10")
        (dim_dir / "cases.yaml").write_text(bad_weight)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 0

    @pytest.mark.asyncio
    async def test_valid_judge_criteria_accepted(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        (dim_dir / "cases.yaml").write_text(VALID_CASE_WITH_CRITERIA)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 1
        assert len(cases[0].judge_criteria) == 2
        assert sum(c.weight for c in cases[0].judge_criteria) == 100

    @pytest.mark.asyncio
    async def test_no_difficulty_is_ok(self, tmp_path: Path):
        dim_dir = tmp_path / "cex"
        dim_dir.mkdir()
        no_diff = VALID_CASE_YAML.replace("    difficulty: L1\n", "")
        (dim_dir / "cases.yaml").write_text(no_diff)

        loader = CaseLoader(tmp_path)
        cases = [c async for c in loader.load_cases_streaming()]
        assert len(cases) == 1
        assert cases[0].difficulty is None
