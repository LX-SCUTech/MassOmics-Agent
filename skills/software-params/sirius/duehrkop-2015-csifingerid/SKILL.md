---
name: duehrkop-2015-csifingerid
kind: workflow_reference
description: SIRIUS 中的 CSI:FingerID 分子指纹与结构库检索。
tools:
  - identification_sirius
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1073/pnas.1509788112"
---

# SIRIUS 中的 CSI:FingerID 分子指纹与结构库检索

需要从 MS/MS 推断可能结构时，可考虑 `identification_sirius`。CSI:FingerID 利用碎片树等信息预测分子指纹，再对结构库中的候选打分。规划时保留前体信息、碎片谱及其特征标识，区分分子式推断与结构检索。

同一分子式可能对应多个结构。排名受候选库覆盖和指纹区分能力影响。B 按实际仪器、软件版本、数据库及服务可用性决定配置，报告时区分已取得的分子式和结构候选。

Dührkop 等，2015，DOI 10.1073/pnas.1509788112。[研究设置与证据](evidence.md)
