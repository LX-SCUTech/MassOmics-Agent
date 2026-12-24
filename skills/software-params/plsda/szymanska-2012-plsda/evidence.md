# PLS-DA 验证论文证据

Szymańska E, Saccenti E, Smilde AK, Westerhuis JA，*Double-check: validation of diagnostic statistics for PLS-DA models in metabolomics studies*，Metabolomics 8（增刊 1），3–16。2011 年在线发表，2012 年卷期。DOI 10.1007/s11306-011-0330-3。[PMC 原文](https://pmc.ncbi.nlm.nih.gov/articles/PMC3337399/)

## 已核对的正文方法

- 双交叉验证外层 CV2 为 8 折，内层 CV1 为 7 折。作者用 MATLAB 2010a 自编程序，部分基于 PLS Toolbox。SIMCA 出现在诊断量讨论中。
- 每个 UPLC-MS 数据集做 3000 次置换，每个 NMR 数据集做 2000 次。作者以 P < 0.01 讨论至少 100 次置换的分辨率限制，同时指出尾部采样可能仍不足。以上均不设为任务默认。
- 式 7 附近文字按置换误分类数 NMC 小于或等于观测值计数。公式图中的分母未核实，暂不转录。MOA 折内验证的 Q² 采用相反方向，按大于或等于观测值计数，计数和有效置换次数各加一后相除。

## 旧摘录待逐项核对

原记录给出两类编码 −1 和 +1，最多考察 6 个潜变量。按 Q² 或 DQ² 优化时常选 1–3 个，按 NMC 或 AUROC 时常选 4–6 个。另有 10000 次置换的讨论。以上仅描述原研究，未复现。

当前 MOA 采用 R/ropls。论文比较的诊断量不能据此认定已全部实现。折内评估与内层选参是否执行，应查实际运行记录。
