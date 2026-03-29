"""
Judge Orchestrator Module

Main orchestrator for multi-model LLM evaluation.
Manages Judge clients, coordinates evaluation, and aggregates results.
"""

import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import List

import aiofiles

from ...config.config_loader import ModelConfig, get_config
from ...models import (
    JudgeDimensionScore,
    JudgePrompt,
    JudgeResult,
    ModelJudgeResult,
    TestCase,
)
from ...utils.token_budget_checker import check_budget
from .clients import AnthropicJudgeClient, JudgeClient, OpenAIJudgeClient


class Judge:
    """
    Main Judge orchestrator.

    Responsibilities:
    1. Manage multiple JudgeClient instances
    2. Invoke multiple models concurrently, optionally in streaming mode
    3. Parse responses and aggregate results
    4. Write `judgement.json` asynchronously
    """

    def __init__(self, model_configs: List[ModelConfig], run_timestamp: str):
        self.model_configs = model_configs
        self.run_timestamp = run_timestamp
        # List[JudgeClient] - supports repeated runs of the same model config, e.g. averaging 3 runs
        self.clients: List[JudgeClient] = []
        self._setup_clients()

    def _setup_clients(self):
        """Initialize all Judge clients."""
        for config in self.model_configs:
            if config.provider == "anthropic":
                self.clients.append(AnthropicJudgeClient(config))
            elif config.provider == "openai":
                self.clients.append(OpenAIJudgeClient(config))
            else:
                raise ValueError(f"Unknown provider: {config.provider}")

    async def evaluate(self, test_case: TestCase, prompt: JudgePrompt) -> JudgeResult:
        """
        Run multi-model evaluation.

        Flow:
        1. For each configured model:
           - create a JudgeClient
           - call the model, streaming if configured
           - accumulate the full response
           - parse it into structured scoring output
        2. Run all model evaluations concurrently
        3. Compute mean and median scores
        4. Write `judgement.json` asynchronously
        5. Return a JudgeResult
        """
        # Run all model evaluations concurrently
        tasks = [self._evaluate_single_model(client, prompt, test_case) for client in self.clients]

        model_results = await asyncio.gather(*tasks, return_exceptions=True)

        # Keep only ModelJudgeResult instances and filter out exceptions
        all_model_results = [
            r for r in model_results if isinstance(r, ModelJudgeResult)
        ]

        # Only count successful evaluations whose fail_reason is None
        success_results = [r for r in all_model_results if r.fail_reason is None]

        # Compute aggregate scores using successful evaluations only
        if success_results:
            scores = [r.score for r in success_results]
            mean_score = sum(scores) / len(scores)

            # Compute the median
            sorted_scores = sorted(scores)
            n = len(sorted_scores)
            if n % 2 == 0:
                median_score = (sorted_scores[n // 2 - 1] + sorted_scores[n // 2]) / 2
            else:
                median_score = sorted_scores[n // 2]
        else:
            # If every model failed, the aggregate score is 0.0
            mean_score = 0.0
            median_score = 0.0

        result = JudgeResult(
            model_results=all_model_results,
            mean_score=mean_score,
            median_score=median_score,
        )

        # Write the judgement file asynchronously
        if get_config().execution.save_judgement:
            await self._write_judgement_file(test_case, result)

        return result

    async def _evaluate_single_model(
        self,
        client: JudgeClient,
        prompt: JudgePrompt,
        test_case: TestCase,
    ) -> ModelJudgeResult:
        """Evaluate a single model."""
        start_time = time.time()

        # Read config from the client
        config = client.config
        model_name = config.name

        # 1. Check token limits and reserve 4000 tokens for model output
        budget_result = check_budget(
            system_message=prompt.system_message,
            user_message=prompt.user_message,
            model=config.model,
            reserved_for_output=4000,
        )

        if not budget_result.passed:
            duration_ms = (time.time() - start_time) * 1000
            return ModelJudgeResult(
                model=model_name,
                score=0.0,
                feedback=budget_result.error_message,
                fail_reason=f"Token limit exceeded: {budget_result.estimated_tokens} tokens > available {budget_result.budget} (max {budget_result.max_context_tokens} - 4000 reserve)",
                duration_ms=duration_ms,
                judge_time=datetime.now(),
                raw_response="",
            )

        try:
            # 2. Call the LLM in streaming or non-streaming mode based on config
            if config.stream:
                chunks = []
                async for chunk in client.evaluate_stream(prompt):
                    chunks.append(chunk)
                full_response = "".join(chunks)
            else:
                full_response = await client.evaluate_sync(prompt)

            # 3. Parse the response and extract a clean JSON string at the same time
            # Pass structured `judge_criteria` from the case so case-defined weights are used
            criteria_dims = None
            if test_case and isinstance(test_case.judge_criteria, list):
                criteria_dims = test_case.judge_criteria
            score, feedback, dimensions_data, raw_json = client.parse_response(
                full_response, criteria_dims=criteria_dims
            )

            # 4. Convert raw dimension data into JudgeDimensionScore objects
            dimensions = []
            for dim in dimensions_data:
                # `score` has already been normalized and written back in `_calc_total_score`
                dimensions.append(
                    JudgeDimensionScore(
                        name=dim.get("name", ""),
                        score=float(dim.get("score", 0.0)),
                        weight=int(dim.get("weight", 0)),
                        reason=dim.get("reason", ""),
                    )
                )

            duration_ms = (time.time() - start_time) * 1000

            return ModelJudgeResult(
                model=model_name,
                score=score,
                feedback=feedback,
                dimensions=dimensions,
                fail_reason=None,  # Success
                duration_ms=duration_ms,
                judge_time=datetime.now(),
                raw_response=raw_json,
            )

        except Exception as e:
            duration_ms = (time.time() - start_time) * 1000
            return ModelJudgeResult(
                model=model_name,
                score=0.0,
                feedback=f"Error: {str(e)}",
                fail_reason=f"Parse/LLM error: {str(e)}",
                duration_ms=duration_ms,
                judge_time=datetime.now(),
                raw_response="",
            )

    async def _write_judgement_file(self, case: TestCase, result: JudgeResult):
        """
        Write `judgement.json` asynchronously.

        Path: results/{timestamp}/{dimension}/{case_id}/judgement.json
        """
        run_dir = Path(f"results/{self.run_timestamp}")
        case_dir = run_dir / case.dimension / case.id
        case_dir.mkdir(parents=True, exist_ok=True)

        json_content = result.model_dump_json(indent=2, ensure_ascii=False)

        async with aiofiles.open(case_dir / "judgement.json", "w") as f:
            await f.write(json_content)
