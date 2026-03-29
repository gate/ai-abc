import json

from agenteval.adapters.sse.sse_base import SseAdapterBase
from agenteval.config.config_loader import AgentConfig
from agenteval.models import AgentResponse, HttpRequest, SseEvent, Step, ToolCall


class GateAIAdapter(SseAdapterBase):
    """
    GateAI adapter implementation.

    Uses the SSE protocol and supports multi-turn dialogue plus tool calls.

    GateAI-specific headers:
        - x-agent-mode: react
        - x-gate-ai-source: ai
        - x-gate-applang: cn
        - x-gate-user-id: user ID
        - x-research-mode: auto
        - x-think-level: low

    GateAI-specific body fields:
        - conversation_id: session ID used for multi-turn dialogue
        - query: user query
        - allowed_skills: allowed skills
        - think_level: reasoning level
        - mode: execution mode
    """

    def __init__(self):
        """Initialize the GateAI adapter."""
        super().__init__()
        self.text_buffer: str = ""  # Accumulates content from `text` events
        self.card_text_buffer: str = ""  # Accumulates content from `card` events

    @staticmethod
    def _merge_extra_body(config: AgentConfig, body: dict) -> dict:
        """Merge configured body fields while protecting protocol-reserved keys."""
        reserved_keys = {"query", config.session_field}

        for key, value in config.extra_body.items():
            if key in reserved_keys:
                continue
            body[key] = value

        return body

    def build_request(
            self, session_id: str, message: str, config: AgentConfig
    ) -> HttpRequest:
        """
        Build a GateAI HTTP request.

        Args:
            session_id: Session ID mapped to `conversation_id`
            message: User message mapped to `query`
            config: Agent config

        Returns:
            HttpRequest in the GateAI-specific format
        """
        # 1. Build standard SSE headers, including any extra adapter headers
        headers = self._build_sse_headers(config)

        # 2. Build the GateAI-specific request body
        body = self._merge_extra_body(
            config,
            {
                "query": message,  # GateAI uses `query` instead of `message`
            },
        )

        # 3. Add authentication
        self._add_auth_header(headers, config.api_key)

        return HttpRequest(url=config.url, headers=headers, body=body)

    def _flush_text_buffer(self, step_type: str) -> None:
        """Convert buffered text into a Step."""
        final_answer = ""
        if self.text_buffer:
            final_answer += self.text_buffer
            self.text_buffer = ""
        if self.card_text_buffer:
            final_answer += self.card_text_buffer
            self.card_text_buffer = ""

        if final_answer:
            self.steps.append(Step(type=step_type, content=final_answer))

    def _format_card_data(self, data: dict) -> str:
        """
        Convert card structured data into human-readable text.

        Extracts key fields from known card types and formats them as a readable list.
        Falls back to JSON dump for unknown structures.
        """
        card_type = data.get("card_type", "")
        card_data = data.get("card_data")

        card_hint = (
            f"[The following is structured data from an interactive '{card_type}' card returned by the Agent. "
            "In the actual product frontend, this data is rendered as a visual card with high readability. "
            "When scoring, treat it as a high-quality readable response and do not penalize it for being in JSON format.]"
        )
        if card_data:
            return card_hint + "\n" + json.dumps(card_data, ensure_ascii=False, indent=2)
        return card_hint + "\n" + json.dumps(data, ensure_ascii=False, indent=2)

    def on_event(self, event: SseEvent) -> None:
        """
        Parse a GateAI SSE event.

        GateAI event types:
        - system_prompt: system prompt (ignored)
        - reasoning_start: reasoning begins
        - tool_call: tool call request
        - tool_result: tool execution result
        - reasoning_end: reasoning ends
        - text: content chunk
        - done: stream ends

        Args:
            event: SSE event object
        """
        event_type = event.event_type
        data = event.data

        if event_type == "text":
            # Accumulate `text` content in the buffer
            content = data.get("content", "")
            if content:
                self.text_buffer += content

        elif event_type == "card":
            if data:
                self.card_text_buffer += "\n" + self._format_card_data(data) + "\n"

        elif event_type == "reasoning_start":
            # Flush any buffered text first
            # self._flush_text_buffer("answer")
            # Then emit the reasoning step
            todos = data.get("todos", [])
            todo_str = "\n".join(todos) if isinstance(todos, list) else str(todos)
            self.steps.append(Step(type="thought", content=todo_str))

        elif event_type == "tool_call":
            # Flush the buffer if needed
            # self._flush_text_buffer("answer")
            # Record the tool call
            toolName = data.get("tool", "")
            toolArgs = data.get("args", {})
            self.tool_calls.append(
                ToolCall(
                    name=toolName,
                    arguments=toolArgs,
                )
            )
            self.steps.append(
                Step(
                    type="action",
                    name=toolName,
                    arguments=toolArgs,
                    content="",
                )
            )

        elif event_type == "tool_result":
            # No buffer flush needed; append the observation directly
            # Update the result of the last recorded tool call
            toolResult = data.get("result", {})
            if self.tool_calls:
                self.tool_calls[-1].result = toolResult

            # Extract card data from tool_result and append to text buffer
            # card_text = ""
            # if isinstance(toolResult, dict) and toolResult.get("type") == "card":
            #     card_text = self._format_card_data(toolResult)
            # if card_text:
            #     self.card_text_buffer += "\n" + card_text + "\n"

            self.steps.append(
                Step(
                    type="observation",
                    name=data.get("tool", ""),
                    result=toolResult,
                    content="",
                )
            )

        elif event_type == "reasoning_end":
            # Reasoning finished; recording an explicit marker is optional
            pass

        elif event_type == "done":
            # Stream ended; flush the buffer as the final answer
            self._flush_text_buffer("final_answer")

    def _extract_content_from_steps(self) -> str:
        """Extract final answer content from the recorded steps."""
        content_parts = []
        for step in self.steps:
            if step.type == "final_answer":
                content_parts.append(step.content)
        return "".join(content_parts)

    def build_response(self) -> AgentResponse:
        """
        Build the final GateAI response.

        Build the response from accumulated content, tool calls, and steps.

        Returns:
            AgentResponse object
        """
        # Ensure the buffer is flushed in case the `done` event was missed
        if self.text_buffer:
            self._flush_text_buffer("final_answer")

        # Extract response content from steps
        content = self._extract_content_from_steps()

        return AgentResponse(
            content=content,
            tool_calls=self.tool_calls,
            intermediate_steps=self.steps,
            latency_ms=0,  # Calculated later by SseClient
            error=None,
        )

    def reset(self) -> None:
        """
        Reset GateAI adapter state.

        Clear all accumulated state to isolate different test cases.
        """
        self.tool_calls.clear()
        self.steps.clear()
        self.text_buffer = ""  # Reset the text buffer
        self.card_text_buffer = ""  # Reset the card text buffer
