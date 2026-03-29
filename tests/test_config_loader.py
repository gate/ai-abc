from pathlib import Path

from agenteval.config.config_loader import AgentConfig, ConfigManager


def test_agent_config_extra_body_defaults_to_empty_dict():
    config = AgentConfig(
        url="https://example.com/chat",
        parser="gateai",
        api_key="secret",
    )

    assert config.extra_body == {}


def test_config_manager_loads_agent_extra_body(tmp_path: Path):
    config_path = tmp_path / "eval_config.yaml"
    config_path.write_text(
        """
agent:
  url: "https://example.com/chat"
  parser: "gateai"
  api_key: "secret"
  session_mode: "body"
  session_field: "conversation_id"
  extra_body:
    think_level: "low"
    mode: "auto"
    allowed_skills:
      - "spot-limit"
      - "assets-account"
cases:
  base_dir: "./dataset-zh"
judge:
  models:
    - name: "gpt-5.2"
      provider: "openai"
      base_url: "https://example.com/v1"
      api_key: "judge-key"
      model: "gpt-5.2"
""".strip(),
        encoding="utf-8",
    )

    manager = ConfigManager()
    manager.load_from_file(str(config_path))

    assert manager.agent is not None
    assert manager.agent.extra_body == {
        "think_level": "low",
        "mode": "auto",
        "allowed_skills": ["spot-limit", "assets-account"],
    }
