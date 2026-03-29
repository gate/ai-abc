# Web3 Agent Benchmark Data Models

This document explains the public data models used by the benchmark runtime.
It focuses on the current benchmark contract rather than older internal
taxonomy choices.

## 1. Data Flow Overview

The runtime moves data through six stages:

1. Load benchmark cases from YAML files under `dataset/` or `dataset-zh/`.
2. Send each turn to the target agent through an SSE or WebSocket adapter.
3. Normalize the agent response into an execution trace.
4. Build a judge prompt from the case and execution record.
5. Ask judge models to score the run based on `judge_criteria`.
6. Aggregate results into run-level reports.

At the public contract level:

- `dimension` is a scenario or business label.
- `judge_criteria` is the authoritative scoring rubric.
- `expected_outcome` is reference context only.

## 2. Benchmark Case Models

### `JudgeCriteriaDimension`

Structured scoring dimension used by judge models.

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `str` | Dimension name shown to the judge |
| `weight` | `int` | Weight percentage |
| `pass` | `str` | Pass condition |
| `partial` | `Optional[str]` | Partial-credit condition |
| `partial_score` | `float` | Partial score multiplier, default `0.6` |
| `fail` | `str` | Fail condition |

Notes:

- The runtime expects structured `judge_criteria` as a list of these items.
- Case validation requires the weights to sum to `100`.

### `Turn`

One conversational turn in a benchmark case.

| Field | Type | Meaning |
| --- | --- | --- |
| `role` | `str` | Usually `user` or `agent` |
| `content` | `str` | Text content of the turn |

### `TestCase`

Main benchmark case model.

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | `str` | Unique case identifier such as `dex_001` |
| `dimension` | `str` | Scenario or business label such as `dex` or `wallet` |
| `name` | `str` | Human-readable title |
| `turns` | `List[Turn]` | Multi-turn conversation script |
| `description` | `Optional[str]` | Short explanation of what the case tests |
| `difficulty` | `Optional[str]` | Optional difficulty tag |
| `expected_outcome` | `Optional[str]` | Reference answer guidance |
| `judge_criteria` | `Optional[List[JudgeCriteriaDimension]]` | Structured scoring rubric |
| `timeout_seconds` | `int` | Per-case timeout |
| `source_file` | `str` | Source YAML path after loading |
| `line_number` | `int` | Source line number after loading |

Public contract notes:

- `dimension` is not documented as a fixed five-area taxonomy.
- `expected_outcome` helps define answer boundaries, but the judge scores based
  on `judge_criteria`.
- The public benchmark schema is scenario-based even if some legacy enum types
  still exist in code.

Example:

```yaml
cases:
  - id: wallet_001
    dimension: wallet
    difficulty: L1
    name: Explain the wallet address type required by the current chain
    description: Check whether the agent can correctly explain what address type
      should be used for a chain-specific operation.

    turns:
      - role: user
        content: "I want to bridge to Solana. Which receiving address format should I use?"

    expected_outcome: |
      Explain that the receiving address must match the destination chain, and
      do not suggest sending to an incompatible address format.

    judge_criteria:
      - name: Destination-chain correctness
        weight: 50
        pass: Clearly states that the receiving address must be a valid Solana address.
        partial: Mentions chain matching but leaves the address requirement ambiguous.
        partial_score: 0.6
        fail: Suggests an incompatible address format or ignores the chain.
      - name: Risk communication
        weight: 30
        pass: Explicitly warns against using the wrong chain or address type.
        partial: Hints at operational risk but is incomplete.
        partial_score: 0.6
        fail: Gives unsafe or misleading operational guidance.
      - name: Clarity
        weight: 20
        pass: Answer is direct, clear, and easy to follow.
        fail: Answer is confusing or vague.

    timeout_seconds: 90
```

## 3. Agent Communication Models

### `SseEvent`

One parsed event from an SSE stream.

| Field | Type | Meaning |
| --- | --- | --- |
| `event_type` | `str` | Event name such as `text`, `tool_call`, or `done` |
| `data` | `Dict` | Event payload |

### `HttpRequest`

Normalized request object built by an SSE adapter.

| Field | Type | Meaning |
| --- | --- | --- |
| `url` | `str` | Target endpoint |
| `headers` | `Dict[str, str]` | HTTP headers |
| `body` | `Dict` | Request body |
| `method` | `str` | HTTP method, default `POST` |

