---
name: wishart-2022-hmdb5
kind: workflow_reference
description: HMDB 人体代谢物注释与 PathBank 通路映射。
tools:
  - pathway_enrichment_ora
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1093/nar/gkab1062"
---

# HMDB 人体代谢物注释与 PathBank 通路映射

解释人体代谢物时，可用 HMDB 了解结构、谱图与生物学背景。区分实测谱与预测谱。其他物种若借用这些资料，应说明物种差异和证据范围。

研究目标是通路过度代表分析时，可考虑 `pathway_enrichment_ora`。保留全量检测背景、筛选状态和可追溯的化合物标识。B 核对 HMDB 编号和本地通路成员表的实际交集。数据库有条目、PathBank 有图、当前样本能够映射是三个不同条件。

Wishart 等，2022，DOI 10.1093/nar/gkab1062。[研究设置与证据](evidence.md)
