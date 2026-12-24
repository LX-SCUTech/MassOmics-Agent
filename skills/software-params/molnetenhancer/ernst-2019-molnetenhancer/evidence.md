# MolNetEnhancer: Enhanced Molecular Networks by Integrating Metabolome Mining and Annotation Tools

Ernst M, Kang KB, Caraballo-Rodríguez AM, Nothias L-F, Wandy J, Chen C, Wang M, Rogers S, Medema MH, Dorrestein PC, van der Hooft JJJ。Metabolites. 2019;9(7):144。DOI 10.3390/metabo9070144，PMID 31315242。[原文 PMC6680503](https://pmc.ncbi.nlm.nih.gov/articles/PMC6680503/)

## 论文依据

本轮部分核对正文，补充材料未复核。下列研究设置仅供理解原研究。

正文说明用 ClassyFire 做层级分类。海洋细菌案例中，连接特征与 Mass2Motif 时采用 probability 0.1 和 overlap 0.3。原研究整合网络、MS2LDA 和计算注释，涉及 NAP、DEREPLICATOR 等来源。

待复核的旧摘录列出 kingdom、superclass、class、subclass、direct parent 五层。示例中黄酮类的加权贡献为 2.25，家族共 6 个节点，共识分为 2.25/6 = 0.375。每家族展示的共享 Motif 数可由用户选择。Euphorbia 图中 cosine >0.6 描述上游网络边。

## MOA 实现说明

annotation_propagation 可结合已有注释和可选的 MS2LDA 结果。当前实现优先利用已有类别，也可用 SMILES 规则或名称推断。应注明实际分类来源，避免将本地推断描述为 ClassyFire 服务输出。
