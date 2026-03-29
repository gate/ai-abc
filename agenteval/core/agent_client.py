"""Unified agent client abstraction for SSE and WebSocket transports."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict

from agenteval.adapters.base import AgentAdapter
from agenteval.adapters.sse.sse_client import SseClient
from agenteval.adapters.ws.ws_base import WsAdapterBase
from agenteval.adapters.ws.ws_client import WsClient
from agenteval.config.config_loader import AgentConfig
from agenteval.models import AgentResponse


def set_json_path(target: Dict[str, Any], path: str, value: Any) -> None:
    """Set a value in a nested dict via dot path; create intermediate objects."""
    keys = [k for k in path.split(".") if k]
    if not keys:
        raise ValueError("json path cannot be empty")

    cursor: Dict[str, Any] = target
    for key in keys[:-1]:
        child = cursor.get(key)
        if child is None:
            child = {}
            cursor[key] = child
        if not isinstance(child, dict):
            raise ValueError(f"path '{path}' collides with non-object key '{key}'")
        cursor = child

    cursor[keys[-1]] = value


class AgentClient(ABC):
    """Transport-agnostic client interface for one dialogue turn."""

    @abstractmethod
    async def send_turn(
        self,
        adapter: AgentAdapter,
        config: AgentConfig,
        run_session_id: str,
        message: str,
        message_id: str,
    ) -> AgentResponse:
        """Send one user turn and return parsed agent response."""

    async def close(self) -> None:
        """Release underlying connection resources. Override in subclasses."""


class SseAgentClient(AgentClient):
    """Agent client implementation for SSE adapters."""

    def __init__(self, timeout: int):
        self._client = SseClient(timeout=timeout)

    async def send_turn(
        self,
        adapter: AgentAdapter,
        config: AgentConfig,
        run_session_id: str,
        message: str,
        message_id: str,
    ) -> AgentResponse:
        request = adapter.build_request(
            session_id=run_session_id,
            message=message,
            config=config,
        )

        if config.session_mode == "header":
            request.headers[config.session_field] = run_session_id
        elif config.session_mode == "body":
            request.body[config.session_field] = run_session_id

        return await self._client.send_request(request=request, adapter=adapter)

    async def close(self) -> None:
        await self._client.close()


class WsAgentClient(AgentClient):
    """Agent client implementation for WebSocket adapters."""

    def __init__(self, timeout: int):
        self._client = WsClient(timeout=timeout)

    async def send_turn(
        self,
        adapter: AgentAdapter,
        config: AgentConfig,
        run_session_id: str,
        message: str,
        message_id: str,
    ) -> AgentResponse:
        if not isinstance(adapter, WsAdapterBase):
            raise ValueError("WsAgentClient requires an adapter extending WsAdapterBase")

        payload = adapter.build_client_message(
            session_id=run_session_id,
            message=message,
            config=config,
            context={
                "message_id": message_id,
            },
        )

        if config.session_mode == "ws_path":
            set_json_path(payload, config.session_field, run_session_id)

        return await self._client.send_turn(
            adapter=adapter,
            config=config,
            payload=payload,
        )

    async def close(self) -> None:
        await self._client.close()
