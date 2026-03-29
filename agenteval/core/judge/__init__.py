"""
Judge Module

Multi-model LLM evaluation for AgentEval.

Exports:
    JudgeClient: Abstract base class for LLM clients
    AnthropicJudgeClient: Claude client implementation
    OpenAIJudgeClient: OpenAI client implementation
    Judge: Main orchestrator for evaluation
"""

from .clients import AnthropicJudgeClient, JudgeClient, OpenAIJudgeClient
from .orchestrator import Judge

__all__ = [
    "AnthropicJudgeClient",
    "Judge",
    "JudgeClient",
    "OpenAIJudgeClient",
]
