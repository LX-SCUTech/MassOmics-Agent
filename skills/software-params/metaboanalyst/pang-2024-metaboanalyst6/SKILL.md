---
name: pang-2024-metaboanalyst6
kind: workflow_reference
description: MetaboAnalyst 6.0 的化合物富集与全峰功能分析。
tools:
  - pathway_enrichment_ora
  - pathway_enrichment_mummichog
  - pathway_enrichment_gsea
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1093/nar/gkae253"
---

# MetaboAnalyst 6.0 的化合物富集与全峰功能分析

已有候选化合物且有可比较的检测背景时，可考虑 `pathway_enrichment_ora`。以全量质荷比和统计结果探索通路时，可参考 `pathway_enrichment_mummichog`。关注有方向的整体变化时，可考虑 `pathway_enrichment_gsea` 并保留完整排序及通路映射。

B 依据实际数据、物种覆盖和可用后端选择配置。MOA 的 MetaboAnalyst 风格富集实现只覆盖平台部分功能。原始谱处理、协变量和跨研究设计可另参考 [2022 年操作指南](../../../lcms-untargeted/metaboanalyst5-protocol-2022/SKILL.md)。

Pang 等，2024，DOI 10.1093/nar/gkae253。[研究设置与证据](evidence.md)
