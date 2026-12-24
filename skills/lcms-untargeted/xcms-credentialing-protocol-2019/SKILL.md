---
name: xcms-credentialing-protocol-2019
kind: workflow_reference
description: 借助天然丰度和均匀同位素标记提取物的已知混合比例，比较非靶向 LC-MS 方法。
metadata:
  source_type: method_general
  doi: "10.1007/978-1-4939-8769-6_1"
---

# XCMS 与同位素 Credentialing 方法比较

1. 先确认天然丰度与均匀标记的提取物、混合比例、文件身份和离子模式。普通未标记样本或混合 QC 可用于常规质量评价，无法提供该协议所需的同位素配对证据。
2. 规划峰检测、分组、保留时间校正、重新分组和补峰，保留特征身份、质荷比、保留时间和各混合样本的强度。
3. 具备标记设计和相应分析能力时，再评估同位素配对及不同混合比例下的响应。比较方法时，区分检测到的峰数与符合标记规律的特征数。

MOA 可选 `ms_preprocessing_xcms` 完成预处理。目前未发现完整 Credentialing 的公开入口。若只完成了常规提峰和对齐，报告范围限于这些实际结果。

论文 DOI 10.1007/978-1-4939-8769-6_1。[证据与待核事项](evidence.md)
