"""
SSE Client Module

Low-level HTTP client for SSE communication.
"""

import asyncio
import time
from typing import Optional

import aiohttp

from agenteval.adapters.sse import SseAdapterBase
from agenteval.models import HttpRequest, AgentResponse


class SseClient:
    """
    Base SSE client.

    Responsibilities:
    1. Open the HTTP connection
    2. Send the request
    3. Receive the SSE stream and delegate parsing to the adapter

    SSE stream parsing is handled by adapter.parse_sse_stream(),
    allowing each adapter to define its own protocol format.

    The underlying aiohttp.ClientSession is lazily created and reused
    across requests to benefit from TCP connection pooling.
    Call `close()` when the client is no longer needed.
    """

    def __init__(self, timeout: int = 120):
        self.timeout = timeout
        self._session: Optional[aiohttp.ClientSession] = None

    def _get_session(self) -> aiohttp.ClientSession:
        """Return the shared session, creating it lazily if needed."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                read_bufsize=2**18,  # 256 KB to avoid "Chunk too big" on large SSE events
            )
        return self._session

    async def close(self) -> None:
        """Close the underlying session and release the connection pool."""
        if self._session is not None and not self._session.closed:
            await self._session.close()
            self._session = None

    async def send_request(
        self, request: HttpRequest, adapter: SseAdapterBase
    ) -> AgentResponse:
        """
        Send an SSE request and return the parsed response.

        Flow:
        1. Reset adapter state
        2. Open the HTTP connection
        3. Send the request
        4. Consume SSE events as a stream
        5. Call `adapter.on_event()` for each event
        6. Call `adapter.build_response()` after the stream ends
        7. Return an AgentResponse

        Args:
            request: HTTP request object
            adapter: AgentAdapter instance

        Returns:
            AgentResponse
        """
        # Reset adapter state
        adapter.reset()

        start_time = time.time()

        try:
            session = self._get_session()

            async with session.request(
                method=request.method,
                url=request.url,
                headers=request.headers,
                json=request.body,
            ) as response:
                if response.status != 200:
                    error_msg = f"HTTP {response.status}: {await response.text()}"
                    return AgentResponse(
                        content="",
                        error=error_msg,
                        latency_ms=(time.time() - start_time) * 1000,
                    )

                # Parse the SSE stream (delegated to adapter)
                async for event in adapter.parse_sse_stream(response):
                    adapter.on_event(event)

                # Build the final response
                result = adapter.build_response()
                result.latency_ms = (time.time() - start_time) * 1000

                return result

        except asyncio.TimeoutError:
            return AgentResponse(
                content="",
                error=f"Request timeout after {self.timeout}s",
                latency_ms=(time.time() - start_time) * 1000,
            )
        except Exception as e:
            return AgentResponse(
                content="", error=str(e), latency_ms=(time.time() - start_time) * 1000
            )

