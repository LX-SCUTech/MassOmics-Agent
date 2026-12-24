# CFM-ID 4.0: More Accurate ESI-MS/MS Spectral Prediction and Compound Identification

Wang F, Liigand J, Tian S, Arndt D, Greiner R, Wishart DS。Anal Chem. 2021;93(34):11692–11700。DOI 10.1021/acs.analchem.1c01465，PMID 34403256。[原文 PMC9064193](https://pmc.ncbi.nlm.nih.gov/articles/PMC9064193/)

## 论文依据

本轮部分核对正文，补充材料未复核。下列研究设置仅供理解原研究。

正文核对了 QTOF 的 10、20、40 eV 和分别建模的 [M+H]⁺、[M−H]⁻。预测谱裁剪看累计强度达到 80% 或保留到 30 个峰。评价峰匹配使用 0.01 Da 或 10 ppm，按先达到的界限处理。作者将此前误称 Jaccard 的指标更正为 Dice，另报告点积。CASMI 候选检索的 10 ppm 与评价峰匹配分属两步。

旧摘录中的 METLIN 训练集分子量 ≤1000 Da、CASMI 2016 的 Orbitrap HCD 到 QTOF 能量换算细节待复核。2022 年网络服务论文另见 DOI 10.1093/nar/gkac383。

## MOA 实现说明

本地实现支持原生程序或 Docker。可通过 parameters 传递 ppm_tol、abs_tol、prune_thresh。命令行剪枝与论文的预测谱裁剪要分开理解，返回候选数也由实际任务决定。
