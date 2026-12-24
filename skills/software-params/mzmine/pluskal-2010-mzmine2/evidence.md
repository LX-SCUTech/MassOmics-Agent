# MZmine 2 的色谱构建与跨样本对齐的证据记录

Pluskal T, Castillo S, Villar-Briones A, Orešič M，*MZmine 2: Modular framework for processing, visualizing, and analyzing mass spectrometry-based molecular profile data*，BMC Bioinformatics. 2010;11:395。DOI 10.1186/1471-2105-11-395，PMID / PMC 为 20650010 / PMC2918584。

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## 主文模块与对齐实验

质量检测包括 Local maxima、Wavelet、Exact mass 和 Centroid。Local maxima 扩展限制 m/z 峰宽，区别于后来的 GridMass。FTMS 可选肩峰过滤。构建色谱时考虑强度顺序、质量容差和最短时间跨度。Local minimum 分峰考虑绝对及相对强度、峰顶与边缘之比。鉴定另需极性、加合物和数据库检索容差。

表 1 的合成数据案例记录 m/z 容差 0.05，校正后 RT 容差 0:25（25 秒），原 RT 容差 0:50（50 秒），RANSAC 迭代 5000 次，最少点比例 20%，阈值 4 秒，启用非线性模型。

正文性能比较另设 Join 保留时间容差 50、20、5 秒。附表 XLS 按 RANSAC、Join-50、Join-20、Join-5 汇总 12 组合成数据的召回率和精确率。区分性能统计与算法输入。
