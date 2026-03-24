"""Swarm slash command handlers."""

from nanobot.bus.events import OutboundMessage
from nanobot.command.router import CommandContext, CommandRouter
from nanobot.swarm.manager import SwarmManager
from nanobot.swarm.types import SwarmStatus


async def cmd_swarm_create(ctx: CommandContext) -> OutboundMessage:
    """Create a new swarm: /swarm create <name> <objective>"""
    parts = ctx.text.split(maxsplit=2)
    if len(parts) < 3:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="Usage: /swarm create <name> <objective>\nExample: /swarm create research_team 'Research AI trends'",
        )

    name = parts[1]
    objective = parts[2]

    # Default agents for quick start
    agent_configs = [
        {"role": "researcher", "description": "Research information on the web"},
        {"role": "analyst", "description": "Analyze and synthesize findings"},
    ]

    session = await ctx.loop.swarm_manager.create_swarm(
        name=name,
        objective=objective,
        agent_configs=agent_configs,
        origin_channel=ctx.msg.channel,
        origin_chat_id=ctx.msg.chat_id,
        session_key=ctx.key,
    )

    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content=(
            f"Created swarm '{session.name}' (id: {session.swarm_id})\n"
            f"Objective: {session.objective}\n"
            f"Default agents: researcher, analyst\n"
            f"Use '/swarm start {session.swarm_id}' to begin execution."
        ),
    )


async def cmd_swarm_start(ctx: CommandContext) -> OutboundMessage:
    """Start a swarm: /swarm start <swarm_id>"""
    parts = ctx.text.split()
    if len(parts) < 2:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="Usage: /swarm start <swarm_id>",
        )

    swarm_id = parts[1]
    session = await ctx.loop.swarm_manager.start_swarm(swarm_id)

    if not session:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} not found.",
        )

    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content=(
            f"Started swarm '{session.name}' (id: {swarm_id})\n"
            f"Status: {session.status.value}\n"
            f"The swarm is now ready to accept tasks via the swarm tool."
        ),
    )


async def cmd_swarm_list(ctx: CommandContext) -> OutboundMessage:
    """List all swarms: /swarm list"""
    swarms = await ctx.loop.swarm_manager.list_swarms()

    if not swarms:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="No swarms found.",
        )

    lines = ["Swarms:"]
    for s in swarms:
        agents = len(s.agents)
        completed = sum(1 for t in s.tasks.values() if t.status.value == "completed")
        total = len(s.tasks)
        lines.append(f"  - {s.name} ({s.swarm_id}): {s.status.value} [{agents} agents, {completed}/{total} tasks]")

    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content="\n".join(lines),
    )


async def cmd_swarm_status(ctx: CommandContext) -> OutboundMessage:
    """Show swarm status: /swarm status <swarm_id>"""
    parts = ctx.text.split()
    if len(parts) < 2:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="Usage: /swarm status <swarm_id>",
        )

    swarm_id = parts[1]
    status = await ctx.loop.swarm_manager.get_swarm_status(swarm_id)

    if not status:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} not found.",
        )

    lines = [
        f"Swarm: {status['name']} (id: {status['swarm_id']})",
        f"Status: {status['status']}",
        f"Objective: {status['objective']}",
        "",
        f"Agents ({len(status['agents']}):",
    ]

    for aid, ainfo in status['agents'].items():
        current = f" (task: {ainfo['current_task']})" if ainfo['current_task'] else ""
        lines.append(f"  - {ainfo['role']} ({aid}): {ainfo['status']}{current}")

    lines.append("")
    lines.append(f"Tasks ({len(status['tasks']}):")
    for tid, tinfo in status['tasks'].items():
        lines.append(f"  - {tid}: {tinfo['status']} (agent: {tinfo['agent_id']})")

    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content="\n".join(lines),
    )


async def cmd_swarm_stop(ctx: CommandContext) -> OutboundMessage:
    """Stop a swarm: /swarm stop <swarm_id>"""
    parts = ctx.text.split()
    if len(parts) < 2:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="Usage: /swarm stop <swarm_id>",
        )

    swarm_id = parts[1]
    success = await ctx.loop.swarm_manager.stop_swarm(swarm_id)

    if success:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} stopped.",
        )
    else:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} not found.",
        )


async def cmd_swarm_destroy(ctx: CommandContext) -> OutboundMessage:
    """Destroy a swarm: /swarm destroy <swarm_id>"""
    parts = ctx.text.split()
    if len(parts) < 2:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content="Usage: /swarm destroy <swarm_id>",
        )

    swarm_id = parts[1]
    success = await ctx.loop.swarm_manager.destroy_swarm(swarm_id)

    if success:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} destroyed and resources cleaned up.",
        )
    else:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Swarm {swarm_id} not found.",
        )


async def cmd_swarm_help(ctx: CommandContext) -> OutboundMessage:
    """Show swarm help: /swarm"""
    lines = [
        "🐝 Swarm commands:",
        "/swarm create <name> <objective> — Create a new swarm with default agents",
        "/swarm start <swarm_id> — Start a swarm for task execution",
        "/swarm list — List all swarms",
        "/swarm status <swarm_id> — Show detailed swarm status",
        "/swarm stop <swarm_id> — Stop all tasks in a swarm",
        "/swarm destroy <swarm_id> — Destroy a swarm and clean up",
        "",
        "For advanced usage, use the 'swarm' tool in conversation.",
    ]
    return OutboundMessage(
        channel=ctx.msg.channel,
        chat_id=ctx.msg.chat_id,
        content="\n".join(lines),
    )


async def cmd_swarm_router(ctx: CommandContext) -> OutboundMessage:
    """Router for /swarm subcommands."""
    text = ctx.text.strip()
    parts = text.split()

    if len(parts) == 1:
        return await cmd_swarm_help(ctx)

    subcommand = parts[1].lower()

    if subcommand == "create":
        return await cmd_swarm_create(ctx)
    elif subcommand == "start":
        return await cmd_swarm_start(ctx)
    elif subcommand == "list":
        return await cmd_swarm_list(ctx)
    elif subcommand == "status":
        return await cmd_swarm_status(ctx)
    elif subcommand == "stop":
        return await cmd_swarm_stop(ctx)
    elif subcommand == "destroy":
        return await cmd_swarm_destroy(ctx)
    elif subcommand == "help":
        return await cmd_swarm_help(ctx)
    else:
        return OutboundMessage(
            channel=ctx.msg.channel,
            chat_id=ctx.msg.chat_id,
            content=f"Unknown swarm command: {subcommand}\nUse /swarm for help.",
        )


def register_swarm_commands(router: CommandRouter) -> None:
    """Register swarm slash commands."""
    router.prefix("/swarm ", cmd_swarm_router)
    router.exact("/swarm", cmd_swarm_help)
