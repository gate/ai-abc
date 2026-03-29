"""
Configuration Management Module

Loads and manages all configuration for AgentEval.
Uses singleton pattern for global access.
"""

import logging
import os
import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

import yaml
from pydantic import BaseModel, Field


# ============================================================
# Token budget model registry
# ============================================================


class Provider(str, Enum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"


@dataclass(frozen=True)
class ModelInfo:
    """Model metadata."""

    provider: Provider
    max_context_tokens: int
    token_estimate_factor: float
    temperature: float  # Recommended or constrained temperature for the model


# Official canonical model registry
MODEL_REGISTRY: Dict[str, ModelInfo] = {
    # Anthropic Claude family
    "claude-opus-4-6":           ModelInfo(Provider.ANTHROPIC, 200_000, 1.15, 0.0),
    "claude-sonnet-4-6":         ModelInfo(Provider.ANTHROPIC, 200_000, 1.15, 0.0),
    "claude-sonnet-4-5-20250929": ModelInfo(Provider.ANTHROPIC, 200_000, 1.15, 0.0),
    "claude-haiku-4-5-20251001": ModelInfo(Provider.ANTHROPIC, 200_000, 1.15, 0.0),
    "claude-sonnet-4-20250514":  ModelInfo(Provider.ANTHROPIC, 200_000, 1.15, 0.0),
    # OpenAI GPT family
    "gpt-5.4":     ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    "gpt-5.4-pro": ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    "gpt-5.3":     ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    "gpt-5-mini":  ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    # Moonshot Kimi family (OpenAI-compatible, base_url: https://api.moonshot.ai/v1)
    "kimi-k2.5":   ModelInfo(Provider.OPENAI, 256_000, 1.20, 1.0),
    # Internal gateway proxy models (OpenAI-compatible, authenticated via extra_headers)
    "claude-opus-4-5-20251101":  ModelInfo(Provider.OPENAI, 200_000, 1.15, 0.0),
    "qwen/qwen3-235B":       ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    "moonshotai/kimi-k2.5":   ModelInfo(Provider.OPENAI, 256_000, 1.20, 1.0),
    "gpt-5.2-2025-12-11":     ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
    "gpt-5.2":     ModelInfo(Provider.OPENAI, 200_000, 1.0, 0.0),
}


class AgentConfig(BaseModel):
    """Agent connection configuration."""

    url: str
    parser: str
    agent_name: str = ""
    version_tag: str = "unknown"
    model: str = ""
    api_key: str
    extra_headers: Dict[str, str] = Field(default_factory=dict)  # Adapter-specific headers
    extra_body: Dict[str, Any] = Field(default_factory=dict)  # Adapter-specific request body fields
    session_mode: str = "header"  # "header" | "body" | "ws_path"
    session_field: str = "X-Session-ID"
    timeout: int = 120
    gateclaw: Dict[str, Any] = Field(default_factory=dict)  # GateClaw-specific options


class CasesConfig(BaseModel):
    """Test case configuration."""

    base_dir: str
    dimensions: Optional[List[str]] = None


class ModelConfig(BaseModel):
    """Judge model configuration."""

    name: str
    provider: str  # "anthropic" / "openai"
    base_url: str
    api_key: str
    model: str
    timeout: int = 60
    max_context_tokens: int = 128000  # Context window limit, default 128K
    extra_headers: Dict[str, str] = Field(default_factory=dict)  # Extra headers required by gateways/proxies
    stream: bool = False  # Whether to use streaming requests
    max_output_tokens: int = 4096  # Maximum output token count
    use_max_completion_tokens: bool = False  # Use `max_completion_tokens` for gateways/newer APIs that require it


class JudgeConfig(BaseModel):
    """Judge configuration."""

    models: List[ModelConfig] = Field(default_factory=list)


class ExecutionConfig(BaseModel):
    """Execution settings."""

    max_concurrent: int = 10
    timeout_per_case: int = 300
    # Intermediate artifact switches. Disabling them speeds up runs and keeps only final reports.
    save_execution: bool = True  # execution.json
    save_prompt: bool = True  # prompt.md
    save_judgement: bool = True  # judgement.json
    prompt_language: str = "en"  # Language for judge prompts: "en" (default) or "zh"


class ConfigManager:
    """
    Configuration manager (global singleton).

    Responsibilities:
    1. Load all configuration at startup
    2. Support environment variable substitution
    3. Validate config values
    4. Provide shared access across modules
    """

    _instance: Optional["ConfigManager"] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.agent: Optional[AgentConfig] = None
        self.cases: Optional[CasesConfig] = None
        self.judge: Optional[JudgeConfig] = None
        self.execution: Optional[ExecutionConfig] = None
        self._initialized = True

    def load_from_file(self, config_path: str) -> None:
        """
        Load configuration from a YAML file.

        Args:
            config_path: Configuration file path
        """
        path = Path(config_path)
        if not path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")

        with open(path, "r", encoding="utf-8") as f:
            raw_config = yaml.safe_load(f)

        # Apply environment variable substitution
        processed_config = self._substitute_env_vars(raw_config)

        # Parse each config section
        self._parse_agent_config(processed_config.get("agent", {}))
        self._parse_cases_config(processed_config.get("cases", {}))
        self._parse_judge_config(processed_config.get("judge", {}))
        self._parse_execution_config(processed_config.get("execution", {}))

        # Validate the final config
        self._validate()

    def _substitute_env_vars(self, obj: Any) -> Any:
        """
        Recursively replace environment variables in config values.

        Supported formats:
        - ${VAR_NAME}
        - ${VAR_NAME:-default}
        """
        if isinstance(obj, dict):
            return {k: self._substitute_env_vars(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._substitute_env_vars(item) for item in obj]
        elif isinstance(obj, str):
            return self._replace_env_vars(obj)
        else:
            return obj

    def _replace_env_vars(self, value: str) -> str:
        """Replace environment variable placeholders inside a string."""
        pattern = r"\$\{([^}]+)\}"

        def replace(match):
            var_expr = match.group(1)
            if ":-" in var_expr:
                var_name, default = var_expr.split(":-", 1)
                return os.getenv(var_name, default)
            else:
                result = os.getenv(var_expr)
                if result is None:
                    logger.warning(
                        f"Environment variable '${{{var_expr}}}' is not set and has no default. "
                        "This may cause authentication or configuration errors."
                    )
                    return ""
                return result

        return re.sub(pattern, replace, value)

    def _parse_agent_config(self, config: Dict) -> None:
        """Parse the agent configuration section."""
        self.agent = AgentConfig(
            url=config.get("url", ""),
            parser=config.get("parser", "openclaw"),
            agent_name=config.get("agent_name", config.get("parser", "openclaw")),
            version_tag=config.get("version_tag", "unknown"),
            model=config.get("model", ""),
            api_key=config.get("api_key", ""),
            extra_headers=config.get("extra_headers", {}),
            extra_body=config.get("extra_body", {}),
            session_mode=config.get("session_mode", "header"),
            session_field=config.get("session_field", "X-Session-ID"),
            timeout=config.get("timeout", 120),
            gateclaw=config.get("gateclaw", {}),
        )

    def _parse_cases_config(self, config: Dict) -> None:
        """Parse the test case configuration section."""
        self.cases = CasesConfig(
            base_dir=config.get("base_dir", "./cases"),
            dimensions=config.get("dimensions"),
        )

    def _parse_judge_config(self, config: Dict) -> None:
        """Parse the judge configuration section."""
        models = []
        for model_conf in config.get("models", []):
            models.append(
                ModelConfig(
                    name=model_conf.get("name", ""),
                    provider=model_conf.get("provider", ""),
                    base_url=model_conf.get("base_url", ""),
                    api_key=model_conf.get("api_key", ""),
                    model=model_conf.get("model", ""),
                    timeout=model_conf.get("timeout", 60),
                    max_context_tokens=model_conf.get("max_context_tokens", 128000),
                    extra_headers=model_conf.get("extra_headers", {}),
                    stream=model_conf.get("stream", False),
                    max_output_tokens=model_conf.get("max_output_tokens", 4096),
                    use_max_completion_tokens=model_conf.get("use_max_completion_tokens", False),
                )
            )

        self.judge = JudgeConfig(models=models)

    def _parse_execution_config(self, config: Dict) -> None:
        """Parse the execution settings section."""
        self.execution = ExecutionConfig(
            max_concurrent=config.get("max_concurrent", 10),
            timeout_per_case=config.get("timeout_per_case", 300),
            save_execution=config.get("save_execution", True),
            save_prompt=config.get("save_prompt", True),
            save_judgement=config.get("save_judgement", True),
            prompt_language=config.get("prompt_language", "en"),
        )

    def _validate(self) -> None:
        """Validate configuration completeness and supported values."""
        if self.agent is None or not self.agent.url:
            raise ValueError("Agent URL is required")

        if self.cases is None or not self.cases.base_dir:
            raise ValueError("Cases base_dir is required")

        if self.judge is None or len(self.judge.models) == 0:
            raise ValueError("At least one judge model is required")

        # Validate session_mode
        if self.agent.session_mode not in ("header", "body", "ws_path"):
            raise ValueError("session_mode must be 'header', 'body', or 'ws_path'")
        if self.agent.session_mode == "ws_path":
            if not self.agent.session_field or "." not in self.agent.session_field:
                raise ValueError(
                    "session_field must be a non-empty dot path in ws_path mode"
                )

        # GateClaw-specific validation
        if self.agent.parser == "gateclaw_ws":
            gateclaw = self.agent.gateclaw or {}
            missing = []
            for key in ("instance_id", "ws_token", "origin", "base_http_url", "auth_cookie"):
                if not gateclaw.get(key):
                    missing.append(f"gateclaw.{key}")
            if not self.agent.model:
                missing.append("agent.model")
            if missing:
                raise ValueError(
                    f"gateclaw_ws parser requires fields: {', '.join(missing)}"
                )

        # Warn about judge models not in the registry (they can still be used
        # if registered at runtime via register_model)
        if self.judge and self.judge.models:
            unsupported = [
                m.model for m in self.judge.models if m.model not in MODEL_REGISTRY
            ]

            if unsupported:
                supported = sorted(MODEL_REGISTRY.keys())
                logger.warning(
                    f"The following judge models are not in the built-in registry: {unsupported}. "
                    f"Token budget checking will be skipped for these models. "
                    f"You can register them via ConfigManager.register_model(). "
                    f"Built-in models: {supported}"
                )


    @staticmethod
    def register_model(name: str, info: ModelInfo) -> None:
        """Register a custom model into MODEL_REGISTRY at runtime."""
        MODEL_REGISTRY[name] = info


def get_config() -> ConfigManager:
    """Return the configuration manager singleton."""
    return ConfigManager()


# ==================== Adapter configuration ====================

# Built-in adapter mapping table.
# If the `parser` field matches one of these keys, it is resolved to the class path below.
BUILTIN_ADAPTERS = {
    "gateai": "agenteval.adapters.sse.gateai_adapter.GateAIAdapter",
    "gateclaw_ws": "agenteval.adapters.ws.gateclaw_ws_adapter.GateClawWsAdapter",
    "gate_dex": "agenteval.adapters.sse.gate_dex_adapter.GateDexAdapter",
    "dexgate": "agenteval.adapters.sse.gate_dex_adapter.GateDexAdapter",
}


def resolve_adapter_class(identifier: str) -> str:
    """
    Resolve an adapter class path.

    Resolution order:
    1. If the identifier is a built-in adapter name in BUILTIN_ADAPTERS, return the mapped class path
    2. If the identifier is already a full class path (contains a dot), return it directly
    3. Otherwise raise an error

    Args:
        identifier: Config value such as "openclaw" or "my_package.module.AdapterClass"

    Returns:
        The fully qualified adapter class path

    Raises:
        ValueError: If the identifier is neither a built-in adapter nor a valid class path

    Examples:
        >>> resolve_adapter_class("gate-ai")
        'agenteval.adapters.openclaw_adapter.OpenClawAdapter'

        >>> resolve_adapter_class("my.custom.Adapter")
        'my.custom.Adapter'

        >>> resolve_adapter_class("invalid")
        ValueError: Unknown adapter 'invalid'...
    """
    # 1. Check the built-in mapping first
    if identifier in BUILTIN_ADAPTERS:
        return BUILTIN_ADAPTERS[identifier]

    # 2. Check whether this already looks like a full class path
    if "." in identifier:
        return identifier

    # 3. Otherwise it is neither built-in nor a valid path
    available = ", ".join(BUILTIN_ADAPTERS.keys())
    raise ValueError(
        f"Unknown adapter '{identifier}'. "
        f"Available built-in adapters: {available}. "
        f"Or provide full class path like 'my_package.module.AdapterClass'"
    )
