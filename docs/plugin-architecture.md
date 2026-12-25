# 插件化架构：领域插件包（domain agent plugin）

本文说明如何把领域能力做成一个可安装的 **domain agent plugin**（领域插件包），
并让它符合 `sunagent` runtime 的插件契约。插件通过 Python entry point 被发现，
依赖方向始终是：

```
领域插件包（domain agent plugin，例如 your_domain / sunagent_plugin_template）
   │ 静态依赖：import runtime、依赖 sunagent
   ▼
公开 runtime：agent_runtime
```

runtime 在运行时反向调用插件（动态调用轴）：

```
agent_runtime ──发现 entry point──▶ 领域插件包
```

harness 配置再通过 `tools.enabled` / `skills` 决定某个领域的工具与知识是否被使用
（功能依赖轴）。三者同时成立：

| 轴 | 方向 | 体现 |
|---|---|---|
| 静态依赖（包 / import） | 领域插件 → runtime | 插件 `pyproject.toml` 写 `sunagent[host]>=3.6.4,<4.0.0`；代码 `from agent_runtime.tools.spec import ToolSpec` |
| 动态调用（运行时控制流） | runtime → 领域插件 | runtime 通过 `sunagent.plugins` entry point 发现插件，调用 `tool_specs(ctx)` / `harness_dirs()` / `skills_dirs()` |
| 功能依赖（配置 / 装配） | harness → 领域插件 | harness manifest 的 `tools.enabled` 列出插件工具名，`skills` 列出插件 skill 名 |

> 参考实现：仓库自带的 `sunagent-plugin-template`（`src/sunagent_plugin_template/plugin.py`、
> `pyproject.toml`、`harnesses/`、`skills/`、`tests/test_plugin.py`）。复制模板后把
> `template` 替换成你的领域名即可。宿主应用（HTTP 命令、事件帧、会话记录）的契约见
> [`host-contract.md`](host-contract.md)，本文只定义插件契约与领域资产边界。

---

## 1. 结论摘要

- `sunagent` 暴露一个最小插件接缝：`Plugin` 协议 + entry point 发现 +
  `PluginContext` + `storage.plugin_dir()` + harness / skills 多目录。
- 一个插件贡献三类东西，全部可选：工具（`ToolSpec`）、harness 目录、skills 目录。
- 插件包通过 `[project.entry-points."sunagent.plugins"]` 注册自己；安装包就是注册步骤，
  不需要改 runtime 源码，也不需要改 launcher。
- 插件包内的 `harnesses/`、`skills/` 随 Python 包一起安装到 `site-packages`，因此文件
  工具默认允许读取 workspace 之外的文件（只读放开、写锁定 workspace）；部署需要严格
  隔离时设置 `AGENT_RUNTIME_ALLOW_EXTERNAL_READS=0`。
- 插件包内资产是只读模板；插件自己的可变状态 / 审计日志放在
  `storage.plugin_dir("<plugin-name>")`（`<root>/state/plugins/<name>/`），不在模型的
  可写 sandbox 内。
- 公共 runtime 必须能独立安装和运行；不安装任何领域插件时，runtime 与通用 host 仍然
  正常工作，只是看不到该领域的工具、harness 和 skill。

---

## 2. 插件契约

### 2.1 `Plugin` 协议

实现在 `agent_runtime.plugins`：

```python
PLUGIN_API_VERSION = 1
ENTRY_POINT_GROUP = "sunagent.plugins"


@dataclass(frozen=True)
class PluginContext:
    """Everything a plugin may touch, frozen at composition time."""

    runtime: RuntimeConfig | None = None
    workspace: Workspace | None = None
    executor: ShellExecutor | None = None


class Plugin(Protocol):
    name: str
    api_version: int

    def tool_specs(self, ctx: PluginContext) -> list[ToolSpec]: ...
    def harness_dirs(self) -> list[Path]: ...
    def skills_dirs(self) -> list[Path]: ...
```

约定：

- `name` 是非空字符串，建议使用领域名（例如 `billing`、`template`）；用于日志和诊断。
  不要用斜杠或 `..`，否则 `plugin_dir(name)` 会拒绝。
- `api_version` 必须等于 `PLUGIN_API_VERSION`（当前为 `1`）；不匹配的插件会被跳过并告警。
- `tool_specs(ctx)` 接收冻结的 `PluginContext`，返回 `list[ToolSpec]`。
  `ctx.workspace` / `ctx.executor` 由组合根（`create_default_registry`）传入，插件不要
  自己从环境变量或 cwd 重新构造 workspace。
