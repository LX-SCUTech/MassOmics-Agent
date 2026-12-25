---
name: kessner-2008-msconvert
kind: workflow_reference
description: >
  ProteoWizard 与 msConvert 原始质谱格式转换路线参考，合并 Kessner 2008 和 Chambers 2012 两篇论文。
  帮助 A 判断是否需要转换为 mzML，以及转换与下游预处理的关系。
tools:
  - convert_raw_to_mzml_msconvert
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: historical_summary_pending_primary_recheck
  dois:
    - "10.1093/bioinformatics/btn323"
    - "10.1038/nbt.2377"
---

# ProteoWizard 与 msConvert 格式转换

供 A 规划原始质谱数据的转换路线。Kessner 2008 介绍 ProteoWizard 数据层及 msConvert，Chambers 2012 扩展介绍工具包、格式互操作和厂商读取支持。两篇历史摘录本轮未重新取得原文核对。

1. 根据真实输入格式判断是否需要 00 数据转换。已有适用 mzML 时可直接衔接后续预处理。
2. MOA 当前公开入口为 `convert_raw_to_mzml_msconvert`，输出 mzML，依赖实际可用的转换程序及厂商读取支持。论文描述的全部格式和功能不等于该入口全部开放。
3. 保留下游所需的 MS1/MS2。默认面向 XCMS 或 MZmine 输出质心化（centroid）mzML（`peak_picking=true`）。仅当明确选用 OpenMS 预处理路线时才保留 profile mzML（`peak_picking=false`）。OpenMS 仅列为候选时仍按默认路线转换。

A 只决定路线、依赖和高层数据要求。B 根据实际输入、下游要求及当前官方文档决定转换配置，执行器托管输入输出路径。历史支持范围不能直接代表当前安装版本，版本不同也不自动构成禁用理由。

本技能是论文流程参考。现代滤镜、压缩、精度、峰拾取及扫描合并的配置需另查当前官方资料，不能从论文年份或软件名称推定默认值。缺少参考资料时记录告警，由 B 结合真实数据判断。

论文 DOI 为 10.1093/bioinformatics/btn323 和 10.1038/nbt.2377。[分篇来源及待核事项](evidence.md)
