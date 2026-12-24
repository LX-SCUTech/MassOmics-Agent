---
name: pre_statistics_general_pipeline
kind: tool_documentation
description: pre_statistics_general_pipeline 的 B 参数决策参考——MOA 自有六步「不校正」配方 general_v1 的本地契约、18 个参数与底层组件官方依据；来源为 MOA 本地实现契约 + 底层组件官方文档 + 方法论文。
tools:
  - pre_statistics_general_pipeline
---

# pre_statistics_general_pipeline · 通用路线

适用于明确无需漂移或批次校正的设计。仍会执行过滤、填补、总面积归一化、变换、标度与异常复核。

本文供 B 根据实际数据选择参数。表中默认值描述程序行为，不代表科学推荐。流程由 MOA 实现，组件文档仅说明相应组件的行为。

## 参数与默认值

| 参数 | 默认值 | 用途与限制 |
| --- | --- | --- |
| `input_dir` | 必填 | 上游线性强度特征表或所在目录，不能重复处理六步输出 |
| `output_dir` | 必填 | 调用方已创建的空目录，不能是符号链接 |
| `metadata_csv` | 必填 | 样本元数据，须能确定每列的生物样本、QC 或空白角色 |
| `contrast_id` | 必填 | 非空对比标识，写入视图和审计 |
| `role_column` | `None` | 默认按别名查找，自定义列名时显式指定，过滤和归一化共用 |
| `background_ratio_filter` | `True` | 布尔开关。仅有空白样本且开启时执行背景比过滤 |
| `blank_ratio_threshold` | `2.0` | 生物样本均值与空白均值之比下限。须为有限正数，拒绝布尔值、字符串和非正值 |
| `presence_filter` | `True` | 是否启用生物样本检出率过滤，与背景比开关独立 |
| `min_presence` | `0.8` | 有限数，启用检出率过滤时在 [0, 1] 内 |
| `presence_scope` | `"all_samples"` | 全部生物样本。`"any_group"` 要求任一生物组达标，启用时生物样本须有非空 Group |
| `presence_basis` | `"legacy_finite"` | 按有限测值判定。启用时选 `"detected"` 或 `"detected_or_gapfilled"` 需有可核验的测量状态 |
| `knn_neighbors` | `5` | 正整数。KNN 采用均匀权重、忽略缺失坐标的欧氏距离，填补前不标度 |
| `missing_value_policy` | `"preserve_zero"` | 默认保留零。确有依据时选 `"zero_as_missing"`，将非空白样本的零按缺失处理 |
| `missing_value_basis` | `None` | 零按缺失处理时必须给出非空依据或明确假设 |
| `zero_policy` | `"error"` | 仅此值。对数变换要求有限正值，不加伪计数 |
| `scaling` | `"uv"` | `"auto"` 同样执行 UV，逐特征按总体标准差标度 |
| `exclude_constant_features` | `False` | 零方差默认失败。开启后仅从模型表排除常量特征 |
| `pca_n_components` | `2` | 正整数。超过可用主成分数时阻断并报告有效秩 |

## 第 3 步的条件与算法 [本地]

固定配方 `general_v1`。第 3 步原样传递第 2 步的线性结果，审计同时记录未执行漂移及批次校正。无需传配方参数。该路线不能用于只读取矩阵或仅划分组别。

## 六步执行与结果 [本地]

1. 已明确声明非线性尺度的源表在第 1 步前阻断。没有尺度记录时先核实原始数据。若某特征在所有非空白样本中均缺失，直接失败。背景比只用实际观测均值，空白均值为正时要求比值达到阈值，空白均值缺失或非正时要求生物均值为正。无空白记 `background_filter_reason="no_blank_samples"`。筛空时停止，不降低阈值。生物样本与 QC 参与 KNN，空白仅用于背景比较。
2. 对每个非空白样本按保留特征总面积归一化。核查分母及重复归一化记录。
3. 按上文的配方处理并生成线性结果。
4. 对有限正值取一次 log2。零值保留时可能在校正或此步失败。
5. 执行 UV，`ddof=0`。模型表保留 `intensity_scale="log2"`，另看 `requested_scaling`、`effective_scaling` 和 `scaled`。
6. PCA 以最大奇异值 × 矩阵最大维度 × 机器精度作为秩容差。检查主成分得分标准差、距离及阈值。标准化得分的欧氏距离超过中位数加 3 × 1.4826 × MAD 时标记样本，不自动删除。

