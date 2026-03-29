"""
Result Aggregator Module

Thread-safe result aggregation using asyncio.Lock.
"""

import asyncio
from typing import Dict, List

from ..models import (
    CaseEvaluation,
    DimensionScore,
    EvaluationResult,
    JudgeResult,
    TestSummary,
)


class Aggregator:
    """
    Result aggregation module (global singleton).

    Responsibilities:
    1. Shared by all workers
    2. Protected by `asyncio.Lock`
    3. Collect session and Judge results
    4. Produce report-ready aggregates after all work completes
    """

    _instance = None
    _lock = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self._initialized = True
        self._cases: List[CaseEvaluation] = []
        self._async_lock = asyncio.Lock()

    async def add_result(
        self,
        case_id: str,
        dimension: str,
        case_name: str,
        judge_result: JudgeResult,
        difficulty: str = None,
    ):
        """
        Add a scored evaluation result in a thread-safe way.

        Args:
            case_id: Case ID
            dimension: Dimension name
            case_name: Case name
            judge_result: Judge result
            difficulty: Difficulty level
        """
        async with self._async_lock:
            case_eval = CaseEvaluation(
                id=case_id,
                dimension=dimension,
                name=case_name,
                status="scored",
                difficulty=difficulty,
                mean_score=judge_result.mean_score,
                median_score=judge_result.median_score,
                model_results=judge_result.model_results,
            )
            self._cases.append(case_eval)

    async def add_error(
        self,
        case_id: str,
        dimension: str,
        case_name: str,
        error_type: str,
        error_detail: str,
        difficulty: str = None,
    ):
        """
        Add an errored case in a thread-safe way.

        Args:
            case_id: Case ID
            dimension: Dimension name
            case_name: Case name
            error_type: Error type
            error_detail: Error detail
            difficulty: Difficulty level
        """
        async with self._async_lock:
            case_eval = CaseEvaluation(
                id=case_id,
                dimension=dimension,
                name=case_name,
                status="error",
                difficulty=difficulty,
                error_type=error_type,
                error_detail=error_detail,
            )
            self._cases.append(case_eval)

    def get_results(self) -> List[CaseEvaluation]:
        """Return all results. Not thread-safe; call only after all work completes."""
        return self._cases.copy()

    def calculate_dimension_scores(self) -> Dict[str, DimensionScore]:
        """Calculate scores for each dimension."""
        from statistics import mean, stdev

        dimension_cases: Dict[str, List[CaseEvaluation]] = {}

        # Group cases by dimension
        for case in self._cases:
            if case.dimension not in dimension_cases:
                dimension_cases[case.dimension] = []
            dimension_cases[case.dimension].append(case)

        # Calculate statistics for each dimension
        dimension_scores = {}
        for dimension, cases in dimension_cases.items():
            scored = [c for c in cases if c.status == "scored"]
            na_count = len([c for c in cases if c.status == "na"])
            error_count = len([c for c in cases if c.status == "error"])

            if scored:
                scores = [c.median_score for c in scored if c.median_score is not None]
                if scores:
                    dimension_scores[dimension] = DimensionScore(
                        dimension=dimension,
                        score=mean(scores),
                        scored_count=len(scored),
                        na_count=na_count,
                        error_count=error_count,
                        min_score=min(scores),
                        max_score=max(scores),
                        std=stdev(scores) if len(scores) > 1 else 0.0,
                    )
                else:
                    dimension_scores[dimension] = DimensionScore(
                        dimension=dimension,
                        score=0.0,
                        scored_count=len(scored),
                        na_count=na_count,
                        error_count=error_count,
                    )
            else:
                dimension_scores[dimension] = DimensionScore(
                    dimension=dimension,
                    score=0.0,
                    scored_count=0,
                    na_count=na_count,
                    error_count=error_count,
                )

        return dimension_scores

    def generate_summary(self) -> TestSummary:
        """Generate the overall test summary."""
        total = len(self._cases)
        scored = len([c for c in self._cases if c.status == "scored"])
        na = len([c for c in self._cases if c.status == "na"])
        error = len([c for c in self._cases if c.status == "error"])

        # Aggregate by dimension
        by_dimension = {}
        dimension_groups: Dict[str, List[CaseEvaluation]] = {}

        for case in self._cases:
            if case.dimension not in dimension_groups:
                dimension_groups[case.dimension] = []
            dimension_groups[case.dimension].append(case)

        for dimension, cases in dimension_groups.items():
            by_dimension[dimension] = {
                "total": len(cases),
                "scored": len([c for c in cases if c.status == "scored"]),
                "na": len([c for c in cases if c.status == "na"]),
                "error": len([c for c in cases if c.status == "error"]),
            }

        # Aggregate by difficulty
        by_difficulty: Dict[str, Dict] = {}
        difficulty_groups: Dict[str, List[CaseEvaluation]] = {}
        for case in self._cases:
            diff_key = case.difficulty or "unspecified"
            if diff_key not in difficulty_groups:
                difficulty_groups[diff_key] = []
            difficulty_groups[diff_key].append(case)

        for diff, cases in difficulty_groups.items():
            diff_scored = [c for c in cases if c.status == "scored"]
            diff_scores = [
                c.median_score for c in diff_scored if c.median_score is not None
            ]
            diff_passed = sum(1 for s in diff_scores if s >= 0.6)
            by_difficulty[diff] = {
                "total": len(cases),
                "scored": len(diff_scored),
                "na": len([c for c in cases if c.status == "na"]),
                "error": len([c for c in cases if c.status == "error"]),
                "avg_score": sum(diff_scores) / len(diff_scores) if diff_scores else 0.0,
                "pass_rate": diff_passed / len(diff_scored) if diff_scored else 0.0,
            }

        # Cross-aggregate by dimension and difficulty
        by_dimension_difficulty: Dict[str, Dict[str, Dict]] = {}
        for case in self._cases:
            dim = case.dimension
            diff_key = case.difficulty or "unspecified"
            if dim not in by_dimension_difficulty:
                by_dimension_difficulty[dim] = {}
            if diff_key not in by_dimension_difficulty[dim]:
                by_dimension_difficulty[dim][diff_key] = []
            by_dimension_difficulty[dim][diff_key].append(case)

        # Convert each cross-group list into summary statistics
        for dim in by_dimension_difficulty:
            for diff_key, cases in by_dimension_difficulty[dim].items():
                diff_scored = [c for c in cases if c.status == "scored"]
                diff_scores = [
                    c.median_score for c in diff_scored if c.median_score is not None
                ]
                diff_passed = sum(1 for s in diff_scores if s >= 0.6)
                by_dimension_difficulty[dim][diff_key] = {
                    "total": len(cases),
                    "scored": len(diff_scored),
                    "avg_score": sum(diff_scores) / len(diff_scores) if diff_scores else 0.0,
                    "pass_rate": diff_passed / len(diff_scored) if diff_scored else 0.0,
                }

        # Count errors by type
        errors_by_type: Dict[str, int] = {}
        for case in self._cases:
            if case.status == "error" and case.error_type:
                errors_by_type[case.error_type] = (
                    errors_by_type.get(case.error_type, 0) + 1
                )

        # Calculate pass rate, where median_score >= 0.6 counts as passing
        scored_cases_list = [c for c in self._cases if c.status == "scored"]
        if scored_cases_list:
            passed = sum(
                1 for c in scored_cases_list
                if c.median_score is not None and c.median_score >= 0.6
            )
            pass_rate = passed / len(scored_cases_list)
        else:
            pass_rate = 0.0

        return TestSummary(
            total_cases=total,
            scored_cases=scored,
            na_cases=na,
            error_cases=error,
            pass_rate=pass_rate,
            by_dimension=by_dimension,
            by_difficulty=by_difficulty,
            by_dimension_difficulty=by_dimension_difficulty,
            errors_by_type=errors_by_type,
        )

    def get_cases_by_dimension(self) -> Dict[str, List[CaseEvaluation]]:
        """Return all case results grouped by dimension."""
        result: Dict[str, List[CaseEvaluation]] = {}
        for case in self._cases:
            if case.dimension not in result:
                result[case.dimension] = []
            result[case.dimension].append(case)
        return result

    def reset(self):
        """Reset aggregator state for a fresh run."""
        self._cases.clear()
        self._async_lock = asyncio.Lock()
