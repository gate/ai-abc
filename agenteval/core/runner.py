"""
Execution Engine - Runner

Main controller for the producer-consumer framework.

This module implements the core execution engine of the evaluation system
using a producer-consumer architecture:
- Producer: CaseLoader streams test cases from the filesystem
- Consumer pool: multiple worker coroutines execute cases concurrently
- Queue: asyncio.Queue decouples producers from consumers

Flow overview:
1. Runner creates a timestamped root directory for the run
2. Starts a producer coroutine to stream test cases into the queue
3. Starts N worker coroutines to consume and execute cases
4. Producer sends sentinel values (`None`) to stop consumers
5. Waits for all work to finish and aggregates results into a report

Concurrency control:
- Uses asyncio.Semaphore to limit concurrency
- SessionManager and Judge are shared from the Runner context
- Aggregator uses asyncio.Lock for thread safety
"""

import asyncio
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from ..config.config_loader import ConfigManager
from ..core.aggregator import Aggregator
from ..core.case_loader import CaseLoader
from ..core.judge import Judge
from ..core.prompt_builder import PromptBuilder
from ..core.tool_checker import ToolChecker
from ..models import EvaluationResult, TestCase
from ..core.session_manager import SessionManager


class Runner:
    """
    Main execution controller for the producer-consumer workflow.

    Responsibilities:
    1. Create the timestamped root directory for a run
    2. Start the producer coroutine and stream cases without loading everything into memory
    3. Start the worker pool and execute cases concurrently
    4. Wait for both the producer and all workers to finish
    5. Build the final report payload through Aggregator

    Attributes:
        config: ConfigManager - global configuration manager
        max_concurrent: int - maximum concurrency, i.e. worker count
        semaphore: asyncio.Semaphore - concurrency control primitive
        aggregator: Aggregator - thread-safe result aggregator
        run_timestamp: str - timestamp used for naming this run
    """

    def __init__(self, config_manager: ConfigManager, max_concurrent: int = 10):
        """
        Initialize the Runner.

        Args:
            config_manager: Configuration manager instance (singleton)
            max_concurrent: Maximum concurrency, i.e. how many cases run at once
        """
        self.config = config_manager
        self.max_concurrent = max_concurrent
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.aggregator = Aggregator()
        self.run_timestamp: str = ""
        self.judge: Optional[Judge] = None
        # Progress counters
        self._total_cases: int = 0
        self._completed_cases: int = 0
        self._progress_lock = asyncio.Lock()

    async def run(
            self, cases_dir: Path, dimensions: Optional[List[str]] = None
    ) -> EvaluationResult:
        """
        Execute all test cases. This is the main entry point.

        It coordinates producers and consumers across the full evaluation flow.

        Execution flow:
        1. Create the timestamped root directory `results/{timestamp}/`
        2. Create an asyncio.Queue as the work queue
        3. Start the producer coroutine to stream test cases
        4. Start N worker coroutines to process cases concurrently
        5. After loading all cases, the producer sends N `None` sentinels
        6. Workers exit when they receive `None`
        7. Wait for all coroutines to finish
        8. Generate the final report through Aggregator

        Args:
            cases_dir: Root test case directory containing dimension subdirectories
            dimensions: Optional dimensions to load; `None` means load all

        Returns:
            EvaluationResult: Full evaluation result including summary and per-dimension scores

        Example:
            >>> runner = Runner(config, max_concurrent=10)
            >>> result = await runner.run(Path("./cases"), dimensions=["tool_calling"])
            >>> print(f"Total: {result.summary.total_cases}")
        """
        # Create the timestamped root directory, e.g. results/YYYYMMDD_HHMMSS/
        self.run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = Path(f"results/{self.run_timestamp}")
        run_dir.mkdir(parents=True, exist_ok=True)

        # Initialize Judge
        if self.config.judge and self.config.judge.models:
            self.judge = Judge(self.config.judge.models, self.run_timestamp)
        else:
            raise ValueError("No Judge config")

        print(f"Starting evaluation run: {self.run_timestamp}")
        print(f"Results will be saved to: {run_dir}")

        # Create a bounded queue to prevent unbounded memory growth
        # Queue size = concurrency x 2 to keep workers busy without letting the producer outrun them
        queue: asyncio.Queue = asyncio.Queue(maxsize=self.max_concurrent * 2)

        # Start the producer coroutine that loads test cases
        producer_task = asyncio.create_task(
            self._producer(queue, cases_dir, dimensions)
        )

        # Create the worker pool; each worker is an independent coroutine
        workers = [
            asyncio.create_task(self._worker(queue)) for _ in range(self.max_concurrent)
        ]

        # Wait for the producer to finish loading all cases into the queue
        await producer_task

        # Wait for all workers to finish processing their cases
        await asyncio.gather(*workers)

        print("\nAll test cases completed!")

        # Build the final evaluation result
        return self._generate_result()

    async def _producer(
            self, queue: asyncio.Queue, cases_dir: Path, dimensions: Optional[List[str]]
    ):
        """
        Producer: stream test cases into the queue.

        Producer responsibilities:
        - Traverse all dimension directories under `cases_dir`
        - Parse YAML files, validate them, and create TestCase objects
        - Put TestCase objects into the queue
        - Stream cases one by one without loading everything into memory

        Shutdown handling:
        - After all cases are loaded, enqueue N `None` sentinels
          where N equals the number of workers
        - Consumers exit when they receive `None`

        Args:
            queue: Work queue; producer pushes TestCase objects and workers pull them
            cases_dir: Root test case directory
            dimensions: Optional list of dimensions to load
        """
        case_loader = CaseLoader(cases_dir)

        case_count = 0
        # Stream cases with async iteration to keep memory usage low
        async for case in case_loader.load_cases_streaming(dimensions):
            case_count += 1
            self._total_cases = case_count
            print(f"  📥 [{case_count}] Loaded case: {case.id} ({case.name})")
            await queue.put(case)

        # Send one sentinel to each worker so every worker can terminate cleanly
        for _ in range(self.max_concurrent):
            await queue.put(None)

    async def _worker(self, queue: asyncio.Queue):
        """
        Worker: pull cases from the queue and process them.

        Worker responsibilities:
        - Pull test cases from the queue, blocking when empty
        - Execute them through SessionManager.execute_case()
        - Record successful results in Aggregator or store errors otherwise
        - Catch exceptions so one failed case does not stop other work
        - Exit when a `None` sentinel is received

        State isolation:
        - Each worker owns its own SessionManager
        - This avoids state leakage across cases

        Error handling:
        - Case execution errors are recorded as `execution_error`
        - Worker-internal failures are recorded as `worker_error`
        - Errored cases do not contribute to scores but are included in the report summary

        Args:
            queue: Work queue
        """
        # Each worker owns its own SessionManager for state isolation
        session_manager = SessionManager(self.config, self.run_timestamp)

        try:
            await self._worker_loop(queue, session_manager)
        finally:
            # Release the connection pool held by this worker
            await session_manager.close()

    async def _worker_loop(self, queue: asyncio.Queue, session_manager: SessionManager):
        """Inner worker loop, separated to ensure close() runs in finally."""
        while True:
            # Wait until the queue has work available
            case = await queue.get()

            if case is None:
                # Received shutdown signal; exit the loop
                queue.task_done()
                break

            try:
                print(f"▶ Processing case: {case.id} ({case.name})")

                # Execute the test case as a multi-turn conversation
                execution_record = await session_manager.execute_case(case)

                if execution_record.status == "error":
                    # Record execution errors
                    await self.aggregator.add_error(
                        case_id=case.id,
                        dimension=case.dimension,
                        case_name=case.name,
                        error_type="execution_error",
                        error_detail=execution_record.error_info or "Unknown error",
                        difficulty=case.difficulty,
                    )
                else:
                    # Execution succeeded; move to the evaluation preparation stages
                    # ============================================
                    # Stage 1: ToolChecker
                    # Compare `test_case.expected_tools` with `execution_record.all_tool_calls`
                    # Produce ToolMatchResult for PromptBuilder and Judge
                    # Return None when expected_tools is empty
                    # ============================================
                    try:
                        tool_match = ToolChecker.check(case, execution_record)
                    except Exception as e:
                        await self.aggregator.add_error(
                            case_id=case.id,
                            dimension=case.dimension,
                            case_name=case.name,
                            error_type="tool_check_error",
                            error_detail=f"{type(e).__name__}: {str(e)}",
                            difficulty=case.difficulty,
                        )
                        print(f"  X Case {case.id} failed during execution: tool_check_error")
                        continue

                    # ============================================
                    # Stage 2: PromptBuilder
                    # Build the Judge prompt from the test case, execution record, and tool match
                    # Automatically write: results/{timestamp}/{dimension}/{case_id}/prompt.md
                    # The Judge stage can reuse that file or rebuild the prompt
                    # ============================================
                    prompt_builder = PromptBuilder(self.run_timestamp)
                    try:
                        judge_prompt = await prompt_builder.build(
                            test_case=case,
                            execution_record=execution_record,
                            tool_match=tool_match,
                        )
                    except Exception as e:
                        await self.aggregator.add_error(
                            case_id=case.id,
                            dimension=case.dimension,
                            case_name=case.name,
                            error_type="prompt_build_error",
                            error_detail=f"{type(e).__name__}: {str(e)}",
                            difficulty=case.difficulty,
                        )
                        print(f"  X Case {case.id} failed during execution: prompt_build_error")
                        continue

                    # ============================================
                    # Stage 3: Judge - run the LLM evaluation
                    # ============================================
                    try:
                        judge_result = await self.judge.evaluate(case, judge_prompt)

                        # Check whether every Judge model failed, e.g. rate limits or timeouts
                        all_failed = all(
                            mr.fail_reason is not None
                            for mr in judge_result.model_results
                        )

                        if all_failed:
                            # Collect failure reasons
                            fail_reasons = [
                                mr.fail_reason for mr in judge_result.model_results
                            ]
                            await self.aggregator.add_error(
                                case_id=case.id,
                                dimension=case.dimension,
                                case_name=case.name,
                                error_type="judge_all_models_failed",
                                error_detail="; ".join(fail_reasons),
                                difficulty=case.difficulty,
                            )
                            print(f"  X Case {case.id} all judge models failed")
                        else:
                            await self.aggregator.add_result(
                                case_id=case.id,
                                dimension=case.dimension,
                                case_name=case.name,
                                judge_result=judge_result,
                                difficulty=case.difficulty,
                            )
                            print(
                                f"  ✓ Case {case.id} judged successfully (median: {judge_result.median_score:.2f})"
                            )
                    except Exception as e:
                        await self.aggregator.add_error(
                            case_id=case.id,
                            dimension=case.dimension,
                            case_name=case.name,
                            error_type="judge_error",
                            error_detail=f"{type(e).__name__}: {str(e)}",
                            difficulty=case.difficulty,
                        )
                        print(f"  X Case {case.id} judge Error: {str(e)}")

            except Exception as e:
                # Record worker-internal exceptions
                print(f"  ✗ Case {case.id} failed: {e}")
                await self.aggregator.add_error(
                    case_id=case.id,
                    dimension=case.dimension,
                    case_name=case.name,
                    error_type="worker_error",
                    error_detail=str(e),
                    difficulty=case.difficulty,
                )

            finally:
                # Update progress counters and print progress
                async with self._progress_lock:
                    self._completed_cases += 1
                    print(f"  📊 Progress: {self._completed_cases}/{self._total_cases} completed")
                # Mark the queue task as done so queue.join() can complete
                queue.task_done()

    def _generate_result(self) -> EvaluationResult:
        """
        Generate the final evaluation result.

        Pull all case results from Aggregator and build an EvaluationResult.
        This includes:
        - summary statistics such as totals, successes, and errors
        - per-dimension scores such as average, min, max, and standard deviation
        - error summaries grouped by type

        Returns:
            EvaluationResult: Complete evaluation result object
        """
        # Get summary statistics from Aggregator
        summary = self.aggregator.generate_summary()

        # Calculate per-dimension scores
        dimension_scores = self.aggregator.calculate_dimension_scores()

        # Calculate the overall score as the average across dimension scores
        if dimension_scores:
            overall_score = sum(
                ds.score for ds in dimension_scores.values()
            ) / len(dimension_scores)
        else:
            overall_score = 0.0

        # Get detailed case results grouped by dimension
        cases_by_dimension = self.aggregator.get_cases_by_dimension()

        return EvaluationResult(
            agent_name=(
                self.config.agent.agent_name
                if self.config.agent and self.config.agent.agent_name
                else "unknown"
            ),
            version_tag=(
                self.config.agent.version_tag
                if self.config.agent and self.config.agent.version_tag
                else "unknown"
            ),
            model=(
                self.config.agent.model
                if self.config.agent and self.config.agent.model
                else "unknown"
            ),
            run_at=datetime.now(),
            parser=self.config.agent.parser if self.config.agent else "unknown",
            overall_score=overall_score,
            summary=summary,
            dimension_scores=dimension_scores,
            cases_by_dimension=cases_by_dimension,
            errors_summary=summary.errors_by_type,
        )
