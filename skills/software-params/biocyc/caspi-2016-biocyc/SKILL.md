---
name: caspi-2016-biocyc
kind: workflow_reference
description: MetaCyc 参考通路与 BioCyc 物种数据库的选择。
tools:
  - pathway_enrichment_ora
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1093/nar/gkv1164"
---

# MetaCyc 参考通路与 BioCyc 物种数据库的选择

MetaCyc 汇集文献中有实验依据的小分子代谢通路。BioCyc 的物种数据库（PGDB）还包含由基因组推断的代谢网络。解释某一物种时，应区分参考通路、物种预测和本次实验的观测证据。

若需要评估候选化合物在哪些通路中过度出现，可考虑 `pathway_enrichment_ora`。规划时保留全量统计背景和注释来源，核对目标物种、BioCyc 或 MetaCyc 化合物编号与通路成员表能否对应。B 根据实际映射范围选择资源和检验配置。

Caspi 等，2016，DOI 10.1093/nar/gkv1164。[研究设置与证据](evidence.md)
