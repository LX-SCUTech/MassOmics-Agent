# The reactome pathway knowledgebase 2022

Gillespie M, Jassal B, Stephan R, et al。Nucleic Acids Res. 2022;50(D1):D687–D692。DOI 10.1093/nar/gkab1028，PMID 34788843。[原文 PMC8689983](https://pmc.ncbi.nlm.nih.gov/articles/PMC8689983/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

原文介绍人类蛋白与分子功能的关联，以及 ReactomeGSA 的跨数据集、跨物种定量比较。知识库、ReactomeGSA 和以标识列表做的过度代表分析应分别说明。旧摘录中的单细胞分析优化细节待核。

## MOA 实现说明

本地 Reactome 富集路线使用 ChEBI 标识，在线分析与离线映射需区分。当前人类反应图使用 R-HSA 通路与固定 SBML 资源。标识转换、图算法及校正方法应据实际实现说明。
