# The MetaCyc database of metabolic pathways and enzymes and the BioCyc collection of pathway/genome databases

Caspi R, Billington R, Ferrer L, et al。Nucleic Acids Res. 2016;44(D1):D471–D480。DOI 10.1093/nar/gkv1164，PMID 26527732。[原文 PMC4702838](https://pmc.ncbi.nlm.nih.gov/articles/PMC4702838/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

原文介绍 MetaCyc 的实验依据与 BioCyc 中物种特异的预测网络。摘要以超过 2400 条通路和约 5700 个物种数据库描述当时的资源规模。

旧摘录待核对版本口径。MetaCyc 17.5 和 19.1 分别记录 2097、2363 条基础通路，BioCyc 19.0 记录超过 5700 个 PGDB。基础通路与全部通路需分开计数。旧摘录还提及 Omics Viewer 可接受 ChEBI 等标识。

## MOA 实现说明

本地 ORA 的 BioCyc 路线要有对应化合物 ID 和通路映射表。上游仅有 ChEBI 时还需可靠的转换依据。本文描述资源，不能据此确定检验阈值。
