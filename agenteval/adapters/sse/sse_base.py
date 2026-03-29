"""
SSE Adapter Base Module

Abstract base class for SSE adapters, providing shared SSE utility methods.

Inheritance:
    AgentAdapter (base.py)
        └── SseAdapterBase (this file)
            ├── GateAIAdapter
            ├── GateDexAdapter
            └── [other SSE adapters]

Usage:
    Subclass SseAdapterBase and implement all abstract methods:
    - build_request(): build the HTTP request
    - on_event(): parse an SSE event
    - build_response(): build the response object
    - reset(): clear adapter state

    Shared helper methods provided by the base class:
    - _build_sse_headers(): build standard SSE headers
    - _add_auth_header(): add an authentication header
"""

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Dict

from agenteval.adapters.base import AgentAdapter
from agenteval.config.config_loader import AgentConfig
from agenteval.models import SseEvent, HttpRequest, AgentResponse

logger = logging.getLogger(__name__)


class SseAdapterBase(AgentAdapter, ABC):
    """
    Abstract base class for SSE adapters.

    Provides a common framework for all Agent adapters built on the SSE protocol.
    Subclasses must implement the abstract methods, but can reuse the helper
    methods provided here.

    Attributes:
        tool_calls: Stored tool call records
        steps: Stored execution steps
    """

    def __init__(self):
        """Initialize adapter state."""
        self.tool_calls: list = []
        self.steps: list = []

    # ========== SSE stream parsing ==========

    async def parse_sse_stream(self, response) -> AsyncGenerator[SseEvent, None]:
        """
        Parse a standard SSE stream line by line.

        Standard SSE format (used by GateAI and others):
            event: event_type
            data: {"key": "value"}

        Subclasses may override this method to handle non-standard SSE formats
        (e.g., GateDexAdapter overrides to unwrap the data.data envelope).

        Args:
            response: aiohttp response object

        Yields:
            SseEvent objects
        """
        current_event: dict = {}

        async for line in response.content:
            try:
                line = line.decode("utf-8").strip()

                if line.startswith("event:"):
                    current_event["event"] = line[6:].strip()

                elif line.startswith("data:"):
                    data_str = line[5:].strip()
                    try:
                        current_event["data"] = json.loads(data_str)
                    except json.JSONDecodeError:
                        current_event["data"] = {"raw": data_str}

                elif line == "":
                    if "event" in current_event:
                        yield SseEvent(
                            event_type=current_event.get("event", "message"),
                            data=current_event.get("data", {}),
                        )
                        current_event = {}

            except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as e:
                logger.debug("Skipping malformed SSE line: %s", e)
                continue

        # Emit the last event if the stream does not end with a blank line
        if "event" in current_event:
            yield SseEvent(
                event_type=current_event.get("event", "message"),
                data=current_event.get("data", {}),
            )

    # ========== Reusable helper methods ==========

    def _build_sse_headers(self, config: AgentConfig) -> Dict[str, str]:
        """
        Build standard SSE request headers.

        Combine standard SSE headers with adapter-specific headers:
        - Accept: text/event-stream (required for SSE)
        - Content-Type: application/json
        - config.extra_headers: adapter-specific headers

        Args:
            config: Agent config containing extra_headers

        Returns:
            Merged headers dictionary

        Example:
            headers = self._build_sse_headers(config)
            # headers = {
            #     'Accept': 'text/event-stream',
            #     'Content-Type': 'application/json',
            #     'x-custom': 'value'  # from extra_headers
            # }
        """
        headers = {
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
        }

        # Merge adapter-specific headers with higher priority
        if config.extra_headers:
            headers.update(config.extra_headers)

        return headers

    def _add_auth_header(self, headers: Dict[str, str], api_key: str) -> None:
        """
        Add an authentication header.

        If an API key is provided, add Bearer token authentication.
        This mutates the provided headers dictionary in place.

        Args:
            headers: Headers dictionary to mutate
            api_key: API key
        """
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

    # ========== Abstract methods for subclasses ==========

    @abstractmethod
    def build_request(
        self, session_id: str, message: str, config: AgentConfig
    ) -> HttpRequest:
        """
        Build the SSE HTTP request.

        Subclasses must implement this to build an adapter-specific HTTP request.
        `_build_sse_headers()` and `_add_auth_header()` can be used as helpers.

        Args:
            session_id: Session ID used to preserve multi-turn context
            message: User message
            config: Agent config containing url, extra_headers, session_mode, etc.

        Returns:
            HttpRequest object

        Raises:
            ValueError or a related exception if request construction fails
        """
        pass

    @abstractmethod
    def on_event(self, event: SseEvent) -> None:
        """
        Handle an SSE event.

        Called whenever an SSE event is received. Subclasses should inspect
        `event.event_type`, parse the payload, and update internal state.

        Args:
            event: SSE event object containing event_type and data

        Note:
            This method is called repeatedly during streaming, once per event.
            Avoid expensive work here so the stream is not blocked.
        """
        pass

    @abstractmethod
    def build_response(self) -> AgentResponse:
        """
        Build the final response.

        Called after the SSE stream ends to build an AgentResponse from
        accumulated state.

        Returns:
            AgentResponse containing content, tool_calls, steps, and related data

        Note:
            This method is called exactly once, after the stream finishes.
        """
        pass

    @abstractmethod
    def reset(self) -> None:
        """
        Reset adapter state.

        Called before each test case starts to clear any prior state.
        Subclasses must implement this to guarantee isolation between cases.

        Note:
            Failing to clear state can leak data across cases.
        """
        pass
