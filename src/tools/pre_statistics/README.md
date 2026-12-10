# 02 pre_statistics：固定六步入口（P04）

本目录有三个公共入口，共享私有编排 `_pipeline.py`：

```python
from src.tools.pre_statistics import run_qc_pipeline, run_batch_pipeline, run_general_pipeline
```

三个入口返回**同一组字段**（契约 §3.5），六步顺序固定且每步只用一个方法。

## 1. 六步（顺序即执行顺序）

| # | 名称 | qc_pipeline 方法 | batch_pipeline 方法 | 输出尺度 |
|---|---|---|---|---|
| 1 | 过滤与填补 | `knn_imputation` | `knn_imputation` | linear |
| 2 | 样本归一化 | `total_area` | `total_area` | linear |
| 3 | 批次/漂移 | `qc_rlsc_lowess_v1` | `batch_ratio_median` | linear |
| 4 | 数据变换 | `log2`（唯一一次） | `log2`（唯一一次） | log2 |
| 5 | 标度化 | `uv` | `uv` | scaled |
| 6 | 异常复核 | `pca_distance_outlier_review` | `pca_distance_outlier_review` | scaled |

任一步非 `success`：后续步骤一律 `not_applicable` 并带 `caused_by_step` 与上游 `reason`；
整体 `status` 取首个非成功步的状态（`failed` > `blocked` > `not_applicable`）。
只有六步全部 `success` 才发布消费者视图；否则 `failure.no_consumer_view` 明确说明未发布。

## 2. 复用而非复制

| 步 | 复用对象 | 说明 |
|---|---|---|
| 1 | `step6.fit_feature_preprocessor` / `transform_feature_preprocessor` | 显式 `intensity_filter=False`；`all_na_policy="error"`；step6 的 `_write_state_provenance` 写 KNN sidecar |
| 2 | `feature_matrix_preprocessing.preprocess_feature_matrix_impl` | `imputation_method="none"`、`min_presence=None`、`normalization_method="total_area"`、`intensity_scale="linear"`；重复 total_area 由其既有规则拒绝 |
| 3（qc） | `src.tools.shared.preprocessing.fit_qc_rlsc_on_log` | 本步显式 `ln → fit → log-域减法 → exp` |
| 3（batch） | `src.tools.shared.preprocessing.batch_ratio_correct` | 本步只校验审计公式，不另算中位数/乘数 |
| 6 | PCA（零中心 SVD）+ step6 `_select_knn_neighbors` 的选择原则 | 本步只做诊断，默认不删样本 |

步骤 4 用 `numpy.log2`（标准数学变换，非新增算法）；步骤 5 是 contract 明确定义的
`(log2 - mean) / std`（ddof=0，与 statsmodels `WLS`/`Sm.var` 一致）。

## 3. 科学裁定落地要点

- **QC-RLSC**：`qc_rlsc_lowess_v1` 明确是 QC-RLSC 的 log 域 robust LOWESS 工程变体
  （`equivalence_claim="variant_not_equivalent"`，`log_base="e"`，`back_transform="exp"`），
  不声称复现 qcrlscR 数值。`frac=0.67` 审计标注 `engineering_default`。
- **QC ≥ 3 是工程下限**：审计写 `statistical_sufficiency_claim="none: 3 QCs is a computational floor only"`。
- **QC 覆盖首尾**：QC 进样序的最小/最大值必须等于全部保留样本的最小/最大值，否则 `blocked`
  （不端点外延、不排名、不续排）。
- **多批次**：`run_qc_pipeline` 检测到 `batch_column` 有 >1 个批次 → 步骤 3 `blocked`（不跨批拟合）。
- **UV 常数特征**：默认 `exclude_constant_features=False` → 步骤 5 `failed`；显式 True 时仅从
  model 视图排除，linear 视图保留，审计记录 `excluded_from_model_view`/`retained_in_linear_view`；
  绝不把 std 替换成 1。
