# Design Document: MOA Complete Integration

## Overview

- Outcome: `MOA_complete` 在不依赖相邻仓库的情况下承载 A、B、C，并以稳定产物契约完成同仓库 A -> B -> C 流程。
- Scope: 规划、执行、产物衔接、可视化报告、项目配置与验证。
- Governing ADRs: `docs/adr/ADR-0002-unified-repository-agent-boundaries.md`, `docs/adr/ADR-0003-artifact-and-report-ownership.md`

## Requirement Boundary

- PRD or convergence carrier: `docs/prd/moa-complete-integration-prd.md`
- Current requirements: FR-001 至 FR-008。
- Non-goals: 不复制大型数据库/模型/R 库/虚拟环境/运行结果；不重写所有外部分析工具；不执行生产发布或 CI/CD 改动。
- Speculative requirements: 远程分布式执行、Web UI、多用户服务化。
- Open requirement fields: 生产环境最终启用的可选外部工具集合未知，但不阻塞核心整合。

## Acceptance Criteria

- **AC-001** — **When** 从仓库根目录启动 A、B、C 或统一入口，系统不得读取或执行相邻源仓库代码。Source: FR-001, FR-003
- **AC-002** — **When** A 生成计划，系统保留丰富步骤合同、工具校验、PlotSpec 与证据引用。Source: FR-002
- **AC-003** — **When** B 接收支持的计划，系统保留 MOA_test 的验证、执行日志、run summary 和 receipt。Source: FR-003
- **AC-004** — **When** 下游需要峰表、MGF 或差异表，B 按显式路径、manifest、受控候选顺序解析；**if** 缺失或歧义，显式失败。Source: FR-004
- **AC-005** — **When** B 创建工具步骤输出，规范路径为 `<run_dir>/<tool_name>/结果/`，manifest 记录实际产物。Source: FR-005
- **AC-006** — **When** 首个统计步骤之前没有插补，execution plan 插入一个 kNN 步骤并保留原计划；**if** 分组存在单重复，PLS-DA/VIP 不被调用且原因可见。Source: FR-006
- **AC-007** — **When** B 成功，C 读取 PlotSpec 与产物生成图、图注、Markdown、PDF 和 manifest；**if** B 失败，统一入口不自动生成成功报告。Source: FR-007
- **AC-008** — **When** 检查仓库内容，禁止的大型资源和敏感配置不在仓库，资源路径可外部配置。Source: FR-008

## Existing Evidence

| Evidence | Location | Design effect |
|---|---|---|
| A 的丰富 `PlanDocument`、`PlanStep`、`PlotSpec` | `source-A/plan/schemas.py` | 作为 A 与下游的计划权威格式 |
| A 的版本化领域检索与评估 | `source-A/plan/retrieval.py`, `source-A/plan/corpus.py`, `source-A/evaluation/` | 原样保留，不退回简化规划器 |
| B 工具目录与 fail-closed 校验 | `source-B/src/tool_catalog.json`, `source-B/src/agent/plan_validation.py` | 工具目录继续由 B 单点维护 |
| B 执行日志、摘要和 receipt | `source-B/run_executor.py`, `source-B/src/run_log.py`, `source-B/src/run_summary.py` | 提取 API 时保留这些可观察输出 |
| 规范结果目录与 artifact resolver | `source-C/src/output_layout.py`, `source-C/src/tools/_artifact_resolve.py` | 选择性移植到 B 基线 |
| 自动 kNN 和单重复保护 | `source-C/agent_b/plan_normalize.py`, `source-C/src/tools/step8_*.py` | 重写为 fail-closed、可追踪预处理和执行保护 |
| C 完整报告链 | `source-C/agent_c/` | 作为 C 基线，补齐 PlotSpec 适配 |
| B 聚焦测试基线 | `source-B/tests/` 的 catalog/executor/adapter/validation/quality 测试 | 作为回归基线；合并后扩大运行范围 |

## Design

### Direct MVP

以目录级职责合并当前工作树：A 使用 `plan/`、`skills/`、小型知识库和评估数据；B 使用 `src/`、现有执行器及测试；C 使用 `agent_c/`。根入口先调用 A，再将经确认计划交给 B 的可调用执行 API，B 成功后将运行目录与 PlotSpec 交给 C。所有路径从项目根目录或显式配置解析。

### Failed Items and Necessary Additions

