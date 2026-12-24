---
name: szymanska-2012-plsda
kind: workflow_reference
description: 两组代谢组 PLS-DA 的模型复杂度选择、双交叉验证与标签置换。
tools:
  - statistics_supervised_pls_da
  - statistics_validation_plsda_fold
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1007/s11306-011-0330-3"
---

# PLS-DA 的预测能力与过拟合检查

两组判别可考虑模块 03 的 `statistics_supervised_pls_da`。若需要评价预测能力，规划时区分模型选择与独立评估。双交叉验证用内层选择潜变量数，外层评估未参与选择的样本。训练集上的分离程度不足以证明模型能预测新样本。

MOA 可用 `statistics_validation_plsda_fold` 在训练折内重新拟合预处理。规划时保留预处理前的输入和样本身份。重复测量应按受试者划分，置换标签前检查研究设计是否允许交换。已有同等验证记录时避免重复安排。

论文讨论两组 PLS-DA。多分类、OPLS-DA 和 VIP 筛选需另评估依据。B 根据样本量、独立受试者数和实际后端决定验证配置。

Szymańska 等，2012，DOI 10.1007/s11306-011-0330-3。[研究设置与证据](evidence.md)
