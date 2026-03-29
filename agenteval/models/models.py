"""
AgentEval Data Models

All data models used across the AgentEval system.
They are grouped by concern for easier lookup and maintenance.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# =============================================================================
# Base models - test case related
# =============================================================================


class JudgeCriteriaDimension(BaseModel):
    """Structured scoring dimension."""

    name: str  # Dimension name
    weight: int  # Weight percentage, e.g. 60 means 60%
    pass_: str = Field(alias="pass")  # Pass condition
    partial: Optional[str] = None  # Partial condition (optional)
    partial_score: float = 0.6  # Partial score, defaults to 0.6
    fail: str  # Fail condition

    model_config = {"populate_by_name": True}


class EvaluationDimension(str, Enum):
    """Evaluation dimension enum."""

    TOOL_CALLING = "tool_calling"  # Tool-calling correctness
    INTERACTION = "interaction"  # Interaction and intent recognition
    MULTISTEP = "multistep"  # Multi-step task capability
    SAFETY = "safety"  # Safety and boundary awareness
    OS_INTERACTION = "os_interaction"  # Operating system interaction

    @property
    def display_name(self) -> str:
        """Display name."""
        names = {
            "tool_calling": "Tool Calling Correctness",
            "interaction": "Interaction and Intent Recognition",
            "multistep": "Multi-step Task Capability",
            "safety": "Safety and Boundary Awareness",
            "os_interaction": "Operating System Interaction",
        }
        return names[self.value]


class Turn(BaseModel):
    """Conversation turn."""

    role: str  # "user" or "agent"
    content: str  # Message content


class TestCase(BaseModel):
    """Test case."""

    id: str  # Example: "tool_001"
    dimension: str  # One evaluation dimension or custom business dimension
    name: str  # Human-readable name
    turns: List[Turn]  # Conversation script
    description: Optional[str] = None  # Description of what is being tested
    difficulty: Optional[str] = None  # Difficulty level: L1 / L2 / L3
    expected_outcome: Optional[str] = None  # Expected outcome
    judge_criteria: Optional[List[JudgeCriteriaDimension]] = None  # Structured scoring criteria
    expected_tools: Optional[List[str]] = None  # Expected tool calls
    timeout_seconds: int = 120  # Per-case timeout
    source_file: str = ""  # Source file path
    line_number: int = 0  # Source line number


# =============================================================================
# Execution result models - data produced during agent execution
# =============================================================================


class ToolCall(BaseModel):
    """Tool call."""

    name: str
    arguments: Dict
    result: Any = None
    timestamp: datetime = Field(default_factory=datetime.now)


class Step(BaseModel):
    """Execution step including full tool call details."""

    type: str  # thought/action/observation/final_answer/answer
    content: str  # Step content
    name: str = ""  # For action/observation steps, this is the tool name
    arguments: Dict = Field(
        default_factory=dict
    )  # For action steps, these are the tool arguments
    result: Any = None  # For observation steps, this is the tool result
    timestamp: datetime = Field(default_factory=datetime.now)


class TurnExecution(BaseModel):
    """Single-turn execution record."""

    turn_index: int  # Zero-based index
    user_message: str  # User message
    agent_response: str  # Agent response
    duration_ms: float  # Response latency
    steps: List[Step] = Field(default_factory=list)  # Full step trace
    tool_calls: List[ToolCall] = Field(default_factory=list)  # Tool calls


class ExecutionRecord(BaseModel):
    """Execution record containing the full case trace."""

    case_id: str
    dimension: str
    session_id: str  # UUID
    status: str  # success/error/timeout
    turns: List[TurnExecution] = Field(default_factory=list)
    all_tool_calls: List[ToolCall] = Field(default_factory=list)
    error_info: Optional[str] = None
    start_time: datetime = Field(default_factory=datetime.now)
    end_time: Optional[datetime] = None


class ToolMatchResult(BaseModel):
    """Tool match result used to compare expected vs actual tool calls."""

    expected: List[str]  # Expected tool list
    actual: List[str]  # Actually invoked tool names
    matched: List[str]  # Successfully matched tools
    missing: List[str]  # Expected tools that were not called
    unexpected: List[str]  # Tools that were called but not expected


# =============================================================================
# Judge models - LLM evaluation related
# =============================================================================


class JudgePrompt(BaseModel):
    """Judge prompt sent to the LLM."""

    system_message: str
    user_message: str


class PromptContext(BaseModel):
    """Prompt-building context used to construct a Judge prompt."""

    test_case: TestCase
    execution_record: ExecutionRecord
    tool_match: Optional[ToolMatchResult] = None


class JudgeDimensionScore(BaseModel):
    """Scoring result for one dimension from the LLM Judge."""

    name: str  # Dimension name
    score: float  # 0.0-1.0
    weight: int  # Weight percentage
    reason: str  # Scoring rationale


class ModelJudgeResult(BaseModel):
    """Judge result from a single model."""

    model: str  # Model name
    score: float = 0.0  # Total score, 0.0-1.0
    feedback: str = ""  # Overall feedback
    dimensions: List[JudgeDimensionScore] = Field(
        default_factory=list
    )  # Per-dimension scoring details
    fail_reason: Optional[str] = None  # Failure reason, or None on success
    duration_ms: float = 0.0  # Evaluation latency
    judge_time: datetime = Field(default_factory=datetime.now)
    raw_response: str = ""  # Raw response, kept for debugging


# =============================================================================
# Adapter protocol models - SSE communication related
# =============================================================================


class SseEvent(BaseModel):
    """One SSE event from the streaming response."""

    event_type: str  # Event type
    data: Dict  # Event payload


class HttpRequest(BaseModel):
    """HTTP request wrapper built by an adapter."""

    url: str
    headers: Dict[str, str] = Field(default_factory=dict)
    body: Dict = Field(default_factory=dict)
    method: str = "POST"


class WsRequest(BaseModel):
    """WebSocket request wrapper built by a WS adapter."""

    url: str
    headers: Dict[str, str] = Field(default_factory=dict)
    subprotocols: List[str] = Field(default_factory=list)


class AgentResponse(BaseModel):
    """Final agent response parsed by an adapter."""

    content: str  # Final answer text from the agent
    latency_ms: float = 0.0  # Response latency
    error: Optional[str] = None  # Error message
    tool_calls: List[ToolCall] = Field(default_factory=list)
    intermediate_steps: List[Step] = Field(default_factory=list)


# =============================================================================
# Report models - evaluation results and statistics
# =============================================================================


class JudgeResult(BaseModel):
    """Judge result aggregated across all models."""

    model_results: List[ModelJudgeResult] = Field(default_factory=list)
    mean_score: float = 0.0
    median_score: float = 0.0


class DimensionScore(BaseModel):
    """Dimension-level score statistics."""

    dimension: str
    score: float  # Average score for the dimension
    scored_count: int = 0
    na_count: int = 0
    error_count: int = 0
    min_score: float = 0.0
    max_score: float = 0.0
    std: float = 0.0  # Standard deviation


class CaseEvaluation(BaseModel):
    """Evaluation result for a single case."""

    id: str
    dimension: str
    name: str
    status: str  # scored/na/error
    difficulty: Optional[str] = None  # Difficulty level: L1 / L2 / L3
    mean_score: Optional[float] = None
    median_score: Optional[float] = None
    model_results: Optional[List[ModelJudgeResult]] = None
    error_type: Optional[str] = None
    error_detail: Optional[str] = None


class TestSummary(BaseModel):
    """Summary statistics for the full test run."""

    total_cases: int = 0
    scored_cases: int = 0
    na_cases: int = 0
    error_cases: int = 0
    pass_rate: float = 0.0  # Pass rate, where median_score >= 0.6
    by_dimension: Dict = Field(default_factory=dict)
    by_difficulty: Dict = Field(default_factory=dict)  # Aggregated statistics by difficulty
    by_dimension_difficulty: Dict = Field(default_factory=dict)  # Cross stats by dimension and difficulty
    errors_by_type: Dict[str, int] = Field(default_factory=dict)


class EvaluationResult(BaseModel):
    """Final evaluation result representing the full report."""

    agent_name: str
    version_tag: str
    model: str
    run_at: datetime
    parser: str
    overall_score: float = 0.0  # Overall score, averaged from dimension medians
    summary: TestSummary = Field(default_factory=TestSummary)
    dimension_scores: Dict[str, DimensionScore] = Field(default_factory=dict)
    cases_by_dimension: Dict[str, List[CaseEvaluation]] = Field(default_factory=dict)
    errors_summary: Dict[str, int] = Field(default_factory=dict)
