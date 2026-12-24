---
name: pre_statistics_batch_pipeline
kind: tool_documentation
description: 02 六步预处理入口 B（batch_ratio_v1）的 B 参数决策参考；MOA 自有流程（无上游官方手册），第 3 步批次比例校正公式为 [本地] MOA 自有纯 numpy 实现，底层组件另给 [官方] 依据。
tools:
  - pre_statistics_batch_pipeline
---

# pre_statistics_batch_pipeline · 批次比例校正

适用于有证据支持乘性批次效应且分组设计可比较的矩阵。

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
| `recipe` | `"batch_ratio_v1"` | 固定配方 |
| `batch_column` | 必填 | 非空白样本的批次列 |
| `group_column` | `None` | 声明乘性作用时必填。仅用于批次设计检查，不改变检出率所用 Group |
| `batch_effect_assumption` | 必填 | `"multiplicative"` 或 `"none_declared"` |
| `batch_effect_evidence` | 必填 | 非空声明依据，写入审计 |

## 第 3 步的条件与算法 [本地]

选择乘性校正时至少两个批次。按生物样本核验设计，每组总数至少 2，每批至少两个有效组，设计矩阵须满秩。缺标签或无法区分组别与批次时阻断。选择 `"none_declared"` 时，第 3 步返回 `not_applicable`，不发布三表。无需校正且需三表时可选 `pre_statistics_general_pipeline`。

测值须为有限正值。按特征池化全部非空白样本（含 QC）求中位数，除以对应批次的中位数后乘原测值。独立复核参考值、批次中位数、乘数和校正结果。明细见 `stages/correct/batch_ratio_audit.csv`。该公式为 MOA 本地实现，不能凭校正成功认定批次效应已消除。

## 六步执行与结果 [本地]

1. 已明确声明非线性尺度的源表在第 1 步前阻断。没有尺度记录时先核实原始数据。若某特征在所有非空白样本中均缺失，直接失败。背景比只用实际观测均值，空白均值为正时要求比值达到阈值，空白均值缺失或非正时要求生物均值为正。无空白记 `background_filter_reason="no_blank_samples"`。筛空时停止，不降低阈值。生物样本与 QC 参与 KNN，空白仅用于背景比较。
2. 对每个非空白样本按保留特征总面积归一化。核查分母及重复归一化记录。
3. 按上文的配方处理并生成线性结果。
4. 对有限正值取一次 log2。零值保留时可能在校正或此步失败。
5. 执行 UV，`ddof=0`。模型表保留 `intensity_scale="log2"`，另看 `requested_scaling`、`effective_scaling` 和 `scaled`。
6. PCA 以最大奇异值 × 矩阵最大维度 × 机器精度作为秩容差。检查主成分得分标准差、距离及阈值。标准化得分的欧氏距离超过中位数加 3 × 1.4826 × MAD 时标记样本，不自动删除。

仅在六步均成功时消费 `result["linear_view"]`、`result["model_view"]` 和 `result["pre_imputation_view"]`。三张表都不含空白。折内验证使用第三张表和原始测量状态重新拟合，不能复用全数据拟合的标度参数。累计填补事件独立记录。处理未成功时检查 `result["failure"]` 和 `result["steps"]`，不得将中间文件用作正式结果。

## 证据与限制

[本地] `src/tools/pre_statistics/batch_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。

[未核实] 尚未核实该公式的最早出处，也未验证与外部软件同名标度方法的等价性。

以下保留 2026-12-18 的组件与文献记录。详细来源见同目录 `evidence.md`。

- `[官方]` scikit-learn `KNNImputer` API Reference — <https://scikit-learn.org/stable/modules/generated/sklearn.impute.KNNImputer.html>（stable 文档；本地 scikit-learn **1.9.1**，`pyproject.toml` 下限 `>=1.4`；`keep_empty_features` 为 1.2 新增；访问 2026-12-18）。
- `[官方]` scikit-learn User Guide 8.4 "Imputation of missing values" — <https://scikit-learn.org/stable/modules/impute.html>（`nan_euclidean_distances`、邻居不足取训练均值）。
- `[官方]` R `stats::median` 手册页 — <https://stat.ethz.ch/R-manual/R-devel/library/stats/html/median.html>（**仅佐证**"中位数是通用统计量"，不构成本公式来源）。
- `[论文]` Dmitrenko A, Reid M, Zamboni N. RALPS. *Bioinformatics* 2023;39(3):btad096. DOI `10.1093/bioinformatics/btad096` —— **划界用**：其综述无"批内中位比例"类目。
- `[论文]` Chen M, et al. *SpringerPlus* 2014;3:439. DOI `10.1186/2193-1801-3-439` —— 最接近但不等价（每批插入参考样本，不是批中位数）。
