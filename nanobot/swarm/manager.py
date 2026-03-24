"""Swarm manager for multi-agent coordination."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger

from nanobot.bus.events import InboundMessage
from nanobot.config.schema import ExecToolConfig, WebSearchConfig
from nanobot.swarm.agent_runner import SwarmAgentRunner
from nanobot.swarm.persistence import SwarmPersistence
from nanobot.swarm.types import (
    SwarmAgent,
    SwarmAgentStatus,
    SwarmMessage,
    SwarmSession,
    SwarmStatus,
    SwarmTask,
    SwarmTaskStatus,
)

if TYPE_CHECKING:
    from nanobot.bus.queue import MessageBus
    from nanobot.providers.base import LLMProvider


class SwarmManager:
    """Manages swarm sessions and coordinates multiple agents."""

    def __init__(
        self,
        workspace: Path,
        bus: "MessageBus",
        provider: "LLMProvider",
        model: str | None = None,
        web_search_config: WebSearchConfig | None = None,
        web_proxy: str | None = None,
        exec_config: ExecToolConfig | None = None,
        restrict_to_workspace: bool = False,
    ):
        self.workspace = workspace
        self.bus = bus
        self.provider = provider
        self.model = model
        self.web_search_config = web_search_config
        self.web_proxy = web_proxy
        self.exec_config = exec_config or ExecToolConfig()
        self.restrict_to_workspace = restrict_to_workspace

        # Swarm workspace directory
        self.swarm_dir = workspace / "swarm"
        self.swarm_dir.mkdir(parents=True, exist_ok=True)

        # Persistence
        self.persistence = SwarmPersistence(self.swarm_dir / "swarms.json")

        # Active runners
        self._runners: dict[str, dict[str, SwarmAgentRunner]] = {}  # swarm_id -> {agent_id -> runner}

    async def create_swarm(
        self,
        name: str,
        objective: str,
        agent_configs: list[dict[str, str]],
        origin_channel: str = "cli",
        origin_chat_id: str = "direct",
        session_key: str | None = None,
    ) -> SwarmSession:
        """Create a new swarm session."""
        swarm_id = str(uuid.uuid4())[:8]
        session_key = session_key or f"{origin_channel}:{origin_chat_id}"

        # Create agents
        agents: dict[str, SwarmAgent] = {}
        for config in agent_configs:
            agent_id = config.get("agent_id") or str(uuid.uuid4())[:6]
            agent_workspace = self.swarm_dir / swarm_id / agent_id
            agent_workspace.mkdir(parents=True, exist_ok=True)

            agents[agent_id] = SwarmAgent(
                agent_id=agent_id,
                role=config["role"],
                description=config.get("description", ""),
                workspace=str(agent_workspace),
            )

        # Create session
        session = SwarmSession(
            swarm_id=swarm_id,
            name=name,
            status=SwarmStatus.PENDING,
            objective=objective,
            agents=agents,
            origin_channel=origin_channel,
            origin_chat_id=origin_chat_id,
            session_key=session_key,
        )

        # Save to persistence
        self.persistence.save_swarm(session)

        logger.info(
            "Created swarm {} with {} agents: {}",
            swarm_id, len(agents), name
        )

        return session

    async def start_swarm(self, swarm_id: str) -> SwarmSession | None:
        """Start a swarm and initialize all agent runners."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return None

        if session.status == SwarmStatus.RUNNING:
            return session

        # Initialize runners for all agents
        runners: dict[str, SwarmAgentRunner] = {}
        for agent_id, agent in session.agents.items():
            runner = SwarmAgentRunner(
                agent_id=agent_id,
                role=agent.role,
                description=agent.description,
                swarm_id=swarm_id,
                workspace=Path(agent.workspace) if agent.workspace else self.swarm_dir / swarm_id / agent_id,
                provider=self.provider,
                model=self.model,
                web_search_config=self.web_search_config,
                web_proxy=self.web_proxy,
                exec_config=self.exec_config,
                restrict_to_workspace=self.restrict_to_workspace,
                on_task_complete=lambda tid, res, err, sid=swarm_id: asyncio.create_task(
                    self._on_task_complete(sid, tid, res, err)
                ),
                on_message=lambda from_id, content, to_id, sid=swarm_id: asyncio.create_task(
                    self._on_agent_message(sid, from_id, content, to_id)
                ),
            )
            runners[agent_id] = runner

        self._runners[swarm_id] = runners
        session.status = SwarmStatus.RUNNING
        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        logger.info("Started swarm {}: {}", swarm_id, session.name)
        return session

    async def assign_task(
        self,
        swarm_id: str,
        agent_id: str,
        task_description: str,
        dependencies: list[str] | None = None,
    ) -> SwarmTask | None:
        """Assign a task to an agent."""
        session = self.persistence.get_swarm(swarm_id)
        if not session or agent_id not in session.agents:
            return None

        # Check dependencies
        deps = dependencies or []
        for dep_id in deps:
            if dep_id in session.tasks:
                dep_task = session.tasks[dep_id]
                if dep_task.status != SwarmTaskStatus.COMPLETED:
                    # Task will be blocked
                    task = SwarmTask(
                        task_id=str(uuid.uuid4())[:8],
                        agent_id=agent_id,
                        description=task_description,
                        status=SwarmTaskStatus.BLOCKED,
                        dependencies=deps,
                    )
                    session.tasks[task.task_id] = task
                    self.persistence.save_swarm(session)
                    return task

        # Create and start task
        task_id = str(uuid.uuid4())[:8]
        task = SwarmTask(
            task_id=task_id,
            agent_id=agent_id,
            description=task_description,
            status=SwarmTaskStatus.RUNNING,
            dependencies=deps,
            started_at=datetime.utcnow(),
        )
        session.tasks[task_id] = task
        session.agents[agent_id].status = SwarmAgentStatus.BUSY
        session.agents[agent_id].current_task = task_id
        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        # Start the runner
        if swarm_id in self._runners and agent_id in self._runners[swarm_id]:
            runner = self._runners[swarm_id][agent_id]
            await runner.start_task(task_id, task_description)

        logger.info(
            "Assigned task {} to agent {} in swarm {}",
            task_id, agent_id, swarm_id
        )
        return task

    async def assign_tasks_parallel(
        self,
        swarm_id: str,
        tasks: list[dict[str, Any]],
    ) -> list[SwarmTask]:
        """Assign multiple tasks in parallel."""
        results = []
        for task_data in tasks:
            agent_id = task_data["agent_id"]
            description = task_data["description"]
            dependencies = task_data.get("dependencies")

            task = await self.assign_task(swarm_id, agent_id, description, dependencies)
            if task:
                results.append(task)

        return results

    async def broadcast_message(
        self,
        swarm_id: str,
        content: str,
        from_agent: str | None = None,
        to_agent: str | None = None,
    ) -> SwarmMessage | None:
        """Send a message within the swarm."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return None

        message = SwarmMessage(
            message_id=str(uuid.uuid4())[:8],
            from_agent=from_agent,
            to_agent=to_agent,
            content=content,
            message_type="chat",
        )
        session.messages.append(message)
        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        logger.debug(
            "Swarm {} message from {} to {}: {}",
            swarm_id, from_agent or "system", to_agent or "all", content[:50]
        )
        return message

    async def aggregate_results(
        self,
        swarm_id: str,
        task_ids: list[str] | None = None,
    ) -> str | None:
        """Aggregate results from completed tasks using LLM."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return None

        # Collect task results
        if task_ids:
            tasks = [session.tasks.get(tid) for tid in task_ids if tid in session.tasks]
        else:
            tasks = list(session.tasks.values())

        completed_tasks = [t for t in tasks if t.status == SwarmTaskStatus.COMPLETED and t.result]
        failed_tasks = [t for t in tasks if t.status == SwarmTaskStatus.FAILED]

        if not completed_tasks and not failed_tasks:
            return "No task results to aggregate."

        # Build aggregation prompt
        parts = [f"# Swarm Objective\n\n{session.objective}\n"]

        if completed_tasks:
            parts.append("## Completed Task Results\n")
            for task in completed_tasks:
                agent = session.agents.get(task.agent_id)
                agent_role = agent.role if agent else "unknown"
                parts.append(f"### Task by {agent_role} ({task.agent_id})\n{task.result}\n")

        if failed_tasks:
            parts.append("## Failed Tasks\n")
            for task in failed_tasks:
                agent = session.agents.get(task.agent_id)
                agent_role = agent.role if agent else "unknown"
                error = task.error or "Unknown error"
                parts.append(f"- {agent_role}: {error}\n")

        parts.append("\nPlease provide a comprehensive summary synthesizing all task results.")

        prompt = "\n".join(parts)

        # Call LLM for aggregation
        messages = [
            {"role": "system", "content": "You are a swarm coordinator. Synthesize the results from multiple agents into a coherent response."},
            {"role": "user", "content": prompt},
        ]

        response = await self.provider.chat_with_retry(
            messages=messages,
            model=self.model,
        )

        result = response.content or "Aggregation failed to produce a result."

        # Save aggregated result
        session.aggregated_result = result
        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        return result

    async def get_swarm_status(self, swarm_id: str) -> dict[str, Any] | None:
        """Get detailed status of a swarm."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return None

        return {
            "swarm_id": session.swarm_id,
            "name": session.name,
            "status": session.status.value,
            "objective": session.objective,
            "agents": {
                aid: {
                    "role": a.role,
                    "status": a.status.value,
                    "current_task": a.current_task,
                    "completed_tasks": len(a.completed_tasks),
                }
                for aid, a in session.agents.items()
            },
            "tasks": {
                tid: {
                    "agent_id": t.agent_id,
                    "status": t.status.value,
                    "has_result": t.result is not None,
                }
                for tid, t in session.tasks.items()
            },
            "message_count": len(session.messages),
            "created_at": session.created_at.isoformat() if session.created_at else None,
        }

    async def list_swarms(self, active_only: bool = False) -> list[SwarmSession]:
        """List all swarms."""
        if active_only:
            return self.persistence.get_active_swarms()
        return self.persistence.list_swarms()

    async def destroy_swarm(self, swarm_id: str) -> bool:
        """Destroy a swarm and clean up resources."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return False

        # Stop all runners
        if swarm_id in self._runners:
            for runner in self._runners[swarm_id].values():
                await runner.stop()
            del self._runners[swarm_id]

        # Remove from persistence
        self.persistence.remove_swarm(swarm_id)

        # Clean up workspace (optional - could be kept for audit)
        swarm_workspace = self.swarm_dir / swarm_id
        if swarm_workspace.exists():
            import shutil
            shutil.rmtree(swarm_workspace)

        logger.info("Destroyed swarm {}: {}", swarm_id, session.name)
        return True

    async def stop_swarm(self, swarm_id: str) -> bool:
        """Stop all agents in a swarm without destroying it."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return False

        # Stop all runners
        if swarm_id in self._runners:
            for runner in self._runners[swarm_id].values():
                await runner.stop()
            del self._runners[swarm_id]

        session.status = SwarmStatus.CANCELLED
        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        logger.info("Stopped swarm {}: {}", swarm_id, session.name)
        return True

    async def _on_task_complete(
        self,
        swarm_id: str,
        task_id: str,
        result: str | None,
        error: str | None,
    ) -> None:
        """Handle task completion callback."""
        session = self.persistence.get_swarm(swarm_id)
        if not session or task_id not in session.tasks:
            return

        task = session.tasks[task_id]
        task.result = result
        task.error = error
        task.status = SwarmTaskStatus.COMPLETED if result else SwarmTaskStatus.FAILED
        task.completed_at = datetime.utcnow()

        # Update agent status
        agent = session.agents.get(task.agent_id)
        if agent:
            agent.status = SwarmAgentStatus.IDLE
            agent.current_task = None
            agent.completed_tasks.append(task_id)

        session.updated_at = datetime.utcnow()
        self.persistence.save_swarm(session)

        # Check if all tasks are complete
        pending_tasks = [t for t in session.tasks.values() if t.status in (SwarmTaskStatus.PENDING, SwarmTaskStatus.RUNNING, SwarmTaskStatus.BLOCKED)]
        if not pending_tasks and session.status == SwarmStatus.RUNNING:
            # Check for blocked tasks that can now run
            unblocked = await self._check_blocked_tasks(swarm_id)
            if not unblocked:
                # All done, mark as completed
                session.status = SwarmStatus.COMPLETED
                session.updated_at = datetime.utcnow()
                self.persistence.save_swarm(session)

                # Notify origin
                await self._announce_swarm_complete(swarm_id)

        logger.info(
            "Task {} completed in swarm {}: {}",
            task_id, swarm_id, "success" if result else "failed"
        )

    async def _check_blocked_tasks(self, swarm_id: str) -> list[SwarmTask]:
        """Check and unblock tasks whose dependencies are now satisfied."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return []

        unblocked = []
        for task in session.tasks.values():
            if task.status == SwarmTaskStatus.BLOCKED:
                can_run = all(
                    session.tasks.get(dep_id) and session.tasks[dep_id].status == SwarmTaskStatus.COMPLETED
                    for dep_id in task.dependencies
                )
                if can_run:
                    task.status = SwarmTaskStatus.RUNNING
                    task.started_at = datetime.utcnow()

                    # Start the runner
                    if swarm_id in self._runners and task.agent_id in self._runners[swarm_id]:
                        runner = self._runners[swarm_id][task.agent_id]
                        await runner.start_task(task.task_id, task.description)

                    unblocked.append(task)

        if unblocked:
            session.updated_at = datetime.utcnow()
            self.persistence.save_swarm(session)

        return unblocked

    async def _on_agent_message(
        self,
        swarm_id: str,
        from_agent: str,
        content: str,
        to_agent: str | None,
    ) -> None:
        """Handle agent message callback."""
        await self.broadcast_message(swarm_id, content, from_agent, to_agent)

    async def _announce_swarm_complete(self, swarm_id: str) -> None:
        """Announce swarm completion to the origin channel."""
        session = self.persistence.get_swarm(swarm_id)
        if not session:
            return

        # Aggregate results
        result = await self.aggregate_results(swarm_id)

        status_text = "completed" if session.status == SwarmStatus.COMPLETED else "finished"

        announce_content = f"""[Swarm '{session.name}' {status_text}]

Objective: {session.objective}

Agents involved: {len(session.agents)}
Tasks completed: {sum(1 for t in session.tasks.values() if t.status == SwarmTaskStatus.COMPLETED)}

Result:
{result}

Summarize this naturally for the user. Keep it brief (2-3 sentences). Do not mention technical details like "swarm" or agent IDs unless relevant."""

        msg = InboundMessage(
            channel="system",
            sender_id="swarm",
            chat_id=session.session_key,
            content=announce_content,
        )

        await self.bus.publish_inbound(msg)
        logger.info("Announced completion of swarm {} to {}", swarm_id, session.session_key)
