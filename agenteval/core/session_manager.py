"""
Execution Engine - Session Manager

Manages single test case execution with multi-turn dialogue support.

Supports dynamic loading of custom adapters:
- Specify the adapter through the `parser` field in config
- Built-in adapters such as "openclaw"
- Custom adapters by full class path, e.g. "my_package.MyAdapter"
"""

import asyncio
import importlib
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiofiles

from ..adapters.base import AgentAdapter
from agenteval.adapters.ws.ws_base import WsAdapterBase
from ..config.config_loader import ConfigManager, resolve_adapter_class
from ..core.agent_client import AgentClient, SseAgentClient, WsAgentClient
from ..models import ExecutionRecord, TestCase, TurnExecution


class SessionManager:
    """
    Session management module (the core worker-side executor).

    Responsibilities:
    1. Manage the session lifecycle
    2. Communicate with the agent through an SSE adapter
    3. Execute multi-turn dialogue turn by turn
    4. Collect and parse response data
    5. Write `execution.json` asynchronously
    """

    def __init__(self, config_manager: ConfigManager, run_timestamp: str):
        self.config = config_manager
        self.run_timestamp = run_timestamp
        self.client: Optional[AgentClient] = None
        self.adapter: Optional[AgentAdapter] = None
        self._setup_adapter()

    def _setup_adapter(self):
        """
        Initialize the SSE adapter, including custom adapters.

        Load the adapter class dynamically from config:
        - Built-in adapter: e.g. "openclaw" -> agenteval.adapters.openclaw_adapter.OpenClawAdapter
        - Custom adapter: e.g. "my_package.MyAdapter" -> import and instantiate dynamically
        """
        agent_config = self.config.agent
        if not agent_config:
            raise ValueError("Agent config not loaded")

        # Resolve the adapter class path
        adapter_class_path = resolve_adapter_class(agent_config.parser)

        # Dynamically import and instantiate the adapter class
        try:
            module_path, class_name = adapter_class_path.rsplit(".", 1)
            module = importlib.import_module(module_path)
            adapter_class = getattr(module, class_name)
            self.adapter = adapter_class()
        except (ImportError, AttributeError) as e:
            raise ValueError(
                f"Failed to load adapter class '{adapter_class_path}': {e}. "
                f"Please check if the module is installed and the class exists."
            )

        if isinstance(self.adapter, WsAdapterBase):
            if agent_config.session_mode != "ws_path":
                raise ValueError(
                    "WS adapters require session_mode='ws_path' for session injection"
                )
            self.client = WsAgentClient(timeout=agent_config.timeout)
        else:
            if agent_config.session_mode == "ws_path":
                raise ValueError(
                    "SSE adapters do not support session_mode='ws_path'"
                )
            self.client = SseAgentClient(timeout=agent_config.timeout)

    async def execute_case(self, case: TestCase) -> ExecutionRecord:
        """
        Execute a single test case as a multi-turn conversation.

        Flow:
        1. Generate a session ID (UUID)
        2. For each turn in `case.turns`:
           - Use the SSE stack to talk to the agent
           - Wait for the streamed response
           - Parse the response
           - Record a TurnExecution
        3. Aggregate all turns
        4. Write `execution.json` asynchronously
        5. Return an ExecutionRecord
        """
        if self.adapter is None:
            raise ValueError("Adapter not initialized")
        agent_config = self.config.agent
        if agent_config is None:
            raise ValueError("Agent config not loaded")
        session_id = await self.adapter.get_session_id(agent_config)
        turns = []
        all_tool_calls = []
        start_time = datetime.now()
        timeout = self.config.execution.timeout_per_case if self.config.execution else 300

        try:
            async with asyncio.timeout(timeout):
                for i, turn in enumerate(case.turns):
                    turn_result = await self._execute_turn(session_id, turn.content)
                    turns.append(turn_result)
                    all_tool_calls.extend(turn_result.tool_calls)

            end_time = datetime.now()

            record = ExecutionRecord(
                case_id=case.id,
                dimension=case.dimension,
                session_id=session_id,
                status="success",
                turns=turns,
                all_tool_calls=all_tool_calls,
                start_time=start_time,
                end_time=end_time,
            )

            # Write the result asynchronously
            if self.config.execution.save_execution:
                await self._write_execution_result(case, record)

            return record

        except TimeoutError:
            end_time = datetime.now()
            return ExecutionRecord(
                case_id=case.id,
                dimension=case.dimension,
                session_id=session_id,
                status="error",
                turns=turns,
                all_tool_calls=all_tool_calls,
                error_info=f"Case execution timed out after {timeout}s",
                start_time=start_time,
                end_time=end_time,
            )
        except Exception as e:
            end_time = datetime.now()
            return ExecutionRecord(
                case_id=case.id,
                dimension=case.dimension,
                session_id=session_id,
                status="error",
                turns=turns,
                all_tool_calls=all_tool_calls,
                error_info=str(e),
                start_time=start_time,
                end_time=end_time,
            )

    async def _execute_turn(self, session_id: str, message: str) -> TurnExecution:
        """Execute a single dialogue turn."""
        agent_config = self.config.agent
        if agent_config is None:
            raise ValueError("Agent config not loaded")
        if self.adapter is None:
            raise ValueError("Adapter not initialized")
        if self.client is None:
            raise ValueError("Agent client not initialized")

        response = await self.client.send_turn(
            adapter=self.adapter,
            config=agent_config,
            run_session_id=session_id,
            message=message,
            message_id=str(uuid.uuid4()),
        )

        if response.error:
            raise Exception(f"Agent error: {response.error}")

        # Build TurnExecution with Pydantic deep copies to avoid shared references
        tool_calls = [tc.model_copy(deep=True) for tc in response.tool_calls]
        steps = [step.model_copy(deep=True) for step in response.intermediate_steps]

        return TurnExecution(
            turn_index=0,  # Set by the caller
            user_message=message,
            agent_response=response.content,
            duration_ms=response.latency_ms,
            steps=steps,
            tool_calls=tool_calls,
        )

    async def _write_execution_result(self, case: TestCase, record: ExecutionRecord):
        """
        Write `execution.json` asynchronously.

        Path: results/{timestamp}/{dimension}/{case_id}/execution.json
        """
        run_dir = Path(f"results/{self.run_timestamp}")
        case_dir = run_dir / case.dimension / case.id
        case_dir.mkdir(parents=True, exist_ok=True)

        # Let Pydantic serialize all fields, including datetimes
        json_content = record.model_dump_json(indent=2, ensure_ascii=False)

        async with aiofiles.open(case_dir / "execution.json", "w") as f:
            await f.write(json_content)

    async def close(self) -> None:
        """Release underlying client connection resources."""
        if self.client is not None:
            await self.client.close()
