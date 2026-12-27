---
name: pre_statistics_qc_pipeline
kind: tool_documentation
description: pre_statistics_qc_pipeline 的 B 参数决策参考：MOA 自有六步 QC-RLSC 配方（无上游官方手册），以 [本地] 实现契约为主、底层 statsmodels lowess 与 CRAN qcrlscR 提供 [官方] 依据，论文仅摘要级 [论文]/[未核实]。
tools:
  - pre_statistics_qc_pipeline
---

# pre_statistics_qc_pipeline · 单批 QC 漂移校正

使用覆盖完整进样范围的 QC 估计漂移。先核实进样次序、QC 分布和批次。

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
| `recipe` | `"qc_rlsc_v1"` | 固定配方 |
| `qc_rlsc_frac` | `0.67` | LOWESS 跨度，在 (0, 1] 内。审计按数值标记 0.67 为工程默认，其他值为显式参数 |
| `qc_rlsc_it` | `3` | 稳健迭代次数，非负整数 |
| `injection_order_column` | `None` | 自动查找 InjectionOrder、injection_order、RunOrder、run_order、Sequence、AcquisitionOrder、injection_sequence |
| `batch_column` | `None` | 自动查找 Batch、BatchID、batch_id、批次。无此列时须由执行器绑定用户对当前数据集和样本范围的明确声明 |

## 第 3 步的条件与算法 [本地]

非空白样本须有有限、唯一的进样序。可使用经时区、身份、重复和覆盖核验的相对采集顺序。不能从时间或文件名推断批次。至少 3 个 QC，覆盖首尾。候选列冲突时核对原始证据。发现多批、已有批次列中有缺失、显式列不存在或 QC 覆盖不足时，第 3 步阻断。

对归一化的正值取自然对数，逐特征仅用填补前为正且有检出依据的 QC 做 LOWESS。补峰和 KNN 值不作检出证据，无状态矩阵按填补前正观测处理并注明局限。核验每个特征的首尾覆盖，按真实进样序插值。以 QC 位置趋势的中位数为参考，减趋势、加参考再取指数还原。内部自然对数往返独立于第 4 步的 log2。该实现与 qcrlscR 的选参和中心化方式有别。

[本地实测] 2026-12-18 的 statsmodels 0.15.0 记录显示，邻域点数为 `int(frac * n_qc + 1e-10)`，再限制到 2 至 QC 总数之间。QC 较少时，调整跨度可能仍得到相同邻域。满足最少 QC 条件不能证明漂移已消除。

`qc_feature_evaluation.csv` 逐特征记录是否应用。内部留出按同一位置比较预测与训练 QC 对数中位数的绝对误差，要求中位数降低且配对改善均值超过一个标准误。各折相互依赖，仅作保守筛选。证据不足、逐点拟合风险和未改善特征保留未校正基准。无合格特征或整体未改善时不发布，复核后可重新选参评价或选已授权基准。部分校正须报告范围。不能用拟合后的 QC 聚集证明预测改善。

## 六步执行与结果 [本地]

1. 已明确声明非线性尺度的源表在第 1 步前阻断。没有尺度记录时先核实原始数据。若某特征在所有非空白样本中均缺失，仅当有明确空白正信号且已开启背景过滤时由该过滤剔除，否则失败。背景比只用实际观测均值，空白均值为正时要求比值达到阈值，空白均值缺失或非正时要求生物均值为正。无空白记 `background_filter_reason="no_blank_samples"`。筛空时停止，不降低阈值。生物样本与 QC 参与 KNN，空白仅用于背景比较。
2. 对每个非空白样本按保留特征总面积归一化。核查分母及重复归一化记录。
3. 按上文的配方处理并生成线性结果。
4. 对有限正值取一次 log2。零值保留时可能在校正或此步失败。
5. 执行 UV，`ddof=0`。模型表保留 `intensity_scale="log2"`，另看 `requested_scaling`、`effective_scaling` 和 `scaled`。
6. PCA 以最大奇异值 × 矩阵最大维度 × 机器精度作为秩容差。检查主成分得分标准差、距离及阈值。标准化得分的欧氏距离超过中位数加 3 × 1.4826 × MAD 时标记样本，不自动删除。

仅在六步均成功时消费 `result["linear_view"]`、`result["model_view"]` 和 `result["pre_imputation_view"]`。三张表都不含空白。折内验证使用第三张表和原始测量状态重新拟合，不能复用全数据拟合的标度参数。累计填补事件独立记录。处理未成功时检查 `result["failure"]` 和 `result["steps"]`，不得将中间文件用作正式结果。

## 证据与限制

[本地] `src/tools/pre_statistics/qc_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。

[未核实] 未复核其他 statsmodels 版本的邻域实现。Dunn 等论文仅核实摘要和免费图题。

以下保留 2026-12-18 的组件与文献记录。详细来源见同目录 `evidence.md`。

- [官方] statsmodels **0.15.0** `lowess` 文档页 <https://www.statsmodels.org/stable/generated/statsmodels.nonparametric.smoothers_lowess.lowess.html>
  （`frac`/`it`/`delta`/`missing`/`return_sorted` 语义、`frac*N closest points`、tricube 权重、残差 6×MAD→权重 0、local linear、Cleveland 1979）；本机 `inspect.signature(lowess)` 一致；本地副本 `scripts/statsmodels_lowess.html`。访问 2026-12-18。
- [官方] **本机 statsmodels 0.15.0 源码**（邻域点数的唯一权威出处，文档页未写）：
  `$CONDA_PREFIX/lib/python3.11/site-packages/statsmodels/nonparametric/_smoothers_lowess.pyx:160-169`
  （`k = int(frac * n + 1e-10)` + `if k < 2: k = 2` + `if k > n: k = n`）；同文件 `:154-155` 为 `0 <= frac <= 1` 校验（比共享函数的 `(0,1]` 更宽）。
  编译产物 `_smoothers_lowess.cpython-311-x86_64-linux-gnu.so` 与本轮实测一致。访问 2026-12-18。
- [官方] CRAN *qcrlscR* **0.1.3**（2025-04-22，GPL ≥2，作者含 Warwick Dunn）<https://cran.r-project.org/web/packages/qcrlscR/index.html>：手册 `qc.rlsc`/`qc.rlsc.wrap` 页与源码 `R/qcrlscR.R`
  （本地副本 `scripts/qcrlscR_manual.txt`、`scripts/qcrlscR_src/`）——`opti`、`method`、`log10`、`outl`、`shift`、`intra`、「does not require batch information」、
  「No missing values imputation is needed」、`ind <- grep("qc", y)`、`mn <- colMeans(x[ind,])`。访问 2026-12-18。
- [论文] Dunn WB, Broadhurst D, Begley P, et al. *Procedures for large-scale metabolic profiling of serum and plasma using GC and LC coupled to mass spectrometry.*
  **Nature Protocols** 2011;6(7):1060-1083；DOI 10.1038/nprot.2011.335；PMID 21720319。**仅摘要与免费图题已核实**（见 §4.1）。
