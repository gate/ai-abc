# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Project:** AI-ABC: AI Agent Benchmark for Crypto — The Universal Evaluation Framework for AI Agents across CEX and Web3.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run all tests
pytest tests/

# Run a single test file
pytest tests/test_runner.py

# Run a single test by name
pytest tests/test_runner.py::test_function_name -v

# Run tests with coverage
coverage run -m pytest tests/ && coverage report

# Lint
ruff check .

# Format
black .

# Type check
mypy agenteval/

# Run a benchmark evaluation
cp eval_config.yaml.example eval_config.yaml   # then edit with your agent URL and API keys
python main.py
python main.py --config eval_config.yaml --dimensions dex wallet --max-concurrent 5
python main.py --cases-dir ./dataset-zh        # use Chinese benchmark
```

## Architecture

### Evaluation Flow

The harness runs an async **producer-consumer** pipeline:

1. **`Runner`** (`agenteval/core/runner.py`) — top-level orchestrator. Creates a timestamped `results/YYYYMMDD_HHMMSS/` directory, fills an `asyncio.Queue` via a producer coroutine, and drains it with `max_concurrent` worker coroutines.
2. **`CaseLoader`** (`agenteval/core/case_loader.py`) — streams `TestCase` objects from YAML files under the dataset directory. Subdirectories are treated as *dimensions* (e.g. `dex/`, `wallet/`).
3. **`SessionManager`** (`agenteval/core/session_manager.py`) — owned per-worker. Executes a single `TestCase` turn-by-turn by calling `AgentClient`, collecting `TurnExecution` records into an `ExecutionRecord`.
4. **`ToolChecker`** → **`PromptBuilder`** → **`Judge`** — three sequential post-execution stages per case:
   - `ToolChecker` compares `expected_tools` against the actual tool calls captured in the execution record.
   - `PromptBuilder` (`agenteval/core/prompt_builder.py`) assembles the LLM judge prompt and optionally writes `prompt.md`.
   - `Judge` (`agenteval/core/judge/orchestrator.py`) fans out to all configured judge models concurrently, aggregates mean/median scores, and optionally writes `judgement.json`.
5. **`Aggregator`** (`agenteval/core/aggregator.py`) — thread-safe result store. Produces `EvaluationResult` with per-dimension statistics after all cases finish.
6. **Reports** — `JSONReportGenerator` and `HTMLReportGenerator` write `report.json` and `report.html` into the run directory.

### Adapter System

`AgentAdapter` (`agenteval/adapters/base.py`) is the abstract base class. Each adapter must implement:
- `build_request(session_id, message, config) -> HttpRequest`
- `on_event(event: SseEvent)` — called per SSE event during streaming
- `build_response() -> AgentResponse`
- `reset()` — called before each case

Built-in adapters live in `agenteval/adapters/sse/` (SSE-based) and `agenteval/adapters/ws/` (WebSocket-based). The `parser` config field maps to an adapter via `BUILTIN_ADAPTERS` in `config_loader.py`, or accepts a full dotted class path for custom adapters.

### Configuration

`ConfigManager` (`agenteval/config/config_loader.py`) is a **singleton** loaded once at startup from `eval_config.yaml`. It supports `${VAR_NAME}` and `${VAR_NAME:-default}` environment variable substitution. The four top-level YAML sections map to `AgentConfig`, `CasesConfig`, `JudgeConfig`, and `ExecutionConfig`.

Judge models are validated against `MODEL_REGISTRY` in `config_loader.py`. To use an unlisted model, call `ConfigManager.register_model(name, ModelInfo(...))` at runtime.

### Data Models

All Pydantic models are centralized in `agenteval/models/models.py`. Key types: `TestCase`, `ExecutionRecord`, `TurnExecution`, `AgentResponse`, `JudgeResult`, `EvaluationResult`.

### Output Structure

```
results/{timestamp}/
  report.html
  report.json
  {dimension}/{case_id}/
    execution.json   # full conversation trace (if save_execution: true)
    prompt.md        # judge prompt (if save_prompt: true)
    judgement.json   # raw judge output (if save_judgement: true)
```

### Adding a Custom Adapter

1. Create a class that inherits `AgentAdapter` (SSE) or `WsAdapterBase` (WebSocket).
2. Set `parser` in `eval_config.yaml` to the full class path: `my_package.module.MyAdapter`.
3. For WS adapters, set `session_mode: "ws_path"` and provide a dot-path `session_field`.

### Benchmark Case Format

Cases are YAML files with a `cases:` list. Each case needs `id`, `dimension`, `name`, `turns`, and `judge_criteria`. The `judge_criteria` list drives scoring: each entry has `name`, `weight`, `pass`, `fail`, and optional `partial`/`partial_score`. Pass threshold is median score ≥ 0.6.
