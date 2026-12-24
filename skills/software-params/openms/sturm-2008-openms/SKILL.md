---
name: sturm-2008-openms
kind: workflow_reference
description: OpenMS 与 TOPP 的信号处理框架。识别谱峰拾取、特征检测和跨样本对齐的不同职责。
tools:
  - ms_preprocessing_openms
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1186/1471-2105-9-163"
---

# OpenMS 与 TOPP 的信号处理框架

这篇早期框架论文以蛋白质组为主。规划时区分单张谱图的峰拾取、沿色谱时间形成特征、跨样本对齐和汇总。保留数据形态与步骤顺序，方便追溯每次转换。

历史示例采用 PeakPickerCWT。MOA 完整入口调用 PeakPickerHiRes，二者的参数含义需分别核对。代谢物特征检测可参考 [Kenar 2014](../kenar-2014-featurefindermetabo/SKILL.md)。

供 A 规划时参考。候选工具为 `ms_preprocessing_openms`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1186/1471-2105-9-163。历史摘录待复核，详见[证据记录](evidence.md)。
