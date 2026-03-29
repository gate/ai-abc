"""
Tool Checker Module

Validates expected_tools against actual tool calls.
"""

from typing import List, Optional

from ..models import ExecutionRecord, TestCase, ToolMatchResult


class ToolChecker:
    """
    Exact tool-call matching checker.

    Responsibilities:
    1. Compare `expected_tools` with actual tool calls
    2. Produce a match result
    3. Provide that result for PromptBuilder to inject into the Judge prompt
    """

    @staticmethod
    def check(
        test_case: TestCase, execution_record: ExecutionRecord
    ) -> Optional[ToolMatchResult]:
        """
        Check tool-call matching.

        Flow:
        1. Return None if `test_case.expected_tools` is empty
        2. Extract the actual tool names from `execution_record`
        3. Compute `matched` as the intersection
        4. Compute `missing` as expected minus actual
        5. Compute `unexpected` as actual minus expected
        6. Return a ToolMatchResult

        Args:
            test_case: Test case containing expected_tools
            execution_record: Execution record containing actual tool calls

        Returns:
            ToolMatchResult, or None if expected_tools is not configured
        """
        # Return early when no expected tools are configured
        if not test_case.expected_tools or len(test_case.expected_tools) == 0:
            return None

        # Extract the actual tool calls
        actual = ToolChecker._extract_actual_tools(execution_record)

        # Run the match logic
        return ToolChecker._match_tools(test_case.expected_tools, actual)

    @staticmethod
    def _extract_actual_tools(execution_record: ExecutionRecord) -> List[str]:
        """
        Extract the names of the actual tool calls from an execution record.

        Args:
            execution_record: Execution record

        Returns:
            List of tool names
        """
        return [tc.name for tc in execution_record.all_tool_calls]

    @staticmethod
    def _match_tools(expected: List[str], actual: List[str]) -> ToolMatchResult:
        """
        Core matching logic.

        Matching is implemented with set operations:
        - matched = expected ∩ actual
        - missing = expected - actual
        - unexpected = actual - expected

        Args:
            expected: Expected tool list
            actual: Actual tool list

        Returns:
            ToolMatchResult
        """
        expected_set = set(expected)
        actual_set = set(actual)

        matched = list(expected_set & actual_set)
        missing = list(expected_set - actual_set)
        unexpected = list(actual_set - expected_set)

        return ToolMatchResult(
            expected=expected,
            actual=actual,
            matched=matched,
            missing=missing,
            unexpected=unexpected,
        )
