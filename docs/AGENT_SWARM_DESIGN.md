# nanobot Agent Swarm 技术方案

> 版本: v1.0
> 日期: 2024-01
> 状态: 已评审通过

---

## 1. 需求背景

### 1.1 问题定义

现有 nanobot 的 `Subagent` 功能只能创建单一后台任务，无法满足以下场景：

- **并行处理** — 需要多个 Agent 同时处理不同子任务
- **角色分工** — 不同 Agent 扮演不同角色（研究员、程序员、审核员）
- **协作通信** — Agent 之间需要交换中间结果
- **结果汇总** — 自动整合多个 Agent 的输出

### 1.2 目标

实现 Agent Swarm（蜂群）功能，支持：

1. 用户通过 `/swarm` 命令创建和管理 Swarm
2. LLM 自动调用 `swarm` 工具分解任务
3. 多 Agent 并行执行，支持 Agent 间通信
4. 结果自动汇总返回给用户

---

## 2. 架构设计

### 2.1 整体架构

```
┌─────────────────────────────────────────────────────────────────┐
│                         Agent Swarm 架构                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   User Layer                                                    │
│   ├─ /swarm create <name> <objective>                          │
│   ├─ /swarm status <swarm_id>                                  │
│   └─ /swarm destroy <swarm_id>                                 │
│                          │                                      │
│                          ▼                                      │
│   Command Layer          ┌─────────────────┐                   │
│   ├─ cmd_swarm_create()  │  CommandRouter  │                   │
│   ├─ cmd_swarm_status()  └────────┬────────┘                   │
│   └─ ...                          │                           │
│                                   ▼                           │
│   Core Layer             ┌─────────────────┐                   │
│   ├─ SwarmManager        │   AgentLoop     │                   │
│   ├─ SwarmSession        │   (modified)    │                   │
│   ├─ SwarmAgent          └────────┬────────┘                   │
│   └─ SwarmTask                    │                           │
│                                   ▼                           │
│   Tool Layer             ┌─────────────────┐                   │
│   ├─ SwarmTool           │  ToolRegistry   │                   │
│   └─ (restricted tools)  └────────┬────────┘                   │
│                                   │                           │
│                          ┌────────┴────────┐                  │
│                          ▼                 ▼                  │
│   Execution     ┌─────────────┐   ┌─────────────┐            │
│   Layer         │Agent Runner │   │Agent Runner │  ...       │
│                 │   (Role A)  │   │   (Role B)  │            │
│                 └──────┬──────┘   └──────┬──────┘            │
│                        │                 │                   │
│                        └────────┬────────┘                   │
│                                 ▼                             │
│   Communication      ┌─────────────────────┐                 │
│   Layer              │     MessageBus      │                 │
│                      │  (system channel)   │                 │
│                      └─────────────────────┘                 │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### 2.2 组件职责

| 组件 | 职责 | 类比 |
|-----|------|------|
| SwarmManager | Swarm 生命周期管理、任务调度、状态持久化 | Kubernetes Scheduler |
| SwarmSession | Swarm 实例状态容器 | Pod |
| SwarmAgent | Agent 元数据和状态 | Container |
| SwarmAgentRunner | 单个 Agent 执行引擎 | Container Runtime |
| SwarmTask | 任务定义和状态 | Job |
| SwarmTool | LLM 交互接口 | API Gateway |

---

## 3. 详细设计

### 3.1 数据模型

#### 3.1.1 SwarmSession

```python
@dataclass
class SwarmSession:
    """Swarm 实例，包含所有 Agent 和任务状态。"""

    # 标识
    swarm_id: str           # 唯一ID (8位短ID，如 "abc123")
    name: str               # 用户指定的名称

    # 状态
    status: SwarmStatus     # PENDING | RUNNING | PAUSED | COMPLETED | FAILED
    objective: str          # Swarm 的整体目标描述

    # 成员
    agents: dict[str, SwarmAgent]   # agent_id -> SwarmAgent
    tasks: dict[str, SwarmTask]     # task_id -> SwarmTask
    messages: list[SwarmMessage]    # Agent 间通信历史

    # 来源信息（用于结果通知）
    origin_channel: str     # 如 "telegram", "discord"
    origin_chat_id: str     # 聊天ID
    session_key: str        # 组合键: "{channel}:{chat_id}"

    # 时间戳
    created_at: datetime
    updated_at: datetime
