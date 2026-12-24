# XCMS 与同位素 Credentialing 方法比较的证据记录

Wang L、Naser FJ、Spalding JL、Patti G，*A Protocol to Compare Methods for Untargeted Metabolomics*，Methods in Molecular Biology，2019 卷期，2018 年在线发表。[作者稿 PMC6482454](https://pmc.ncbi.nlm.nih.gov/articles/PMC6482454/)，PMID 30315456。 [DOI 10.1007/978-1-4939-8769-6_1](https://doi.org/10.1007/978-1-4939-8769-6_1)。

## 实验设计与代码示例

作者使用天然丰度和均匀标记提取物按体积 1∶1 及 1∶2 混合。示例从 mzXML 经 xcmsSet、group、retcor、再次 group、fillPeaks、xsGroupExtract 到 credentialing。XCMS 小版本未明确，换用其他接口时按功能和单位核对。

- §3.7.2 的 centWave 案例采用 20 ppm、峰宽 10–30 秒、信噪比 5、预过滤 (3, 100)。两轮分组使用 bw 5、mzwid 0.015、minfrac 0.5。mzwid 是质荷比窗口。obiwarp 的 profStep 1 表示质量轮廓步长。fillPeaks 未显式指定配置。提取强度时使用 intchoice 为 into、sampling 为 1。
- §3.7.4 的配对示例用 20 ppm、rtwin 2、rtcom 5、ratio1 1、ratio2 0.5、ratio_tol 0.1 和 ratios_tol 0.2。作者稿解释了两轮保留时间窗口，单位尚未确认。这里的质量容差用于配对，独立于峰检测。

## 表 2 按仪器列出的参考起点

这些是引用既往研究的条件，与上面示例代码分开。bw 为分组带宽，按 XCMS 的秒制解释。预过滤项为扫描数和强度。

| 仪器 | 质量误差（ppm） | 峰宽（秒） | bw | mzwid | 预过滤 |
|---|---|---|---|---|---|
| HPLC / Orbitrap | 2.5 | 10–60 | 5 | 0.015 | (3, 5000) |
| UPLC / Orbitrap | 2.5 | 5–20 | 2 | 0.015 | (3, 5000) |
| HPLC / Q-TOF | 15 | 10–60 | 5 | 0.015 | (0, 0) |
| UPLC / Q-TOF | 15 | 5–20 | 2 | 0.015 | (0, 0) |
