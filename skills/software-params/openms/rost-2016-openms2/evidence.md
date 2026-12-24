# OpenMS 2.0 代谢组工作流与结果追溯的证据记录

Röst HL, Sachsenberg T, Aiche S, et al.，*OpenMS: a flexible open-source software platform for mass spectrometry data analysis*，Nat Methods. 2016。DOI 10.1038/nmeth.3959，PMID / PMC 为 27575624 / —。

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## 作者终稿第 5–6 页与补充教程 §5.2 第 39–41 页

历史来源为 MDC 15966 作者稿和同记录附件。平台支持记录输入、工具版本和参数，提供 TOPP、Python 绑定及工作流集成。代谢组定量关联 Kenar 2014。教程导出制表符分隔的定量表。

| 教程环节 | 旧摘录 |
|---|---|
| 特征检测 | chrom_fwhm 8.0，trace_termination_criterion 为 sample_rate，min/max_trace_length 为 3.0 / 600.0，width_filtering 关闭 |
| 对齐 | max_num_peaks_considered 为 −1，num_used_points 为 10000，mz_pair_max_distance 为 0.005 |
| 对齐的 pairfinder | RT 最大差 20.0，m/z 最大差 20 ppm |
| 跨样本链接 | RT 最大差 40.0，m/z 最大差 20 ppm |

除表中明确写出的 ppm 外，其余量纲需对照教程和相应版本文档核实。轨迹长度和峰宽分别解释。

本地实现另核。完整入口直接传递 chrom_fwhm（秒），另传 min_fwhm 和 max_fwhm。当前完整流程没有开放上述对齐与链接容差。不能由接口字段反推教程单位。
