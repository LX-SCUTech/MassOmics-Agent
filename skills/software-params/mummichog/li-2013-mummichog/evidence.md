# Predicting Network Activity from High Throughput Metabolomics

Li S, Park Y, Duraisingham S, Strobel FH, Khan N, Soltow QA, Jones DP, Pulendran B。PLoS Comput Biol. 2013;9(7):e1003123。DOI 10.1371/journal.pcbi.1003123，PMID 23861661。[原文 PMC3701697](https://pmc.ncbi.nlm.nih.gov/articles/PMC3701697/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

原文从参考特征中抽取与目标列表等长的随机列表，重复映射并构建零分布。模块活性与通路富集是不同检验。

旧摘录待逐项核对。树突状细胞例的 p 约 0.05、敏感性分析范围 0.001–0.2 和尿液例的 p<0.01（524 个特征）对应不同分析。另有酵母案例。原研究还讨论人代谢网络与 BioCyc 资源。

旧方法摘录包括加合物与同位素映射、可选的 -z 母离子要求、2–4 步子网及模块零分布的 Gamma 拟合。通路部分记录右尾 Fisher 检验、EASE 扣减一个命中、重叠代谢物与对应特征数取较小者以及 Berriz 置换秩调整。原文与后续版本需分开核查。

## MOA 实现说明

本地实现按 KEGG 映射做检验，缺少官方程序的部分加合物及保留时间合并处理。不能据旧文推定实际执行了 EASE、采用固定质量窗、置换次数或 BH 校正。解释结果需查看执行记录。
