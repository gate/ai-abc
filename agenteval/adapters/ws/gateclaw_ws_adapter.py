"""GateClaw WebSocket adapter implementation."""

import asyncio
import json
from datetime import datetime, timezone
from typing import Dict, List
from urllib.parse import quote

import aiohttp

from agenteval.adapters.ws.ws_base import WsAdapterBase
from agenteval.config.config_loader import AgentConfig
from agenteval.models import AgentResponse, HttpRequest, SseEvent, Step, ToolCall, WsRequest


class GateClawWsAdapter(WsAdapterBase):
    """GateClaw adapter based on captured WebSocket protocol."""

    def __init__(self):
        self.reset()

    # Compatibility methods required by AgentAdapter (unused for WS path)
    def build_request(self, session_id: str, message: str, config: AgentConfig) -> HttpRequest:
        raise NotImplementedError("GateClawWsAdapter only supports WebSocket transport")

    def on_event(self, event: SseEvent) -> None:
        raise NotImplementedError("GateClawWsAdapter does not parse SSE events")

    async def get_session_id(self, config: AgentConfig) -> str:
        """Create a new GateClaw conversation and return its ID."""
        gateclaw_conf = config.gateclaw or {}
        url = (
            f"{gateclaw_conf.get('base_http_url', '').rstrip('/')}"
            f"/api/web/v1/gateclaw/instances/{gateclaw_conf.get('instance_id', '')}/conversations"
        )

        headers = {
            "Accept": "*/*",
            "Content-Type": "application/json",
            "Cookie": gateclaw_conf.get("auth_cookie", ""),
        }
        headers.update(gateclaw_conf.get("create_conversation_headers", {}))

        verify_ssl = gateclaw_conf.get("verify_ssl", False)
        payload = {"model": config.model}

        timeout = aiohttp.ClientTimeout(total=config.timeout)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    url,
                    headers=headers,
                    json=payload,
                    ssl=verify_ssl,
                ) as response:
                    if response.status < 200 or response.status >= 300:
                        text = await response.text()
                        raise ValueError(
                            f"Failed to create GateClaw conversation: HTTP {response.status}: {text}"
                        )

                    data = await response.json()
        except asyncio.TimeoutError as exc:
            raise ValueError(
                f"GateClaw conversation creation timeout after {config.timeout}s"
            ) from exc
        except aiohttp.ContentTypeError as exc:
            raise ValueError("GateClaw conversation creation returned non-JSON response") from exc
        except aiohttp.ClientError as exc:
            raise ValueError(f"GateClaw conversation creation failed: {exc}") from exc

        conversation = data.get("conversation", {})
        conversation_id = conversation.get("id")
        if not conversation_id:
            raise ValueError("GateClaw conversation creation response missing conversation.id")
        self.gateway_session_key = conversation.get("gateway_session_key", "")
        return str(conversation_id)

    def build_ws_request(self, config: AgentConfig) -> WsRequest:
        gateclaw_conf = config.gateclaw or {}
        ws_url = f"{config.url}?instance_id={gateclaw_conf.get('instance_id', '')}"

        subprotocol_payload = quote(
            json.dumps(
                {
                    "token": gateclaw_conf.get("ws_token", ""),
                    "device_type": str(gateclaw_conf.get("device_type", "0")),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            safe="",
        )

        headers = {"Origin": gateclaw_conf.get("origin", "")}
        headers.update(config.extra_headers)

        return WsRequest(url=ws_url, headers=headers, subprotocols=[subprotocol_payload])

    def build_client_message(
        self,
        session_id: str,
        message: str,
        config: AgentConfig,
        context: Dict[str, str],
    ) -> Dict:
        message_id = context["message_id"]
        gateclaw_conf = config.gateclaw or {}
        self.expected_message_id = message_id

        return {
            "type": "client.input",
            "message_id": message_id,
            "ts": self._iso_ts(),
            "payload": {
                "session_id": "",
                "content": message,
                "format": "markdown",
                "metadata": {
                    "client_message_id": message_id,
                    "response_language": gateclaw_conf.get(
                        "response_language", "zh-CN"
                    ),
                },
            },
        }

    def on_ws_message(self, message: Dict) -> None:
        msg_type = message.get("type", "")
        payload = message.get("payload", {})

        if msg_type == "server.ack":
            self.ack_message_id = payload.get("message_id", "")
            if payload.get("conversation_id"):
                self.ack_conversation_id = payload["conversation_id"]
            self.ack_seen = True
            if self.expected_message_id and self.ack_message_id != self.expected_message_id:
                self.error_message = (
                    "WS ack message_id mismatch: "
                    f"expected={self.expected_message_id}, actual={self.ack_message_id}"
                )
            return

        if msg_type == "server.delta":
            delta = payload.get("delta", "")
            if not delta:
                return
            index = payload.get("index")
            if isinstance(index, int):
                self.delta_parts.append((index, delta))
            else:
                self.delta_parts.append((10**9 + len(self.delta_parts), delta))
            return

        if msg_type == "server.message.final":
            self.final_content = payload.get("content", "")
            if payload.get("session_id"):
                self.remote_session_id = payload["session_id"]
            return

        if msg_type == "server.event":
            event_name = payload.get("event_name")
            phase = payload.get("phase")
            if event_name == "gateway.agent.lifecycle":
                self.lifecycle_events.append(f"{phase}")
                run_id = payload.get("run_id", "")
                if run_id:
                    self.run_ids.append(run_id)
                if payload.get("session_id"):
                    self.remote_session_id = payload["session_id"]

    def is_terminal_message(self, message: Dict) -> bool:
        msg_type = message.get("type", "")
        payload = message.get("payload", {})
        if msg_type == "server.message.final":
            return True
        if msg_type == "server.event":
            return (
                payload.get("event_name") == "gateway.agent.lifecycle"
                and payload.get("phase") == "end"
            )
        return False

    def has_error(self) -> bool:
        return bool(self.error_message)

    def build_response(self) -> AgentResponse:
        if self.error_message:
            return AgentResponse(
                content="",
                tool_calls=self.tool_calls,
                intermediate_steps=[],
                error=self.error_message,
            )

        content = self.final_content
        if not content and self.delta_parts:
            sorted_parts = sorted(self.delta_parts, key=lambda x: x[0])
            content = "".join(part for _, part in sorted_parts)

        if not self.ack_seen:
            return AgentResponse(
                content="",
                tool_calls=self.tool_calls,
                intermediate_steps=[],
                error="WS ack not received",
            )

        steps: List[Step] = []
        if self.lifecycle_events:
            steps.append(
                Step(
                    type="thought",
                    content=f"lifecycle={'/'.join(self.lifecycle_events)}",
                )
            )

        return AgentResponse(
            content=content,
            tool_calls=self.tool_calls,
            intermediate_steps=steps,
            error=None,
        )

    def reset(self) -> None:
        self.delta_parts: List[tuple[int, str]] = []
        self.final_content: str = ""
        self.tool_calls: List[ToolCall] = []
        self.lifecycle_events: List[str] = []
        self.run_ids: List[str] = []
        self.ack_message_id: str = ""
        self.ack_conversation_id: str = ""
        self.remote_session_id: str = ""
        self.expected_message_id: str = ""
        self.error_message: str = ""
        self.ack_seen: bool = False
        self.gateway_session_key: str = ""

    @staticmethod
    def _iso_ts() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
            "+00:00", "Z"
        )