```

#### 3.1.2 SwarmAgent

```python
@dataclass
class SwarmAgent:
    """Swarm 中的单个 Agent。"""

    agent_id: str           # 唯一ID: "{swarm_id}_{role}_{random}"
    role: str               # 角色: "researcher", "coder", "reviewer"

    # 状态
    status: AgentStatus     # IDLE | BUSY | COMPLETED | FAILED

    # 当前任务
    assigned_task: str | None       # 任务描述
    task_history: list[str]         # 历史任务ID列表

    # 结果
    result: str | None      # 最后任务结果

    # 元数据
    metadata: dict          # 扩展配置: 模型、工具偏好等
    created_at: datetime
```

#### 3.1.3 SwarmTask

```python
@dataclass
class SwarmTask:
    """分配给 Agent 的任务。"""

    task_id: str            # 唯一ID: "{swarm_id}_{random}"
    description: str        # 任务描述

    # 分配
    assigned_to: str | None         # Agent ID

    # 依赖（DAG 支持）
    dependencies: list[str]         # 依赖的任务ID列表

    # 状态
    status: TaskStatus      # PENDING | RUNNING | COMPLETED | FAILED

    # 结果
    result: str | None
    error: str | None       # 失败原因

    # 时间戳
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
```

#### 3.1.4 SwarmMessage

```python
@dataclass
class SwarmMessage:
    """Agent 间通信消息。"""

    msg_id: str             # 消息唯一ID
    msg_type: MessageType   # BROADCAST | DIRECT | SYSTEM

    # 路由
    from_agent: str | None  # 发送方 (None = 主Agent/协调者)
    to_agent: str | None    # 接收方 (None = 广播)

    # 内容
    content: str            # 消息内容

    # 元数据
    timestamp: datetime
    metadata: dict          # 扩展信息
```

### 3.2 SwarmManager 设计

#### 3.2.1 类定义

```python
class SwarmManager:
    """
    Swarm 管理器，负责所有 Swarm 的生命周期和协调。

    单例模式，每个 AgentLoop 实例拥有一个 SwarmManager。
    """

    def __init__(
        self,
        workspace: Path,
        bus: MessageBus,
        provider: LLMProvider,
        model: str | None = None,
        web_search_config: WebSearchConfig | None = None,
        web_proxy: str | None = None,
        exec_config: ExecToolConfig | None = None,
        restrict_to_workspace: bool = False,
    ):
        self._workspace = workspace
        self._swarm_dir = workspace / "swarm"
        self._state_file = self._swarm_dir / "swarms.json"

        self._bus = bus
        self._provider = provider
        self._model = model or provider.get_default_model()
        self._web_search_config = web_search_config
        self._web_proxy = web_proxy
        self._exec_config = exec_config
        self._restrict_to_workspace = restrict_to_workspace

        # 内存状态
        self._swarms: dict[str, SwarmSession] = {}
        self._agent_runners: dict[str, SwarmAgentRunner] = {}

        # 加载持久化状态
        self._load_state()
```

#### 3.2.2 核心方法

**创建 Swarm**

```python
async def create_swarm(
    self,
    name: str,
    objective: str,
    agent_configs: list[dict],  # [{"role": "coder", "description": "..."}]
    origin_channel: str = "cli",
    origin_chat_id: str = "direct",
    session_key: str | None = None,
) -> SwarmSession:
    """
    创建新 Swarm，初始化所有 Agent。

    Args:
        name: Swarm 名称
        objective: 整体目标描述
        agent_configs: Agent 配置列表
        origin_channel: 来源频道
        origin_chat_id: 来源聊天ID

    Returns:
        创建的 SwarmSession

    Example:
        >>> configs = [
        ...     {"role": "researcher", "description": "搜索最新AI论文"},
        ...     {"role": "summarizer", "description": "总结论文要点"},
        ... ]
        >>> swarm = await manager.create_swarm(
        ...     name="paper_review",
        ...     objective="Review latest AI papers",
        ...     agent_configs=configs,
        ... )
    """
