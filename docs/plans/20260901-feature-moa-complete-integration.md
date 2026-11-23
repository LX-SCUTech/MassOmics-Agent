# Work Plan: MOA Complete Integration

Created Date: 2026-09-01
Type: feature
Related Issue/PR: N/A
Review Scope: `MOA_complete` 的规划、执行、产物衔接、报告、配置、文档和测试；不修改三个源工作区。

## WorkPlan Review

- **Status**: approved
- **Approval evidence**: 用户在确认当前工作树与同仓库 MCP stdio 后明确要求按具体详细方案开始实施。

## Governing Documents

- Design Doc: `docs/design/moa-complete-integration-design.md`
- ADR: `docs/adr/ADR-0002-unified-repository-agent-boundaries.md`
- ADR: `docs/adr/ADR-0003-artifact-and-report-ownership.md`
- PRD: `docs/prd/moa-complete-integration-prd.md`

## Implementation Scope

以当前 `MassOmics-Agent`、`MOA_test`、`MOA/agent_c` 工作区分别作为 A、B、C 权威基线，在目标仓库建立可独立部署、产物可追踪、报告职责单一且不包含大型资源的同仓库流程。

## Implementation Phases

### Phase 1: 建立轻量单仓库基线

#### Tasks

- [ ] **P1-T1: 合并 A、B、C 权威代码和基线测试**
  - **Source**: Design Doc Existing Evidence、Change Surface；AC-001/002/003/008
  - **Scope**: `plan/`, `skills/`, `data/kb/`, `evaluation/`, `src/`, `run_executor.py`, `agent_c/`, `tests/`
  - **Depends on**: none
  - **Verification**: 文件清单检查；运行 A 核心测试和 B 已知通过的 104 项聚焦测试
  - **Primary failure**: 整文件覆盖导致 MOA_test 当前工作树功能回退
  - **Observable check**: B catalog 数量、支持状态及聚焦测试与源基线一致
- [ ] **P1-T2: 建立轻量依赖和资源边界**
  - **Source**: Design Doc Security Boundary、Migration Behavior；AC-008
  - **Scope**: `.gitignore`, `.env.example`, requirements, resource config, README
  - **Depends on**: P1-T1
  - **Verification**: 禁止目录扫描、配置路径测试、仓库大小检查
  - **Primary failure**: 大型目录或真实环境配置被复制
  - **Observable check**: 目标仓库不含 `.venv`、输入/输出、模型、R 库或数据库目录

#### Phase Completion

- [ ] Phase tasks are complete and their verification passes

### Phase 2: 建立 B 执行前与产物契约

#### Tasks

- [ ] **P2-T1: 实现 fail-closed execution plan 预处理和 kNN 插入**
  - **Source**: ADR-0003 Decision；Design Doc Contracts；AC-004/006
  - **Scope**: `agent_b/` preflight、plan transformation log、相关测试
  - **Depends on**: P1-T1
  - **Verification**: RED/GREEN 聚焦测试覆盖无插补、已有插补、未知工具、多统计步骤
  - **Primary failure**: 静默删除不认识的工具或重复插入 kNN
  - **Observable check**: 原始计划不变，execution plan 只出现一次插入且 transformation 可读
- [ ] **P2-T2: 实现规范结果目录和类型化 artifact 解析**
  - **Source**: ADR-0003 Decision；Design Doc Contracts；AC-004/005
  - **Scope**: `src/output_layout.py`, artifact resolver/bridge/manifest、执行器目录计算
  - **Depends on**: P1-T1
  - **Verification**: RED/GREEN 测试覆盖 peak table、MGF、differential table、旧布局、缺失和歧义
  - **Primary failure**: 递归扫描误选无关文件
  - **Observable check**: 新写入路径精确为 `<tool>/结果`，歧义为明确错误
- [ ] **P2-T3: 在统计执行边界保护单重复 PLS-DA/VIP**
  - **Source**: ADR-0003 Implementation Guidance；AC-006
  - **Scope**: 分组设计检查、PLS-DA/VIP 工具入口、run summary
  - **Depends on**: P2-T2
  - **Verification**: RED/GREEN 测试断言算法调用未发生、跳过原因落盘；合法重复保持原行为
  - **Primary failure**: 只在计划层检查，直接调用工具仍崩溃
  - **Observable check**: 工具公共入口对单重复返回结构化 skipped 结果

#### Phase Completion

- [ ] Phase tasks are complete and their verification passes

### Phase 3: 连接 C 与统一入口

#### Tasks

