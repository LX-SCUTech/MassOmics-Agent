# HMDB 5.0: the Human Metabolome Database for 2022

Wishart DS, Guo A, Oler E, et al。Nucleic Acids Res. 2022;50(D1):D622–D631。DOI 10.1093/nar/gkab1062，PMID 34986597。[原文 PMC8728138](https://pmc.ncbi.nlm.nih.gov/articles/PMC8728138/)

## 论文依据

本轮部分核对正文，补充材料未复核。研究设置仅供理解原研究。

原文说明 PathWhiz 绘制的 PathBank 通路图与 HMDB 的关联。通路展示和可供统计的成员表用途不同。

HMDB 5.0 旧摘录待逐项核数。2.0 至 5.0 条目依次为 6408、40153、114100、217920。通路图 132335 张，覆盖 136878 个代谢物。另有 ChemFOnt 本体更新。预测可观测量共 9445375 套，分为 NMR 312980、GC–MS 1752677、LC–MS/MS 1440324、保留指数 5067714 和碰撞截面 871680。数据库规模不能作为实验覆盖率。

## MOA 实现说明

本地 HMDB 路线需要真实 HMDB ID 或有依据的结构、KEGG 到 HMDB 映射，以及可用的通路表。需记录转换失败及多义映射。
