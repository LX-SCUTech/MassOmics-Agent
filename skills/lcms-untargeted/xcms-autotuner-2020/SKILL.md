---
name: xcms-autotuner-2020
kind: workflow_reference
description: 通过代表性 LC-MS 数据和色谱诊断评估峰检测及跨样本分组条件。
metadata:
  source_type: method_general
  doi: "10.1021/acs.analchem.9b04804"
---

# AutoTuner 与 XCMS 峰检测

适合需要从实际高分辨 LC-MS 数据了解峰形和质量误差的任务。

1. 核对质心化状态、仪器、极性和色谱条件。选择能覆盖样本差异的代表性数据，分开评估采集条件明显不同的批次。
2. 先从总离子流图（TIC）定位信号区间，再用提取离子流图（EIC）检查峰宽、噪声、扫描密度和质量偏差。只有最终峰表时，说明哪些诊断缺少原始证据。
3. 区分单个色谱峰的宽度和跨样本分组的保留时间差异。用峰形、检出稳定性与错配情况评价处理效果，避免按下游显著结果调参。

MOA 可选 `ms_preprocessing_xcms` 处理原始谱。目前未发现独立运行 AutoTuner 的公开入口。只有取得估计记录时，才可将具体配置归因于 AutoTuner。

论文 DOI 10.1021/acs.analchem.9b04804。[证据与待核事项](evidence.md)
