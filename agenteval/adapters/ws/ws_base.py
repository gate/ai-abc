"""WebSocket adapter base module."""

from abc import abstractmethod
from typing import Dict

from agenteval.adapters.base import AgentAdapter
from agenteval.config.config_loader import AgentConfig
from agenteval.models import WsRequest


class WsAdapterBase(AgentAdapter):
    """Abstract base class for WebSocket adapters."""

    @abstractmethod
    def build_ws_request(self, config: AgentConfig) -> WsRequest:
        """Build WebSocket connection request details."""

    @abstractmethod
    def build_client_message(
        self,
        session_id: str,
        message: str,
        config: AgentConfig,
        context: Dict[str, str],
    ) -> Dict:
        """Build outbound JSON payload for one turn."""

    @abstractmethod
    def on_ws_message(self, message: Dict) -> None:
        """Handle one parsed WebSocket message."""

    @abstractmethod
    def is_terminal_message(self, message: Dict) -> bool:
        """Return whether the current message ends the turn."""

    @abstractmethod
    def has_error(self) -> bool:
        """Return whether the adapter has entered an error state."""
