"""
SSE Adapters Package

Contains all adapter implementations built on the
SSE (Server-Sent Events) protocol.

Available adapters:
    - GateAIAdapter: GateAI (skill agent) adapter
    - GateDexAdapter: DEX Chat adapter (parser: gate_dex)
    - DexGateAdapter: alias of GateDexAdapter (parser: dexgate)

Example:
    from agenteval.adapters.sse import GateDexAdapter

    adapter = GateDexAdapter()
    request = adapter.build_request(session_id, message, config)
"""

from .dexgate_adapter import DexGateAdapter
from .gate_dex_adapter import GateDexAdapter
from .gateai_adapter import GateAIAdapter
from .sse_base import SseAdapterBase

__all__ = [
    "DexGateAdapter",
    "GateDexAdapter",
    "GateAIAdapter",
    "SseAdapterBase",
]
