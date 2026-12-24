# OpenMS 与 TOPP 的信号处理框架的证据记录

Sturm M, Bertsch A, Gröpl C, et al.，*OpenMS – An open-source software framework for mass spectrometry*，BMC Bioinformatics. 2008;9:163。DOI 10.1186/1471-2105-9-163，PMID / PMC 为 18366760 / PMC2311306。

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## 数据处理框架与图 4

历史示例组合 TopHatFilter 和 PeakPickerCWT，代码未显式设置拾峰参数，沿用当时默认值。旧摘录没有对应数值，不能推定当前 HiRes 的信噪比。

框架允许通过 XML 读写参数。文中提及平滑和 FeatureFinder 的同位素峰宽，旧记录未给可迁移数值。复核历史运行时可对照具体工具、版本及其参数文件。