| Direct MVP failure | Evidence | Smallest adopted addition | Subtraction evidence |
|---|---|---|---|
| 原 A 仍指向 `MOA_test` 相邻目录 | A 配置与 ActAgent 代码 | 项目内路径配置和 API 适配 | 移除后违反 AC-001 |
| 原 B 仅保证各工具运行，不保证多命名产物衔接 | MOA 与 MOA_test 差异 | 类型化 artifact resolver、bridge 和 manifest 增强 | 移除后违反 AC-004 |
| MOA 的计划归一化会静默跳过未知工具/步骤 | `MOA/agent_b/plan_normalize.py` | 保留 B fail-closed 校验，仅做显式 kNN 变换 | 静默跳过会违反 AC-004/006 |
| 只统一目录无法处理同目录多候选 | 现有工具多文件输出 | artifact kind、优先级和歧义错误 | 移除后可能误选产物 |
| C 旧适配器主要读取 `visualizations` | `MOA/agent_c/plan_adapter.py` | 优先消费 A 的 `plot_specs`，兼容旧格式 | 移除后 AC-007 无法保留 A 绘图意图 |
| B 失败后仍可能触发 C | MOA 顶层流程退出码分支 | 统一编排只在明确 success 时自动调用 C | 移除后会产生伪成功报告 |

### Change Surface

| Responsibility or expected file | Change | Governing source | Unaffected boundary to preserve |
|---|---|---|---|
| `plan/`, `skills/`, `data/kb/`, `evaluation/` | 迁移 A 当前工作树，移除跨仓库执行路径 | AC-001/002 | A schema、RAG 和工具校验语义 |
| `src/`, `run_executor.py` | 迁移 B 当前工作树并提取可调用 API | AC-003/005 | MCP、日志、summary、receipt、fail-closed |
| `src/output_layout.py`, `src/tools/_artifact_resolve.py`, `agent_b/` | 引入规范目录、产物解析、计划预处理 | AC-004/005/006 | B 工具目录为唯一工具真源 |
| 统计工具模块 | 调用前检查单重复设计 | AC-006 | 合法设计的现有算法参数与输出 |
| `agent_c/` | 迁移 C 并适配 PlotSpec/manifest | AC-007 | C 现有图注和 Markdown/PDF 能力 |
| 根入口和配置 | 同仓库 A -> B -> C 编排、独立入口 | AC-001/007/008 | 用户确认、退出码和异常可见性 |
| `.gitignore`, `.env.example`, requirements, README | 轻量资源边界和部署说明 | AC-008 | 不修改真实 `.env` 或凭据 |
| `tests/` | 合并基线并新增契约/集成测试 | 全部 AC | 现有 B 测试继续有效 |

### Components and Flow

```text
User request
    |
    v
A planner ---- original plan + evidence
    |
    v
B preflight -- execution plan + transformations
    |
    v
B executor -- <run>/<tool>/结果 + artifacts.json + run_summary.json
    |
    | success only
    v
C reporter -- figures + captions + final_report.md/pdf + report_manifest.json
```

A 负责“做什么和为什么”；B preflight 负责“执行前必要且可追踪的机械变换”；B executor 负责“如何运行与实际产生了什么”；C 负责“如何呈现结果”。原始计划永不被覆盖。

### Contracts, State, and Persistence

| Boundary | Input / exact format | Output / exact format | Error or state behavior | Compatibility |
|---|---|---|---|---|
| A -> B preflight | `PlanDocument` JSON，含 `steps`、可选 `plot_specs`、证据与合同 | `execution_plan.json` + `plan_transformations.json` | 未知/不支持工具或不满足合同即失败 | 以 A 当前 schema 为主；兼容必要的旧字段别名 |
| B preflight -> executor | 经 catalog 校验的步骤和参数 | 每步状态、日志、产物记录 | 不静默跳过必需步骤 | 保留 MOA_test plan validation |
| B step -> downstream step | 显式路径或 artifact kind (`peak_table`, `mgf`, `differential_table` 等) | 解析后的唯一实际路径 | 0 个候选为 missing，多个同优先级候选为 ambiguous | 读取旧布局；新写入只用规范布局 |
| B -> C | run dir、execution plan、artifacts manifest、run summary | C 输入 inventory | B 非 success 时统一入口停止 | C 独立入口可显式处理部分结果 |
| C -> user | PlotSpec + inventory | figures、captions、`final_report.md`、`final_report.pdf`、manifest | 单图失败进入报告诊断；核心报告失败为非零状态 | 保留 C 现有模板与降级策略 |

`run_id` 的传播：统一入口创建或接受 `run_id` -> B 所有规范目录、日志和 summary 使用相同 `run_id` -> C 报告 manifest 引用相同 `run_id` 和 B summary。

### Security Boundary

计划和工具参数属于不可信输入：路径解析必须限制到显式输入/输出根或明确允许的外部资源；不得将 `.env`、token 或凭据写入计划、日志和报告。仓库只提供 `.env.example`。

### Repository-Owned Migration, Flag, or Deployment Behavior

