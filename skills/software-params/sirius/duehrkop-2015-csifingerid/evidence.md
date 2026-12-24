# Searching molecular structure databases with tandem mass spectra using CSI:FingerID

Dührkop K, Shen H, Meusel M, Rousu J, Böcker S。Proc Natl Acad Sci USA. 2015;112(41):12580–12585。DOI 10.1073/pnas.1509788112，PMID 26392543。[原文 PMC4611636](https://pmc.ncbi.nlm.nih.gov/articles/PMC4611636/)

## 论文依据

本轮部分核对正文，补充材料未复核。下列研究设置仅供理解原研究。

正文列出碎片树计算的相对偏差 10 ppm 和绝对偏差 0.002 Da。本次未核定两者的组合规则。论文用 PubChem 等结构库评价指纹检索，范围不覆盖后续 SIRIUS 的全部功能。

旧摘录待核对的数据条件包括正离子 CID、GNPS Q-TOF 数据的前体精度 10 ppm 或更好、质量 <1010 Da、至少 5 个相对强度 >2% 的峰。Agilent 与 GNPS 评价集 5923、合并集 6258 和 MassBank 独立集需分别核对样本口径。

旧摘录还记录了 1415 个可学习指纹位、十折交叉验证、树大小先验从 exp(−0.5) 起倍增以解释至少 90% 可分解峰强度，以及 PPKr 去噪的 20 ppm。具体实现及补充材料待核。

## MOA 实现说明

当前入口可配置 profile 和 database。旧研究的仪器条件不能决定本次仪器档。结构检索还需核对所用版本的账户和服务要求。
