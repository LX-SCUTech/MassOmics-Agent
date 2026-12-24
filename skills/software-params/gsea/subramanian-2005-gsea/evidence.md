# Gene set enrichment analysis: A knowledge-based approach for interpreting genome-wide expression profiles

Subramanian A, Tamayo P, Mootha VK, et al。PNAS 2005, 102(43), 15545–15550。DOI 10.1073/pnas.0506580102，PMID 16199517。[原文 PMC1239896](https://pmc.ncbi.nlm.nih.gov/articles/PMC1239896/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

正文与附录中，作者按基因与表型的关联排序，沿序列累积命中与未命中的贡献，以偏离零最远的有符号值为 ES。命中增量为 |r|^p 除以集合内权重总和，未命中减量为 1/(N−NH)，N 为总数，NH 为集合命中数。示例使用至少 15 个成员的基因集，并做 1000 次表型标签置换，每次重新排序。上述规模针对表达数据。

旧摘录记录示例 p=1、p=0 对应不加权统计量，按正负分别归一并保留 NES 符号，以观察和零分布尾部估计 FDR。leading edge 表示驱动富集的核心成员。基因置换会破坏基因间相关结构。表 2 的 FDR ≤0.25、MSigDB 1.0 的 1325 个集合（319、522、57、427）及每基因一个探针的选择细节待进一步核对。

## MOA 实现说明

本地 R 路线采用 fgseaMultilevel，简单阶段的置换数与论文表型置换次数含义不同。R 路线使用 BH，和原文经验 FDR 有别。当前 R 导出移除了 leadingEdge 列，报告时以实际文件为准。