不迁移历史大型输出。新运行只写规范布局，读取端保留旧目录扫描兼容。外部资源用配置引用，不自动复制或下载。原三个源工作区保持不变。

### Versioned RAG Enrichment

`MOA_test` 的 `softwares_database` 与清洗工作流作为知识源，重新分块并构建
`MOA_complete` 的版本化 Chroma 索引；旧 LlamaIndex 向量不直接复用。A 按
workflow/method/parameter 检索，C 按 figure/interpretation 检索，B 不加载 RAG。
索引与语料位于仓库外，只通过命令参数或环境变量定位。索引 manifest 和检索元数据
只保存相对来源与内容指纹，不保存构建机器的绝对路径或任何凭据。

## Implementation Approach

- Slicing: hybrid
- Dependency order: 文档与仓库骨架 -> 共享契约/路径 -> B 产物与保护 -> C 适配 -> 统一入口 -> 端到端验证
- First observable checkpoint: 在目标仓库运行 A 与 B 的基线聚焦测试，证明合并未破坏两侧核心合同。
- Rationale: 先保留各权威基线，再逐条移植 MOA 增量，可避免用较旧的整文件覆盖 MOA_test 当前改动；契约稳定后才连接统一入口。

## Verification Strategy

| Claim / AC | Level | Repository command or operation | Observable pass condition |
|---|---|---|---|
| A schema/RAG/catalog 保留（AC-002） | L1/L2 | A schema、retrieval、tool validation 测试 | 丰富字段往返且 catalog 校验通过 |
| B 基线未回退（AC-003） | L1/L2 | 运行 catalog、executor、adapter、validation、quality 测试 | 既有测试全部通过 |
| 产物解析与规范目录（AC-004/005） | L1/L2 | 新 artifact resolver/bridge 测试 | 三类候选正确解析；缺失/歧义失败；输出路径精确匹配 |
| kNN 和单重复保护（AC-006） | L1/L2 | preflight 与统计 guard 测试 | 只插入一次 kNN；PLS-DA/VIP 调用未发生并记录原因 |
| C 报告所有权（AC-007） | L2 | 最小真实文件 inventory 的 C 集成测试 | 生成图、caption、MD、PDF、manifest |
| 同仓库端到端（AC-001/007） | L2/L3 | 使用无外部重工具的代表性计划执行统一入口 | 无相邻仓库访问；B success 后 C success；失败时不误报 |
| 轻量仓库（AC-008） | L1 | 路径扫描、`.gitignore` 测试和目录大小检查 | 禁止目录不存在于目标仓库且规则覆盖 |
| 丰富 RAG（AC-002/007/008） | L2/L3 | 构建临时版本化索引、运行黄金检索集、执行 A/C 降级与接入测试 | 四类语料可追踪；A/C 命中对应领域；B 无 RAG 依赖 |

- Early verification point: 合并基线后运行现有 104 个 B 聚焦测试和 A 核心测试。
- Data/persistence boundary: 使用测试临时目录写真实 JSON/CSV/MGF/Markdown/PDF，不 mock 文件契约。
- Existing observable-output comparison: 对同一代表性计划比较源 A 的 schema round-trip 与目标结果；对 B 现有聚焦测试保持相同期望。

## Material Risks

| Risk | Evidence | In-scope response or verification |
|---|---|---|
| MOA_test 环境不是干净环境 | `pip check` 已发现 blink/llama-index 既有冲突 | 不复制 `.venv`；记录依赖并用现有环境做代码验证，不能将其宣称为可复现安装 |
| 本机缺少 Rscript/OpenMS/ThermoRawFileParser | 环境能力探测 | 真实外部工具 E2E 标记为环境限制；核心契约使用本地代表性路径验证 |
| C PDF 字体或库在新环境不可用 | C 现有 PDF 依赖 | 集成测试验证当前环境；失败时给出明确依赖诊断，不伪造 PDF |
| 自动候选可能选错同类文件 | 多工具存在多 CSV/MGF 输出 | 候选优先级 + manifest；同优先级多候选显式歧义错误 |

## References

- `docs/prd/moa-complete-integration-prd.md`
- `docs/adr/ADR-0002-unified-repository-agent-boundaries.md`
- `docs/adr/ADR-0003-artifact-and-report-ownership.md`
- `source-A/docs/adr/ADR-0001-versioned-domain-rag.md`
- `source-B/docs/design/massomics-moa-integration-design.md`

## Update History

| Date | Version | Changes |
|------|---------|---------|
| 2026-09-01 | 1.0 | Initial integration design |
| 2026-09-02 | 1.1 | Add MOA_test corpus migration, A/C RAG ownership, external index and privacy boundary |
