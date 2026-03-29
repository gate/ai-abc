"""
LLM Judge Clients Module

All LLM communication clients for Judge evaluation.
Includes base class and implementations for Anthropic and OpenAI.
"""

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import AsyncGenerator, Dict, List, Optional, Tuple

from ...config.config_loader import MODEL_REGISTRY, ModelConfig
from ...models import JudgeCriteriaDimension, JudgePrompt

logger = logging.getLogger(__name__)


class JudgeClient(ABC):
    """Abstract Judge client base class used to talk to LLMs."""

    def __init__(self, config: ModelConfig):
        self.config: ModelConfig = config

    @abstractmethod
    async def evaluate_stream(self, prompt: JudgePrompt) -> AsyncGenerator[str, None]:
        """
        Evaluate in streaming mode and yield response chunks.

        Yields:
            Response text chunks, typically fragments of a JSON payload
        """
        yield ""
        return

    @abstractmethod
    async def evaluate_sync(self, prompt: JudgePrompt) -> str:
        """
        Evaluate in non-streaming mode and return the full response.

        Returns:
            Full response text
        """
        pass

    @abstractmethod
    def parse_response(
        self,
        full_response: str,
        criteria_dims: Optional[List[JudgeCriteriaDimension]] = None,
    ) -> Tuple[float, str, List[Dict], str]:
        """
        Parse a full model response.

        Args:
            full_response: Raw LLM response
            criteria_dims: Structured scoring dimensions from the case, used to source weights

        Returns:
            (total_score, feedback, dimensions, extracted_json_str)
        """
        pass

    @staticmethod
    def _calc_total_score(
        dimensions: List[Dict],
        criteria_dims: Optional[List[JudgeCriteriaDimension]] = None,
    ) -> float:
        """Compute the total score from dimension score × weight pairs.

        Prefer weights from `criteria_dims` when available; otherwise fall back
        to the weights returned by the model.
        """
        if not dimensions:
            return 0.0

        # Build a name -> weight map from the case definition
        weight_map = {}
        if criteria_dims:
            weight_map = {d.name: d.weight for d in criteria_dims}

        total_weight = 0.0
        weighted_sum = 0.0
        for d in dimensions:
            name = d.get("name", "")
            score = JudgeClient._safe_parse_score(d.get("score", 0))
            d["score"] = score  # Write back the normalized numeric score
            # Prefer the case-defined weight and fall back to the model output
            weight = float(weight_map.get(name, d.get("weight", 0)))
            # Write the resolved weight back so downstream consumers see the correct value
            d["weight"] = round(weight)
            total_weight += weight
            weighted_sum += score * weight

        if total_weight == 0:
            return 0.0
        return round(weighted_sum / total_weight, 2)

    @staticmethod
    def _safe_parse_score(raw) -> float:
        """Parse a score value defensively across common LLM output formats.

        Supported formats:
        - Plain numbers: 0.6, 1.0, 0
        - Tagged values: "partial=0.6", "pass=1.0", "fail=0.0"
        - Parenthesized forms: "(0.6)", "(partial=0.6)"

        Returns a float clamped to [0.0, 1.0].
        """
        value: float = 0.0

        if isinstance(raw, (int, float)):
            value = float(raw)
        else:
            raw_str = str(raw).strip().strip("()")
            # First try a direct float conversion
            try:
                value = float(raw_str)
            except ValueError:
                # Then try extracting from an "xxx=number" pattern
                match = re.search(r"=\s*([\d.]+)", raw_str)
                if match:
                    value = float(match.group(1))
                else:
                    # Finally try extracting any floating-point number
                    match = re.search(r"([\d.]+)", raw_str)
                    if match:
                        value = float(match.group(1))

        if value < 0.0 or value > 1.0:
            logger.warning(
                "Score value %.4f is outside [0, 1], clamping. Raw input: %r", value, raw
            )
            value = max(0.0, min(1.0, value))

        return value

    @staticmethod
    def _extract_json(full_response: str) -> Tuple[dict, str]:
        """
        Extract a JSON object from an LLM response.

        Supports multiple response layouts such as raw JSON, fenced markdown,
        or JSON with surrounding prose.

        Extraction order:
        1. Fenced code block (```json ... ``` or ``` ... ```)
        2. First '{' to last '}' fallback

        Returns:
            (parsed_dict, raw_json_str)
        """
        # 1. Try fenced code block first
        fence_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", full_response, re.DOTALL)
        if fence_match:
            json_str = fence_match.group(1).strip()
            try:
                data = json.loads(json_str)
                return data, json_str
            except json.JSONDecodeError:
                pass  # Fall through to brace-matching

        # 2. Fallback: first '{' to last '}'
        start_idx = full_response.find("{")
        end_idx = full_response.rfind("}")

        if start_idx == -1 or end_idx == -1:
            raise ValueError("No JSON found in response")

        json_str = full_response[start_idx: end_idx + 1]
        data = json.loads(json_str)
        return data, json_str