- [ ] **P3-T1: 使 C 优先消费 A PlotSpec 和 B artifact manifest**
  - **Source**: ADR-0003 Decision；Design Doc Contracts；AC-007
  - **Scope**: `agent_c/plan_adapter.py`, inventory/report pipeline、测试
  - **Depends on**: P2-T2
  - **Verification**: PlotSpec 字段/证据往返测试；最小真实 CSV/MGF inventory 报告集成测试
  - **Primary failure**: C 忽略 `plot_specs` 或根据文件名生成错误图语义
  - **Observable check**: report manifest 引用 plot_id、source artifact、图注和输出文件
- [ ] **P3-T2: 将 B CLI 提取为同仓库可调用执行 API**
  - **Source**: ADR-0002 Decision；Design Doc Direct MVP；AC-001/003
  - **Scope**: `run_executor.py`, `agent_b/runner.py`、CLI 适配和测试
  - **Depends on**: P2-T1, P2-T2, P2-T3
  - **Verification**: 现有 executor 测试 + API 返回值/异常映射测试
  - **Primary failure**: 通过 stdout 或退出码猜测 run directory
  - **Observable check**: API 返回 run_id、run_dir、status、summary、receipt 的结构化结果
- [ ] **P3-T3: 实现统一入口和 A/B/C 独立入口**
  - **Source**: ADR-0002 Implementation Guidance；Design Doc Components and Flow；AC-001/007
  - **Scope**: 根入口、项目路径配置、README 命令、流程测试
  - **Depends on**: P3-T1, P3-T2
  - **Verification**: 无相邻仓库路径的代表性流程；B 失败分支断言 C 未调用
  - **Primary failure**: 失败分析仍生成表面成功的最终报告
  - **Observable check**: 只有 B status=`success` 时自动创建 C 报告目录

#### Phase Completion

- [ ] Phase tasks are complete and their verification passes

### Phase 4: 回归与交付验证

#### Tasks

- [ ] **P4-T1: 运行聚焦、全量和静态质量检查**
  - **Source**: Design Doc Verification Strategy；AC-001 至 AC-008
  - **Scope**: 全仓库测试、lint/type checks（以现有配置为准）、编译检查
  - **Depends on**: P3-T3
  - **Verification**: `pytest`、项目既有 ruff/mypy 配置和 `compileall`；记录环境导致的不可运行项
  - **Primary failure**: 只跑单元测试却声称真实外部工具已端到端通过
  - **Observable check**: 每项成功声明对应实际命令；环境缺口单列
- [ ] **P4-T2: 审核轻量仓库和来源可追踪性**
  - **Source**: Design Doc Migration Behavior；AC-008
  - **Scope**: source manifest、目录大小、敏感/大型路径扫描、最终文档
  - **Depends on**: P4-T1
  - **Verification**: 文件来源清单与大小报告；确认无 `.env`、token、数据库和运行输出
  - **Primary failure**: 当前工作树中的大型或敏感文件被意外带入
  - **Observable check**: 扫描结果为空，源版本/工作树说明可查

#### Phase Completion

- [ ] Phase tasks are complete and their verification passes

### Phase 5: 丰富并接入版本化 RAG

#### Tasks

- [ ] **P5-T1: 扩充语料构建与可追踪元数据**
  - **Scope**: `plan/corpus.py`, `plan/build_curated_rag.py`、构建测试
  - **Verification**: 顶层工具/指南、paper workflows、repro recipes、cleaned workflows 全部可纳入；排除项和 quarantine 可验证
- [ ] **P5-T2: 强化 A 的索引加载诊断**
  - **Scope**: `plan/retrieval.py`, `plan/knowledge.py`, `agent_a.py`、运行时测试
  - **Verification**: 缺失、旧版、不完整、维度不兼容和就绪状态可区分；不改变 A 校验循环顺序
- [ ] **P5-T3: 将 C 接到同一版本化 RAG**
  - **Scope**: `agent_c/plotting/literature_rag.py`、作图知识与报告解读入口、相关测试
  - **Verification**: figure/interpretation 分域检索可追踪；RAG 不可用时 C 保持原有降级行为
- [ ] **P5-T4: 外部索引、黄金集与隐私验证**
  - **Scope**: resource config、`evaluation/`, `temporary_script/rag_evaluate.py`, README
  - **Verification**: 外部测试索引构建和黄金集运行成功；仓库无大型索引、绝对用户路径和凭据

#### Phase Completion

- [ ] A/C 共用版本化 RAG，B 不依赖 RAG，聚焦与全量回归测试通过

## Completion Criteria

- [ ] Every Design Doc obligation needed for implementation is covered by at least one task
- [ ] Every task cites each directly constraining governing section and its applicable ACs
- [ ] Every task produces a repository implementation outcome required by the Design Doc
- [ ] Dependencies permit execution in the listed order
- [ ] Verification is executable from repository artifacts or the task's own output
- [ ] Task verification passes and the cited acceptance criteria are satisfied