仅在六步均成功时消费 `result["linear_view"]`、`result["model_view"]` 和 `result["pre_imputation_view"]`。三张表都不含空白。折内验证使用第三张表和原始测量状态重新拟合，不能复用全数据拟合的标度参数。累计填补事件独立记录。处理未成功时检查 `result["failure"]` 和 `result["steps"]`，不得将中间文件用作正式结果。

## 证据与限制

[本地] `src/tools/pre_statistics/general_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。

[未核实] 没有对旧版本 scikit-learn 或不同 NumPy 版本做数值复验。检出率阈值是本地默认参数，文献使用的具体算法和数据条件可能不同。

以下保留 2026-12-18 的组件与文献记录。详细来源见同目录 `evidence.md`。

- [官方] `sklearn.impute.KNNImputer`（scikit-learn 1.9.1，访问 2026-12-18）：`n_neighbors=5, weights='uniform', metric='nan_euclidean', keep_empty_features=False`；`keep_empty_features`「imputed value is **always 0**，Added in version 1.2」；References 引 Troyanskaya 2001 —— <https://scikit-learn.org/1.9/modules/generated/sklearn.impute.KNNImputer.html>
- [官方] scikit-learn User Guide §8.4.4「Nearest neighbors imputation」（按 `n_neighbors` 邻居取均值；多缺失时每个特征的邻居可不同）/ §8.4.5 全空列默认丢弃 —— <https://scikit-learn.org/stable/modules/impute.html>
- [官方] `nan_euclidean_distances` 1.9.1：权重 = 总坐标数/现有坐标数；「all coordinates missing 或无共同现有坐标 → **NaN**」 —— <https://scikit-learn.org/1.9/modules/generated/sklearn.metrics.pairwise.nan_euclidean_distances.html>
- [官方] scikit-learn §8.3.1 + `sklearn.preprocessing.scale` Notes：「**biased** estimator … equivalent to `numpy.std(x, ddof=0)`」；同页 Warning（Risk of data leak）：「Do not use scale unless you know what you are doing. A common mistake is to apply it to the entire data before splitting」 —— <https://scikit-learn.org/stable/modules/preprocessing.html> · <https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.scale.html>
- [官方] `numpy.log2`、`numpy.linalg.svd`（2.4 Manual，`full_matrices=False` 时 `K=min(M,N)`）、`numpy.median` —— <https://numpy.org/doc/stable/reference/generated/numpy.log2.html> · <https://numpy.org/doc/2.4/reference/generated/numpy.linalg.svd.html>
- [官方] `scipy.stats.median_abs_deviation`（`scale="normal"` = 1/0.67449 ≈ 1.4826）——**仅作对照**，本入口未调用 —— <https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.median_abs_deviation.html>
- [论文] Wei R, Wang J, Su M, et al. 2018, *Sci Rep* 8:663, **10.1038/s41598-017-19120-0**（PMC5766532，全文已取）：「80% rule」与「modified 80% rule（每个生物组内非缺失比例 <80% 才剔除）」原文；其 kNN 用 **R 包 `impute`**、按**样本**找邻居、只做对照比较 → **论文设置不是本入口默认值**（本入口用 sklearn `KNNImputer`，没有 missForest/QRILC/中位数/半最小值可选）
- [论文] Troyanskaya O, et al. 2001, *Bioinformatics* 17(6):520-525, **10.1093/bioinformatics/17.6.520**（仅题录）；Bijlsma S, et al. 2006, *Anal Chem* 78:567-574, **10.1021/ac051495j**（仅题录）；Yang J, et al. 2015, *Front Mol Biosci* 2:4, **10.3389/fmolb.2015.00004**（仅题录）
