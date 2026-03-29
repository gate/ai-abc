"""
Gate DEX Adapter Implementation

DEX Chat API adapter, parallel to GateAIAdapter (gateai_adapter.py).

API: POST /api/v1/dex/chat (SSE, text/event-stream)
Headers: X-Gate-User-Id or X-Gate-Account-Id (one required), optional X-Gate-Applang, etc.
Body: conversation_id, query, optional attachments/context, allowed_skills, verbose

Live DEX streams often emit: message (+ answer chunks), think, workflow_finished,
workflow_started, feedback, etc. Tool traces may appear as debug events
(debug_type: tool_call / tool_result, payload in debug_data: tool, args, result).

Also supports doc-style text / tool_call / tool_result / done and Gate-style tool/args/result.
"""

import json
import logging
from typing import Any

from agenteval.adapters.sse.sse_base import SseAdapterBase
from agenteval.config.config_loader import AgentConfig
from agenteval.models import AgentResponse, HttpRequest, SseEvent, Step, ToolCall

logger = logging.getLogger(__name__)


class GateDexAdapter(SseAdapterBase):
    """
    Gate DEX (DEX Chat) adapter.

    Configure via eval_config.yaml:
        parser: gate_dex
        session_mode: body
        session_field: conversation_id
        extra_headers: x-gate-account-id / x-gate-user-id, x-gate-applang, etc.
    """

    def __init__(self):
        super().__init__()
        self.text_buffer: str = ""

    def build_request(
        self, session_id: str, message: str, config: AgentConfig
    ) -> HttpRequest:
        headers = self._build_sse_headers(config)

        body = {
            config.session_field: session_id,
            "query": message,
            "allowed_skills": [],
            "verbose": True,
        }

        self._add_auth_header(headers, config.api_key)

        return HttpRequest(url=config.url, headers=headers, body=body)

    async def parse_sse_stream(self, response):
        """
        Override standard SSE parsing to handle the GateDex data-only envelope.

        GateDex events arrive as data-only lines (no ``event:`` prefix):
            data: {"data": {"event": "message", "answer": "..."}}

        The base class requires an ``event:`` line to yield, so all GateDex
        events would be silently dropped. This override parses data-only
        lines and unwraps the inner envelope to recover the real event type.
        """
        current_data = None

        async for line in response.content:
            try:
                line = line.decode("utf-8").strip()

                if line.startswith("data:"):
                    data_str = line[5:].strip()
                    try:
                        current_data = json.loads(data_str)
                    except json.JSONDecodeError:
                        current_data = {"raw": data_str}

                elif line == "":
                    if current_data is not None:
                        raw_event = SseEvent(event_type="message", data=current_data)
                        yield self._unwrap_event(raw_event)
                        current_data = None

            except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as e:
                logger.debug("Skipping malformed SSE line: %s", e)
                continue

        # Emit the last event if stream does not end with a blank line
        if current_data is not None:
            raw_event = SseEvent(event_type="message", data=current_data)
            yield self._unwrap_event(raw_event)

    def _unwrap_event(self, event: SseEvent) -> SseEvent:
        """
        Unwrap the GateDex data.data envelope.

        Handles two shapes:
          - {"data": {"event": "...", ...}}   ← GateDex live stream
          - {"event": "...", ...}             ← flat shape (some edge cases)
        """
        data = event.data
        if not isinstance(data, dict):
            return event

        inner = data.get("data")
        if isinstance(inner, dict) and isinstance(inner.get("event"), str):
            et = inner["event"]
            rest = {k: v for k, v in inner.items() if k != "event"}
            return SseEvent(event_type=et, data=rest)

        if isinstance(data.get("event"), str) and data.get("event"):
            et = data["event"]
            rest = {k: v for k, v in data.items() if k != "event"}
            return SseEvent(event_type=et, data=rest)

        return event

    def _flush_text_buffer(self, step_type: str) -> None:
        if self.text_buffer:
            self.steps.append(Step(type=step_type, content=self.text_buffer))
            self.text_buffer = ""

    def _tool_call_fields(self, data: dict) -> tuple[str, dict]:
        name = data.get("tool_name") or data.get("tool") or ""
        if "tool_args" in data:
            args = data.get("tool_args") or {}
        else:
            args = data.get("args") or {}
        if not isinstance(args, dict):
            args = {}
        return name, args

    def _tool_result_payload(self, data: dict):
        if "results" in data:
            return data.get("results")
        return data.get("result", {})

    def _tool_result_name(self, data: dict) -> str:
        return data.get("tool_name") or data.get("tool") or ""

    def on_event(self, event: SseEvent) -> None:
        event_type = event.event_type
        data = event.data

        if event_type == "text":
            content = data.get("content", "")
            if content:
                self.text_buffer += content

        elif event_type == "message":
            chunk = data.get("answer") or data.get("content") or ""
            if chunk:
                self.text_buffer += chunk

        elif event_type == "think":
            msg = data.get("message") or data.get("answer") or ""
            if msg:
                self.steps.append(Step(type="thought", content=msg))

        elif event_type == "reasoning_start":
            todos = data.get("todos", [])
            todo_str = "\n".join(todos) if isinstance(todos, list) else str(todos)
            self.steps.append(Step(type="thought", content=todo_str))

        elif event_type == "tool_call":
            tool_name, tool_args = self._tool_call_fields(data)
            self.tool_calls.append(ToolCall(name=tool_name, arguments=tool_args))
            self.steps.append(
                Step(
                    type="action",
                    name=tool_name,
                    arguments=tool_args,
                    content="",
                )
            )

        elif event_type == "tool_result":
            tool_result = self._tool_result_payload(data)
            if self.tool_calls:
                if isinstance(tool_result, list) and len(tool_result) > 0:
                    self.tool_calls[-1].result = tool_result[0]
                else:
                    self.tool_calls[-1].result = tool_result

            self.steps.append(
                Step(
                    type="observation",
                    name=self._tool_result_name(data),
                    result=tool_result,
                    content="",
                )
            )

        elif event_type == "error":
            error_msg = data.get("message", "")
            if error_msg:
                self.steps.append(
                    Step(type="observation", content=f"Error: {error_msg}")
                )

        elif event_type == "debug":
            dtype = data.get("debug_type") or ""
            dd = data.get("debug_data")
            if not isinstance(dd, dict):
                dd = {}
            if dtype == "tool_call":
                tool_name = dd.get("tool", "")
                tool_args = dd.get("args", {})
                if not isinstance(tool_args, dict):
                    tool_args = {}
                if tool_name:
                    self.tool_calls.append(
                        ToolCall(name=tool_name, arguments=tool_args)
                    )
                    self.steps.append(
                        Step(
                            type="action",
                            name=tool_name,
                            arguments=tool_args,
                            content="",
                        )
                    )
            elif dtype == "tool_result":
                tool_result = dd.get("result")
                tool_name = dd.get("tool", "")
                summarized = self._summarize_tool_result(tool_result)
                if self.tool_calls:
                    self.tool_calls[-1].result = summarized
                self.steps.append(
                    Step(
                        type="observation",
                        name=tool_name,
                        result=summarized,
                        content="",
                    )
                )

        elif event_type == "dynamic_card":
            dd = data.get("dynamic_data") or {}
            formatted = self._format_dynamic_card(dd)
            if formatted:
                self.text_buffer += "\n" + formatted + "\n"

        elif event_type == "message_card":
            pass  # Frontend card placeholder HTML, not added to buffer

        elif event_type in ("done", "workflow_finished"):
            self._flush_text_buffer("final_answer")

    def _summarize_tool_result(self, result) -> Any:
        """
        Summarize large tool results to avoid polluting evaluation prompts.

        Rules:
          - skill_content (get_skill_detail): keep name only
          - api_data list (chain-list etc.): replace with a note
          - card type (quote): keep type + summary only
          - everything else: pass through as-is
        """
        if not isinstance(result, dict):
            return result

        # get_skill_detail → keep only the skill name from the skill doc
        if "skill_content" in result:
            content = result["skill_content"]
            # Try to extract name from YAML frontmatter
            name = ""
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("name:"):
                    name = line[5:].strip()
                    break
            return {"skill_name": name}

        # card type (quote response) → keep only type and summary
        if result.get("type") == "card":
            return {
                "type": "card",
                "card_type": result.get("card_type", ""),
                "card_summary": result.get("card_summary", ""),
            }

        # api_data is a list (chain-list etc.) → note item count, omit content
        api_data = result.get("api_data")
        if isinstance(api_data, list):
            return {
                "type": result.get("type", "result"),
                "note": f"Returned {len(api_data)} items; content omitted, does not affect scoring",
            }

        # api_data is a dict (search-token etc.) → may also be large
        if isinstance(api_data, dict):
            tokens = api_data.get("tokens")
            if isinstance(tokens, list):
                return {
                    "type": result.get("type", "result"),
                    "note": f"Returned {len(tokens)} token results; content omitted, does not affect scoring",
                }

        return result

    def _format_dynamic_card(self, data: dict) -> str:
        """
        Convert dynamic card data into human-readable text.

        Dispatches by card type. Unknown types are silently dropped
        to avoid polluting the prompt with noisy raw data.
        """
        card_type = data.get("type", "")
        if card_type == "web3_swap":
            return self._format_web3_swap_card(data.get("web3_swap") or {})
        # Unknown card types: return empty to avoid prompt noise
        return ""

    def _format_web3_swap_card(self, swap: dict) -> str:
        """Format a web3_swap card into a concise readable summary."""
        if not swap:
            return ""

        from_token = swap.get("from_token") or {}
        to_token = swap.get("to_token") or {}

        from_symbol = from_token.get("token_symbol", "")
        to_symbol = to_token.get("token_symbol", "")
        chain = from_token.get("chain_name", "")

        amount_in = swap.get("amount_in", "")
        amount_out = swap.get("amount_out", "")
        min_amount_out = swap.get("min_amount_out", "")
        gas_usd = swap.get("estimate_gas_fee_amount_usd", "")
        slippage = swap.get("slippage", "0")

        try:
            slippage_pct = f"{float(slippage) * 100:.1f}%"
        except (ValueError, TypeError):
            slippage_pct = slippage

        try:
            gas_usd_str = f"${float(gas_usd):.4f}"
        except (ValueError, TypeError):
            gas_usd_str = gas_usd

        lines = [
            "[Swap Preview]",
            f"- Chain: {chain}",
            f"- Pay: {amount_in} {from_symbol}",
            f"- Estimated receive: {amount_out} {to_symbol}",
            f"- Minimum receive: {min_amount_out} {to_symbol}",
            f"- Gas fee: {gas_usd_str}",
            f"- Slippage: {slippage_pct}",
        ]
        return "\n".join(lines)

    def _extract_content_from_steps(self) -> str:
        return "".join(
            step.content for step in self.steps if step.type == "final_answer"
        )

    def build_response(self) -> AgentResponse:
        if self.text_buffer:
            self._flush_text_buffer("final_answer")

        content = self._extract_content_from_steps()

        return AgentResponse(
            content=content,
            tool_calls=self.tool_calls,
            intermediate_steps=self.steps,
            latency_ms=0,
            error=None,
        )

    def reset(self) -> None:
        self.tool_calls.clear()
        self.steps.clear()
        self.text_buffer = ""
