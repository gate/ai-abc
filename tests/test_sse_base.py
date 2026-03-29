"""Tests for agenteval.adapters.sse.sse_base — SSE stream parsing and helpers."""

import pytest

from agenteval.adapters.sse.sse_base import SseAdapterBase
from agenteval.config.config_loader import AgentConfig
from agenteval.models import AgentResponse, HttpRequest, SseEvent


# Concrete stub for testing the abstract base class
class _StubAdapter(SseAdapterBase):
    def build_request(self, session_id, message, config):
        return HttpRequest(url="http://test", headers={}, body={})

    def on_event(self, event):
        pass

    def build_response(self):
        return AgentResponse(content="", latency_ms=0)

    def reset(self):
        self.tool_calls.clear()
        self.steps.clear()


# ---------------------------------------------------------------------------
# Helpers — fake aiohttp response content
# ---------------------------------------------------------------------------

class _FakeContent:
    """Simulates response.content async iterator yielding bytes lines."""

    def __init__(self, lines: list[str]):
        self._lines = [line.encode("utf-8") for line in lines]

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._lines:
            raise StopAsyncIteration
        return self._lines.pop(0)


class _FakeResponse:
    def __init__(self, lines: list[str]):
        self.content = _FakeContent(lines)


# =============================================================================
# parse_sse_stream
# =============================================================================

class TestParseSseStream:
    @pytest.mark.asyncio
    async def test_single_event(self):
        adapter = _StubAdapter()
        lines = [
            "event: text\n",
            'data: {"content": "hello"}\n',
            "\n",
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 1
        assert events[0].event_type == "text"
        assert events[0].data == {"content": "hello"}

    @pytest.mark.asyncio
    async def test_multiple_events(self):
        adapter = _StubAdapter()
        lines = [
            "event: text\n",
            'data: {"content": "a"}\n',
            "\n",
            "event: done\n",
            'data: {}\n',
            "\n",
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 2
        assert events[0].event_type == "text"
        assert events[1].event_type == "done"

    @pytest.mark.asyncio
    async def test_non_json_data_wrapped_in_raw(self):
        adapter = _StubAdapter()
        lines = [
            "event: msg\n",
            "data: not-json\n",
            "\n",
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 1
        assert events[0].data == {"raw": "not-json"}

    @pytest.mark.asyncio
    async def test_no_trailing_blank_line_still_emits(self):
        """If the stream ends without a blank line, the last event is still emitted."""
        adapter = _StubAdapter()
        lines = [
            "event: text\n",
            'data: {"content": "tail"}\n',
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 1
        assert events[0].data == {"content": "tail"}

    @pytest.mark.asyncio
    async def test_blank_line_without_event_ignored(self):
        adapter = _StubAdapter()
        lines = [
            'data: {"x": 1}\n',
            "\n",  # No preceding event: line → nothing yielded
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 0

    @pytest.mark.asyncio
    async def test_malformed_line_skipped(self):
        """Lines that cause decode errors are skipped."""
        adapter = _StubAdapter()
        # Mix a valid event with a non-UTF8 line won't happen in our fake,
        # but we can check that unknown prefixes are simply ignored.
        lines = [
            "event: text\n",
            "random-garbage-line\n",
            'data: {"ok": true}\n',
            "\n",
        ]
        events = [e async for e in adapter.parse_sse_stream(_FakeResponse(lines))]
        assert len(events) == 1
        assert events[0].data == {"ok": True}


# =============================================================================
# Helper methods
# =============================================================================

class TestSseHelpers:
    def test_build_sse_headers_default(self):
        adapter = _StubAdapter()
        config = AgentConfig(
            url="http://test",
            parser="test",
            session_mode="body",
            session_field="sid",
            api_key="",
        )
        headers = adapter._build_sse_headers(config)
        assert headers["Accept"] == "text/event-stream"
        assert headers["Content-Type"] == "application/json"

    def test_build_sse_headers_with_extras(self):
        adapter = _StubAdapter()
        config = AgentConfig(
            url="http://test",
            parser="test",
            session_mode="body",
            session_field="sid",
            api_key="",
            extra_headers={"X-Custom": "value"},
        )
        headers = adapter._build_sse_headers(config)
        assert headers["X-Custom"] == "value"

    def test_add_auth_header(self):
        adapter = _StubAdapter()
        headers = {}
        adapter._add_auth_header(headers, "my-key")
        assert headers["Authorization"] == "Bearer my-key"

    def test_add_auth_header_empty_key(self):
        adapter = _StubAdapter()
        headers = {}
        adapter._add_auth_header(headers, "")
        assert "Authorization" not in headers
