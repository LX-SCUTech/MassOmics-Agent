# ADR-0006 PLS-DA discovery and validation boundaries

## Status

Accepted，2026-10-12，版本1.1。用户已授权实施。真实预处理器与 R/ropls 验证已通过定向联调；最终入口验收进行中。

## Context

当前ropls已在每个训练折内重拟合缩放，支持固定容量和同一CV曲线选容量；上游kNN、过滤和部分QC校正先在全数据完成。只把`component_selection`改为`cv`，仍不能获得选择后独立的性能估计。科学发现矩阵和预测评估需要不同学习边界，但继续使用同一R/ropls模型实现。

## Decision Point

- 问题：在既有统计工具中如何区分发现模型、固定矩阵条件CV和可学习预处理的嵌套验证？
- 可行选项：只补报告限制；让全局A/B流程在每折重跑；由B统计责任内执行有界fit/transform和验证计划。
- 范围：[PRD](/data3/luxiang/MOA_complete/docs/prd/scientific-lcms-reliability-prd.md) FR-05、FR-06、FR-08、FR-10。

## Decision

建议保留`statistical_analysis_simca`与R/ropls，新增明确验证范围；B统计责任内部管理训练/测试ID、fold内预处理与内层容量选择。全样本发现模型继续输出统计表、VIP和图所需矩阵；验证模型输出独立预测、折审计和稳定性，不能把验证折VIP冒充最终发现结果。

这些规则在A选择PLS-DA并提出相应预测/验证声明时适用。探索组成、描述样本关系或发现候选不自动触发PLS-DA、嵌套CV或置换；A可使用其他适合的方法，或不建监督模型，并说明其结论范围。新增验证能力不构成通用必经流程。

| 选项 | 科学能力 | 生命周期成本 | 判断 |
|---|---|---|---|
| 保持全矩阵CV，仅补限制 | 可以诚实表达当前证据 | 最小，但不能解决学习预处理泄漏或选择后评价要求 | 作为兼容模式保留，非完整修复 |
| 在每折重启A/B全流程 | 可覆盖更宽的raw→结果边界 | LLM选择不可控、提峰/对齐成本高、折身份难冻结 | 超出本轮必要范围 |
| B内有界验证，复用预处理fit/transform与ropls | 可隔离矩阵级学习并单独评价容量选择 | 新增一个验证责任模块与小型R拟合接口，需维护明确输入边界 | 推荐 |

## Consequences

提供`fixed_matrix`兼容模式和`fold_preprocessing`模式；`component_selection=fixed/cv`继续独立控制容量。需要报告选择后性能且没有独立测试集时，fold模式下选择容量采用嵌套内外层；只作内部容量探索时可给选择曲线并标明选择偏倚。数据不足返回对应验证不可用及原因，保留适用的发现能力，不静默降成看似独立验证。

共同提峰/对齐得到的特征字典、来源混合QC和外部谱库仍属于条件输入；本模式不声称raw全链或独立队列验证。全样本发现模型可以服务代谢差异探索，预测性能必须引用对应验证范围。

折内重拟合与置换增加成本。固定预算、保存所有折与失败信息，只在完整有效的空模型统计量上报告p值；不以重跑、丢弃失败置换或改变分组换取高分。

## Architecture Impact

不增加第三种Agent或跨仓库依赖。A声明目的、候选容量和预算；B执行冻结协议及学习范围；C展示发现结果与验证证据。[ADR-0002](/data3/luxiang/MOA_complete/docs/adr/ADR-0002-unified-repository-agent-boundaries.md)和[ADR-0004](/data3/luxiang/MOA_complete/docs/adr/ADR-0004-external-paper-reproduction-benchmarks.md)保持。

若将来要求跨批次独立队列预测或raw全链评测，再单独设计数据字典冻结与外部验证。具体算法、可行性和测试见[设计D4](/data3/luxiang/MOA_complete/docs/design/20261012-scientific-lcms-reliability-design.md)。
