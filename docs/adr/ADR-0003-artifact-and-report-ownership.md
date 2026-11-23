# ADR-0003 Artifact and Report Ownership

## Status

Accepted

## Context

B 的多个分析工具产生峰表、MGF、差异表和图形，历史文件名与目录并不完全一致。MOA 已加入候选文件解析、规范结果目录和更完整的 C，但部分逻辑会静默跳过步骤，且旧 PlotSpec 设计曾将确定性绘图放在 B。用户现在明确要求统一 `<工具名称>/结果/`，增强 B 产物衔接，并由 C 独立负责图、图注和 Markdown/PDF 报告。

## Decision Point

- **Question**: 跨工具产物如何定位，最终图表和报告由 B 还是 C 拥有？
- **Why a decision exists**: 可强制每个工具采用一个精确文件名；可用全局模糊扫描；也可由 B 生成规范目录和产物清单并提供受控候选解析。绘图可继续散落于 B，也可统一归 C。
- **Scope boundary**: PRD FR-004、FR-005、FR-006、FR-007。

## Decision

B 拥有分析产物、规范目录、产物清单和衔接解析；C 拥有最终可视化、图注和报告。解析顺序为显式参数 -> 上游产物清单 -> 受控候选文件名；歧义或缺失时显式失败。A 的 PlotSpec 由 B 原样登记并交给 C，B 的编排路径不生成最终报告。

### Decision Details

| Item | Content |
|------|---------|
| **Decision** | B 输出 `<run_dir>/<tool_name>/结果/` 和 manifest，C 基于 PlotSpec 与 manifest 生成最终报告。 |
| **Why this** | 兼顾旧工具多样输出与稳定下游接口，并让最终视觉语义集中在 C。 |
| **Known unknowns** | 某些第三方工具输出格式可能需要新增显式 artifact kind 映射。 |
| **Reconsider when** | 工具都原生支持同一结构化 artifact API，或 C 被替换为外部报告服务时。 |

## Rationale

只规定目录不能解决一个目录内多文件歧义；全局递归取第一个文件会把错误推迟到下游。规范目录加类型化 manifest 提供稳定主路径，有限候选名用于兼容已有工具。最终报告集中到 C 可避免 B 与 C 对同一图表重复负责，也符合用户指定职责。

### Options Considered

| Option | Requirement and repository fit | Current-scope benefit | Lifecycle cost | Maintainability | Material trade-offs |
|--------|--------------------------------|-----------------------|----------------|-----------------|---------------------|
| 每类产物固定唯一文件名 | 对既有工具兼容性低 | 最简单 | 需改造大量第三方输出 | 中 | 不满足兼容不同文件名 |
| 全目录模糊扫描第一个匹配 | 表面满足自动查找 | 改动少 | 误选难诊断 | 低 | 不可靠且可能静默污染结果 |
| 规范目录 + manifest + 受控候选解析 | 完整满足 FR-004/005 | 可追踪且兼容 | 需维护 artifact kind 映射 | 高 | 遇到歧义会提前失败 |
| B 与 C 都生成最终图表/报告 | 不符合 C 独立负责 | 兼容旧流程 | 双重逻辑长期漂移 | 低 | 职责不清 |
| C 独占最终图表和报告 | 符合 FR-007 | 单一视觉责任 | 需转接 PlotSpec | 高 | B 独立运行只产分析结果 |

**Selected**: 规范目录 + manifest + 受控候选解析，并由 C 独占最终图表与报告。

## Consequences

### Positive Consequences

- 下游按 artifact kind 而不是偶然文件名取数。
- C 可稳定扫描规范目录并保留旧结果兼容。
- 自动 kNN、单重复跳过和报告生成都有机器可读记录。

### Negative Consequences

- 每个工具需要正确登记 artifact kind 和实际路径。
- 历史运行目录缺少 manifest 时只能走兼容扫描，可靠性低于新运行。

### Neutral Consequences

- B 工具可以继续生成诊断图，但这些不是统一流程的最终报告图。

## Architecture Impact

B 的计划预处理生成不可变原始计划、执行计划和 transformation log。执行器为每步建立规范目录、解析输入并写 manifest/run summary。C 读取 execution plan 中的 PlotSpec、manifest 和实际文件，写入独立报告目录。统一入口仅在 B 成功后自动进入 C。

## Implementation Guidance

候选解析必须限定在明确的上游步骤或运行目录，并按 artifact kind 排序；多个同优先级候选必须报歧义。单重复保护应在真正调用 PLS-DA/VIP 前再次检查，而不只依赖计划文本。

## Related Information

- `docs/prd/moa-complete-integration-prd.md`
- `docs/adr/ADR-0002-unified-repository-agent-boundaries.md`
- `docs/design/moa-complete-integration-design.md`
