# scikit-learn 论文证据

Pedregosa F, Varoquaux G, Gramfort A 等，*Scikit-learn: Machine Learning in Python*，JMLR 12，2825–2830，2011。[JMLR 原文](https://www.jmlr.org/papers/volume12/pedregosa11a/pedregosa11a.pdf)

- 已核对表 1。Madelon 数据集的 PCA 采用 9 个成分，比较的是不同软件的运行时间。该数值仅适用于这次基准测试。
- 正文介绍估计器、变换和 GridSearchCV 的交叉验证选参。本文不能为代谢组的 VIP、FDR、倍数变化阈值或 PLS-DA 配置提供依据。
- 旧记录的 ACM 标识 10.5555/1953048.2078195 未独立核实，引用以 JMLR 出版记录为准。

本地对应模块为 src/tools/statistics/unsupervised/pca.py。输入需为有限数值，已标度视图不再重复缩放。未复现论文计时实验。
