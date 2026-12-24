# Wei 2018 缺失值处理的证据

Wei R, Wang J, Su M, Jia E, Chen S, Chen T, Ni Y. *Missing Value Imputation Approach for Mass Spectrometry-based Metabolomics Data*. Scientific Reports 8, 663 (2018). DOI 10.1038/s41598-017-19120-0，[PMC 正文](https://pmc.ncbi.nlm.nih.gov/articles/PMC5766532/)，PMID 29330539。

## 已核对的正文内容

- 引言和处理建议提到先回查可恢复的信号，再考虑过滤。修订的 80% 规则按生物组计算检出率，各组均低于 80% 时可考虑剔除。即使总检出率低，仍可能有一组达到标准。MetImp 允许在 0% 至 100% 之间调整。
- Methods 的 kNN 用 R 包 impute 按样本找邻居，样本为行、变量为列。未核实具体邻居数及其与本地距离和权重设置的等价性。
- MetImp 网页将随机森林（RF）用于完全随机缺失或随机缺失（MCAR/MAR），将 QRILC 用于非随机缺失（MNAR）中的左删失情形。仅凭靶标或非靶标标签无法判定缺失机制。

## 原技能保留的实验细节，待逐项复核

评价数据涉及 GC/MS 和靶向 LC/MS 已鉴定代谢物矩阵，外推到未鉴定全峰表时需评估差异。旧摘录列出 kNN、RF、SVD、均值、中位数、QRILC、半最小值和零填补。SVD 先中心化和缩放，使用 5 个成分后还原尺度。QRILC 案例先取对数。旧记录中左删失场景下 QRILC 优于半最小值的结论限于原实验。

模拟完全随机缺失的比例为 2.5% 至 50%，步长 2.5 个百分点。左删失模拟先抽取 4% 至 80% 的变量，再按各变量的第 30 至 60 百分位截断。模拟比例和 SVD 成分数均不用于指定当前 KNN 配置。

## 本地实现

三个模块 02 入口共用 src/tools/pre_statistics/_pipeline.py 中的过滤与 KNN 步骤。当前入口没有切换到 missForest、QRILC 或 BPCA 的选项。实际过滤范围和填补参数以执行记录为准。未复现论文实验。
