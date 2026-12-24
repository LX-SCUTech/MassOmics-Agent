# Mass spectral molecular networking of living microbial colonies

Watrous J, Roach P, Alexandrov T, et al. Proc Natl Acad Sci USA. 2012;109(26):E1743–E1752。DOI 10.1073/pnas.1203689109，PMID 22586093。[原文 PMC3387089](https://pmc.ncbi.nlm.nih.gov/articles/PMC3387089/)

## 论文依据

本轮部分核对正文，补充材料未复核。下列研究设置仅供理解原研究。

论文以活菌落 nanoDESI MS/MS 为例。正文讨论常见余弦阈值 0.5–0.7，该研究构网采用余弦 ≥0.7 且至少 6 个匹配峰。前体和碎片质量容差分别为 1.0 Da 和 0.3 Da。

旧摘录提到每节点通常最多 10 个连接、配对质量差 <45% 且最多 400 Da。百分比基准及具体筛选条件待复核。网络互为 Top-K 约束邻居关系，库检索的 top_k 控制返回候选数。

## MOA 实现说明

以本地 GNPS 经典网络为例，位移匹配可选，默认关闭。贪心配对与论文的最优匹配可能得到不同分数。其他实现也可参考上述原理，比较结果时需说明实际配对规则。
