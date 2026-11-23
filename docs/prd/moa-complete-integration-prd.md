# PRD: MOA Complete Integration

## Overview

### One-line Summary

将分析规划智能体 A、分析执行智能体 B、可视化与报告智能体 C 整合为一个可部署、可追踪产物、轻量化的仓库。

### Background

现有能力分散在三个工作区：`MassOmics-Agent` 的 A 规划能力最完整，`MOA_test` 的 B 执行能力和测试最完整，`MOA` 包含已打通的产物衔接增强及完整 C。跨仓库路径和子进程调用使部署依赖本机目录结构，B 的工具产物命名又会影响后续工具和 C 的扫描。目标是在不复制大型数据库与运行产物的前提下，合并三个基线并建立稳定的 A -> B -> C 契约。

## Product Context (Non-binding)

| Dimension | Current Understanding | Evidence State | Source |
|-----------|-----------------------|----------------|--------|
| Business value | 降低多仓库部署、路径配置和运行维护成本 | user-provided | 用户要求 1、2、7 |
| User value | 一次规划后能连续完成分析、可视化和报告 | user-provided | 用户要求 1、3、4、6 |
| UX clarity | 单入口，但 A/B/C 仍保持独立职责与可单独调用入口 | user-provided | 用户要求 1、6 |
| Success signal | 代表性计划可通过同仓库流程产生规范化分析产物和最终报告 | inferred | 用户目标与现有三个代码库能力 |
| Feasibility / rough effort | 大型整合；涉及共享契约、进程边界、目录布局和跨阶段测试 | observed | 三个工作区代码与测试调研 |

## User Stories

### Primary Users

需要运行代谢组学分析流程、检查分析步骤并获得可复现报告的研究人员或开发维护者。

### User Stories

```text
As a MOA user
I want to plan, execute, visualize, and report from one repository
So that deployment and artifact handoff do not depend on sibling repositories
```

```text
As a pipeline maintainer
I want each tool to emit discoverable artifacts under a stable directory contract
So that downstream tools and the reporting agent do not depend on one exact filename
```

### Use Cases

1. 从自然语言需求生成经确认的分析计划，再在同一仓库执行并生成最终报告。
2. 直接向 B 提交已有计划，获得分析产物和机器可读运行摘要。
3. 直接向 C 提交已完成的 B 运行目录，重新生成或补充图表、图注和报告。

## Functional Requirements

### MVP Requirements

- [ ] FR-001: A、B、C 必须位于同一仓库，具有清晰的统一入口和独立入口。
  - AC-001: 从仓库根目录启动统一入口时，不要求存在 `../MassOmics-Agent`、`../MOA_test` 或 `../MOA`。
  - AC-002: A、B、C 的代码目录、输入输出和职责在 README 与运行契约中可区分。
- [ ] FR-002: A 以当前 `MassOmics-Agent` 工作区为能力基线。
  - AC-003: 保留丰富计划字段、工具目录校验、证据引用和版本化领域 RAG 能力。
- [ ] FR-003: B 以当前 `MOA_test` 工作区为能力和测试基线。
  - AC-004: B 保留当前工具目录、计划校验、执行日志、运行摘要和执行收据能力。
  - AC-005: B 内部允许通过同仓库 MCP stdio 子进程运行工具，但不得调用其他仓库脚本。
- [ ] FR-004: B 必须稳健衔接峰表、MGF 和差异分析表。
  - AC-006: 下游工具可以从显式路径、上游产物清单或兼容候选文件名中解析所需输入。
  - AC-007: 无法唯一解析必需输入时必须显式失败，不得静默跳过分析步骤。
- [ ] FR-005: B 的规范输出目录必须为 `<run_dir>/<tool_name>/结果/`。
  - AC-008: 产物清单和 C 的扫描优先读取该规范目录，并兼容读取已有旧布局。
- [ ] FR-006: 统计分析前必须自动补充 kNN，并保护单重复实验设计。
  - AC-009: 首个统计分析步骤之前没有缺失值插补时，执行前计划中自动插入一次 kNN 步骤并记录变换。
  - AC-010: 任一组样本数小于 2 时，不运行 PLS-DA/VIP；该跳过原因进入运行摘要且不伪造输出。
- [ ] FR-007: C 独立负责最终可视化和报告。
  - AC-011: C 消费 A 的 PlotSpec、B 的产物清单和运行目录，生成图、图注、`final_report.md`、`final_report.pdf` 与报告清单。
  - AC-012: B 失败或中止时，统一入口不得将运行标记为成功报告；C 独立入口仍可由用户显式用于部分结果报告。
- [ ] FR-008: 仓库必须保持轻量。
  - AC-013: 大型数据库、模型、R 库、虚拟环境、用户输入和运行产物不复制进仓库，并由 `.gitignore` 覆盖。
  - AC-014: 外部资源通过环境变量或项目配置指向，仓库提供示例配置但不包含密钥。

