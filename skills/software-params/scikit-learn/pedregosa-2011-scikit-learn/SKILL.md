---
name: pedregosa-2011-scikit-learn
kind: workflow_reference
description: 用 scikit-learn PCA 探索样本结构，区分无监督降维与监督模型选择。
tools:
  - statistics_unsupervised_pca
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
---

# scikit-learn 与主成分分析

规划模块 03 时，若要观察样本整体差异、聚类趋势或潜在异常，可考虑 `statistics_unsupervised_pca`。先确认模块 02 已交付可用矩阵，保留样本与特征标识，区分线性表和已标度表，避免重复标度。

PCA 不用分组标签拟合。图上分离可提示进一步检查批次、混杂和生物学差异，不能单凭分离认定差异显著或删除样本。若目标是评价分类预测，还需另行规划验证。

上述为 MOA 规划建议。主成分数及标度配置由 B 结合实际矩阵和工具能力决定。论文中的 GridSearchCV 属于通用模型选择示例。

Pedregosa 等，JMLR 2011，12，2825–2830。[原文定位和证据](evidence.md)
