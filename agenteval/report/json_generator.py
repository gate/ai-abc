"""
JSON Report Generator

Generates JSON evaluation reports.
"""

from pathlib import Path
from typing import Union

from ..models import EvaluationResult


class JSONReportGenerator:
    """JSON report generator."""

    def generate(self, result: EvaluationResult, output_path: Union[str, Path]):
        """
        Generate a JSON report.

        Args:
            result: Evaluation result
            output_path: Output file path
        """
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        json_content = result.model_dump_json(indent=2, ensure_ascii=False)

        with open(output_path, "w", encoding="utf-8") as f:
            f.write(json_content)
