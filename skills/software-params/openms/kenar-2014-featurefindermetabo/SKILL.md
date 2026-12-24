---
name: kenar-2014-featurefindermetabo
kind: workflow_reference
description: OpenMS FeatureFinderMetabo 代谢物特征检测。评估质心 LC-MS 数据中的质量轨迹、色谱分峰和同位素组装。
tools:
  - ms_preprocessing_openms
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1074/mcp.M113.031278"
---

# OpenMS FeatureFinderMetabo 代谢物特征检测

在质心谱上沿保留时间追踪质量接近的信号，按色谱峰形拆分轨迹，再结合质量间距、共洗脱和强度关系判断同位素归属。评估弱信号、扫描密度及质量误差对定量的影响。同位素归组不能单独证明加合物身份。

这里的质心谱是特征检测阶段的输入。MOA 完整 OpenMS 路线还会先执行峰拾取，规划时要区分原始输入与中间产物，避免重复质心化。

供 A 规划时参考。候选工具为 `ms_preprocessing_openms`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1074/mcp.M113.031278。历史摘录待复核，详见[证据记录](evidence.md)。
