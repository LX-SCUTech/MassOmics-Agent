---
name: wei-2018-imputation
kind: workflow_reference
description: 规划统计前处理的缺失值过滤与填补，区分漏峰、随机缺失和低于检测限的信号，评估 KNN 适用性。
tools:
  - pre_statistics_general_pipeline
  - pre_statistics_qc_pipeline
  - pre_statistics_batch_pipeline
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1038/s41598-017-19120-0"
---

# 模块 02 第一步 · 缺失值过滤与填补

1. 从特征表和样本信息出发，先检查缺失是否集中在特定组别、批次或低强度区域。怀疑漏峰或错配时，可回查模块 01 的原始信号与对齐结果。区分重新提取的峰与统计估算值。
2. 评估高缺失特征时保留组别信息。若某组稳定检出、另一组很少检出，仅看总体检出率可能丢失有意义的差异。若缺失集中于检测限以下，按相似样本填补可能高估低丰度信号。
3. MOA 的通用、QC 漂移校正和批次校正三条流程均在第一步使用 KNN。A 根据研究设计和校正需求规划候选路线，提示缺失机制带来的风险。B 结合真实数据决定过滤范围、检出率和邻居数等配置。

Wei 等，2018，DOI 10.1038/s41598-017-19120-0。[论文方法与适用范围](evidence.md)
