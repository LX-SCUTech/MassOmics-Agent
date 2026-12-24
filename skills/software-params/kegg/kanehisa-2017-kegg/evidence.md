# KEGG: new perspectives on genomes, pathways, diseases and drugs

Kanehisa M, Furumichi M, Tanabe M, Sato Y, Morishima K。Nucleic Acids Res. 2017;45(D1):D353–D361。DOI 10.1093/nar/gkw1092，PMID 27899662。[原文 PMC5210567](https://pmc.ncbi.nlm.nih.gov/articles/PMC5210567/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

正文表格区分 COMPOUND 的 C 编号与 KO 的 K 编号，并说明 KO 在通路映射中承担的功能角色。PATHWAY、BRITE 与 MODULE 组织知识的粒度不同。

旧摘录中的 KEGG Mapper 多类标识映射、BlastKOALA 和 GhostKOALA 的序列注释范围待逐项核对。本文没有为当前代谢物任务确定质量误差、显著性或多重校正参数。

## MOA 实现说明

本地统计需要核对实际通路快照、物种和映射分母。反应图实现中茶树为 Camellia sinensis，通路编号以 csin 开头，需核验 KGML 和交叉引用表。该范围来自 MOA 实现，不能据此推断其他物种已接入。
