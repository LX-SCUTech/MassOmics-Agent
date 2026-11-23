# ADR-0002 Unified Repository Agent Boundaries

## Status

Accepted

## Context

A、B、C 当前散落在三个工作区。原 B 集成设计通过跨仓库路径和子进程调用 A，能够降低早期耦合，但部署依赖固定的相邻目录、Python 解释器和重复配置。用户要求三者进入同一仓库、取消跨仓库调用，同时明确允许同仓库 MCP stdio 子进程。

## Decision Point

- **Question**: A、B、C 应以何种代码和进程边界整合？
- **Why a decision exists**: 可选择继续保持三个仓库并通过进程契约通信，也可合并仓库但保留子进程入口，还可将编排层改为进程内调用并仅在工具 MCP 边界使用 stdio。
- **Scope boundary**: PRD FR-001、FR-002、FR-003、FR-008。

## Decision

采用单仓库、模块化职责和薄编排层：A 与 B/C 编排通过项目内 Python API 传递版本化文件契约；B 具体工具仍可由同仓库 MCP stdio 子进程执行。禁止统一入口调用相邻仓库脚本。

### Decision Details

| Item | Content |
|------|---------|
| **Decision** | A、B、C 同仓库，统一入口进程内编排；工具执行保留同仓库 MCP stdio。 |
| **Why this** | 去除跨仓库路径配置，同时保留 B 现有 MCP 隔离、日志和工具注册机制，改动范围小于完全重写执行器。 |
| **Known unknowns** | 部分外部工具的实际部署依赖随分析计划变化。 |
| **Reconsider when** | 需要将 A/B/C 独立扩缩容、远程执行或建立稳定网络服务边界时。 |

## Rationale

统一仓库是用户明确要求。完全进程内执行所有工具会推翻 B 已验证的 MCP 工具协议、错误隔离和日志路径；继续跨仓库则不能满足可移植性。薄编排层加同仓库 MCP stdio 是满足当前目标的最小变化。

### Options Considered

| Option | Requirement and repository fit | Current-scope benefit | Lifecycle cost | Maintainability | Material trade-offs |
|--------|--------------------------------|-----------------------|----------------|-----------------|---------------------|
| 保持三个仓库和跨仓库子进程 | 符合旧设计，不符合 FR-001/FR-003 | 迁移成本最低 | 持续维护路径与多仓库版本匹配 | 差 | 部署脆弱，直接否决 |
| 单仓库但 A/B/C 全部使用子进程 | 部分满足路径要求 | 复用 CLI | 仍需重复序列化、解释器和子进程错误处理 | 中 | 入口复杂，难以传递精确运行结果 |
| 单仓库进程内编排，工具层保留 MCP stdio | 完整满足确认范围 | 路径简单并保留 B 工具隔离 | 需要提取可调用 API | 高 | 统一进程需明确异常和退出码映射 |
| 全部改为进程内工具调用 | 满足单仓库 | 理论上开销最低 | 大量重写 B 执行器和工具注册 | 低 | 风险与收益不匹配 |

**Selected**: 单仓库进程内编排，工具层保留同仓库 MCP stdio。

## Consequences

### Positive Consequences

- 统一入口不再依赖三个相邻仓库名称和绝对路径。
- A、B、C 可共享版本化契约、配置和运行标识。
- 保留 B 已验证的 MCP 工具执行和日志隔离。

### Negative Consequences

- 需要将原 CLI 中的核心逻辑提取为可调用函数，并稳定异常/返回值。
- 同一 Python 环境需要覆盖 A、B、C 的核心依赖。

### Neutral Consequences

- B 的外部 R、Docker、Java、数据库等工具依赖仍按需存在，但移出代码仓库。

## Architecture Impact

仓库根目录新增统一入口；`plan/` 负责 A；`src/`、`agent_b/` 负责 B；`agent_c/` 负责 C。共享运行契约置于项目模块中，路径均由仓库根目录和显式配置推导。B MCP 服务命令必须引用当前仓库文件。

## Implementation Guidance

保留现有 CLI 作为薄适配器；核心函数返回结构化结果而非依靠 stdout 解析。统一入口只在 B 成功时自动调用 C。不得通过兼容逻辑重新引入相邻仓库探测。

## Related Information

- `docs/prd/moa-complete-integration-prd.md`
- `docs/adr/ADR-0003-artifact-and-report-ownership.md`
- `docs/design/moa-complete-integration-design.md`
