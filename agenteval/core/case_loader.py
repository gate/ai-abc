"""
Test Case Management Module

Loads and manages YAML format test cases with streaming support.
"""

import itertools
import re
from pathlib import Path
from typing import AsyncGenerator, Dict, List, Optional, Tuple

import yaml

from ..models import JudgeCriteriaDimension, TestCase, Turn


class CaseLoader:
    """
    Case loading module (producer side).

    Responsibilities:
    1. Scan dimension directories under the target root
    2. Parse YAML files
    3. Validate fields
    4. Yield cases in a streaming fashion

    Supports two modes:
    - Directory mode: base_dir points to a directory containing dimension sub-dirs
    - Single-file mode: base_dir points to a single .yaml/.yml file directly
    """

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)

    async def load_cases_streaming(
        self, dimensions: Optional[List[str]] = None
    ) -> AsyncGenerator[TestCase, None]:
        """
        Stream test cases lazily.

        Single-file mode (base_dir is a .yaml/.yml file):
            Load all cases from that one file directly; `dimensions` filter is ignored.

        Directory mode (base_dir is a directory):
            1. Iterate over subdirectories in `base_dir` as dimension directories
            2. If `dimensions` is specified, only process matching directories
            3. Iterate over all `.yaml` files under each dimension directory
            4. Parse YAML and extract the `cases` list
            5. Validate each case
            6. Yield TestCase objects lazily

        Args:
            dimensions: Optional list of dimensions to load (directory mode only).
                `None` means load all dimensions.

        Yields:
            TestCase: Validated test case objects
        """
        # ── Single-file mode ──────────────────────────────────────────────
        if self.base_dir.is_file() and self.base_dir.suffix in (".yaml", ".yml"):
            try:
                cases_data = self._load_yaml_file(self.base_dir)
                for i, case_dict in enumerate(cases_data):
                    case = self._parse_case(
                        case_dict, source_file=str(self.base_dir), line=i + 1
                    )
                    is_valid, errors = self._validate_case(case)
                    if not is_valid:
                        print(f"Warning: Invalid case {case.id}: {errors}")
                        continue
                    yield case
            except Exception as e:
                print(f"Error loading {self.base_dir}: {e}")
            return

        # ── Directory mode ────────────────────────────────────────────────
        if not self.base_dir.exists():
            raise FileNotFoundError(f"Cases directory not found: {self.base_dir}")

        for dimension_dir in self.base_dir.iterdir():
            if not dimension_dir.is_dir():
                continue

            # Filter by dimension when requested
            if dimensions and dimension_dir.name not in dimensions:
                continue

            # Load all YAML files (.yaml and .yml) in the current dimension directory
            for yaml_file in itertools.chain(
                sorted(dimension_dir.glob("*.yaml")),
                sorted(dimension_dir.glob("*.yml")),
            ):
                try:
                    cases_data = self._load_yaml_file(yaml_file)

                    for i, case_dict in enumerate(cases_data):
                        case = self._parse_case(
                            case_dict, source_file=str(yaml_file), line=i + 1
                        )

                        is_valid, errors = self._validate_case(case)
                        if not is_valid:
                            print(f"Warning: Invalid case {case.id}: {errors}")
                            continue

                        yield case  # Yield one case at a time for streaming processing

                except Exception as e:
                    print(f"Error loading {yaml_file}: {e}")
                    continue

    def _load_yaml_file(self, file_path: Path) -> List[Dict]:
        """Load one YAML file and return its `cases` list."""
        with open(file_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not isinstance(data, dict):
            raise ValueError(f"Invalid YAML format in {file_path}")

        cases = data.get("cases", [])
        if not isinstance(cases, list):
            raise ValueError(f"'cases' must be a list in {file_path}")

        return cases

    def _parse_case(self, case_dict: Dict, source_file: str, line: int) -> TestCase:
        """Parse a single case dictionary into a TestCase object."""
        # Parse turns
        turns = []
        for turn_data in case_dict.get("turns", []):
            turns.append(
                Turn(
                    role=turn_data.get("role", "user"),
                    content=turn_data.get("content", ""),
                )
            )

        # Parse judge_criteria; structured lists are supported
        raw_criteria = case_dict.get("judge_criteria")
        judge_criteria = self._parse_judge_criteria(raw_criteria)

        return TestCase(
            id=case_dict.get("id", ""),
            dimension=case_dict.get("dimension", ""),
            name=case_dict.get("name", ""),
            turns=turns,
            description=case_dict.get("description"),
            difficulty=case_dict.get("difficulty"),
            expected_outcome=case_dict.get("expected_outcome"),
            judge_criteria=judge_criteria,
            expected_tools=case_dict.get("expected_tools"),
            timeout_seconds=case_dict.get("timeout_seconds", 120),
            source_file=source_file,
            line_number=line,
        )

    @staticmethod
    def _parse_judge_criteria(raw) -> Optional[list]:
        """Parse a structured `judge_criteria` list."""
        if raw is None:
            return None
        if isinstance(raw, list):
            return [JudgeCriteriaDimension(**item) for item in raw]
        raise ValueError(f"judge_criteria must be a list, got {type(raw).__name__}")

    def _validate_case(self, case: TestCase) -> Tuple[bool, List[str]]:
        """
        Validate case fields.

        Returns:
            (is_valid, error_messages)
        """
        errors = []

        # ID format: dimension_prefix_number, e.g. tool_001, cex_001, market_analysis_001
        if not re.match(r"^[a-z][a-z0-9_]*_\d{3,}$", case.id):
            errors.append(f"Invalid id format: {case.id}, expected pattern: <dimension>_<number> (e.g. cex_001)")

        # `dimension` cannot be empty. Custom business dimensions are allowed.
        if not case.dimension or not case.dimension.strip():
            errors.append("dimension is required and cannot be empty")

        # At least one turn is required
        if not case.turns or len(case.turns) == 0:
            errors.append("At least one turn required")

        # `name` cannot be empty
        if not case.name or len(case.name.strip()) == 0:
            errors.append("Name is required")

        # Validate difficulty when present
        from ..config.difficulty import get_valid_difficulty_ids

        valid_difficulties = get_valid_difficulty_ids()
        if case.difficulty is not None and case.difficulty not in valid_difficulties:
            errors.append(
                f"Invalid difficulty: {case.difficulty}, must be one of {sorted(valid_difficulties)}"
            )

        # Validate structured judge_criteria
        if isinstance(case.judge_criteria, list):
            total_weight = sum(d.weight for d in case.judge_criteria)
            if total_weight != 100:
                errors.append(
                    f"judge_criteria weights sum to {total_weight}, expected 100"
                )

        return len(errors) == 0, errors
