---
name: hulstaert-2020-thermorawfileparser
kind: workflow_reference
description: >
  ThermoRawFileParser 的 Thermo RAW 到 mzML 转换路线参考，基于 Hulstaert 2020 工具论文。
  帮助 A 理解厂商输入限制、谱图状态与下游预处理依赖。
tools:
  - convert_raw_to_mzml_ThermoRawFileParser
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: historical_summary_pending_primary_recheck
  doi: "10.1021/acs.jproteome.9b00328"
---

# ThermoRawFileParser 转换路线

供 A 规划 Thermo Fisher RAW 数据的转换。Hulstaert 2020 介绍基于 Thermo API 的模块化跨平台转换工具，历史摘录本轮未重新取得原文核对。

1. 仅对适用的 Thermo RAW 考虑该转换路线。已有适用 mzML 时可直接衔接后续预处理，其他厂商格式应选择其实际支持的路线。
2. MOA 的 00 步已公开 `convert_raw_to_mzml_ThermoRawFileParser`，当前入口输出 mzML。论文讨论的其他写出形式不代表当前入口全部开放。
3. 保留下游所需的 MS1/MS2。默认面向 XCMS 或 MZmine 输出质心化（centroid）mzML（`peak_picking=true`）。仅当明确选用 OpenMS 预处理路线时才保留 profile mzML（`peak_picking=false`）。OpenMS 仅列为候选时仍按默认路线转换。

A 不选择具体工具参数。B 根据真实输入、当前官方文档及下游要求决定转换配置，执行器托管路径。是否可用取决于实际转换程序和厂商读取支持，不能只凭软件版本年份判断。

论文中的峰数比较和后续鉴定结果用于评价原研究，不是本任务要达到的目标，后续搜库容差也不是转换器参数。缺少论文或官方文档只记录告警，不能据此阻断正常分析。

论文 DOI 为 10.1021/acs.jproteome.9b00328。[来源、历史摘录与当前接口边界](evidence.md)