```

**分配任务**

```python
async def assign_task(
    self,
    swarm_id: str,
    agent_id: str | None,       # None = 自动选择
    task: str,
    dependencies: list[str] | None = None,
) -> SwarmTask:
    """
    分配任务给指定 Agent。

    如果指定了 dependencies，任务会等待依赖完成后再执行。
    """
```

**Agent 间通信**

```python
async def broadcast(
    self,
    swarm_id: str,
    message: str,
    from_agent: str | None = None,   # None = 协调者
    to_agent: str | None = None,     # None = 广播给所有
) -> None:
    """
    在 Swarm 内发送消息。

    - to_agent=None: 广播给所有 Agent
    - to_agent="xxx": 点对点发送
    """
```

**并行执行**

```python
async def run_parallel(
    self,
    swarm_id: str,
    tasks: list[dict],  # [{"agent_role": "coder", "task": "实现功能A"}]
    wait_for_completion: bool = True,
) -> list[SwarmTask]:
    """
    并行执行多个任务。

    根据 role 自动匹配合适的 Agent。
    如果 wait_for_completion=True，会等待所有任务完成。
    """
```

**结果汇总**

```python
async def aggregate_results(
    self,
    swarm_id: str,
    task_ids: list[str] | None = None,
    aggregation_prompt: str | None = None,
) -> str:
    """
    使用 LLM 汇总所有 Agent 的结果。

    默认提示词会要求 LLM 整合成连贯的回复。
    可自定义 aggregation_prompt。
    """
```

### 3.3 SwarmAgentRunner 设计

#### 3.3.1 职责

`SwarmAgentRunner` 是单个 Agent 的执行引擎，类比 `SubagentManager._run_subagent()`，但有以下增强：

1. **通信能力** — 可接收和发送 Swarm 消息
2. **状态持久化** — 任务状态实时保存
3. **工具限制** — 无 spawn、无直接 message

#### 3.3.2 执行流程

```
开始
  │
  ▼
创建 Agent workspace
  │
  ▼
构建角色特定的 system prompt
  │
  ▼
初始化受限工具集
  │
  ▼
运行 Agent Loop (最多 20 轮)
  │    ├─ 检查是否有 Swarm 消息
  │    ├─ 调用 LLM
  │    ├─ 执行工具调用
  │    └─ 循环直到完成或达到最大轮数
  │
  ▼
保存结果到 SwarmTask
  │
  ▼
通过 MessageBus 通知完成
  │
  ▼
结束
```

#### 3.3.3 工具集

```python
def _build_tools(self) -> ToolRegistry:
    """构建受限的工具集。"""
    tools = ToolRegistry()

    # 文件操作（限制在 Agent workspace）
    tools.register(ReadFileTool(
        workspace=self._workspace,
        allowed_dir=self._workspace if self._restrict else None
    ))
    tools.register(WriteFileTool(workspace=self._workspace, ...))
    tools.register(EditFileTool(workspace=self._workspace, ...))
    tools.register(ListDirTool(workspace=self._workspace, ...))

    # Shell（可选）
    if self._exec_config.enable:
        tools.register(ExecTool(
            working_dir=str(self._workspace),
            timeout=self._exec_config.timeout,
            restrict_to_workspace=self._restrict,
        ))

    # Web
    tools.register(WebSearchTool(config=self._web_search_config, ...))
    tools.register(WebFetchTool(proxy=self._web_proxy))

    # 注意：没有 spawn，没有 message 工具
    # Agent 只能通过 Swarm 系统通信

    return tools