class AnthropicJudgeClient(JudgeClient):
    """Claude judge client with streaming support."""

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self._client = None

    def _get_client(self):
        """Lazily initialize the Anthropic client."""
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic(
                api_key=self.config.api_key, base_url=self.config.base_url
            )
        return self._client

    async def evaluate_stream(self, prompt: JudgePrompt) -> AsyncGenerator[str, None]:
        """Run a Claude evaluation in streaming mode."""
        client = self._get_client()
        model_info = MODEL_REGISTRY[self.config.model]

        stream = await client.messages.create(
            model=self.config.model,
            max_tokens=self.config.max_output_tokens,
            temperature=model_info.temperature,
            system=prompt.system_message,
            messages=[
                {"role": "user", "content": prompt.user_message},
            ],
            stream=True,
        )

        async for chunk in stream:
            if chunk.type == "content_block_delta":
                text = chunk.delta.text if hasattr(chunk.delta, "text") else ""
                if text:
                    yield text

    async def evaluate_sync(self, prompt: JudgePrompt) -> str:
        """Run a Claude evaluation in non-streaming mode."""
        client = self._get_client()
        model_info = MODEL_REGISTRY[self.config.model]

        response = await client.messages.create(
            model=self.config.model,
            max_tokens=self.config.max_output_tokens,
            temperature=model_info.temperature,
            system=prompt.system_message,
            messages=[
                {"role": "user", "content": prompt.user_message},
            ],
        )

        return response.content[0].text if response.content else ""

    def parse_response(
        self,
        full_response: str,
        criteria_dims: Optional[List[JudgeCriteriaDimension]] = None,
    ) -> Tuple[float, str, List[Dict], str]:
        """Parse the JSON returned by Claude."""
        try:
            data, json_str = self._extract_json(full_response)

            feedback = data.get("feedback", "")
            dimensions = data.get("dimensions", [])
            if not isinstance(dimensions, list):
                dimensions = []

            score = self._calc_total_score(dimensions, criteria_dims)
            return (score, feedback, dimensions, json_str)
        except Exception as e:
            raise ValueError(f"Failed to parse response: {e}")


class OpenAIJudgeClient(JudgeClient):
    """OpenAI judge client with streaming support."""

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self._client = None

    def _get_client(self):
        """Lazily initialize the OpenAI client."""
        if self._client is None:
            import openai

            self._client = openai.AsyncOpenAI(
                api_key=self.config.api_key,
                base_url=self.config.base_url,
                default_headers=self.config.extra_headers or None,
            )
        return self._client

    def _token_limit_kwargs(self) -> Dict:
        """Return `max_tokens` or `max_completion_tokens` based on config."""
        if self.config.use_max_completion_tokens:
            return {"max_completion_tokens": self.config.max_output_tokens}
        return {"max_tokens": self.config.max_output_tokens}

    async def evaluate_stream(self, prompt: JudgePrompt) -> AsyncGenerator[str, None]:
        """Run an OpenAI evaluation in streaming mode."""
        client = self._get_client()
        model_info = MODEL_REGISTRY[self.config.model]

        stream = await client.chat.completions.create(
            model=self.config.model,
            messages=[
                {"role": "system", "content": prompt.system_message},
                {"role": "user", "content": prompt.user_message},
            ],
            temperature=model_info.temperature,
            response_format={"type": "json_object"},
            stream=True,
            **self._token_limit_kwargs(),
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def evaluate_sync(self, prompt: JudgePrompt) -> str:
        """Run an OpenAI evaluation in non-streaming mode."""
        client = self._get_client()
        model_info = MODEL_REGISTRY[self.config.model]

        response = await client.chat.completions.create(
            model=self.config.model,
            messages=[
                {"role": "system", "content": prompt.system_message},
                {"role": "user", "content": prompt.user_message},
            ],
            temperature=model_info.temperature,
            response_format={"type": "json_object"},
            stream=False,
            **self._token_limit_kwargs(),
        )

        return response.choices[0].message.content or ""

    def parse_response(
        self,
        full_response: str,
        criteria_dims: Optional[List[JudgeCriteriaDimension]] = None,
    ) -> Tuple[float, str, List[Dict], str]:
        """Parse the JSON returned by OpenAI."""
        try:
            data, json_str = self._extract_json(full_response)

            feedback = data.get("feedback", "")
            dimensions = data.get("dimensions", [])
            if not isinstance(dimensions, list):
                dimensions = []

            score = self._calc_total_score(dimensions, criteria_dims)
            return (score, feedback, dimensions, json_str)
        except Exception as e:
            raise ValueError(f"Failed to parse response: {e}")
