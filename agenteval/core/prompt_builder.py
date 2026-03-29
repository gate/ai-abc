"""
Prompt Builder Module

Constructs Judge prompts for LLM evaluation.
"""

import copy
import json
from pathlib import Path
from typing import Optional

import aiofiles
from pydantic import RootModel

from ..config.config_loader import get_config
from ..models import (
    ExecutionRecord,
    JudgePrompt,
    PromptContext,
    TestCase,
    ToolMatchResult,
)


# ============================================================
# System prompt: defines only role and output format.
# Evaluation focus is injected dynamically from each case's `judge_criteria`.
# ============================================================

_STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "system_prompt": (
            "You are a scoring expert for the AgentEval evaluation system.\n\n"
            "Your task is to score the agent's multi-turn conversation performance "
            "based on the 'Reference Answer' and 'Scoring Criteria'.\n\n"
            "## Workflow\n"
            "1. Read the 'Reference Answer' to understand what a reasonable agent response looks like for each turn\n"
            "2. Read the 'Agent Execution Record' to understand what the agent actually did\n"
            "3. Score each dimension strictly according to the pass/partial/fail conditions in the 'Scoring Criteria'\n"
            "4. Score each dimension independently (0.0–1.0); the final score is weighted automatically\n\n"
            "## Scoring Principles\n"
            "- Only score based on the dimensions and conditions defined in the 'Scoring Criteria'; do not invent your own rubric\n"
            "- pass = 1.0, fail = 0.0, partial defaults to 0.6 (use the specified value if the criteria defines one)\n"
            "- If the agent's performance falls between pass and fail but the criteria has no partial condition, treat it as fail\n"
            "- All reasonable strategies listed in the reference answer count as pass; do not penalize for strategy differences"
        ),
        "case_info_header": "## Test Case Info",
        "case_name_label": "Name",
        "case_desc_label": "Description",
        "expected_outcome_header": "## Reference Answer（⚠️ For reference only, not to be used as a scoring basis.）",
        "expected_outcome_missing": "(No reference answer provided; score independently based on the criteria.)",
        "execution_record_header": "## Agent Execution Record",
        "execution_record_intro": "Below is the complete conversation record of the agent in this test:",
        "tool_match_header": "## Tool Match Result (auto-detected)",
        "tool_match_expected": "Expected tools",
        "tool_match_actual": "Actual calls",
        "tool_match_matched": "Matched",
        "tool_match_missing": "Missing tools",
        "tool_match_unexpected": "Extra tools",
        "judge_criteria_header": "## Scoring Criteria (⚠️ Score strictly by the dimensions below)",
        "judge_criteria_missing": "(No scoring criteria provided; score holistically based on agent performance.)",
        "partial_score_hint": "(score {score})",
        "output_header": "## Output Requirements",
        "output_missing_criteria": "Please score holistically based on agent performance and return the result in JSON format.",
        "output_intro": "Return the scoring result strictly in JSON format, with a score for each dimension:",
        "output_reason_hint": "cite the agent's specific behavior",
        "output_notes": (
            "Notes:\n"
            "- Score only the dimensions listed in the Scoring Criteria above; do not add or omit any\n"
            "- score must be a plain number (e.g. 1.0, 0.6, 0.0); no text or equals signs\n"
            "- Determine score based on the pass/partial/fail conditions in the criteria\n"
            "- reason must cite the agent's specific behavior as evidence; avoid vague statements\n"
            "- Do not return total_score; the system calculates it automatically"
        ),
        "feedback_label": "one-sentence overall comment",
    },
    "zh": {
        "system_prompt": (
            "你是 AgentEval 评测系统的评分专家。\n\n"
            "你的任务是根据「参考答案」和「评分标准」，对 agent 的多轮对话表现进行评分。\n\n"
            "## 工作流程\n"
            "1. 阅读「参考答案」，理解每轮对话中 agent 的合理响应是什么\n"
            "2. 阅读「Agent 执行记录」，了解 agent 实际做了什么\n"
            "3. 严格按照「评分标准」中的维度和 pass/partial/fail 条件逐项打分\n"
            "4. 每个维度独立给分（0.0-1.0），最终按权重计算总分\n\n"
            "## 评分原则\n"
            "- 只依据「评分标准」中定义的维度和条件打分，不自行发明评判标准\n"
            "- pass = 1.0, fail = 0.0, partial 默认 = 0.6（评分标准中如有指定其他分数则按指定值）\n"
            "- 如果 agent 的表现介于 pass 和 fail 之间但评分标准未定义 partial，按 fail 处理\n"
            "- 参考答案中列出的多种合理策略均视为 pass，不因策略选择不同而扣分"
        ),
        "case_info_header": "## 测试用例信息",
        "case_name_label": "名称",
        "case_desc_label": "描述",
        "expected_outcome_header": "## 参考答案（⚠️ 仅作参考不作为评分依据）",
        "expected_outcome_missing": "（未提供参考答案，请根据评分标准独立判断）",
        "execution_record_header": "## Agent 执行记录",
        "execution_record_intro": "以下是 agent 在本次测试中的完整对话记录：",
        "tool_match_header": "## Tool 匹配结果（系统自动检测）",
        "tool_match_expected": "预期工具",
        "tool_match_actual": "实际调用",
        "tool_match_matched": "匹配成功",
        "tool_match_missing": "缺失工具",
        "tool_match_unexpected": "额外工具",
        "judge_criteria_header": "## 评分标准（⚠️ 严格按以下维度和条件评分）",
        "judge_criteria_missing": "（未提供评分标准，请根据 agent 表现综合评分）",
        "partial_score_hint": "（得分 {score}）",
        "output_header": "## 输出要求",
        "output_missing_criteria": "请根据 agent 表现综合评分，以 JSON 格式返回。",
        "output_intro": "请严格以 JSON 格式返回评分结果，按以下维度逐项打分：",
        "output_reason_hint": "引用 agent 具体行为",
        "output_notes": (
            "注意：\n"
            "- 严格按上面评分标准部分列出的维度打分，不要增加或遗漏维度\n"
            "- score 必须是纯数字（如 1.0、0.6、0.0），不要包含任何文字或等号\n"
            "- score 根据评分标准中的 pass/partial/fail 条件判定\n"
            "- reason 必须引用 agent 的具体行为作为依据，不要泛泛而谈\n"
            "- 不需要返回 total_score，系统会自动计算"
        ),
        "feedback_label": "一句话总评",
    },
}


