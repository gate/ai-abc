"""Tests for agenteval.config.config_loader — env vars, validation, adapter resolution."""

import os

import pytest
from pathlib import Path

from agenteval.config.config_loader import (
    ConfigManager,
    ModelInfo,
    MODEL_REGISTRY,
    Provider,
    resolve_adapter_class,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MINIMAL_YAML = """\
agent:
  url: "https://example.com/chat"
  parser: "gateai"
  api_key: "secret"
  session_mode: "body"
  session_field: "conversation_id"
cases:
  base_dir: "./cases"
judge:
  models:
    - name: "gpt-5.2"
      provider: "openai"
      base_url: "https://api.openai.com/v1"
      api_key: "judge-key"
      model: "gpt-5.2"
"""


@pytest.fixture(autouse=True)
def reset_singleton():
    """Reset ConfigManager singleton between tests."""
    ConfigManager._instance = None
    yield
    ConfigManager._instance = None


def _write_config(tmp_path: Path, content: str) -> str:
    p = tmp_path / "config.yaml"
    p.write_text(content, encoding="utf-8")
    return str(p)


# =============================================================================
# Environment variable substitution
# =============================================================================


class TestEnvVarSubstitution:
    def test_simple_env_var(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TEST_API_KEY", "my-secret")
        yaml = MINIMAL_YAML.replace('api_key: "secret"', 'api_key: "${TEST_API_KEY}"')
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.agent.api_key == "my-secret"

    def test_env_var_with_default(self, tmp_path, monkeypatch):
        monkeypatch.delenv("NONEXISTENT_VAR", raising=False)
        yaml = MINIMAL_YAML.replace(
            'api_key: "secret"', 'api_key: "${NONEXISTENT_VAR:-fallback}"'
        )
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.agent.api_key == "fallback"

    def test_missing_env_var_becomes_empty(self, tmp_path, monkeypatch):
        monkeypatch.delenv("MISSING_VAR", raising=False)
        yaml = MINIMAL_YAML.replace(
            'api_key: "secret"', 'api_key: "${MISSING_VAR}"'
        )
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.agent.api_key == ""


# =============================================================================
# Validation
# =============================================================================


class TestValidation:
    def test_missing_agent_url_raises(self, tmp_path):
        yaml = MINIMAL_YAML.replace('url: "https://example.com/chat"', 'url: ""')
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        with pytest.raises(ValueError, match="Agent URL"):
            mgr.load_from_file(path)

    def test_missing_cases_base_dir_raises(self, tmp_path):
        yaml = MINIMAL_YAML.replace('base_dir: "./cases"', 'base_dir: ""')
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        with pytest.raises(ValueError, match="Cases base_dir"):
            mgr.load_from_file(path)

    def test_no_judge_models_raises(self, tmp_path):
        yaml = MINIMAL_YAML.replace(
            """judge:
  models:
    - name: "gpt-5.2"
      provider: "openai"
      base_url: "https://api.openai.com/v1"
      api_key: "judge-key"
      model: "gpt-5.2"
""",
            "judge:\n  models: []\n",
        )
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        with pytest.raises(ValueError, match="judge model"):
            mgr.load_from_file(path)

    def test_invalid_session_mode_raises(self, tmp_path):
        yaml = MINIMAL_YAML.replace('session_mode: "body"', 'session_mode: "invalid"')
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        with pytest.raises(ValueError, match="session_mode"):
            mgr.load_from_file(path)

    def test_valid_config_loads_all_sections(self, tmp_path):
        path = _write_config(tmp_path, MINIMAL_YAML)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.agent is not None
        assert mgr.cases is not None
        assert mgr.judge is not None
        assert mgr.execution is not None
        assert mgr.agent.parser == "gateai"
        assert mgr.execution.max_concurrent == 10  # default


# =============================================================================
# Execution config defaults
# =============================================================================


class TestExecutionConfig:
    def test_defaults(self, tmp_path):
        path = _write_config(tmp_path, MINIMAL_YAML)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.execution.timeout_per_case == 300
        assert mgr.execution.save_execution is True
        assert mgr.execution.save_prompt is True
        assert mgr.execution.prompt_language == "en"

    def test_custom_execution_values(self, tmp_path):
        yaml = MINIMAL_YAML + """\nexecution:
  max_concurrent: 5
  timeout_per_case: 60
  save_execution: false
  prompt_language: "zh"
"""
        path = _write_config(tmp_path, yaml)
        mgr = ConfigManager()
        mgr.load_from_file(path)
        assert mgr.execution.max_concurrent == 5
        assert mgr.execution.timeout_per_case == 60
        assert mgr.execution.save_execution is False
        assert mgr.execution.prompt_language == "zh"


# =============================================================================
# resolve_adapter_class
# =============================================================================


class TestResolveAdapterClass:
    def test_builtin_gateai(self):
        cls = resolve_adapter_class("gateai")
        assert "GateAIAdapter" in cls

    def test_builtin_gate_dex(self):
        cls = resolve_adapter_class("gate_dex")
        assert "GateDexAdapter" in cls

    def test_custom_full_path(self):
        cls = resolve_adapter_class("my.package.MyAdapter")
        assert cls == "my.package.MyAdapter"

    def test_unknown_raises(self):
        with pytest.raises(ValueError, match="Unknown adapter"):
            resolve_adapter_class("nonexistent")


# =============================================================================
# register_model
# =============================================================================


class TestRegisterModel:
    def test_register_and_lookup(self):
        info = ModelInfo(Provider.OPENAI, 128_000, 1.0, 0.0)
        ConfigManager.register_model("test-model-xyz", info)
        assert "test-model-xyz" in MODEL_REGISTRY
        assert MODEL_REGISTRY["test-model-xyz"].max_context_tokens == 128_000
        # Cleanup
        del MODEL_REGISTRY["test-model-xyz"]


# =============================================================================
# File not found
# =============================================================================


class TestFileNotFound:
    def test_missing_file_raises(self):
        mgr = ConfigManager()
        with pytest.raises(FileNotFoundError):
            mgr.load_from_file("/nonexistent/path/config.yaml")
