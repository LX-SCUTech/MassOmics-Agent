# pre_statistics_batch_pipeline 查证附录

## 2026-12-23 本地接口与实现

核对 `src/tools/pre_statistics/batch_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。公开入口与注册层均接收 `background_ratio_filter=True` 和 `blank_ratio_threshold=2.0`。实际是否启用及原因见第 1 步审计。真实空白只用于背景比较。`imputation.py` 负责训练与变换，`feature_matrix.py` 负责总面积归一化与累计事件交接。

选择乘性校正时至少两个批次。按生物样本核验设计，每组总数至少 2，每批至少两个有效组，设计矩阵须满秩。缺标签或无法区分组别与批次时阻断。选择 `"none_declared"` 时，第 3 步返回 `not_applicable`，不发布三表。无需校正且需三表时可选 `pre_statistics_general_pipeline`。

测值须为有限正值。按特征池化全部非空白样本（含 QC）求中位数，除以对应批次的中位数后乘原测值。独立复核参考值、批次中位数、乘数和校正结果。明细见 `stages/correct/batch_ratio_audit.csv`。该公式为 MOA 本地实现，不能凭校正成功认定批次效应已消除。

`_pipeline.py` 负责已声明尺度检查、六步状态、模型表 UV 记录、有效秩及 PCA 距离检查。原始测量状态保留给折内输入。`test_pre_statistics_batch6.py` 覆盖实际 MCP 调用、背景过滤、折内输入、尺度与秩等边界。合成输入的契约验证不能证明真实数据上的校正效果。

[未核实] 尚未核实该公式的最早出处，也未验证与外部软件同名标度方法的等价性。

## 历史组件与文献记录

以下材料来自 2026-12-18 的调查，脚本与资料路径相对于 `outputspace/20261218_111029_634698/`。本次只更新本地契约，未重新下载或跨版本复验。历史探针结果仅对应当时的版本及条件。

## 2. 完整来源题录

### 2.1 `[官方]`（第三方组件官方文档，本轮访问日期 2026-12-18，调查报告 §2.1 一手副本在运行目录 `scripts/`）

| # | 题名 | 机构 | 版本 | URL | 定位要点 |
|---|---|---|---|---|---|
| S1 | `KNNImputer` — API Reference | scikit-learn | stable 文档页；本地安装 **1.9.1**（`pyproject.toml` 下限 `>=1.4`）；副本 `scripts/knnimputer_doc.html` | <https://scikit-learn.org/stable/modules/generated/sklearn.impute.KNNImputer.html> | 签名默认 `n_neighbors=5`、`weights='uniform'`、`metric='nan_euclidean'`；`keep_empty_features` 自 1.2 新增、缺失值填 0；References 引 Troyanskaya 2001 |
| S2 | User Guide 8.4 "Imputation of missing values"（Nearest neighbors imputation） | scikit-learn | 同上；副本 `scripts/sklearn_impute_userguide.html` | <https://scikit-learn.org/stable/modules/impute.html> | 默认 `nan_euclidean_distances`；可用邻居不足 `n_neighbors` 时用训练集均值；训练中一直缺失的特征在 transform 时被移除 |
| S3 | `stats::median` R 官方手册页 | R Development Core Team（CRAN 镜像） | 页面自报 `stats 4.7.0`（R-devel）；副本 `scripts/r_stats_median.html` | <https://stat.ethz.ch/R-manual/R-devel/library/stats/html/median.html> | **只作概念佐证**「中位数是通用统计量、偶数样本取两中值均值」；**不构成**本公式来源 |
| S4 | 本地组件版本事实（本地一手观测） | 本项目环境 | 本轮读取 | `moa python -c "import sklearn, numpy, pandas"` | scikit-learn **1.9.1**、numpy **2.4.6**、pandas **3.1.2**（本轮 probe 再次确认 sklearn 1.9.1 / numpy 2.4.6） |

**没有**任何上游软件为"这条六步流水线"提供官方手册；`六步`、`batch_ratio_v1`、状态机、`not_applicable` 不冒充成功都是 MOA 本地契约。

### 2.3 `[论文]`（划界用：**均不是**本入口的方法来源）

| # | 题名 | 作者/年份 | DOI | 本轮用途 |
|---|---|---|---|---|
| P1 | Regularized adversarial learning for normalization of multi-batch untargeted metabolomics data（RALPS） | Dmitrenko A, Reid M, Zamboni N；2023；*Bioinformatics* 39(3):btad096；PMC9978579 | `10.1093/bioinformatics/btad096` | 其 §1 批间归一化方法谱系（内部标准 / QC 趋势去除 / ComBat / EigenMS / PQN / WaveICA / NormAE）**没有**"批内中位比例"类目 → 支撑"本项目公式追溯不到具体论文"的**正面证据** |
| P2 | A modified data normalization method for GC-MS-based metabolomics to minimize batch variation | Chen M, Rao RS, Zhang Y, Zhong CX, Thelen JJ；2014；*SpringerPlus* 3:439；PMC4149678 | `10.1186/2193-1801-3-439` | **最接近但不等价**：每批插入 1 个参考样本，按"相对参考样本的比值"校正 → 分母是参考样本值，不是批中位数 |
| P3 | 结构最接近公式的**二手转述**（原文未取得） | Chen 2014 引言转述 Kloet FMVD 等，*J Proteome Res* 2009;8:5132-5141 | `10.1021/pr900499r`（转述出处） | 该文用 **QC 样本**算批/分析物校正因子（batch median / global median）；**原文需订阅，本轮未取得** → 手册标 `[未核实]` |
| P4 | Batch correction and harmonization of –Omics datasets with a tunable median polish of ratio（tuneComBat） | Dammer EB, Seyfried NT, Johnson ECB；2023；*Front Syst Biol* 3 | `10.3389/fsysb.2023.1092341` | 题录已核实、正文未读；名字相近但**不是**本实现（本地不做 median polish / 区间估计 / 对数域）→ 手册**不列为来源** |
| P5 | QC-RSC（between-batch feature alignment + within-batch drift correction） | Brunius C, Shi L, Landberg R；2016；*Metabolomics* 12:173；PMC5031781 | `10.1007/s11306-016-1124-4` | 划界：属 `pre_statistics_qc_pipeline` 的 QC 漂移族，与本入口无关 |
| P6 | Optimal inter-batch normalization method for GC/MS/MS-based targeted metabolomics | Zaitsu K 等；2019；*Anal Bioanal Chem* | `10.1007/s00216-019-02073-w` | 划界：其 MI/TI 比较是**论文实验结论**，不是官方建议，也不是本入口默认值依据 |
