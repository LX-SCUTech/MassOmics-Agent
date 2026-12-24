---
name: watrous-2012-modified-cosine
kind: workflow_reference
description: Modified Cosine 谱图相似性与分子网络方法参考。
tools:
  - identification_gnps
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1073/pnas.1203689109"
---

# Modified Cosine 谱图相似性与分子网络方法参考

比较 MS/MS 谱图、寻找可能的结构类似物或规划分子网络时，可参考 Modified Cosine。普通余弦通常比较直接对齐的碎片峰。修正余弦还考虑与前体质量差相符的位移峰，可帮助发现部分碎片发生偏移的相似谱。

解读相似度时应同时查看匹配峰数和谱图质量，少数强峰也可能产生高分。MOA 中的 `identification_gnps` 是一个应用示例。B 根据实际算法、质量精度和任务目标决定是否考虑位移及如何筛选匹配。

Watrous 等，2012，DOI 10.1073/pnas.1203689109。[研究设置与证据](evidence.md)