```

### 3.4 SwarmTool 设计

#### 3.4.1 功能

`SwarmTool` 是 LLM 与 Swarm 系统交互的接口，允许 LLM：

1. 动态创建 Swarm
2. 分配和调整任务
3. 广播消息给所有 Agent
4. 获取状态和结果

#### 3.4.2 参数定义

```python
{
    "type": "object",
    "properties": {
        "operation": {
            "type": "string",
            "enum": ["create", "destroy", "assign", "broadcast", "results", "status"],
            "description": "要执行的操作"
        },

        # create 参数
        "name": {"type": "string"},
        "objective": {"type": "string"},
        "agents": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "role": {"type": "string"},
                    "description": {"type": "string"}
                }
            }
        },

        # 其他操作共用参数
        "swarm_id": {"type": "string"},

        # assign 参数
        "agent_id": {"type": "string"},
        "agent_role": {"type": "string"},  # 替代 agent_id，按角色分配
        "task": {"type": "string"},

        # broadcast 参数
        "message": {"type": "string"},
    },
    "required": ["operation"]
}
```

#### 3.4.3 使用示例

**创建 Swarm**

```python
swarm(
    operation="create",
    name="code_review",
    objective="Review codebase for security and performance",
    agents=[
        {"role": "security_reviewer", "description": "Check for security vulnerabilities"},
        {"role": "perf_reviewer", "description": "Check for performance issues"},
        {"role": "style_reviewer", "description": "Check code style and best practices"},
    ]
)
# 返回: "Created swarm 'code_review' (ID: abc123) with 3 agents"
```

**分配任务**

```python
# 按 Agent ID 分配
swarm(
    operation="assign",
    swarm_id="abc123",
    agent_id="abc123_security_reviewer_xxx",
    task="Review auth.py for SQL injection vulnerabilities"
)

# 或按角色分配（自动选择空闲 Agent）
swarm(
    operation="assign",
    swarm_id="abc123",
    agent_role="security_reviewer",
    task="Review auth.py for SQL injection vulnerabilities"
)
```

**广播消息**

```python
swarm(
    operation="broadcast",
    swarm_id="abc123",
    message="Focus on critical vulnerabilities first"
)
```

**获取结果**

```python
swarm(
    operation="results",
    swarm_id="abc123"
)
# 返回: LLM 汇总的完整报告
```

### 3.5 命令设计

#### 3.5.1 命令清单

| 命令 | 功能 | 示例 |
|-----|------|------|
| `/swarm` | 显示帮助 | `/swarm` |
| `/swarm create <name> <objective>` | 创建 Swarm | `/swarm create audit "Audit security"` |
| `/swarm list` | 列出活跃 Swarm | `/swarm list` |
| `/swarm status <id>` | 查看 Swarm 状态 | `/swarm status abc123` |
| `/swarm destroy <id>` | 销毁 Swarm | `/swarm destroy abc123` |
| `/swarm stop <id>` | 停止所有 Agent | `/swarm stop abc123` |

#### 3.5.2 状态显示格式

```
Swarm: code_review (abc123)
Status: RUNNING
Objective: Review codebase for security and performance
Created: 2024-01-15 10:30:00

Agents (3):
  ├─ security_reviewer (abc123_sec_xxx) - BUSY
  │   Task: Review auth.py for SQL injection
  │   Progress: 60%
  ├─ perf_reviewer (abc123_perf_yyy) - COMPLETED
  │   Result: Found 2 issues...
  └─ style_reviewer (abc123_style_zzz) - IDLE

Tasks (3):
  ├─ task_001 - RUNNING (security_reviewer)
  ├─ task_002 - COMPLETED (perf_reviewer)
  └─ task_003 - PENDING

Messages (5):
  ├─ [10:35] coordinator -> all: "Focus on critical vulnerabilities"
  └─ [10:40] security_reviewer -> coordinator: "Found potential SQLi in line 45"
```

---

## 4. 存储设计

### 4.1 目录结构

```
~/.nanobot/workspace/
├── sessions/                    # 现有
├── memory/                      # 现有
├── skills/                      # 现有
└── swarm/                       # 新增
    ├── swarms.json              # Swarm 状态文件
    └── {swarm_id}/              # 每个 Swarm 的目录
        ├── {agent_id}/          # Agent 工作目录
        │   ├── files...         # Agent 创建的文件
        │   └── state.json       # Agent 状态
        └── shared/              # 共享工作区（可选）
