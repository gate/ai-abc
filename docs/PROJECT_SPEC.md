# Web3 Agent Benchmark Project Specification

This document describes the current public-facing shape of the repository as a
Web3 benchmark dataset plus an automation harness for evaluating external
agents. It is intended to be readable by benchmark users, adapter authors, and
maintainers.

## 1. Project Overview

This repository provides three things together:

- public benchmark assets for Web3 agent evaluation;
- an automated runtime that executes cases, captures traces, and asks judge
  models to score them;
- adapter examples that show how to connect external agents into the benchmark
  flow.

The benchmark assets are organized around real Web3 scenarios rather than a
fixed five-dimension taxonomy. The primary English benchmark set lives in
`dataset/`. The Chinese directory `dataset-zh/` is the mirrored Chinese version
of the same benchmark questions.

## 2. What the Repo Provides

### Benchmark assets

- Scenario-grouped YAML benchmark cases under `dataset/` and `dataset-zh/`
- Multi-turn dialogue cases that can exercise planning, tool use, and response
  quality in realistic Web3 tasks
- Structured scoring rubrics through `judge_criteria`

### Automated evaluation harness

- Case loading and validation
- Concurrent execution through a worker-based runtime
- Session-aware communication with target agents
- Judge-model scoring and final report generation

### Adapter examples

- Built-in reference adapters for real agent products and protocols
- Examples covering both SSE and WebSocket transports
- A path for external teams to add thin compatibility adapters for their own
  agent stacks

## 3. Benchmark Assets and Coverage

The public benchmark assets are currently exposed through two aligned roots:

- `dataset/`: the primary English benchmark set
- `dataset-zh/`: the Chinese mirror of the same benchmark set

Each scenario group contains YAML files with one or more cases under a `cases`
list. The `dimension` field in each case is treated as a scenario or business
label, not as a fixed public taxonomy.

Current public scenario groups include:

- `cex`
- `dex`
- `wallet`
- `market_analysis`
- `project_research`
- `onchain_investigation`

The expectation is that `dataset/` and `dataset-zh/` stay aligned case-for-case
as the benchmark set evolves.

## 4. Evaluation Workflow

The runtime is rubric-first rather than tool-path-first.

1. Load benchmark cases from `dataset/` or `dataset-zh/`.
2. Validate case structure, difficulty, and `judge_criteria`.
3. Send each user turn to the target agent through the configured adapter.
4. Collect the final answer and any adapter-visible intermediate trace.
5. Build a judge prompt from the execution record and the case metadata.
6. Ask one or more judge models to score the run based on `judge_criteria`.
7. Aggregate results and write HTML / JSON reports.

Two scoring rules are central to the public contract:

- `judge_criteria` is the scoring source of truth.
- `expected_outcome` is reference context only. It helps define the boundary of
  a reasonable answer, but it is not the scoring basis itself.

## 5. Runtime Architecture

The runtime keeps the benchmark assets, transport logic, and scoring pipeline
separate so external agents can be integrated without changing the case format.

### Core execution flow

`CaseLoader` streams YAML cases from the filesystem, `Runner` fans them out to a
worker pool, `SessionManager` executes each case turn by turn, and the judge
pipeline scores the execution record before the report layer writes artifacts.

### Main runtime components

- `CaseLoader`: parses YAML files, validates schema, and streams cases without
  loading the entire benchmark set into memory
- `Runner`: coordinates the producer-consumer workflow and run-level result
  aggregation
- `SessionManager`: manages one case execution, including session lifecycle,
  turn execution, and `execution.json`
- `AgentClient`: transport-specific communication layer for SSE and WebSocket
  adapters
- `PromptBuilder`: renders the judge prompt and writes `prompt.md` when enabled
- `Judge`: invokes one or more judge models and writes `judgement.json`
- Report generators: emit `report.json` and `report.html`

### Transport model

The current runtime supports both streaming transports and adapter-mediated
compatibility layers:

- SSE adapters through the SSE client stack
- WebSocket adapters through the WS client stack
- Thin compatibility adapters that translate another internal protocol into the
  harness request/response model

## 6. Agent Integration Paths

External teams can integrate their own agents in three common ways.

### 6.1 Direct SSE integration

Use an SSE adapter when the target agent already exposes an HTTP streaming
interface. The adapter is responsible for building the request, parsing stream
events, and returning the normalized final response.

### 6.2 Direct WebSocket integration

Use a WebSocket adapter when the target agent communicates over WS. The adapter
builds the connection metadata and client payload, then translates received
messages into the same normalized response structure used by the rest of the
runtime.

### 6.3 Thin compatibility adapter

If the target agent does not expose SSE or WebSocket directly, add a thin
adapter layer that maps your internal queue, RPC, HTTP, or service protocol
into the benchmark harness contract.

In all three paths, the harness ultimately needs the same core capabilities:

- send a user turn;
- preserve session context across turns;
- capture the final answer;
- optionally capture intermediate tool traces and reasoning-visible steps.

Current reference implementations include:

- `gateai`
- `gate_dex`
- `gateclaw_ws`

The `parser` field can reference a built-in adapter alias or a fully qualified
custom class path resolved at runtime.

## 7. Configuration and Execution Entry Points

### Configuration

The main configuration entry point is `eval_config.yaml.example`. The effective
config is divided into four sections:

- `agent`: target agent URL, parser, API key, session settings, timeout, and
  adapter-specific request metadata such as `extra_headers` and `extra_body`
- `cases`: benchmark root directory and optional scenario filters
- `judge`: judge-model list and provider configuration
- `execution`: concurrency and artifact-saving switches

Important agent fields for adapter authors:

- `parser`
- `url`
- `session_mode`
- `session_field`
- `extra_headers`
- `extra_body`
- `timeout`

### Execution entry point

The CLI entry point is `main.py`.

Common commands:

```bash
python main.py
python main.py --config eval_config.yaml
python main.py --dimensions dex wallet
python main.py --cases-dir ./dataset
python main.py --cases-dir ./dataset-zh
python main.py --max-concurrent 5
```

For public benchmark runs:

- use `./dataset` for the primary English benchmark set;
- use `./dataset-zh` for the Chinese mirror of the same set.

## 8. Reporting Outputs

Each run creates a timestamped directory under `results/{timestamp}/`.

Run-level outputs:

- `report.html`: the primary human-readable report
- `report.json`: machine-readable summary and case-level results

Case-level outputs are written under `results/{timestamp}/{dimension}/{case_id}/`
when enabled:

- `execution.json`
- `prompt.md`
- `judgement.json`

Dimension-level aggregation is keyed by scenario or business dimension, not by a
fixed five-area public taxonomy.

## 9. Current Constraints

- The public benchmark contract is scenario-based. Some legacy or internal code
  constructs may still exist, but they should not be treated as the public
  benchmark taxonomy.
- Trace richness depends on adapter fidelity. Agents that only expose final
  answers can still be benchmarked, but intermediate artifacts will be less
  informative.
- Judge quality depends on the quality of the case rubric and the configured
  judge models.
- `dataset/` is treated as the primary English benchmark set, and `dataset-zh/`
  should remain aligned with it over time.
