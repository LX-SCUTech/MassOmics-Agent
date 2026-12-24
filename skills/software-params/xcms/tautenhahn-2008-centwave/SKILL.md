---
name: tautenhahn-2008-centwave
kind: workflow_reference
description: XCMS centWave 高分辨 LC-MS 提峰。判断质心谱能否支持连续质量轨迹与多尺度色谱峰检测。
tools:
  - ms_preprocessing_xcms
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1186/1471-2105-9-504"
---

# XCMS centWave 高分辨 LC-MS 提峰

高分辨 LC-MS 的质心点可沿连续扫描按 m/z 聚成感兴趣区域（ROI），再沿保留时间用墨西哥帽连续小波变换（CWT）识别色谱峰。规划时关注扫描密度能否覆盖峰形、质量漂移是否会拆散轨迹，以及低强度峰与噪声能否区分。

在 MOA 中可考虑完整 XCMS 预处理。本文只支持其中的提峰思路。跨样本分组和保留时间校正还需依据样本重复性和漂移情况另行判断。

供 A 规划时参考。候选工具为 `ms_preprocessing_xcms`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1186/1471-2105-9-504。历史摘录待复核，详见[证据记录](evidence.md)。
