# MetaboAnalyst 5.0 的四类分析路线的证据记录

Pang Z 等，2022，*Using MetaboAnalyst 5.0 for LC–HRMS spectra processing, multi-omics integration and covariate adjustment of global metabolomics data*，Nature Protocols 17，1735–1761。 [DOI 10.1038/s41596-022-00710-w](https://doi.org/10.1038/s41596-022-00710-w)。

## 正文步骤和案例

以下为 5.0 协议的历史设置。平台选项、案例选择和 MOA 实际执行配置分别记录。

- 步骤 1–18、框 1。原始谱流程使用质心化的 mzXML、mzData、mzML 或 netCDF。疟疾例含 12 个血浆样本和 3 个 QC。OptiLCMS 针对 centWave，优化时排除跨越半段以上色谱的持续峰，仍保留原始数据。用核密度估计噪声、预过滤条件和质量误差，以 44 组设计考察峰宽、mzdiff、信噪比与分组带宽，依据峰质量评价。MatchedFilter、Massifquant 是其他检测选择，LOESS 与 Obiwarp 是不同的校正选择。
- 步骤 7、13。谱文件平均信号低于总体平均的 5% 涉及文件筛除，与特征缺失比例无关。CAMERA 同位素、加合物以及数据库候选属于推定注释。可借助基峰图、总离子流和提取离子流检查峰表。
- 步骤 19–31、框 2。示例用正离子、4.3 ppm、保留时间以秒计，排除全零和仅一个非零值的特征，做对数变换并移除 QC 后重新归一化。mummichog 2.0 使用保留时间，按 P 值排序取前 10% 的峰与设 P < 0.1 不等价。GSEA 使用排序统计量，无需这个截断。区分置换检验、单变量多重校正和步骤 28 的 Fisher 合并。通路库覆盖不足会限制推断。
- 步骤 32–45、框 3。同研究的已注释分子可合并查询或整合通路 P 值，留意数量多的分子类型主导结果。步骤 36 选总体权重，路径级加权使用 Z 检验。步骤 41 的基因与非靶向峰示例涉及 Fisher 或 Stouffer 合并和 0.001 的筛选阈值。步骤 44 的 0.35 仅供探索展示。
- 步骤 46–65、框 4。TCE 案例按检出限处理缺失，具体限值待核。示例以中位数归一化、对数变换和自动缩放处理矩阵，以浓度为主变量，考虑性别、年龄、批次，排除由浓度派生的类别。ComBat 与 limma 处理批次的位置不同。分类时合并暴露组属于研究设计，训练表现需要独立验证。

## 补充表 S1 旧摘录，待复核

`41596_2022_710_MOESM1_ESM.pdf` 记录的仪器参考范围为 Orbitrap 2–5 ppm、TOF 15–30 ppm。峰宽单位为秒。分组带宽 Q-E 2–5、TOF 5–15，单位待核。MinFraction > 0.5。历史平台值包括 snthresh 10、noise 1000、minSamples 1、maxFeatures 100 和 MatchedFilter 的 fwhm 30（单位待核）。峰宽上下限、预过滤扫描数与强度、CAMERA 各项具体取值未据此确定。
