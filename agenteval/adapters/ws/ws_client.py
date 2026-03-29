"""WebSocket client module.

The underlying aiohttp.ClientSession is lazily created and reused
across turns to benefit from TCP connection pooling.
Call `close()` when the client is no longer needed.
"""

import asyncio
import json
import time
from typing import Optional

import aiohttp

from agenteval.adapters.ws.ws_base import WsAdapterBase
from agenteval.models import AgentResponse


class WsClient:
    """Low-level WebSocket client for turn-based communication."""

    def __init__(self, timeout: int = 120):
        self.timeout = timeout
        self._session: Optional[aiohttp.ClientSession] = None

    def _get_session(self) -> aiohttp.ClientSession:
        """Return the shared session, creating it lazily if needed."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
            )
        return self._session

    async def close(self) -> None:
        """Close the underlying session and release the connection pool."""
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def send_turn(
        self,
        adapter: WsAdapterBase,
        config,
        payload: dict,
    ) -> AgentResponse:
        """Open a WS connection, send one turn, and parse streamed response."""
        adapter.reset()
        start_time = time.time()

        try:
            session = self._get_session()
            ws_request = adapter.build_ws_request(config)

            async with session.ws_connect(
                ws_request.url,
                headers=ws_request.headers,
                protocols=ws_request.subprotocols,
                timeout=self.timeout,
                heartbeat=30,
            ) as ws:
                await ws.send_str(json.dumps(payload, ensure_ascii=False))

                while True:
                    msg = await ws.receive(timeout=self.timeout)

                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            obj = json.loads(msg.data)
                        except json.JSONDecodeError:
                            continue

                        adapter.on_ws_message(obj)
                        if adapter.has_error() or adapter.is_terminal_message(obj):
                            break

                    elif msg.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSED,
                        aiohttp.WSMsgType.CLOSING,
                    ):
                        break
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        return AgentResponse(
                            content="",
                            error=str(ws.exception() or "WebSocket error"),
                            latency_ms=(time.time() - start_time) * 1000,
                        )

                result = adapter.build_response()
                result.latency_ms = (time.time() - start_time) * 1000
                return result

        except asyncio.TimeoutError:
            partial = adapter.build_response()
            partial.error = f"Request timeout after {self.timeout}s"
            partial.latency_ms = (time.time() - start_time) * 1000
            return partial
        except Exception as e:
            partial = adapter.build_response()
            partial.error = str(e)
            partial.latency_ms = (time.time() - start_time) * 1000
            return partial