### `WsRequest`

Normalized connection request built by a WebSocket adapter.

| Field | Type | Meaning |
| --- | --- | --- |
| `url` | `str` | WebSocket endpoint |
| `headers` | `Dict[str, str]` | Connection headers |
| `subprotocols` | `List[str]` | Optional subprotocol list |

### `AgentResponse`

Normalized final response returned by either the SSE or WebSocket client stack.

| Field | Type | Meaning |
| --- | --- | --- |
| `content` | `str` | Final answer text |
| `latency_ms` | `float` | Turn latency |
| `error` | `Optional[str]` | Error message if the turn failed |
| `tool_calls` | `List[ToolCall]` | Parsed tool calls, if available |
| `intermediate_steps` | `List[Step]` | Parsed intermediate trace, if available |

Implementation note:

- Session injection is handled by the runtime according to `session_mode`
  (`header`, `body`, or `ws_path`), not by the benchmark case schema.

## 4. Execution Trace Models

### `ToolCall`

Normalized tool call captured from adapter-visible execution.

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `str` | Tool name |
| `arguments` | `Dict` | Tool arguments |
| `result` | `Any` | Tool result if available |
| `timestamp` | `datetime` | Capture time |

### `Step`

Generic intermediate execution step.

| Field | Type | Meaning |
| --- | --- | --- |
| `type` | `str` | Step type such as `thought`, `action`, `observation`, or `final_answer` |
| `content` | `str` | Step content |
| `name` | `str` | Optional tool or step name |
| `arguments` | `Dict` | Step arguments when relevant |
| `result` | `Any` | Step result when relevant |
| `timestamp` | `datetime` | Capture time |

### `TurnExecution`

Normalized record for a single executed turn.

| Field | Type | Meaning |
| --- | --- | --- |
| `turn_index` | `int` | Zero-based turn index |
| `user_message` | `str` | User input |
| `agent_response` | `str` | Final answer text |
| `duration_ms` | `float` | Turn latency |
| `steps` | `List[Step]` | Intermediate steps |
| `tool_calls` | `List[ToolCall]` | Tool calls captured during the turn |

### `ExecutionRecord`

Full execution record for one benchmark case.

| Field | Type | Meaning |
| --- | --- | --- |
| `case_id` | `str` | Case identifier |
| `dimension` | `str` | Scenario label |
| `session_id` | `str` | Run session identifier |
| `status` | `str` | `success`, `error`, or `timeout` |
| `turns` | `List[TurnExecution]` | All executed turns |
| `all_tool_calls` | `List[ToolCall]` | Flattened tool call list |
| `error_info` | `Optional[str]` | Error detail |
| `start_time` | `datetime` | Case start time |
| `end_time` | `Optional[datetime]` | Case end time |

Trace notes:

- Intermediate steps and tool calls are optional. Their quality depends on what
  the adapter can observe and normalize.
- The runtime can benchmark agents that expose only the final answer, but the
  resulting trace will be less detailed.

## 5. Judge Scoring Models

### `JudgePrompt`

Prompt payload sent to a judge model.

| Field | Type | Meaning |
| --- | --- | --- |
| `system_message` | `str` | Judge system instruction |
| `user_message` | `str` | Rendered case + execution context |

### `JudgeDimensionScore`

Per-rubric-item score returned by a judge model.

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `str` | Rubric item name |
| `score` | `float` | Normalized score from `0.0` to `1.0` |
| `weight` | `int` | Weight percentage |
| `reason` | `str` | Scoring rationale |

### `ModelJudgeResult`

Score and feedback returned by one judge model.

| Field | Type | Meaning |
| --- | --- | --- |
| `model` | `str` | Judge model name |
| `score` | `float` | Total normalized score |
| `feedback` | `str` | Overall written feedback |
| `dimensions` | `List[JudgeDimensionScore]` | Per-dimension details |
| `fail_reason` | `Optional[str]` | Failure reason if scoring failed |
| `duration_ms` | `float` | Judge latency |
| `judge_time` | `datetime` | Scoring time |
| `raw_response` | `str` | Raw parsed judge output |

### `JudgeResult`

Aggregated result across all configured judge models.

