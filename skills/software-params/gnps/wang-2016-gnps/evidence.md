# Sharing and community curation of mass spectrometry data with Global Natural Products Social Molecular Networking

Wang M, Carver JJ, Phelan VV, et al. Nat Biotechnol. 2016;34(8):828–837。DOI 10.1038/nbt.3597，PMID 27504778。[原文 PMC5321674](https://pmc.ncbi.nlm.nih.gov/articles/PMC5321674/)

## 论文依据

本轮部分核对正文，补充材料未复核。下列研究设置仅供理解原研究。

正文中 272 个公共数据集的谱库统计使用 cosine >0.7。网络相关性统计采用 0.8，更探索性的分析使用 0.65。作者建议至少匹配 6 个碎片离子。前体与碎片容差由用户指定，互为 Top-K 的筛选要求两个节点各自将对方列入近邻。

精确谱库匹配可用归一化点积，网络比较可考虑带位移的余弦。暂未核实补充表 8、11 的作业设置、K 的具体取值及旧摘录中个别实验的 <50 ppm 条件。特征网络另见 Nothias 等，2020，DOI 10.1038/s41592-020-0933-6。

## MOA 实现说明

本地入口提供 library_search、classical_network、fbmn 和 annotation_propagation。调用本地入口不代表向 GNPS 平台提交了任务。经典网络默认关闭位移匹配，采用贪心配对，不能据此声称复现了原文最优配对或 MSCluster 共识谱流程。
