---
name: schmid-2023-mzmine3
kind: workflow_reference
description: MZmine 3 多模态质谱处理。区分常规 LC-MS、离子淌度和成像流程，评估跨模态对齐与下游导出。
tools:
  - ms_preprocessing_mzmine
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1038/s41587-023-01690-2"
---

# MZmine 3 多模态质谱处理

常规 LC-MS 可规划色谱构建、分峰和对齐。含离子淌度的数据还要保留淌度维度，分别评估保留时间分峰和淌度分峰。成像数据需保留空间坐标。对齐时可检查匹配距离和多重候选，结合原始信号判断错配。

MOA 的 MZmine 入口覆盖部分液相流程。GC、离子淌度、成像整合和其他平台模块需另核实际支持。需要 GNPS 或 SIRIUS 时，规划保留二级谱与特征表的对应关系，区分导出与下游分析。

常规液相流程另见 [Heuckeroth 2024 操作协议](../../../lcms-untargeted/mzmine3-reproducible-processing-2024/SKILL.md)。

供 A 规划时参考。候选工具为 `ms_preprocessing_mzmine`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1038/s41587-023-01690-2。历史摘录待复核，详见[证据记录](evidence.md)。
