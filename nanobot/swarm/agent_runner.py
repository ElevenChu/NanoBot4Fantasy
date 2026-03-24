"""Agent runner for executing tasks within a swarm."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from loguru import logger

from nanobot.agent.skills import BUILTIN_SKILLS_DIR
from nanobot.agent.tools.filesystem import EditFileTool, ListDirTool, ReadFileTool, WriteFileTool
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.shell import ExecTool
from nanobot.agent.tools.web import WebFetchTool, WebSearchTool
from nanobot.config.schema import ExecToolConfig, WebSearchConfig
from nanobot.swarm.types import SwarmAgentStatus, SwarmTaskStatus
from nanobot.utils.helpers import build_assistant_message

if TYPE_CHECKING:
    from nanobot.providers.base import LLMProvider


class SwarmAgentRunner:
    """Runs a single agent within a swarm session."""

    def __init__(
        self,
        agent_id: str,
        role: str,
        description: str,
        swarm_id: str,
        workspace: Path,
        provider: "LLMProvider",
        model: str | None = None,
        web_search_config: WebSearchConfig | None = None,
        web_proxy: str | None = None,
        exec_config: ExecToolConfig | None = None,
        restrict_to_workspace: bool = False,
        on_task_complete: Callable[[str, str | None, str | None], None] | None = None,
        on_message: Callable[[str, str, str | None], None] | None = None,
    ):
        self.agent_id = agent_id
        self.role = role
        self.description = description
        self.swarm_id = swarm_id
        self.workspace = workspace
        self.provider = provider
        self.model = model or provider.get_default_model()
        self.web_search_config = web_search_config or WebSearchConfig()
        self.web_proxy = web_proxy
        self.exec_config = exec_config or ExecToolConfig()
        self.restrict_to_workspace = restrict_to_workspace
        self.on_task_complete = on_task_complete
        self.on_message = on_message
        self._current_task: str | None = None
        self._running = False
        self._task: asyncio.Task | None = None

    async def start_task(self, task_id: str, task_description: str) -> None:
        """Start executing a task."""
        if self._running:
            raise RuntimeError(f"Agent {self.agent_id} is already running a task")

        self._current_task = task_id
        self._running = True

        self._task = asyncio.create_task(
            self._execute_task(task_id, task_description)
        )

        def _cleanup(t: asyncio.Task) -> None:
            self._running = False
            self._task = None

        self._task.add_done_callback(_cleanup)

    async def _execute_task(self, task_id: str, task_description: str) -> None:
        """Execute the task with the agent loop."""
        logger.info(
            "Swarm agent [{}:{}] starting task {}: {}",
            self.swarm_id, self.agent_id, task_id, task_description[:50]
        )

        result: str | None = None
        error: str | None = None

        try:
            # Build tools (no spawn, no message - communication via swarm system)
            tools = self._build_tools()

            # Build system prompt
            system_prompt = self._build_system_prompt()

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": task_description},
            ]

            # Agent loop
            max_iterations = 20
            iteration = 0

            while iteration < max_iterations and self._running:
                iteration += 1

                response = await self.provider.chat_with_retry(
                    messages=messages,
                    tools=tools.get_definitions(),
                    model=self.model,
                )

                if response.has_tool_calls:
                    tool_call_dicts = [
                        tc.to_openai_tool_call()
                        for tc in response.tool_calls
                    ]
                    messages.append(build_assistant_message(
                        response.content or "",
                        tool_calls=tool_call_dicts,
                        reasoning_content=response.reasoning_content,
                        thinking_blocks=response.thinking_blocks,
                    ))

                    # Execute tools
                    for tool_call in response.tool_calls:
                        args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                        logger.debug(
                            "Swarm agent [{}:{}] executing: {} with args: {}",
                            self.swarm_id, self.agent_id, tool_call.name, args_str
                        )

                        # Handle swarm_send_message tool specially
                        if tool_call.name == "swarm_send_message":
                            await self._handle_send_message(tool_call.arguments)
                            result_text = "Message sent."
                        else:
                            result_text = await tools.execute(tool_call.name, tool_call.arguments)

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "name": tool_call.name,
                            "content": result_text,
                        })
                else:
                    result = response.content
                    break

            if result is None:
                result = "Task completed but no final response was generated."

            logger.info(
                "Swarm agent [{}:{}] completed task {} successfully",
                self.swarm_id, self.agent_id, task_id
            )

        except asyncio.CancelledError:
            logger.info(
                "Swarm agent [{}:{}] task {} was cancelled",
                self.swarm_id, self.agent_id, task_id
            )
            error = "Task was cancelled"
            raise

        except Exception as e:
            error = str(e)
            logger.error(
                "Swarm agent [{}:{}] task {} failed: {}",
                self.swarm_id, self.agent_id, task_id, e
            )

        finally:
            self._running = False
            if self.on_task_complete:
                self.on_task_complete(task_id, result, error)

    async def _handle_send_message(self, args: dict[str, Any]) -> None:
        """Handle agent sending a message to another agent or broadcast."""
        content = args.get("content", "")
        to_agent = args.get("to_agent")  # None for broadcast

        if self.on_message:
            self.on_message(self.agent_id, content, to_agent)

    def _build_tools(self) -> ToolRegistry:
        """Build the tool registry for this agent."""
        tools = ToolRegistry()
        allowed_dir = self.workspace if self.restrict_to_workspace else None
        extra_read = [BUILTIN_SKILLS_DIR] if allowed_dir else None

        tools.register(ReadFileTool(
            workspace=self.workspace,
            allowed_dir=allowed_dir,
            extra_allowed_dirs=extra_read,
        ))
        tools.register(WriteFileTool(
            workspace=self.workspace,
            allowed_dir=allowed_dir,
        ))
        tools.register(EditFileTool(
            workspace=self.workspace,
            allowed_dir=allowed_dir,
        ))
        tools.register(ListDirTool(
            workspace=self.workspace,
            allowed_dir=allowed_dir,
        ))
        tools.register(ExecTool(
            working_dir=str(self.workspace),
            timeout=self.exec_config.timeout,
            restrict_to_workspace=self.restrict_to_workspace,
            path_append=self.exec_config.path_append,
        ))
        tools.register(WebSearchTool(
            config=self.web_search_config,
            proxy=self.web_proxy,
        ))
        tools.register(WebFetchTool(proxy=self.web_proxy))

        return tools

    def _build_system_prompt(self) -> str:
        """Build the system prompt for this agent."""
        from nanobot.agent.context import ContextBuilder
        from nanobot.agent.skills import SkillsLoader

        time_ctx = ContextBuilder._build_runtime_context(None, None)

        parts = [f"""# Swarm Agent: {self.role}

{time_ctx}

You are an agent in a swarm collaborating with other agents to achieve a common objective.
Your specific role: {self.role}

Role description: {self.description}

## Guidelines
- Stay focused on your assigned task and role
- Use tools to accomplish your work
- You can send messages to other agents using the swarm_send_message tool
- Your final response will be reported back to the swarm coordinator

## Workspace
{self.workspace}

## Communication
You can communicate with other agents:
- To broadcast: use swarm_send_message with content only
- To send to specific agent: include to_agent parameter
"""]

        # Add skills summary
        skills_summary = SkillsLoader(self.workspace).build_skills_summary()
        if skills_summary:
            parts.append(f"## Skills\n\nRead SKILL.md with read_file to use a skill.\n\n{skills_summary}")

        return "\n\n".join(parts)

    async def stop(self) -> None:
        """Stop the current task."""
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    @property
    def is_running(self) -> bool:
        """Check if the agent is currently running a task."""
        return self._running

    @property
    def current_task_id(self) -> str | None:
        """Get the current task ID."""
        return self._current_task