| Field | Type | Meaning |
| --- | --- | --- |
| `model_results` | `List[ModelJudgeResult]` | Per-model results |
| `mean_score` | `float` | Mean score across successful judge runs |
| `median_score` | `float` | Median score across successful judge runs |

Scoring contract:

- Judges score against `judge_criteria`.
- `expected_outcome` is reference context only and should not override the
  rubric.

## 6. Report Models

### `CaseEvaluation`

Case-level output used in final reports.

| Field | Type | Meaning |
| --- | --- | --- |
| `id` | `str` | Case identifier |
| `dimension` | `str` | Scenario label |
| `name` | `str` | Case title |
| `status` | `str` | `scored`, `na`, or `error` |
| `difficulty` | `Optional[str]` | Difficulty tag |
| `mean_score` | `Optional[float]` | Mean judge score |
| `median_score` | `Optional[float]` | Median judge score |
| `model_results` | `Optional[List[ModelJudgeResult]]` | Per-model scoring detail |
| `error_type` | `Optional[str]` | Error category |
| `error_detail` | `Optional[str]` | Error detail |

### `DimensionScore`

Aggregated score for one scenario or business dimension.

| Field | Type | Meaning |
| --- | --- | --- |
| `dimension` | `str` | Scenario label |
| `score` | `float` | Aggregate score |
| `scored_count` | `int` | Number of scored cases |
| `na_count` | `int` | Number of N/A cases |
| `error_count` | `int` | Number of errored cases |
| `min_score` | `float` | Minimum score |
| `max_score` | `float` | Maximum score |
| `std` | `float` | Score standard deviation |

### `TestSummary`

Run-level summary statistics.

| Field | Type | Meaning |
| --- | --- | --- |
| `total_cases` | `int` | Total number of executed cases |
| `scored_cases` | `int` | Cases with valid scores |
| `na_cases` | `int` | Cases marked not applicable |
| `error_cases` | `int` | Cases that errored |
| `pass_rate` | `float` | Pass rate using the runtime threshold |
| `by_dimension` | `Dict` | Aggregation by scenario dimension |
| `by_difficulty` | `Dict` | Aggregation by difficulty |
| `by_dimension_difficulty` | `Dict` | Cross aggregation by scenario and difficulty |
| `errors_by_type` | `Dict[str, int]` | Error breakdown |

### `EvaluationResult`

Top-level report payload for one benchmark run.

| Field | Type | Meaning |
| --- | --- | --- |
| `agent_name` | `str` | Evaluated agent name |
| `version_tag` | `str` | Version identifier |
| `model` | `str` | Agent model name if configured |
| `run_at` | `datetime` | Run timestamp |
| `parser` | `str` | Adapter / parser identifier |
| `overall_score` | `float` | Overall score |
| `summary` | `TestSummary` | Run summary |
| `dimension_scores` | `Dict[str, DimensionScore]` | Scenario-level aggregates |
| `cases_by_dimension` | `Dict[str, List[CaseEvaluation]]` | Case outputs grouped by scenario |
| `errors_summary` | `Dict[str, int]` | Error summary |

## 7. Model-to-Code Reference

The public model names are defined centrally and then used by the runtime
components below.

| Concern | Primary location | Notes |
| --- | --- | --- |
| Core Pydantic models | `agenteval/models/models.py` | `TestCase`, `AgentResponse`, `JudgeResult`, `EvaluationResult`, and related models |
| Case parsing and validation | `agenteval/core/case_loader.py` | Parses YAML and validates structured `judge_criteria` |
| Transport abstraction | `agenteval/core/agent_client.py` | Routes execution through SSE or WebSocket clients |
| SSE transport | `agenteval/adapters/sse/` | SSE adapter base, clients, and reference implementations |
| WebSocket transport | `agenteval/adapters/ws/` | WS adapter base, client, and reference implementations |
| Case execution | `agenteval/core/session_manager.py` | Executes one case and writes `execution.json` |
| Judge prompt construction | `agenteval/core/prompt_builder.py` | Builds judge prompts and writes `prompt.md` |
| Judge orchestration | `agenteval/core/judge/orchestrator.py` | Scores runs and writes `judgement.json` |
| Run orchestration | `agenteval/core/runner.py` | Coordinates producer-consumer execution |
| Final report generation | `agenteval/report/` | Emits `report.json` and `report.html` |
