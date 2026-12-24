# XCMS centWave 高分辨 LC-MS 提峰的证据记录

Tautenhahn R, Böttcher C, Neumann S，*Highly sensitive feature detection for high resolution LC/MS*，BMC Bioinformatics. 2008;9:504。DOI 10.1186/1471-2105-9-504，PMID / PMC 为 19040729 / PMC2639432。

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## MM14 混合物案例

| 来源 | peakwidth（秒） | ppm | snthresh | prefilter（点数，强度） |
|---|---|---|---|---|
| 主文表 2 | 5–10 | 30 | 5 | (2, 400) |
| 附件 S4 §1.1 表 1 | 5–10 | 30 | 4 | (2, 200) |

两行分别记录不同试验组合。主文另举信噪比阈值 10，旧摘录的公式为 SNR = (Imax − BL) / NL。预筛选考察 ROI 内超过强度门槛的点数。matchedFilter 和 MZmine 的对照设置单独解释。

S1 第 1 页记录 MicrOTOF-Q、ESI 正离子、m/z 100–1000、3 Hz 和 20 分钟 UPLC 梯度。按 3 Hz 乘峰宽估算约 15–30 次扫描，属于推算。仪器标称精度 3–5 ppm 与扫描间建轨容差含义不同。

S2 保存标准混合物标注、保留时间（秒）、计算 m/z 和相对强度。S3 及 S4 的性能比较依赖原研究真值，不能据此设定新样本的命中数或验收分数。