```

### 4.2 swarms.json 格式

```json
{
  "version": 1,
  "updated_at": "2024-01-15T10:30:00",
  "swarms": {
    "abc123": {
      "swarm_id": "abc123",
      "name": "code_review",
      "status": "running",
      "objective": "Review codebase for security and performance",
      "origin_channel": "telegram",
      "origin_chat_id": "123456789",
      "session_key": "telegram:123456789",
      "created_at": "2024-01-15T10:00:00",
      "updated_at": "2024-01-15T10:30:00",
      "agents": {
        "abc123_security_xxx": {
          "agent_id": "abc123_security_xxx",
          "role": "security_reviewer",
          "status": "busy",
          "assigned_task": "Review auth.py...",
          "result": null,
          "created_at": "2024-01-15T10:00:00"
        }
      },
      "tasks": {
        "abc123_task_001": {
          "task_id": "abc123_task_001",
          "description": "Review auth.py...",
          "assigned_to": "abc123_security_xxx",
          "dependencies": [],
          "status": "running",
          "result": null,
          "created_at": "2024-01-15T10:05:00"
        }
      },
      "messages": [
        {
          "msg_id": "msg_001",
          "msg_type": "broadcast",
          "from_agent": null,
          "to_agent": null,
          "content": "Focus on critical vulnerabilities",
          "timestamp": "2024-01-15T10:10:00"
        }
      ]
    }
  }
}
```

### 4.3 持久化策略

参考 `CronService` 的实现：

1. **内存优先** — 所有操作在内存中完成，保证性能
2. **异步保存** — 状态变更后异步写入磁盘
3. **防冲突** — 启动时加载，运行期间不监听外部变更
4. **原子写入** — 先写临时文件，再重命名

---

## 5. 集成点

### 5.1 AgentLoop 集成

```python
# nanobot/agent/loop.py

class AgentLoop:
    def __init__(self, ...):
        # ... 现有初始化 ...

        # 新增: SwarmManager
        self.swarm_manager = SwarmManager(
            workspace=self.workspace,
            bus=self.bus,
            provider=self.provider,
            model=self.model,
            web_search_config=self.web_search_config,
            web_proxy=self.web_proxy,
            exec_config=self.exec_config,
            restrict_to_workspace=self.restrict_to_workspace,
        )

        # ... 其他初始化 ...
        self._register_default_tools()

    def _register_default_tools(self) -> None:
        # ... 现有工具注册 ...

        # 新增: SwarmTool
        from nanobot.agent.tools.swarm import SwarmTool
        self.tools.register(SwarmTool(manager=self.swarm_manager))
```

### 5.2 命令注册

```python
# nanobot/command/builtin.py

def register_builtin_commands(router: CommandRouter) -> None:
    # ... 现有命令 ...

    # 新增: Swarm 命令
    from nanobot.command.swarm_commands import register_swarm_commands
    register_swarm_commands(router)
```

### 5.3 路径配置

```python
# nanobot/config/paths.py

def get_swarm_dir(config_path: Path | None = None) -> Path:
    """Return the swarm storage directory."""
    return get_runtime_subdir("swarm", config_path)
```

---

## 6. 关键设计决策

### 6.1 与 Subagent 的区别

| 特性 | Subagent | Swarm Agent |
|-----|----------|-------------|
| 数量 | 单实例 | 多实例 |
| 通信 | 单向通知 | 双向通信 |
| 协调 | 无 | 有（SwarmManager）|
| 结果 | 直接返回 | 汇总后返回 |
| 角色 | 无 | 有（role 字段）|
| 使用场景 | 后台任务 | 并行协作 |

### 6.2 通信机制选择

**方案对比：**

| 方案 | 优点 | 缺点 | 选择 |
|-----|------|------|------|
| MessageBus 扩展 | 复用现有架构 | 需要修改 Bus | ✓ |
| 独立消息队列 | 解耦 | 增加复杂度 | ✗ |
| 共享内存 | 高性能 | 不适合分布式 | ✗ |
| 文件系统 | 简单持久化 | 性能差 | ✗ |

**决策：** 使用现有 MessageBus 的 system 频道，通过 `metadata` 区分 Swarm 消息。

### 6.3 任务调度策略

**并行 vs 串行：**

- **并行（默认）** — 无依赖的任务同时执行
- **DAG 支持** — 通过 `dependencies` 字段定义依赖关系
- **自动触发** — 依赖完成后自动启动下游任务

### 6.4 错误处理

**策略：**

1. **单点失败不影响整体** — 单个 Agent 失败，其他继续执行
2. **失败重试** — 可配置重试次数（默认 0）
3. **失败标记** — 结果汇总时明确标记失败的 Agent
4. **用户通知** — 关键失败通过 MessageBus 通知用户

---

## 7. 安全考虑

### 7.1 隔离策略

1. **Workspace 隔离** — 每个 Agent 有自己的子目录
2. **工具限制** — Swarm Agent 无法创建子 Agent 或直接发消息
3. **权限继承** — 遵循 `restrict_to_workspace` 配置

### 7.2 资源限制

1. **最大 Agent 数** — 可配置，默认 10
2. **最大迭代数** — 单个 Agent 最多 20 轮
3. **超时控制** — 单个任务可配置超时

---

## 8. 测试策略

### 8.1 单元测试

```python
# tests/test_swarm_manager.py

