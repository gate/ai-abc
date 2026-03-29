"""
Agent Adapter Base Classes

Defines the abstract base class for agent adapters.
All data models are now imported from agenteval.models.
"""

from abc import ABC, abstractmethod
import uuid
from typing import TYPE_CHECKING

from ..models import SseEvent, HttpRequest, AgentResponse

if TYPE_CHECKING:
    from ..config.config_loader import AgentConfig


class AgentAdapter(ABC):
    """
    Abstract base class for agent adapters.

    Responsibilities:
    1. Build product-specific HTTP requests
    2. Parse product-specific SSE response events
    3. Build the final AgentResponse

    Implementations must handle both request construction and response parsing.
    """

    async def get_session_id(self, config: "AgentConfig") -> str:
        """Return the session ID to use for a test case."""
        return str(uuid.uuid4())

    @abstractmethod
    def build_request(
        self, session_id: str, message: str, config: "AgentConfig"
    ) -> HttpRequest:
        """
        Build the HTTP request.

        Args:
            session_id: Session ID
            message: User message
            config: Adapter configuration

        Returns:
            HttpRequest object
        """
        pass

    @abstractmethod
    def on_event(self, event: SseEvent):
        """
        Handle a single SSE event.

        Called once for each event received during SSE streaming.
        Implementations should parse the event and accumulate state here.

        Args:
            event: SSE event object
        """
        pass

    @abstractmethod
    def build_response(self) -> AgentResponse:
        """
        Build the final response.

        Called after the SSE stream ends to build an AgentResponse from
        accumulated state.

        Returns:
            AgentResponse object
        """
        pass

    @abstractmethod
    def reset(self):
        """
        Reset internal state.

        Called before each case starts to ensure state isolation.
        """
        pass
