---
name: pluskal-2010-mzmine2
kind: workflow_reference
description: MZmine 2 的色谱构建与跨样本对齐。结合谱型和保留时间漂移，比较 Join 与 RANSAC 对齐思路。
tools:
  - ms_preprocessing_mzmine
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1186/1471-2105-11-395"
---

# MZmine 2 的色谱构建与跨样本对齐

先区分轮廓谱与质心谱，再考虑质量检测、跨扫描构建色谱、分峰和样本间对齐。检查对齐偏差后再评估补峰，避免将错配解释为信号缺失。

Join 依赖质量和保留时间窗口。漂移呈非线性时，可评估 RANSAC 匹配与 LOESS 校正的价值。MOA 的 MZmine 实现分别有 ADAP 配合 Join、GridMass 配合 RANSAC 的路线。两条路线的检测和对齐步骤有差异，不能从一条推定另一条已完成校正。

供 A 规划时参考。候选工具为 `ms_preprocessing_mzmine`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1186/1471-2105-11-395。历史摘录待复核，详见[证据记录](evidence.md)。
