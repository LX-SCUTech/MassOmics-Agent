---
name: gillespie-2022-reactome
kind: workflow_reference
description: Reactome 通路富集、反应网络与拓扑解释。
tools:
  - pathway_enrichment_ora
  - pathway_enrichment_topology
  - pathway_enrichment_network
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1093/nar/gkab1028"
---

# Reactome 通路富集、反应网络与拓扑解释

Reactome 以人工整理的人类生物过程为重要基础。若关注某组化合物在通路中是否过度出现，可考虑 `pathway_enrichment_ora`。保留全量背景、命中状态和 ChEBI 映射，并核对物种和通路覆盖。

若关注人类指定通路中命中物的位置或反应连接，可考虑 `pathway_enrichment_topology` 或 `pathway_enrichment_network`。B 核对相应 SBML 模型、资源清单和节点身份。网络中心性不能作为富集显著性，反应方向也不能直接说明样本中的代谢通量。

Gillespie 等，2022，DOI 10.1093/nar/gkab1028。[研究设置与证据](evidence.md)
