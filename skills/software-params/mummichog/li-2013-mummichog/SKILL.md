---
name: li-2013-mummichog
kind: workflow_reference
description: Mummichog 全峰背景与通路活性探索。
tools:
  - pathway_enrichment_mummichog
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1371/journal.pcbi.1003123"
---

# Mummichog 全峰背景与通路活性探索

尚未逐一确证代谢物、希望从高分辨质谱特征探索通路时，可考虑 `pathway_enrichment_mummichog`。保留全量检测特征（Lref）、显著子集（Lsig）的来源、质荷比、原始 p 值、离子极性以及可用的保留时间和统计量。仅有显著峰无法还原参照背景。

同一质荷比可对应多个候选，多个峰也可能来自同一化合物。B 需核对物种、离子模式、实际映射和后端。MOA 本地实现依赖 KEGG 映射，与官方程序处理加合物和共洗脱特征的方式有差异。通路信号用于提出假设，不能确证单个代谢物。

Li 等，2013，DOI 10.1371/journal.pcbi.1003123。[研究设置与证据](evidence.md)
