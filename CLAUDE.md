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

# Alternative: use uv (faster)
uv pip install -e ".[dev]"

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
nanobot agent -m "Hello" --no-markdown  # Plain text output
nanobot agent --logs              # Show runtime logs during chat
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
- Max iterations: 40 (configurable via `max_tool_iterations`)
- Tool result limit: 16KB (`_TOOL_RESULT_MAX_CHARS = 16_000`)
- Supports streaming responses and concurrent tool execution
- Subagent support via `SpawnTool` for background task execution

**Message Bus** (`nanobot/bus/`):
- `MessageBus` routes `InboundMessage` → `OutboundMessage`
- Async queue-based communication between channels and agent

**Channels** (`nanobot/channels/`):
- `BaseChannel` abstract class for chat platforms
- Built-in: Telegram, Discord, WhatsApp, Feishu, Slack, Matrix, QQ, DingTalk, Email, WeCom
- Plugin system via `nanobot.channels` entry points (see `docs/CHANNEL_PLUGIN_GUIDE.md`)
- Key methods: `start()`, `stop()`, `send()`, `send_delta()` (streaming)
- `allowFrom` whitelist: empty `[]` denies all, `["*"]` allows all

**Providers** (`nanobot/providers/`):
- `ProviderSpec` registry in `registry.py` - single source of truth for 20+ providers
- LiteLLM-based providers vs Direct providers (bypass LiteLLM: Custom, Azure OpenAI, OVMS)
- Gateways (OpenRouter, AiHubMix, VolcEngine) vs Direct (Anthropic, OpenAI, DeepSeek)
- OAuth providers (OpenAI Codex, GitHub Copilot) - no API key needed

**Tools** (`nanobot/agent/tools/`):
- `Tool` base class with JSON Schema validation
- Built-in: read/edit/write files, shell exec, web search/fetch, spawn (subagents), cron, message, MCP
- Tool registry auto-registers tools with LLM
- MCP support for external tool servers (stdio and HTTP/SSE transport)

**Configuration** (`nanobot/config/`):
- Pydantic-based schema with camelCase aliases (accepts both camelCase and snake_case)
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
1. Add `ProviderSpec` to `nanobot/providers/registry.py`:
   - `name`: config field name
   - `keywords`: model-name keywords for auto-matching
   - `env_key`: LiteLLM env var
   - `litellm_prefix`: auto-prefix model names
   - `is_gateway`: True for providers routing any model (OpenRouter)
   - `is_direct`: True to bypass LiteLLM entirely (Custom, Azure, OVMS)
   - `is_oauth`: True for OAuth-based providers (Codex, Copilot)
2. Add field to `ProvidersConfig` in `nanobot/config/schema.py`

**Adding a Channel Plugin**:
1. Subclass `BaseChannel`, implement `start()`, `stop()`, `send()`
2. Register via `nanobot.channels` entry point in `pyproject.toml`
3. Override `default_config()` for auto-config during `nanobot onboard`
4. Override `send_delta()` for streaming support (optional)

**Adding a Tool**:
1. Subclass `Tool`, implement `name`, `description`, `parameters`, `execute()`
2. Register in `AgentLoop._register_default_tools()`

### Testing Structure

- Tests in `tests/` directory
- Uses `pytest-asyncio` with `asyncio_mode = "auto"` (configured in `pyproject.toml`)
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
- Metadata flags: `_stream_delta`, `_stream_end`, `_resuming`

**Cron**:
- Cron jobs stored in `~/.nanobot/cron/jobs.json`
- Natural language scheduling ("remind me tomorrow")
- Delivered to most recently active channel

**Heartbeat**:
- Wakes up every 30 minutes (configurable via `gateway.heartbeat.intervalS`)
- Executes tasks from `HEARTBEAT.md` in workspace
- Results delivered to most recently active channel

## Code Style

- Line length: 100 characters
- Target: Python 3.11+
- Ruff rules: E, F, I, N, W (E501 ignored)
- Prefer simple, readable code over clever abstractions
- Maintain clean boundaries between components
- Philosophy from CONTRIBUTING.md: "solutions should be powerful without becoming heavy, and ambitious without becoming needlessly complicated"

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
- `agents.defaults`: model, provider, workspace, temperature, max_tokens, reasoning_effort
- `channels.{name}`: enabled, allowFrom, streaming, channel-specific settings
- `tools.web.search`: web search provider config (brave, tavily, duckduckgo, searxng, jina)
- `tools.mcpServers`: MCP server definitions (stdio or HTTP/SSE)
- `tools.restrictToWorkspace`: sandbox option
- `gateway.port`: HTTP port (default: 18790)
- `gateway.heartbeat`: periodic task execution

See `nanobot/config/schema.py` for full schema and `README.md` for detailed examples.

## Branching Strategy

| Branch | Purpose |
|--------|---------|
| `main` | Stable releases — bug fixes and minor improvements |
| `nightly` | Experimental features — new features and breaking changes |

Target `nightly` for: new features, refactoring, API changes
Target `main` for: bug fixes, documentation improvements

Stable features are cherry-picked from `nightly` to `main` approximately weekly (not merged as a whole branch).