- `harness_dirs()` / `skills_dirs()` 无参，只声明静态目录，返回 `list[Path]`。
- 三类贡献都是可选的；不需要某一类时返回 `[]` 或删除对应方法即可。

`tool_specs` 使用 `PluginContext` 而不是裸 `runtime`：新增能力（未来的事件总线、
插件数据目录等）可以带默认值追加字段，不需要破坏已有插件的签名。

### 2.2 贡献类型

| 贡献 | 返回类型 | 用途 |
|---|---|---|
| tools | `list[ToolSpec]` | 追加到 `ToolRegistry`，再按 harness 的 `tools.enabled` 白名单过滤 |
| harness dirs | `list[Path]` | 目录中的 `*.yaml` 出现在 harness 选择器里，并按 id 可解析 |
| skills dirs | `list[Path]` | 目录中的 `skills/<name>/SKILL.md` 可被 `resolve_skills` 找到 |

工具只有在 **harness 的 `tools.enabled` 显式列出** 时才会暴露给模型；只安装插件不会
自动把所有插件工具塞进每个 harness。`create_default_registry(enabled=None)` 会返回
所有内置工具 + 已发现插件的工具；带 `enabled` 时还总是会附带基础设施工具
`read_output`。

### 2.3 插件 API 的公开面

插件只应依赖下面这些模块；其余（`agent_runtime.agent.*`、`webui.*`、`trace` 内部、
`sunagent_host` 内部）不是插件 API，重构不保证兼容：

| 模块 | 插件可依赖的公开符号 |
|---|---|
| `agent_runtime.tools.spec` | `ToolSpec` |
| `agent_runtime.tools` / `agent_runtime.tools.tools` | `ToolRegistry`、`ToolExecutor`、`create_default_registry`（测试/装配用） |
| `agent_runtime.runtime_config` | `RuntimeConfig` |
| `agent_runtime.storage` | `sunagent_root`、`state_dir`、`workspace_dir`、`plugin_dir` |
| `agent_runtime.harness` | `HarnessSpec`、`HarnessError`、`load_harness`、`list_harnesses`、`resolve_harness` |
| `agent_runtime.skills` | `Skill`、`resolve_skills` |
| `agent_runtime.execution.base` | `Workspace`、`ShellExecutor` |
| `agent_runtime.events` | `EventEmitter`（可选） |
| `agent_runtime.plugins` | `Plugin`、`PluginContext`、`PLUGIN_API_VERSION`、`ENTRY_POINT_GROUP`、`resolve_runtime_config` |

`Workspace` / `ShellExecutor` 通过 `PluginContext` 传入，插件不要自己构造；
`RuntimeConfig` 也只在 `ctx.runtime` 里出现，插件不得另读环境变量改变路径或运行条件。

### 2.4 `storage.plugin_dir(name)`

```python
def plugin_dir(name: str) -> Path:
    """Where a plugin keeps its own data: <SUNAGENT_ROOT>/state/plugins/<name>."""
```

- 默认根目录：`~/.sunagent`，由 `SUNAGENT_ROOT` 覆盖（当前 3.6.x 的唯一根开关）。
- `state_dir()` = `<root>/state`，保存 sessions / traces / metrics / board / plugin data。
- `workspace_dir()` = `<root>/workspace`，是文件工具的唯一可写沙箱（包含 `memory/`）。
- `plugin_dir(name)` 在 `state/plugins/<name>`，位于 `workspace/` 之外，所以模型可以读
  但不可写；插件应把审计日志、可变选择器覆盖、缓存等写到这里。
- 非法名字（空、`.`、`..`、包含 `/` 或 `\`）会抛 `ValueError`。

示例：

```python
from agent_runtime import storage

def audit_path() -> Path:
    return storage.plugin_dir("your-domain") / "actions.jsonl"