### Future / Out of Scope

| Capability | Disposition | Reason |
|---|---|---|
| 将现有大型数据库、模型、R 库和历史运行结果纳入仓库 | out-of-scope | 用户明确要求代码仓库保持轻量 |
| 修复或替换所有第三方分析工具本身 | out-of-scope | 当前目标是整合已有能力和契约，不是重写外部工具 |
| 生产部署、CI/CD 发布和凭据配置 | out-of-scope | 未获发布或 CI/CD 修改授权 |

## Non-Functional Requirements

| Area | Requirement | Evidence / Source |
|------|-------------|-------------------|
| Reliability | 必需产物缺失、歧义或不受支持工具必须可诊断失败 | 用户要求 3；现有 B fail-closed 设计 |
| Maintainability | 工具目录由 B 单点维护，A/C 只消费共享契约 | 已接受的 B 工具目录设计与用户要求 1 |
| Portability | 代码路径由仓库根目录推导；资源路径允许外部配置 | 用户要求 2、7 |
| Traceability | 原始计划、执行计划、自动变换、产物清单、运行摘要和报告清单均需落盘 | 端到端可验证性要求 |

## Success Criteria

### Converged Outcome

`MOA_complete` 可独立承载 A、B、C，通过同仓库路径完成计划、分析产物衔接和最终报告，同时不包含大型运行资源。

### Success Evidence

| Signal | Method | Evidence State | Source |
|--------|--------|----------------|--------|
| 不依赖相邻仓库 | 临时隔离/路径测试与源码路径扫描 | inferred | FR-001、FR-003 |
| B 产物衔接稳定 | 峰表、MGF、差异表候选名的聚焦测试 | inferred | FR-004 |
| kNN 和单重复保护生效 | 计划预处理与执行保护测试 | inferred | FR-006 |
| C 能独立产出完整报告 | 使用最小代表性 B 结果目录运行 C 集成测试 | inferred | FR-007 |
| 仓库轻量 | 目录大小与忽略规则检查 | inferred | FR-008 |

## Product Feasibility Context

### Dependencies

- Python 3.10 及项目 Python 依赖。
- B 的部分工具仍依赖 R、Docker、Java、OpenMS、GNPS、数据库或模型；这些是按分析计划选择的外部运行依赖。
- PDF 生成依赖 C 当前支持的 PDF 库和可用字体。

### Constraints

- 当前三个源工作区均包含未提交修改；用户明确要求以当前工作区内容为准。
- 当前 `MOA_test/.venv` 是覆盖最广的验证环境，但 `pip check` 存在既有可选依赖冲突，不能等同于干净可复现环境。
- 本机未发现 `Rscript`、OpenMS 和 ThermoRawFileParser，因此不能在本轮证明依赖这些外部工具的真实分析全链路。

### Assumptions

- `MassOmics-Agent` 当前工作区是 A 的权威源，`MOA_test` 当前工作区是 B 的权威源，`MOA/agent_c` 是 C 的权威源；来源由用户明确指定。
- 同仓库 MCP stdio 子进程是允许的；用户已明确确认。
- 现有大型资源保留在仓库外，运行时由配置引用；由用户要求 7 和已确认方案支持。

### Risks and Mitigation

| Risk | Impact | Probability | Mitigation |
|------|--------|-------------|------------|
| 直接覆盖 MOA 对 B 的改动会回退 MOA_test 新功能 | High | High | 以 MOA_test 文件为底，只移植有测试约束的衔接增量 |
| 自动 kNN 改变用户批准的计划 | High | Medium | 在执行前生成独立 execution plan 和 transformation log，不覆盖原计划 |
| 单重复判断依赖不一致的分组元数据 | High | Medium | 统一设计检查函数；无法判定时不声称已保护并给出诊断 |
| 外部工具缺失导致端到端真实分析无法验证 | Medium | High | 分层验证合同与本地可运行路径，单独记录环境能力缺口 |

## Undetermined Items

| Item | Kind | Why It Matters | Evidence State | Next Handling |
|------|------|----------------|----------------|---------------|
| 具体生产环境需要启用哪些可选外部工具 | contextual | 决定外部安装清单，不改变本次代码整合边界 | unknown | 保留能力探测和按工具报错，部署时按实际计划补齐 |

## Appendix

### References

- `source-A`（规划智能体基线）
- `source-B`（执行智能体基线）
- `source-C`（可视化与报告基线）
- `docs/adr/ADR-0002-unified-repository-agent-boundaries.md`
- `docs/adr/ADR-0003-artifact-and-report-ownership.md`

### Glossary

- **A**: 分析规划智能体。
- **B**: 分析执行智能体。
- **C**: 可视化与报告智能体。
- **PlotSpec**: A 生成并由 C 消费的结构化绘图意图。
- **Artifact manifest**: B 对每步输出产物的机器可读登记。
