"""Swarm data types for multi-agent coordination."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class SwarmStatus(Enum):
    """Swarm session status."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SwarmAgentStatus(Enum):
    """Individual agent status within a swarm."""
    IDLE = "idle"
    BUSY = "busy"
    COMPLETED = "completed"
    FAILED = "failed"


class SwarmTaskStatus(Enum):
    """Task status within a swarm."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"  # Waiting for dependencies


@dataclass
class SwarmMessage:
    """Message for agent-to-agent communication."""
    message_id: str
    from_agent: str | None  # None for system/broadcast
    to_agent: str | None    # None for broadcast
    content: str
    timestamp: datetime = field(default_factory=datetime.utcnow)
    message_type: str = "chat"  # chat, result, request, status


@dataclass
class SwarmTask:
    """Task assigned to an agent in the swarm."""
    task_id: str
    agent_id: str
    description: str
    status: SwarmTaskStatus = SwarmTaskStatus.PENDING
    dependencies: list[str] = field(default_factory=list)
    result: str | None = None
    error: str | None = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    started_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass
class SwarmAgent:
    """Agent configuration and state within a swarm."""
    agent_id: str
    role: str
    description: str
    status: SwarmAgentStatus = SwarmAgentStatus.IDLE
    current_task: str | None = None
    completed_tasks: list[str] = field(default_factory=list)
    workspace: str | None = None  # Agent-specific workspace path


@dataclass
class SwarmSession:
    """Swarm session containing all agents and tasks."""
    swarm_id: str
    name: str
    status: SwarmStatus
    objective: str
    agents: dict[str, SwarmAgent] = field(default_factory=dict)
    tasks: dict[str, SwarmTask] = field(default_factory=dict)
    messages: list[SwarmMessage] = field(default_factory=list)
    origin_channel: str = "cli"
    origin_chat_id: str = "direct"
    session_key: str = "cli:direct"
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    aggregated_result: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "swarmId": self.swarm_id,
            "name": self.name,
            "status": self.status.value,
            "objective": self.objective,
            "agents": {
                aid: {
                    "agentId": a.agent_id,
                    "role": a.role,
                    "description": a.description,
                    "status": a.status.value,
                    "currentTask": a.current_task,
                    "completedTasks": a.completed_tasks,
                    "workspace": a.workspace,
                }
                for aid, a in self.agents.items()
            },
            "tasks": {
                tid: {
                    "taskId": t.task_id,
                    "agentId": t.agent_id,
                    "description": t.description,
                    "status": t.status.value,
                    "dependencies": t.dependencies,
                    "result": t.result,
                    "error": t.error,
                    "createdAt": t.created_at.isoformat() if t.created_at else None,
                    "startedAt": t.started_at.isoformat() if t.started_at else None,
                    "completedAt": t.completed_at.isoformat() if t.completed_at else None,
                }
                for tid, t in self.tasks.items()
            },
            "messages": [
                {
                    "messageId": m.message_id,
                    "fromAgent": m.from_agent,
                    "toAgent": m.to_agent,
                    "content": m.content,
                    "timestamp": m.timestamp.isoformat() if m.timestamp else None,
                    "messageType": m.message_type,
                }
                for m in self.messages
            ],
            "originChannel": self.origin_channel,
            "originChatId": self.origin_chat_id,
            "sessionKey": self.session_key,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
            "aggregatedResult": self.aggregated_result,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SwarmSession":
        """Create from dictionary."""
        agents = {
            aid: SwarmAgent(
                agent_id=a["agentId"],
                role=a["role"],
                description=a["description"],
                status=SwarmAgentStatus(a["status"]),
                current_task=a.get("currentTask"),
                completed_tasks=a.get("completedTasks", []),
                workspace=a.get("workspace"),
            )
            for aid, a in data.get("agents", {}).items()
        }

        tasks = {
            tid: SwarmTask(
                task_id=t["taskId"],
                agent_id=t["agentId"],
                description=t["description"],
                status=SwarmTaskStatus(t["status"]),
                dependencies=t.get("dependencies", []),
                result=t.get("result"),
                error=t.get("error"),
                created_at=datetime.fromisoformat(t["createdAt"]) if t.get("createdAt") else None,
                started_at=datetime.fromisoformat(t["startedAt"]) if t.get("startedAt") else None,
                completed_at=datetime.fromisoformat(t["completedAt"]) if t.get("completedAt") else None,
            )
            for tid, t in data.get("tasks", {}).items()
        }

        messages = [
            SwarmMessage(
                message_id=m["messageId"],
                from_agent=m.get("fromAgent"),
                to_agent=m.get("toAgent"),
                content=m["content"],
                timestamp=datetime.fromisoformat(m["timestamp"]) if m.get("timestamp") else None,
                message_type=m.get("messageType", "chat"),
            )
            for m in data.get("messages", [])
        ]

        return cls(
            swarm_id=data["swarmId"],
            name=data["name"],
            status=SwarmStatus(data["status"]),
            objective=data["objective"],
            agents=agents,
            tasks=tasks,
            messages=messages,
            origin_channel=data.get("originChannel", "cli"),
            origin_chat_id=data.get("originChatId", "direct"),
            session_key=data.get("sessionKey", "cli:direct"),
            created_at=datetime.fromisoformat(data["createdAt"]) if data.get("createdAt") else None,
            updated_at=datetime.fromisoformat(data["updatedAt"]) if data.get("updatedAt") else None,
            aggregated_result=data.get("aggregatedResult"),
        )