async def test_create_swarm():
    manager = SwarmManager(...)
    swarm = await manager.create_swarm(
        name="test",
        objective="test objective",
        agent_configs=[{"role": "tester"}]
    )
    assert swarm.name == "test"
    assert len(swarm.agents) == 1

async def test_assign_task():
    # ...

async def test_broadcast():
    # ...
```

### 8.2 集成测试

```python
# tests/test_swarm_integration.py

async def test_full_swarm_lifecycle():
    """测试完整 Swarm 生命周期。"""
    # 1. 创建 Swarm
    # 2. 分配任务
    # 3. 等待完成
    # 4. 获取结果
    # 5. 销毁 Swarm
```

### 8.3 命令测试

```python
# tests/test_swarm_commands.py

def test_swarm_create_command():
    # 测试 /swarm create
```

---

## 9. 使用场景示例

### 9.1 代码审查

```python
# LLM 自动创建 Swarm
swarm(
    operation="create",
    name="security_audit",
    objective="Audit the codebase for security vulnerabilities",
    agents=[
        {"role": "input_validator", "description": "Check input validation"},
        {"role": "auth_reviewer", "description": "Review authentication"},
        {"role": "crypto_reviewer", "description": "Review cryptography"},
        {"role": "dependency_checker", "description": "Check dependencies"},
    ]
)

# 并行分配任务
swarm(operation="assign", agent_role="input_validator", task="Check all API endpoints")
swarm(operation="assign", agent_role="auth_reviewer", task="Review auth.py and jwt.py")
swarm(operation="assign", agent_role="crypto_reviewer", task="Review encryption.py")
swarm(operation="assign", agent_role="dependency_checker", task="Check requirements.txt")

# 获取汇总报告
swarm(operation="results", swarm_id="abc123")
```

### 9.2 多源研究

```python
swarm(
    operation="create",
    name="ai_research",
    objective="Research latest AI developments",
    agents=[
        {"role": "arxiv_researcher", "description": "Search arxiv.org"},
        {"role": "web_researcher", "description": "Search web"},
        {"role": "twitter_researcher", "description": "Search Twitter/X"},
    ]
)

# 分配相同任务给不同 Agent
for role in ["arxiv", "web", "twitter"]:
    swarm(operation="assign", agent_role=role, task="Find latest LLM papers from 2024")

# 汇总结果
swarm(operation="results", swarm_id="xyz789")
```

---

## 10. 后续扩展

### 10.1 可能的增强

1. **动态 Agent 增减** — 运行时添加/移除 Agent
2. **Agent 能力竞价** — Agent 根据自己的能力竞标任务
3. **Swarm 间协作** — 多个 Swarm 可以互相通信
4. **可视化界面** — Web UI 显示 Swarm 状态图
5. **学习优化** — 根据历史数据优化任务分配策略

### 10.2 与其他功能集成

- **Heartbeat** — Swarm 可以处理周期性任务
- **Cron** — 定时启动 Swarm
- **Memory** — Swarm 共享长期记忆

---

## 11. 附录

### 11.1 术语表

| 术语 | 定义 |
|-----|------|
| Swarm | 一组协作 Agent 的集合 |
| Agent | Swarm 中的单个执行单元 |
| Role | Agent 的角色定义（如 researcher, coder）|
| Task | 分配给 Agent 的具体任务 |
| Coordinator | 主 Agent，负责分解任务和汇总结果 |

### 11.2 参考实现

- `nanobot/agent/subagent.py` — SubagentManager 实现
- `nanobot/cron/service.py` — 持久化模式参考
- `nanobot/agent/tools/spawn.py` — Tool 实现参考

---

**文档结束**
