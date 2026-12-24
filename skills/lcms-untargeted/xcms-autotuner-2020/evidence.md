# AutoTuner 与 XCMS 峰检测的证据记录

McLean C、Kujawinski EB，2020，*AutoTuner: High Fidelity and Robust Parameter Selection for Metabolomics Data Processing*。[作者稿 PMC7310949](https://pmc.ncbi.nlm.nih.gov/articles/PMC7310949/)。 [DOI 10.1021/acs.analchem.9b04804](https://doi.org/10.1021/acs.analchem.9b04804)。

## 论文方法与验证案例

- Data Processing 中 0.005 Da 是 AutoTuner 搜集误差分布时使用的绝对质量误差范围。相对误差随质荷比变化，这个数字不能直接填入 XCMS 的 ppm。
- TIC Peak Detection 描述用滑动窗口定位色谱峰，并从边界的三个点拟合线性模型。旧摘录记载 R² ≥ 0.8 和局部极值作为边界判据，具体判断顺序待复核。该过程仍涉及人工选择。
- 表 1 区分 ppm、信噪比、噪声、预过滤、峰宽和分组带宽。XCMS 的 peakwidth 表示峰宽范围，bw 表示跨样本保留时间分组带宽，两者通常以秒计。prefilter 包含扫描数和强度。centWave 与 ADAP 等算法的参数定义需分别核对。
- 验证案例旧摘录中，标准品匹配涉及强度 > 10⁴、质量误差 5 ppm 和保留时间误差 5 秒。培养实验中比较 AutoTuner 与 IPO 两张表时，使用质量误差 < 5 ppm、保留时间差 < 20 秒。两者目的不同。补充表 S2、S4 本轮未取得，各数据集的具体估计值待核。

## 独立教程记录

作者仓库 `KujawinskiLaboratory/Autotuner` 的 `vignettes/Autotuner.Rmd`（2019-08-01，旧摘录）示范使用三个 mtbls2 的 mzData 文件，元数据包含匹配文件名和实验因子。示例数量不能推导出最低样本数。格式列表中的 msData 与示例扩展名有差异。此教程讲解 AutoTuner，不能替代论文补充表或 XCMS 的官方参数说明。