- **零值**：步骤 1 默认 `missing_value_policy="preserve_zero"`（0 是真实观测）；当 0 进入步骤 4
  时 `zero_policy="error"` → `failed`。只有显式 `zero_as_missing` + `missing_value_basis` 时 0
  才作为缺失交由 KNN 填补，且只在步骤 1 发生；步骤 4 之后**不再** impute。
- **全 NA 特征**：原始表中某特征在所有样本均缺失 → 步骤 1 在过滤**之前** `failed`。
- **批次效应**：`batch_effect_assumption="none_declared"` → 步骤 3 `not_applicable`，整体不是
  `success`，不冒充六步成功。`"multiplicative"` 必须提供非空 `batch_effect_evidence` 与
  `group_column`。
- **剥离混杂**：某分组的全部样本在同一批次 / 某批次只含一个有效分组 → 步骤 3 `blocked`。
- **批次参考中位数**：共享函数审计按契约 §3.1 复核 `ref=median(池化正测)`、
  `multiplier=ref/median(批内正测)`、`P_corr=P*multiplier`；同时记录
  `median_of_batch_medians` 并断言 `median_of_batch_medians_used=False`（负向证据）。
- **step4 只一次 log2**：`model_view == (log2(linear_view) - mean) / std`，`mean`/`std` 由
  `stages/scale/scaling_parameters.csv`（含 `ddof`）重建；步骤 3 的 ln/exp 是校正内部往返。
- **方法身份**：只有六步全部成功才写 `preprocessing_leakage`（qc → `qc_rlsc_upstream`，
  batch → `batch_ratio_upstream`，general → `no_drift_or_batch_correction`）；失败/阻塞/不适用时为 `not_applicable`。
  `pre_imputation` 消费者视图指向**步骤 1 输出**（KNN 之后、total_area 之前），即 03
  若从它折内重拟合即可覆盖步骤 2/3。

## 4. 输入 / 输出目录约定

- `output_dir` 必须由 `create_run_directory`（`python -m src.run_directories`）分配。
  空目录直接用；非空 → `ValueError`（不复用一次运行）。不存在的嵌套路径会交给官方分配器
  在父目录下按北京时间时间戳分配。
- 输出布局（`<run>/`）：

```
stages/
  filter_impute/feature_table_post_impute.csv          # 步骤 1（KNN 后、total_area 前）
  normalize/feature_table.csv, method_audit.json, ...  # 步骤 2（既有实现的原始产物）
  correct/feature_table_linear.csv                     # 步骤 3 线性正值
  transform/feature_table_log2.csv                     # 步骤 4
  scale/feature_table_model.csv, scaling_parameters.csv# 步骤 5
  diagnose/sample_pca_distances.csv                    # 步骤 6
pre_statistics/                                        # 只有六步全部成功才写消费者视图
  feature_table_linear.csv   feature_table_model.csv  feature_table_pre_imputation.csv
  method_audit.json  _provenance/feature_views.json  _provenance/processing_audit.json
  summary.json  pre_statistics.log
```

`artifact://<logical_name>:linear|model|pre_imputation` 中 `<logical_name>` 取运行目录名
（即 `create_run_directory` 分配的北京时间时间戳）。`feature_views` 数组含三项：
`preprocessing_linear`、`preprocessing_model`、`statistics_input`（`pre_imputation=True`），
每项带 `feature_namespace`、`contrast_id`、`transform_history`，`preprocessing_model` 额外
带 `preprocessing_leakage`，可直接交给 `ArtifactManifest.publish(structured={"feature_views": ...})`。

## 5. 返回字段（契约 §3.5 + 真实附加字段）

稳定字段：`status`、`recipe`、`steps`（固定 6 项，含 `step`/`name`/`method`/`status`/
`input_scale`/`output_scale`/`parameters`/`artifact_paths`/`reason`/`audit`）、
`linear_view`、`model_view`、`audit_path`、`feature_views`、`preprocessing_leakage`、
`failure`。