```

插件不得把插件数据写进 agent sandbox（`<root>/workspace`）；需要跨会话保留、又不希望
模型修改的信息放 `plugin_dir`。

---

## 3. 插件资产与文件读写边界

### 3.1 包内资产的位置

插件包内的 `skills/<name>/SKILL.md` 和 `skills/<name>/references/*`（以及 harness
目录）随包安装到 `site-packages/your_domain/...`，**必然在 `workspace.root` 之外**。

| 操作 | 边界 |
|---|---|
| `read_file` / `list_dir` / `grep_search` / `find_files` | 默认允许读取 `workspace.root` 之外（可由 `AGENT_RUNTIME_ALLOW_EXTERNAL_READS=0` 关闭） |
| `write_file` / `edit_file` / `apply_patch` / `execute_code` | 始终锁在 `workspace.root` 内 |
| `read_output` | 始终锁在 `.outputs/` |
| `sunagent_host` 的 HTTP 文件 API | 始终锁在 workspace 内 |
| `memory` | 保持在 `workspace/memory/` 内，模型可写 |

读写边界由 `RuntimeConfig.allow_external_reads`（默认 `True`）和
`AGENT_RUNTIME_ALLOW_EXTERNAL_READS` 控制：设为 `0/false/no/off` 后，读写都回到严格
workspace 隔离；该变量也会进入 trace 的 `ENV_WHITELIST` / `run.config` 快照，保证可复现。

插件侧必须遵守：

- 包内 `references/` 是**只读默认模板**：模型可以读，不能改；
- 可变覆盖（选择器、话术、配置）写到 `plugin_dir("<name>")`（或显式配置目录），由
  插件代码读取，不靠模型修改包内文件；
- 如果部署时设置 `AGENT_RUNTIME_ALLOW_EXTERNAL_READS=0`，包内 `references/` 会重新
  不可读。此时要么把 skill 必需内容内联进 `SKILL.md`（≤4000 字符），要么在插件启动/
  安装时把它复制到 workspace，并由插件代码维护版本；
- `edit_file` / `apply_patch` 在读取外部路径前会调用 `check_writable`，所以对外部路径
  会立即报 `path escapes the workspace`，而不是误导性的 `cannot read file`。

注意：**读放开是可用性选择，不是安全边界**。默认配置下模型可读取进程可读的宿主机文件
（包括 `.env`、密钥目录等）；

---

## 4. 发现、失败隔离与版本兼容

### 4.1 entry point 发现

插件通过标准 Python entry points 注册：

```toml
[project.entry-points."sunagent.plugins"]
your-domain = "your_domain.plugin:YourDomainPlugin"
```

runtime 的 `discover_plugins()`：

- 使用 `importlib.metadata.entry_points(group="sunagent.plugins")`；
- 按 entry point 名称排序（保证重名冲突的处理顺序确定，不依赖 `entry_points()` 返回顺序）；
- 逐个 `ep.load()()`；任一插件导入或构造抛异常时记录 warning 并跳过，其他插件继续；
- 检查 `api_version == PLUGIN_API_VERSION`，不匹配记录 warning 并跳过；
- 结果缓存在进程内（`discover_plugins.cache_clear()` 可用于测试）。插件安装/卸载后
  需要重启进程，运行时不支持热加载。

`create_default_registry(..., plugins=None)` 默认调用 `discover_plugins()`；测试或组合根
已冻结插件集合时，可传入 `plugins=[...]` 注入 fake / 已发现的元组。

### 4.2 失败隔离边界

一个坏插件不能拖垮 runtime 启动或其他插件。隔离覆盖发现、版本、回调和校验各阶段：

| 阶段 | 隔离点 | 失败处理 |
|---|---|---|
| 发现 | `ep.load()` 与 `ep.load()()` | log + skip 该插件 |
| 版本 | `api_version != PLUGIN_API_VERSION` | log + skip |
| 回调 | 逐个插件调用 `tool_specs(ctx)` / `harness_dirs()` / `skills_dirs()` | log + 丢弃该插件的该项贡献，其他插件继续 |
| 工具 spec 校验 | 每个 `ToolSpec` 单独检查：`name` 非空字符串、`handler` 是 async 函数、`schema` 是 dict | log + 只跳过该 spec，不影响同一插件的其他 spec |
| 目录 | `harness_dirs()` / `skills_dirs()` 返回的目录不存在或不可构造 | log + skip 该目录 |

`tool_specs` / `harness_dirs` / `skills_dirs` 返回的值按列表处理：

- 返回 `None` 等价于空贡献；
- 返回裸 `str` / `bytes` / `Path` 会被明确拒绝（避免字符串逐字符迭代或把 `/` 当目录）；
- 返回不可迭代对象会记录 warning 并跳过该贡献。

重名策略（确定性）：

- 工具与内置工具重名：**内置工具优先**，插件工具被跳过并告警；
- 插件之间工具重名：按 entry point 名称排序，**先注册者胜出**，后者被跳过；
- harness 同名 `spec.id`：扫描顺序中先出现者胜出，优先级为
  **本地/工作目录 > 插件目录 > runtime 内置目录**；
- skills 同名：解析时先搜本地 `skills/`，再按插件顺序搜索，先找到的
  `skills/<name>/SKILL.md` 生效。

### 4.3 版本兼容

- `PLUGIN_API_VERSION` 只在插件协议发生**破坏性变更**时递增；当前为 `1`。
- 插件 `pyproject.toml` 用依赖范围表达兼容区间，例如
  `sunagent[host]>=3.6.4,<4.0.0`；不要把 runtime 版本与插件 API 版本混为一谈。
- 包版本使用 PEP 440（如 `0.1.0`），Git tag 使用 `v0.1.0`；
  升级 runtime 时显式更新依赖范围并重新跑插件测试。

---

## 5. 领域插件包结构与示例

### 5.1 目录布局

一个最小领域插件包只需要 Python 包 + 三类资产：

```text
your-domain/
  pyproject.toml
  src/your_domain/
    __init__.py
    plugin.py                    # Plugin 实现：tools / harness dirs / skills dirs
    tool.py                      # 工具实现（可拆分）
    harnesses/your-v1.yaml       # 领域 harness
    skills/your-playbook/
      SKILL.md                   # 常驻核心，≤4000 字符
      references/                # 长资料，按需读取（只读模板）
  tests/
    test_plugin.py
```

如果该包同时还是一个完整的领域 App（控制台 / 本地服务），可以像模板一样在同一包内放
`app.py`、`console/`、`frontend/`；宿主组合根只依赖 `sunagent[host]`，不要复制
`sunagent_host/sessions.py` 或 `turns.py`。

### 5.2 `pyproject.toml`

```toml
[project]
name = "your-domain"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "sunagent[host]>=3.6.4,<4.0.0",
]

[project.entry-points."sunagent.plugins"]
your-domain = "your_domain.plugin:YourDomainPlugin"

[project.scripts]
your-domain-console = "your_domain.app:main"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/your_domain"]
```

- 只做 runtime 工具插件、不提供 host HTTP / UI 时，可以把依赖改为
  `sunagent>=3.6.4,<4.0.0`；需要 `sunagent_host` HTTP 时才需要 `[host]` extra。
- 运维命令 / 自检脚本由插件包通过 `[project.scripts]` 暴露，不要假设用户工作目录里
  存在 runtime 仓库的 `scripts/`。
- 确认 wheel 包含 harness / skill 资产（上面的 package 布局默认包含包内非 Python
  文件；发布前建议解包 wheel 或用 `importlib.resources` 检查一次）。

### 5.3 `plugin.py`

```python
from pathlib import Path

from agent_runtime.plugins import PLUGIN_API_VERSION, PluginContext
from agent_runtime.tools.spec import ToolSpec

from your_domain.tool import your_tool_spec

_PACKAGE_DIR = Path(__file__).resolve().parent


class YourDomainPlugin:
    name = "your-domain"
    api_version = PLUGIN_API_VERSION

    def tool_specs(self, ctx: PluginContext) -> list[ToolSpec]:
        # ctx.workspace 是组合根冻结的 workspace；需要路径约束时直接使用它。
        return [your_tool_spec(ctx.workspace)]

    def harness_dirs(self) -> list[Path]:
        return [_PACKAGE_DIR / "harnesses"]

    def skills_dirs(self) -> list[Path]:
        return [_PACKAGE_DIR / "skills"]


__all__ = ["YourDomainPlugin"]
```

工具 handler 必须是 `async def`，参数与 `ToolSpec.parameters` 的 JSON schema 对应：

```python
from typing import Any

from agent_runtime.tools.spec import ToolSpec


async def your_tool(query: str, **_: Any) -> dict[str, Any]:
    return {"result": query}


def your_tool_spec(workspace: Any = None) -> ToolSpec:
    return ToolSpec(
        name="your_tool",
        description="Run the domain action.",
        parameters={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        handler=your_tool,
    )
```

### 5.4 harness manifest

插件 harness 放在 `harnesses/*.yaml`（不会递归扫描子目录），通过 `id` 被选择器发现：

```yaml
id: your-v1
mutation: 'initial domain harness'
reason: 'domain-specific policy and tools'
prompt:
  system: |
    You are a domain assistant. Follow the domain playbook and stop when done.
tools:
  enabled:
    - read_file
    - grep_search
    - find_files
    - write_file
    - your_tool
skills:
  - your-playbook
control:
  max_iterations: 100
context:
  strategy: llm_summary
```

- `tools.enabled` 必须包含 `your_tool`，否则模型看不到该工具；
- `tools.enabled` 出现未知工具名会在构建 registry 时抛 `ValueError`（启动/回合失败），
  所以插件 harness 只能列出内置工具或本插件贡献的工具；
- `skills` 列出的名字必须能在本地 `skills/` 或插件 `skills_dirs()` 中找到，否则
  `resolve_skills` 抛 `HarnessError`。

### 5.5 skill 与 playbook 约束

Skill 目录为 `skills/<name>/SKILL.md`：

```markdown
---
name: your-playbook
version: 2026-12-10
---
# Your playbook

核心步骤和边界，保持简短，正文不超过 4000 字符。
长资料（选择器、模板、示例）放 `references/`，由模型按需 `read_file`。
```

- front-matter 必须有非空 `version`；`name` 如果写了必须与目录名一致；
- 正文超过 `MAX_SKILL_CHARS`（4000）会直接报错，不会静默截断；
- 多 skill 时按 harness 的 `skills` 顺序渲染，后者可按主题覆盖前者；
- playbook 不得引用 runtime 仓库相对路径（`scripts/`、`harnesses/`、`skills/` 的仓库
  根目录），只写包内相对路径或 `[project.scripts]` 暴露的命令名；
- 不要指导模型修改包内 `SKILL.md` 或 `references/`；包目录在 `site-packages` 下且
  工具写操作锁定 workspace。需要报告失效或修改配置时，由插件代码读写
  `plugin_dir("<name>")`。

---

## 6. 装配与多目录解析

### 6.1 `RuntimeConfig` 与统一装配入口

`RuntimeConfig` 中与插件相关的字段：

```python
harness_dirs: tuple[str, ...] | None = None
skills_dirs: tuple[str, ...] | None = None
allow_external_reads: bool = True
```

路径字段 `sunagent_root` / `workspace_root` / `memory_dir` 由 `SUNAGENT_ROOT` 派生并保留
在 `run.config` 中用于复现。`harness_dirs` / `skills_dirs` 的默认值必须是 `None`，不能
是 `()`：`None` 表示“自动发现已安装插件”，`()` 表示“明确禁用插件目录”（测试隔离或
组合根已冻结结果）。如果直接调用 `RuntimeConfig.from_env()` 而不经统一装配，插件
harness / skill 会静默不可见。

组合根应调用统一装配入口：

```python
from agent_runtime.plugins import resolve_runtime_config

runtime = resolve_runtime_config()
# runtime.harness_dirs / runtime.skills_dirs 已被冻结为插件目录 tuple
```

`resolve_runtime_config(plugins=...)` 返回 `RuntimeConfig.from_env()` 的副本，
`harness_dirs` / `skills_dirs` 由 `collect_plugin_dirs(plugins, ...)` 收集；
没有插件时是 `()`。

宿主侧 `AgentRunner` 会只发现一次插件并冻结配置，`TurnService(sessions, plugins=...)`
也接受已发现插件元组或 `plugins=None` 自动发现。通常领域 App 的组合根只需要：

```python
turns = TurnService(sessions, plugins=plugins)  # plugins=None 走 entry point 发现
```

如果需要在组合根注入自定义 `RuntimeConfig`，先构造
`runner = AgentRunner(runtime=..., plugins=plugins)`，再传给
`TurnService(sessions, runner=runner, plugins=plugins)`。

### 6.2 harness / skills 多目录接口

底层加载器支持 `extra_dirs`：

```python
manifest_candidates(harness_id, *, extra_dirs=None)
list_harnesses(*, extra_dirs=None)
resolve_harness(value, *, extra_dirs=None)
resolve_skills(names, skills_dir=None, *, extra_dirs=None)
```

三种取值：

| 取值 | 语义 |
|---|---|
| `None`（默认） | 自动合并已发现插件的 `harness_dirs()` / `skills_dirs()`，复用 `collect_plugin_dirs()` 的失败隔离 |
| `()` | 不扫描插件目录，只扫描本地 / 内置目录（测试隔离，或组合根已冻结为“无插件”） |
| 非空序列 | 只使用给定目录，叠加在本地 / 内置之后 |

搜索顺序：

- harness：本地工作目录 `harnesses/` → 插件目录 → runtime 内置 `harnesses`；
  跨目录按 `spec.id` 去重，先出现者胜出，所以本地文件始终覆盖插件，插件可覆盖内置同名；
- skills：本地/配置 `skills_dir`（默认 `skills`）→ 插件 `skills_dirs()`；
  找到第一个包含 `skills/<name>/SKILL.md` 的目录即使用。

启动校验（例如 `--harness your-v1`）也必须使用同一份已冻结的 `harness_dirs`，不要
绕过组合根直接 `resolve_harness(value)`；否则启动通过但回合快照 400。

---

## 7. 测试与验收

### 7.1 插件单元测试

以模板 `tests/test_plugin.py` 为例：

- `YourDomainPlugin.api_version == PLUGIN_API_VERSION`，`name` 非空；
- `tool_specs(PluginContext())` 返回预期工具名，且 handler 是 `async def`；
- `harness_dirs()` / `skills_dirs()` 指向包内存在的目录，目录中有预期的
  `*.yaml` / `skills/*/SKILL.md`；
- `resolve_harness("your-v1", extra_dirs=plugin.harness_dirs())` 能解析；
- `resolve_skills(["your-playbook"], extra_dirs=plugin.skills_dirs())` 能解析。

不要依赖真实环境里随机安装的第三方插件：测试注入 `plugins=[YourDomainPlugin()]`，
必要时 `discover_plugins.cache_clear()` 清理缓存。

### 7.2 Runtime / host 集成测试

- `create_default_registry(plugins=[plugin], runtime=...)` 的 schema 包含你的工具；
- `create_default_registry(enabled=["your_tool"], plugins=[plugin])` 只保留该工具与
  `read_output`；
- 名字冲突（与内置同名 / 两个插件同名）符合 §4.2；
- 通过宿主 `create_app(...)` 测试：`GET /api/config` 的 `harnesses` 包含插件 harness，
  `POST /api/sessions` / `PATCH /api/sessions/{id}` 可选择该 harness，回合快照的工具和
  skill 来自插件；
- 失败隔离：插件方法抛异常、目录不存在、spec 无效都只影响该插件/该 spec。

### 7.3 打包 smoke 与验收标准

- `uv build` 后把 wheel 装进干净 venv，能导入插件包并发现 entry point；
- 包内 `harnesses/` / `skills/` 随 wheel 安装，`sunagent_root()` 默认不在
  `site-packages` 下（默认 `~/.sunagent`，可用 `SUNAGENT_ROOT` 覆盖）；
- 默认配置下模型可用 `read_file` 读取插件包内 `references/`，`write_file` /
  `edit_file` / `apply_patch` 写外部路径立即报 `path escapes the workspace`；
- 设置 `AGENT_RUNTIME_ALLOW_EXTERNAL_READS=0` 后读写均回到严格 workspace 隔离；
- 不安装插件时 runtime/host 正常启动，只是没有该领域工具、harness 和 skill。

---

## 8. 边界与设计约束

- **领域能力放在领域插件包**：不要 fork runtime，不要把领域专属工具 / harness / skill
  写进 `agent_runtime` 或 `sunagent_host`；host 领域功能通过 `routers`、`lifespan`、
  hooks、`health_contributor` 和 `SessionStore(default_origin=...)` 接入，见
  [`host-contract.md`](host-contract.md)。
- **不要过度插件化**：核心工具（files / shell / search / patch / code）、harness 引擎、
  context 策略、providers、channels 留在 runtime；插件点面向需要 Python 代码的新工具 /
  执行器，harness 与 skill 本身已经是数据扩展点，不需要再包一层 Python 框架。
- **数据边界**：可写 sandbox 是 `<root>/workspace`；插件可变状态和审计日志放
  `plugin_dir("<name>")`（`<root>/state/plugins/<name>`），不要放进 workspace，也不要
  依赖包内 `site-packages` 文件可写。
- **读放开不是安全边界**：默认允许外部读是为了让 `site-packages` 里的 skill 资产可读；
  若存在敏感信息暴露风险可显式关闭外部读。
- **隐私与版本**：领域私有资产、站点策略、密钥和客户数据只放在领域插件包/私库；
  公开 runtime 不包含领域包名或依赖；插件包 CI 固定兼容的 runtime 版本范围，升级时显式
  bump 并验证。
- **进程级发现**：entry point 发现是进程启动期状态，不支持运行中热插拔；修改已安装
  插件后重启进程。
