# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

nanobot is an ultra-lightweight personal AI assistant framework. It provides:
- An agent loop with tool use (filesystem, shell, web search, MCP)
- Multi-channel chat support (Telegram, Discord, WhatsApp, Feishu, etc.)
- Multiple LLM provider support (OpenRouter, Anthropic, OpenAI, local models)
- Skills system for extensibility
- Memory and session management

**Key Metrics:** Python 3.11+, ~99% smaller than OpenClaw, uses LiteLLM for provider abstraction.

## Common Commands

```bash
# Development setup
pip install -e ".[dev]"          # Install with dev dependencies

# Testing
pytest                            # Run all tests
pytest tests/test_commands.py     # Run specific test file
pytest -k "test_name"            # Run specific test

# Code quality
ruff check nanobot/               # Lint code
ruff format nanobot/              # Format code
ruff check --fix nanobot/         # Auto-fix lint issues

# Running the application
nanobot onboard                   # Initialize config (~/.nanobot/)
nanobot onboard --wizard         # Interactive setup
nanobot agent -m "Hello"          # Single message
nanobot agent                     # Interactive CLI mode
nanobot gateway                   # Start gateway (with channels)
nanobot status                    # Show configuration status

# Channel management
nanobot channels login            # WhatsApp QR code login
nanobot channels status           # Show enabled channels
nanobot plugins list              # List built-in + plugin channels

# Provider OAuth
nanobot provider login openai-codex
nanobot provider login github-copilot

# Docker
docker compose run --rm nanobot-cli onboard
docker compose up -d nanobot-gateway
```

## Architecture Overview

### Core Components

**Agent Loop** (`nanobot/agent/loop.py`):
- `AgentLoop` is the core processing engine
- Receives messages from bus → builds context → calls LLM → executes tools → responds
- Max iterations: 40 (configurable), Tool result limit: 16KB
- Supports streaming responses and concurrent tool execution

**Message Bus** (`nanobot/bus/`):
- `MessageBus` routes `InboundMessage` → `OutboundMessage`
- Async queue-based communication between channels and agent

**Channels** (`nanobot/channels/`):
- `BaseChannel` abstract class for chat platforms
- Built-in: Telegram, Discord, WhatsApp, Feishu, Slack, Matrix, QQ, DingTalk, Email, WeCom
- Plugin system via `nanobot.channels` entry points (see `docs/CHANNEL_PLUGIN_GUIDE.md`)
- Key methods: `start()`, `stop()`, `send()`, `send_delta()` (streaming)

**Providers** (`nanobot/providers/`):
- `ProviderSpec` registry in `registry.py` - single source of truth
- Supports 20+ providers via LiteLLM + direct implementations
- Gateways (OpenRouter) vs Direct (Azure, Custom, OVMS)
- OAuth providers (OpenAI Codex, GitHub Copilot)

**Tools** (`nanobot/agent/tools/`):
- `Tool` base class with JSON Schema validation
- Built-in: read/edit/write files, shell exec, web search/fetch, spawn (subagents), cron, message, MCP
- Tool registry auto-registers tools with LLM
- MCP support for external tool servers

**Configuration** (`nanobot/config/`):
- Pydantic-based schema with camelCase aliases
- File: `~/.nanobot/config.json`
- Key sections: `providers`, `agents`, `channels`, `tools`, `gateway`

**Security** (`nanobot/security/`):
- Path traversal protection
- Dangerous command blocking (rm -rf /, mkfs, etc.)
- `allowFrom` whitelist for channels (empty = deny all, `["*"]` = allow all)
- `restrictToWorkspace` sandbox option

### Data Flow

```
Channel (Telegram/etc) → MessageBus → AgentLoop → LLM Provider
                                              ↓
                                         Tool Registry
                                              ↓
                                         Files/Shell/Web/etc
```

### Key Patterns

**Adding a Provider** (2 steps):
1. Add `ProviderSpec` to `nanobot/providers/registry.py`
2. Add field to `ProvidersConfig` in `nanobot/config/schema.py`

**Adding a Channel Plugin**:
1. Subclass `BaseChannel`, implement `start()`, `stop()`, `send()`
2. Register via `nanobot.channels` entry point in `pyproject.toml`
3. Override `default_config()` for auto-config

**Adding a Tool**:
1. Subclass `Tool`, implement `name`, `description`, `parameters`, `execute()`
2. Register in `AgentLoop._register_default_tools()`

### Testing Structure

- Tests in `tests/` directory
- Uses `pytest-asyncio` (auto mode enabled in `pyproject.toml`)
- Provider tests use mocking (don't require real API keys)
- Channel tests mock external APIs

### Important Implementation Details

**Async Concurrency**:
- Agent loop uses `asyncio.Semaphore` for max concurrent requests (default: 3)
- Per-session locks ensure serial processing within a session
- Cross-session concurrency for multiple users

**Memory Management**:
- `MemoryConsolidator` triggers by token count thresholds
- Summarizes old messages to maintain context window
- Session history stored in workspace

**Streaming**:
- Channels opt-in via `streaming: true` config + `send_delta()` override
- Think tags stripped from streaming output

**Cron**:
- Cron jobs stored in `~/.nanobot/cron/jobs.json`
- Natural language scheduling ("remind me tomorrow")
- Delivered to most recently active channel

## Code Style

- Line length: 100 characters
- Target: Python 3.11+
- Ruff rules: E, F, I, N, W (E501 ignored)
- Prefer simple, readable code over clever abstractions
- Maintain clean boundaries between components

## File Structure

```
nanobot/
├── agent/          # Core agent logic (loop, context, memory, skills, tools)
├── bus/            # Message routing (events, queue)
├── channels/       # Chat platform integrations
├── cli/            # CLI commands and UI
├── command/        # Slash command handling
├── config/         # Configuration (schema, loader, paths)
├── cron/           # Scheduled tasks
├── heartbeat/      # Periodic wake-up tasks
├── providers/      # LLM provider implementations
├── security/       # Security checks (paths, network, shell)
├── session/        # Conversation session management
├── skills/         # Bundled skills (README + skill directories)
├── templates/      # Workspace templates (AGENTS.md, HEARTBEAT.md, etc.)
└── utils/          # Helpers

bridge/             # WhatsApp Node.js bridge (Baileys)
tests/              # Test suite
docs/               # Documentation (CHANNEL_PLUGIN_GUIDE.md)
```

## Configuration Reference

**Default config location**: `~/.nanobot/config.json`

**Key config sections**:
- `providers.{name}`: API keys and base URLs
- `agents.defaults`: model, provider, workspace, temperature, max_tokens
- `channels.{name}`: enabled, allowFrom, channel-specific settings
- `tools.web.search`: web search provider config
- `tools.mcpServers`: MCP server definitions
- `gateway.port`: HTTP port (default: 18790)
- `gateway.heartbeat`: periodic task execution

See `nanobot/config/schema.py` for full schema and `README.md` for detailed examples.