附加字段：`pre_imputation_view`、`downstream_preprocessing_input_dir`（03 的手交接目录，
即 `pre_imputation` 所在目录，可直接作为 `preprocessing_input_dir`）、`published_paths`（仅成功时）、
`output_dir`、`source_path`、`contrast_id`、`started_at_utc`/`finished_at_utc`/`elapsed_seconds`。

失败时 `linear_view`/`model_view`/`pre_imputation_view` 为空字符串，`feature_views` 为空列表，
`failure = {"step", "status", "reason", "no_consumer_view"}`。

## 6. 接口依赖待核对项（P02(b) 共享模块，独立作者交付）

本 worker 未写共享模块，也未改变契约签名；以下为**需要协调者与共享模块作者核对**的点：

1. `src/tools/shared/preprocessing.py` 在本 checkout 中**不存在**。本包通过
   `importlib.import_module("src.tools.shared.preprocessing")` 懒加载，缺模块或函数时抛
   `SharedPreprocessingUnavailable`（ImportError 子类，**不**冒充数据 `failed`），
   并且只在步骤 3 触发——步骤 1/2 失败时不会为缺模块报错。
2. `fit_qc_rlsc_on_log(log_values, qc_mask, injection, *, frac=0.67, it=3) -> dict`：
   本次调用的假设是返回 `{"trend": (samples, features), "ref": (features,)}`；本步额外校验
   `ref == median(trend[qc_mask], axis=0)` 与形状/有限性，不符即步骤 3 `failed`。若交付的
   `trend` 转置为 features×samples、或 `ref` 是标量，需要共享作者确认后同步本调用。
3. `batch_ratio_correct` 调用形式为 `fn(values, batch_ids, return_audit=True)`，接受返回
   `(corrected, audit)` 或含 `corrected`/`audit` 的 dict；`batch_ids` 是长度 = 样本数的字符串数组，
   `values` 为 samples × features 且全为正。若最终签名不同（例如关键字名、审计键名
   `reference_median`/`batch_median`/`multiplier`/`fit_sample_ids`/`batch_ids` 或
   `{(feature_id, batch_id): value}` 的结构），需要同步。审计字段缺失时步骤 3
   记 `status="unverifiable"` 并 `failed`（明确“依赖未核对”，而不是静默通过）。
4. 契约 §3.5 的签名没有暴露 `qc_rsd_max`/`min_intensity`，但“零方差 QC 必填项”需要 QC 过滤
   参数。本实现让步骤 1 的 `intensity_filter` 显式 False（audit 有记录），并**不**实现
   QC RSD 过滤；若需要，应由契约补充显式参数，本包不擅自新增。
5. `run_qc_pipeline` 额外接受 `injection_order_column`（可选），并提供列名别名回退
   （`InjectionOrder`/`RunOrder`/`Sequence`/…）；若最终约定从 `_provenance/acquisition_samples.csv`
   读取进样序，需要共享作者确认，本包未读该文件。

## 7. 测试

步骤 2 在 `stages/_handoff_input/feature_table.csv` 接收步骤 1 的过滤、填补结果；
该目录同时保留上游测量状态、填补事件和归一化历史，用于既有归一化工具的输入核验。
原始特征表保持不变，已有 total_area 历史继续拒绝重复归一化。

`tests/test_b_pre_statistics.py` 覆盖契约 §9.1 可测的 1/3/4/5/6/7/8 项及全 NA、缺 metadata、
多批次、混杂、`none_declared`、缺共享模块等状态；需要共享模块数值结果的用例（测试 2）在
共享模块缺失时断言 `not_applicable`，而不是用 skip 掩盖。运行命令见测试文件头。

`general_pipeline.py` 提供 `general_v1`：执行过滤/填补、总面积归一化、log2、UV 标度和异常复核，第三步显式记录不执行漂移或批次校正。正式消费者表排除 blank 列，保留生物样本和 QC；原始空白证据保留在内部阶段产物中。
