---
name: rost-2016-openms2
kind: workflow_reference
description: OpenMS 2.0 代谢组工作流与结果追溯。规划从质心化、代谢物特征检测到保留时间对齐和跨样本链接的依赖。
tools:
  - ms_preprocessing_openms
metadata:
  source_type: tool_reference
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1038/nmeth.3959"
---

# OpenMS 2.0 代谢组工作流与结果追溯

教程从质心 mzML 开始，用 FeatureFinderMetabo 检测特征，再由 MapAlignerPoseClustering 校正保留时间、FeatureLinkerUnlabeledQT 跨样本链接，最后导出定量表。保留样本与特征表的对应关系，便于追溯。

MOA 完整入口从轮廓谱开始，先调用 PeakPickerHiRes，跨样本链接至少需要两个 mzML 文件。规划转换时应保留下游需要的轮廓谱与谱图级别。若已有质心谱，需评估可直接接收该谱型的路线。

供 A 规划时参考。候选工具为 `ms_preprocessing_openms`，具体子路线和参数由 B 结合实际数据及可用的官方资料判断。

论文 DOI 10.1038/nmeth.3959。历史摘录待复核，详见[证据记录](evidence.md)。
