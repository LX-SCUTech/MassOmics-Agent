---
name: ernst-2019-molnetenhancer
kind: workflow_reference
description: MolNetEnhancer 分子家族分类与注释传播。
tools:
  - identification_gnps
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.3390/metabo9070144"
---

# MolNetEnhancer 分子家族分类与注释传播

已有分子网络，希望结合候选结构、化学类别或共享碎片模式解释分子家族时，可考虑 `identification_gnps` 的注释传播。规划时保留节点、边与注释的对应关系。有 MS2LDA 结果时还可结合 Mass2Motif 辅助解释。

家族共识反映成员类别的一致程度，无法确证单个节点的结构。保留外部分类、结构规则推断、名称推断和未知类别的区别。B 根据实际可对齐的输入决定整合方式。

Ernst 等，2019，DOI 10.3390/metabo9070144。[研究设置与证据](evidence.md)
