# pre_statistics_general_pipeline 查证附录

## 2026-12-23 本地接口与实现

核对 `src/tools/pre_statistics/general_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。公开入口与注册层均接收 `background_ratio_filter=True` 和 `blank_ratio_threshold=2.0`。实际是否启用及原因见第 1 步审计。真实空白只用于背景比较。`imputation.py` 负责训练与变换，`feature_matrix.py` 负责总面积归一化与累计事件交接。

固定配方 `general_v1`。第 3 步原样传递第 2 步的线性结果，审计同时记录未执行漂移及批次校正。无需传配方参数。该路线不能用于只读取矩阵或仅划分组别。

`_pipeline.py` 负责已声明尺度检查、六步状态、模型表 UV 记录、有效秩及 PCA 距离检查。原始测量状态保留给折内输入。`test_pre_statistics_batch6.py` 覆盖实际 MCP 调用、背景过滤、折内输入、尺度与秩等边界。合成输入的契约验证不能证明真实数据上的校正效果。

[未核实] 没有对旧版本 scikit-learn 或不同 NumPy 版本做数值复验。检出率阈值是本地默认参数，文献使用的具体算法和数据条件可能不同。

## 历史组件与文献记录

以下材料来自 2026-12-18 的调查，脚本与资料路径相对于 `outputspace/20261218_111029_634698/`。本次只更新本地契约，未重新下载或跨版本复验。历史探针结果仅对应当时的版本及条件。

## 2. `[官方]` 来源（全部 2026-12-18 访问；下载件在 `scripts/web02/`）

| # | 条目 | URL / 本地文件 | 本轮定位到 |
|---|---|---|---|
| S1 | `sklearn.impute.KNNImputer` API 页（页面版本 **1.9.1**，与本机一致） | `knnimputer_1.9.html(.txt)`；<https://scikit-learn.org/1.9/modules/generated/sklearn.impute.KNNImputer.html> | 签名 `KNNImputer(*, missing_values=nan, n_neighbors=5, weights='uniform', metric='nan_euclidean', copy=True, add_indicator=False, keep_empty_features=False)`；`n_neighbors` 「Number of neighboring samples to use for imputation」（默认 **5**）；`keep_empty_features` 默认 **False**，「If True, features that consist exclusively of missing values **when fit is called** are returned… The imputed value is **always 0**」+「Added in version 1.2」；References 引 Troyanskaya 2001（`BIOINFORMATICS Vol. 17 no. 6, 2001 Pages 520-525`） |
| S2 | scikit-learn User Guide §8.4.4「Nearest neighbors imputation」（页面版本 1.10.0 stable） | `impute.html(.txt)`；<https://scikit-learn.org/stable/modules/impute.html> | 「Each missing feature is imputed using values from `n_neighbors` nearest neighbors that have a value for the feature. The feature of the neighbors are averaged uniformly or weighted by distance to each neighbor. **If a sample has more than one feature missing, then the neighbors for that sample can be different depending on the particular feature being imputed.**」；§8.4.5「Keeping the number of features constant」：`keep_empty_features` 用常数（多数为 0）保留空列 |
| S3 | `sklearn.metrics.pairwise.nan_euclidean_distances` API 页（1.9.1） | `nan_euclidean_1.9.html` | 「`dist(x,y) = sqrt(weight * sq. distance from present coordinates)` where `weight = Total # of coordinates / # of present coordinates`」；「If **all** the coordinates are missing or if there are **no common present coordinates** then **NaN is returned** for that pair」；Added in version 0.22 |
| S4 | scikit-learn User Guide §8.3.1「Standardization, or mean removal and variance scaling」+ `sklearn.preprocessing.scale` / `StandardScaler` API 页 Notes | `preprocessing.html(.txt)`、`sklearn.preprocessing.scale.html(.txt)`、`sklearn.preprocessing.StandardScaler.html(.txt)`；<https://scikit-learn.org/stable/modules/preprocessing.html> · <https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.scale.html> | §8.3.1「they might behave badly if the individual features do not more or less look like standard normally distributed data: Gaussian with zero mean and unit variance」；Notes「We use a **biased** estimator for the standard deviation, equivalent to `numpy.std(x, ddof=0)`. Note that the choice of ddof is unlikely to affect model performance」；`scale` 页 **Warning（Risk of data leak）**：「Do not use scale unless you know what you are doing. A common mistake is to apply it to the entire data before splitting into training and test sets. This will bias the model evaluation because information would have leaked from the test set to the training set」 |
| S5 | `numpy.log2` API 页 | `numpy.log2.html(.txt)`；<https://numpy.org/doc/stable/reference/generated/numpy.log2.html> | 「Base-2 logarithm of x」；**文档未对 x≤0 给建议**（本机实测 `np.log2(0.0)` → `-inf` + RuntimeWarning，因此本入口必须自己做正值守卫，`_pipeline.py:1176`） |
| S6 | `numpy.linalg.svd` API 页（**v2.4 Manual**） | `numpy2.4_svd.html(.txt)`；<https://numpy.org/doc/2.4/reference/generated/numpy.linalg.svd.html> | 签名 `linalg.svd(a, full_matrices=True, compute_uv=True, hermitian=False)`；「When a is a 2D array, and `full_matrices=False`, then it is factorized as `u @ np.diag(s) @ vh` … `K = min(M, N)`」（本入口用 `full_matrices=False`） |
| S7 | `numpy.median` API 页 | `numpy.median.html(.txt)`；<https://numpy.org/doc/stable/reference/generated/numpy.median.html> | 「Compute the median along the specified axis」；`axis` 默认 `None`（摊平）——本入口显式传 `axis=0`/`ax`，与默认不同 |
| S8 | `scipy.stats.median_abs_deviation` API 页（页面 1.18.0；本机 scipy 1.17.1） | `scipy.stats.median_abs_deviation.html(.txt)`；<https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.median_abs_deviation.html> | 「`scale` … The string "normal" … results in scale being the inverse of the standard normal quantile function at 0.75, which is approximately **0.67449**」。**仅作对照**：本入口**没有**调用该函数，而是本地常量 `PCA_MAD_SCALE = 1.4826`（`_pipeline.py:142`）手写 MAD 阈值 |

