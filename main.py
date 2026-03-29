#!/usr/bin/env python3
"""
AgentEval CLI Entry Point

AgentEval command-line entry point that coordinates configuration loading,
evaluation execution, and report generation.

Usage:
    # Run with the default configuration
    python main.py

    # Run with a custom configuration
    python main.py --config /path/to/config.yaml

    # Evaluate only specific dimensions
    python main.py --dimensions tool_calling interaction

    # Specify the test case directory
    python main.py --cases-dir /path/to/cases

    # Adjust the concurrency level
    python main.py --max-concurrent 5

Execution flow:
1. Parse command-line arguments
2. Load the configuration file (YAML)
3. Validate configuration completeness
4. Create a Runner instance
5. Execute the evaluation asynchronously
6. Generate JSON and HTML reports
7. Print a summary

Exit codes:
    0 - Success, no error cases
    1 - Execution failed or some cases errored
    130 - Interrupted by user (Ctrl+C)
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

from agenteval.config.config_loader import ConfigManager, get_config
from agenteval.core.runner import Runner
from agenteval.report.html_generator import HTMLReportGenerator
from agenteval.report.json_generator import JSONReportGenerator


def parse_args():
    """
    Parse command-line arguments.

    Supported arguments:
        --config: Path to the config file (default: eval_config.yaml)
        --dimensions: Dimensions to evaluate, separated by spaces
        --cases-dir: Override the case directory from config
        --max-concurrent: Override the concurrency value from config

    Returns:
        argparse.Namespace: Parsed argument object
    """
    parser = argparse.ArgumentParser(
        description="AI-ABC: AI Agent Benchmark for Crypto",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Usage examples:
  # Run with the default configuration
  python main.py
  
  # Run with a custom configuration
  python main.py --config eval_config.yaml
  
  # Evaluate only tool-calling and interaction dimensions
  python main.py --dimensions tool_calling interaction
  
  # Use a specific test case directory
  python main.py --cases-dir ./my_cases
  
  # Limit concurrency to 5
  python main.py --max-concurrent 5
        """,
    )

    parser.add_argument(
        "--config",
        type=str,
        default="eval_config.yaml",
        help="Path to the config file (default: eval_config.yaml)",
    )

    parser.add_argument(
        "--dimensions",
        nargs="+",
        help="Dimensions to evaluate, separated by spaces. If omitted, all dimensions are evaluated.",
    )

    parser.add_argument(
        "--cases-dir",
        type=str,
        help="Override the case directory from the config file",
    )

    parser.add_argument(
        "--max-concurrent",
        type=int,
        help="Override the maximum concurrency from the config file",
    )

    return parser.parse_args()


async def main():
    """
    Main async entry point.

    Execution flow:
    1. Parse command-line arguments
    2. Load the config file with environment variable substitution support
    3. Validate configuration completeness
    4. Create a Runner and execute the evaluation
    5. Generate reports (JSON + HTML)
    6. Print a result summary

    Returns:
        int: Exit code (0=success, 1=failure, 130=user interrupt)
    """
    args = parse_args()
    total_start = time.time()

    # ========== 1. Load configuration ==========
    config_manager = get_config()
    config_path = Path(args.config)

    # Check whether the config file exists
    if not config_path.exists():
        print(f"Error: Config file does not exist: {config_path}")
        print("Hint: Create the config file or specify the correct path.")
        print("Example: cp eval_config.yaml.example eval_config.yaml")
        sys.exit(1)

    try:
        # Load config with environment variable substitution support, e.g. ${API_KEY}
        config_manager.load_from_file(str(config_path))
        print(f"✓ Config loaded successfully: {config_path}")
    except Exception as e:
        print(f"Error: Failed to load config file: {e}")
        sys.exit(1)

    # ========== 2. Validate configuration ==========
    # Ensure required config sections are loaded
    if config_manager.cases is None:
        print("Error: Case configuration is missing. Check the 'cases' section in the config file.")
        sys.exit(1)

    if config_manager.execution is None:
        print("Error: Execution configuration is missing. Check the 'execution' section in the config file.")
        sys.exit(1)

    # ========== 3. Apply command-line overrides ==========
    # Command-line arguments take precedence over the config file
    cases_dir = (
        Path(args.cases_dir) if args.cases_dir else Path(config_manager.cases.base_dir)
    )
    max_concurrent = args.max_concurrent or config_manager.execution.max_concurrent
    dimensions = args.dimensions or config_manager.cases.dimensions

    # Check whether the case directory exists
    if not cases_dir.exists():
        print(f"Error: Case directory does not exist: {cases_dir}")
        print("Hint: Create the directory or update 'cases.base_dir' in the config file.")
        sys.exit(1)

    # Print effective configuration
    print(f"✓ Case directory: {cases_dir}")
    print(f"✓ Max concurrency: {max_concurrent}")
    if dimensions:
        print(f"✓ Selected dimensions: {', '.join(dimensions)}")
    else:
        print("✓ Selected dimensions: all")
    print()

    # ========== 4. Initialize Runner ==========
    # Runner coordinates producers and consumers to execute all test cases
    runner = Runner(config_manager=config_manager, max_concurrent=max_concurrent)

    # ========== 5. Run evaluation ==========
    try:
        # Execute the evaluation asynchronously.
        # This starts the producer-consumer workflow for all test cases.
        result = await runner.run(cases_dir=cases_dir, dimensions=dimensions)

        # ========== 6. Generate reports ==========
        # Result directory: results/{timestamp}/
        run_dir = Path(f"results/{runner.run_timestamp}")

        # Generate the machine-readable JSON report
        json_gen = JSONReportGenerator()
        json_path = run_dir / "report.json"
        json_gen.generate(result, json_path)
        print(f"\n✓ JSON report saved: {json_path}")

        # Generate the visual HTML report
        html_gen = HTMLReportGenerator()
        html_path = run_dir / "report.html"
        html_gen.generate(result, html_path)
        print(f"✓ HTML report saved: {html_path}")

        # ========== 7. Print summary ==========
        print(f"\n{'=' * 50}")
        print("Evaluation completed!")
        print(f"Output directory: {run_dir}")
        print(f"\nOverall Score: {result.overall_score:.2f} (median)")
        print(
            f"Pass rate: {result.summary.pass_rate * 100:.0f}% "
            f"({result.summary.scored_cases} scored / {result.summary.total_cases} total)"
        )
        print(f"Error cases: {result.summary.error_cases}")

        # Show scores for each dimension
        if result.dimension_scores:
            print("\nPer-dimension scores (median):")
            for dim, ds in result.dimension_scores.items():
                print(
                    f"  {dim}: {ds.score:.2f}  "
                    f"(n={ds.scored_count}, min={ds.min_score:.2f}, max={ds.max_score:.2f})"
                )

        elapsed = time.time() - total_start
        minutes, seconds = divmod(int(elapsed), 60)
        print(f"Total elapsed time: {minutes}m {seconds}s")
        print(f"{'=' * 50}")

        # Return a non-zero exit code if any cases errored
        return 0 if result.summary.error_cases == 0 else 1

    except KeyboardInterrupt:
        # User interrupt (Ctrl+C)
        print("\n\nEvaluation interrupted by user")
        return 130
    except Exception as e:
        # Unexpected execution error
        print(f"\nError: Evaluation failed: {e}")
        import traceback

        traceback.print_exc()
        return 1


if __name__ == "__main__":
    # Run the async main function
    exit_code = asyncio.run(main())
    sys.exit(exit_code)
