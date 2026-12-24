# OpenMS FeatureFinderMetabo 代谢物特征检测的证据记录

Kenar E, Franken H, Forcisi S, et al.，*Automated Label-free Quantification of Metabolites from Liquid Chromatography–Mass Spectrometry Data*，Mol Cell Proteomics. 2014;13:348–359。DOI 10.1074/mcp.M113.031278，PMID / PMC 为 24176773 / PMC3879626。

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## Methods 与模拟实验

质量轨迹从高强度点开始延伸。用户强度门槛排除弱点，仪器质量误差影响跨扫描连接。局部多项式平滑窗按典型峰半高全宽内的扫描点数估计，点数与以秒表示的峰宽需要结合采样率换算。定量可基于色谱峰面积。

模拟的质量误差 σ 为 10 和 40 ppm。两者描述模拟噪声，不能推作检测器推荐容差。旧文档提到与 XCMS 加 CAMERA 比较。补充材料中的完整检测设置尚未取得，具体参数及加合物处理范围待核。