class PromptBuilder:
    """
    Prompt construction module.

    Responsibilities:
    1. Build Judge prompts from test cases and execution records
    2. Inject `expected_outcome` and `judge_criteria`
    3. Inject tool match results when available
    4. Require the Judge to score each dimension separately
    5. Write `prompt.md` asynchronously
    """

    def __init__(self, run_timestamp: str):
        self.run_timestamp = run_timestamp

    @property
    def _lang(self) -> str:
        """Return the configured prompt language, defaulting to 'en'."""
        try:
            return get_config().execution.prompt_language or "en"
        except Exception:
            return "en"

    @property
    def _s(self) -> dict[str, str]:
        """Return the string table for the current language."""
        return _STRINGS.get(self._lang, _STRINGS["en"])

    async def build(
        self,
        test_case: TestCase,
        execution_record: ExecutionRecord,
        tool_match: Optional[ToolMatchResult] = None,
    ) -> JudgePrompt:
        """
        Build a Judge prompt.

        Args:
            test_case: Test case
            execution_record: Execution record
            tool_match: Optional tool match result

        Returns:
            JudgePrompt object
        """
        system_prompt = self._s["system_prompt"]

        context = PromptContext(
            test_case=test_case,
            execution_record=execution_record,
            tool_match=tool_match,
        )
        user_prompt = self._build_user_prompt(context)

        prompt = JudgePrompt(system_message=system_prompt, user_message=user_prompt)

        if get_config().execution.save_prompt:
            await self._write_prompt_file(test_case, prompt)

        return prompt

    def _build_user_prompt(self, context: PromptContext) -> str:
        """Build the user prompt."""
        sections = []

        # ---- 1. Basic test case information ----
        sections.append(self._build_case_info(context.test_case))

        # ---- 2. Reference answer (`expected_outcome`) ----
        sections.append(self._build_expected_outcome(context.test_case))

        # ---- 3. Agent execution record ----
        sections.append(self._build_execution_record(context.execution_record))

        # ---- 4. Tool match result (optional) ----
        if context.tool_match:
            sections.append(self._build_tool_match(context.tool_match))

        # ---- 5. Scoring criteria (`judge_criteria`) ----
        sections.append(self._build_judge_criteria(context.test_case))

        # ---- 6. Output format requirements ----
        sections.append(self._build_output_instructions(context.test_case))

        return "\n\n".join(sections)

    def _build_case_info(self, test_case: TestCase) -> str:
        """Build the basic case information section."""
        s = self._s
        lines = [
            s["case_info_header"],
            f"{s['case_name_label']}: {test_case.name}",
        ]
        if test_case.description:
            lines.append(f"{s['case_desc_label']}: {test_case.description}")
        return "\n".join(lines)

    def _build_expected_outcome(self, test_case: TestCase) -> str:
        """Build the reference-answer section for the Judge."""
        s = self._s
        lines = [s["expected_outcome_header"]]
        if test_case.expected_outcome:
            lines.append(test_case.expected_outcome)
        else:
            lines.append(s["expected_outcome_missing"])
        return "\n".join(lines)

    # Field exclusion strategy:
    # TurnExecution level: remove tool_calls (duplicated by steps) and duration_ms (not useful for scoring)
    # Step level: remove timestamp (not useful for scoring)
    EXCLUDED_TURN_FIELDS = {"tool_calls", "duration_ms"}
    EXCLUDED_STEP_FIELDS = {"timestamp"}

    def _build_execution_record(self, execution_record: ExecutionRecord) -> str:
        """Build the execution-record section after stripping redundant fields."""
        s = self._s
        cleaned_turns = self._clean_turns(execution_record.turns)

        lines = [
            s["execution_record_header"],
            "\n",
            s["execution_record_intro"],
            "\n",
            "```json",
            json.dumps(cleaned_turns, indent=2, ensure_ascii=False, default=str),
            "```",
        ]
        return "\n".join(lines)

    def _clean_turns(self, turns) -> list[dict]:
        """
        Deep-copy turns and remove fields that do not help Judge scoring.

        TurnExecution level:
        - tool_calls: fully duplicated by action/observation steps
        - duration_ms: latency is not meaningful for scoring

        Step level:
        - timestamp: step timestamp is not meaningful for scoring
        """
        raw = RootModel(turns).model_dump()
        cleaned = copy.deepcopy(raw)

        for turn in cleaned:
            for field in self.EXCLUDED_TURN_FIELDS:
                turn.pop(field, None)

            for step in turn.get("steps", []):
                for field in self.EXCLUDED_STEP_FIELDS:
                    step.pop(field, None)

        return cleaned

    def _build_tool_match(self, tool_match: ToolMatchResult) -> str:
        """Build the tool-match section."""
        s = self._s
        lines = [
            s["tool_match_header"],
            f"- {s['tool_match_expected']}: {tool_match.expected}",
            f"- {s['tool_match_actual']}: {tool_match.actual}",
            f"- {s['tool_match_matched']}: {tool_match.matched}",
            f"- {s['tool_match_missing']}: {tool_match.missing}",
            f"- {s['tool_match_unexpected']}: {tool_match.unexpected}",
        ]
        return "\n".join(lines)

    def _build_judge_criteria(self, test_case: TestCase) -> str:
        """Build the scoring-criteria section, the Judge's only rubric."""
        s = self._s
        lines = [s["judge_criteria_header"]]
        if not test_case.judge_criteria:
            lines.append(s["judge_criteria_missing"])
        else:
            lines.append("")
            for i, dim in enumerate(test_case.judge_criteria, 1):
                lines.append(f"### {i}. {dim.name} ({dim.weight}%)")
                lines.append(f"- **pass**: {dim.pass_}")
                if dim.partial:
                    score_hint = (
                        s["partial_score_hint"].format(score=dim.partial_score)
                        if dim.partial_score != 0.6
                        else ""
                    )
                    lines.append(f"- **partial**: {dim.partial}{score_hint}")
                lines.append(f"- **fail**: {dim.fail}")
                lines.append("")
        return "\n".join(lines)

    def _build_output_instructions(self, test_case: TestCase) -> str:
        """Build output instructions for per-dimension scoring."""
        s = self._s
        if not test_case.judge_criteria:
            return f"{s['output_header']}\n\n{s['output_missing_criteria']}"

        if self._lang == "zh":
            or_word = " 或 "
        else:
            or_word = " or "

        dims_template = []
        reason_hint = s["output_reason_hint"]
        for dim in test_case.judge_criteria:
            if dim.partial:
                score_hint = f"1.0{or_word}{dim.partial_score}{or_word}0.0"
            else:
                score_hint = f"1.0{or_word}0.0"
            dims_template.append(
                f'    {{"name": "{dim.name}", "score": "<number: {score_hint}>", "reason": "{reason_hint}"}}'
            )
        dims_json = ",\n".join(dims_template)
        feedback_label = s["feedback_label"]
        return (
            f"{s['output_header']}\n\n"
            f"{s['output_intro']}\n\n"
            f"```json\n"
            f"{{\n"
            f'  "dimensions": [\n'
            f"{dims_json}\n"
            f"  ],\n"
            f'  "feedback": "{feedback_label}"\n'
            f"}}\n"
            f"```\n\n"
            f"{s['output_notes']}"
        )

    async def _write_prompt_file(self, case: TestCase, prompt: JudgePrompt):
        """Write `prompt.md` asynchronously."""
        run_dir = Path(f"results/{self.run_timestamp}")
        case_dir = run_dir / case.dimension / case.id
        case_dir.mkdir(parents=True, exist_ok=True)

        content = f"# System Prompt\n\n{prompt.system_message}\n\n"
        content += f"# User Prompt\n\n{prompt.user_message}"

        async with aiofiles.open(case_dir / "prompt.md", "w") as f:
            await f.write(content)