**版本差异（已具体核实）**：S1 的 `keep_empty_features` 在 scikit-learn **1.0/1.1 的官方页签名里不存在**
（本轮下载 `k_1.0.html`/`k_1.1.html`/`k_1.2.html`/`k_1.3.html` 四版比对：1.0/1.1 = `…add_indicator=False)`；
1.2/1.3 = `…add_indicator=False, keep_empty_features=False)`，标 `Added in version 1.2`）。本机 1.9.1 支持它；
`imputation.py` 恒传 `keep_empty_features=True` ⇒ **在 sklearn < 1.2 会 `TypeError: unexpected keyword`**（据文档签名推断，见 §5）。

## 3. `[论文]` 来源（题录经 Crossref 核对；全文以 PMC EFetch 取回）

| # | 题名 | 作者 | 年份 | DOI / PMC | 类别与定位 |
|---|---|---|---|---|---|
| P1 | *Missing Value Imputation Approach for Mass Spectrometry-based Metabolomics Data* | Wei R, Wang J, Su M, Jia E, Chen S, Chen T, Ni Y | 2018-01-12（Sci Rep 8:663） | **10.1038/s41598-017-19120-0**；PMC5766532；`crossref_wei2018.json` + `wei2018_pmc.xml`（本轮全文已取） | Introduction：「missing values that exist in more than 20% of samples may be removed from the data, which is called "**80% rule**"」；「"**modified 80% rule**" was proposed that variables can be excluded from the data when the proportion of non-missing elements are accounted for **less than 80% among each biological group**」（引 Yang 2015）。Methods：「kNN … In metabolomics studies, we applied kNN to find k nearest **samples** instead and imputed the missing elements. We applied **R package impute** for this imputation approach」；SVD「we scaled and centralized the data matrix first and then applied … with the number of PCs setting to **five** … `pcaMethods`」；QRILC「A beforehand log-transformation … `imputeLCMD`」；RF「`missForest`」；共比较 zero/HM/mean/median/RF/SVD/kNN/QRILC 八种。**结论**：RF 对 MCAR/MAR 最好、QRILC 对左删失 MNAR 最好 |
| P2 | *Missing value estimation methods for DNA microarrays* | Troyanskaya O, Cantor M, Sherlock G, Brown P, Hastie R, Tibshirani R, Botstein D, Altman RB | 2001（Bioinformatics 17(6):520-525） | **10.1093/bioinformatics/17.6.520**；`cr_10.1093_bioinformatics_17.6.520.json` | S1 的 References 点名的原始 kNN 填补论文 ⇒ 这是「本地 KNN 算法」的学术出处，**不是**「这条六步流水线」的出处。**全文未取**（§5） |
| P3 | *A data preprocessing strategy for metabolomics to reduce the mask effect in data analysis* | Yang J, Zhao X, Lu X, Lin X, Xu G | 2015（Front Mol Biosci 2:4） | **10.3389/fmolb.2015.00004**；`q_80.json`（Crossref 查询首条，含作者/卷/日期） | P1 里「**修订的 80% 规则**（按生物组）」的出处，对应本入口 `presence_scope="any_group"`。**全文未取** |
| P4 | *Large-Scale Human Metabolomics Studies: A Strategy for Data (Pre-) Processing and Validation* | Bijlsma S, Bobeldijk I, Verheij ER, Ramaker R, et al. | 2006（Anal Chem 78:567-574） | **10.1021/ac051495j**；`cr2_10.1021_ac051495j.json` | P1 里「**80% 规则**」的出处，对应 `presence_filter=True` + `min_presence=0.8`。**全文未取** |

**明确一句话**：`pre_statistics_general_pipeline` 这条六步流水线**没有上游官方文档**；上游只提供它调用的
**组件级**官方依据（S1–S8），整套流程契约是 MOA 本地实现。**论文设置不是官方默认**：P1 的 kNN 用 R `impute`
按**样本**找邻居、其 SVD 用 5 个 PC、其结论「RF/QRILC 最好」**都不**是本入口的默认值或建议值；本入口只对
「80% rule/modified 80% rule」这条**概念**提供文献侧出处（P3/P4），而 `min_presence=0.8` 是**本地默认**。
