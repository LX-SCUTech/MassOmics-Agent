---
name: subramanian-2005-gsea
kind: workflow_reference
description: GSEA 全量排序与通路富集方向。
tools:
  - pathway_enrichment_gsea
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1073/pnas.0506580102"
---

# GSEA 全量排序与通路富集方向

若问题是某组代谢物是否集中在变化排序的某一端，可考虑 `pathway_enrichment_gsea`。保留全部可排序特征、比较方向、有符号的 log2FC 和可追溯的 KEGG 映射。只交付显著特征会丢失排序背景。正负方向要结合比较组与参照组解释。

原研究从表达矩阵出发，置换样本表型后重新排序。MOA 当前使用预排序数据。B 应根据实际后端解释零分布及多重检验方式，避免把原论文的表型置换写进本次执行记录。

Subramanian 等，2005，DOI 10.1073/pnas.0506580102。[研究设置与证据](evidence.md)
