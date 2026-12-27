# 统计前处理

`__init__.py` 只公开三个 Python 入口。MCP 在 `src/mcp_server/registrations/pre_statistics.py` 注册对应工具。三条路线共用 `_pipeline.py`，第 3 步按实验设计选择。

| Python 入口 | 配方 | 第 3 步 |
| --- | --- | --- |
| `run_general_pipeline` | `general_v1` | 保留总面积归一化结果，记录未做漂移和批次校正 |
| `run_qc_pipeline` | `qc_rlsc_v1` | 单批 QC-RLSC，至少 3 个 QC，有限唯一的原始进样序，QC 要覆盖非空白样本的首尾 |
| `run_batch_pipeline` | `batch_ratio_v1` | 声明乘性效应及依据，核对分组与批次设计后按中位数比例校正。声明 `none_declared` 时返回 `not_applicable` |

## 输入与参数

传入 `input_dir`、`output_dir`、`metadata_csv` 和非空 `contrast_id`。源特征表应为线性测量。已声明非线性尺度的输入在步骤 1 前阻断。未声明尺度时需自行核实。禁止重复处理已产出的六步视图。元数据中的角色必须可解析为生物样本、QC 或空白，`role_column` 可指定自定义角色列。

`background_ratio_filter=True` 控制背景比过滤，`blank_ratio_threshold=2.0` 为比值下限。前者只接受布尔值，后者必须为有限正数，关闭时也校验。无空白时审计记为 `no_blank_samples`，有空白但关闭时记为 `disabled`。每条路线的全部参数及约束见 `skills/official-tools/pre_statistics_*_pipeline/SKILL.md`。

## 六步与审计

1. `shared.preprocessing.imputation` 使用真实空白信号做背景比较。空白均值为正时要求生物均值与空白均值之比达到阈值，空白均值缺失或非正时要求生物均值为正。检出率仅按生物样本计算，`any_group` 依赖生物样本的 Group。生物样本和 QC 参与 KNN，空白不参与。仅空白有正信号且所有非空白都缺失的行在开启背景过滤时由该过滤剔除，记录 ID、数量与原因。其他全部非空白缺失的行或筛选后无特征均报错。
2. `shared.preprocessing.feature_matrix` 对非空白样本逐列做总面积归一化，记录分母，不再次过滤或填补。阶段间的临时输入位于 `stages/_handoff_input/`。
3. 按表中配方处理。QC 配方自动识别常用批次和进样序列名，候选值冲突时先核对来源，显式选列不消除冲突。无批次列时可用经确认且绑定数据集与样本表的用户声明。无显式顺序时可核验采集时间。部分校正的范围以线性视图的 qc_correction 和逐特征 qc_feature_evaluation.csv 为准。批次配方按生物样本检查设计，按全部非空白样本计算中位数。数值约定见相邻的 [共享前处理说明](../shared/preprocessing/README.md)。
4. 仅对严格正且有限的线性强度取一次 log2。保留的零会阻止对数变换。若有依据把零视为缺失，须在第 1 步声明并给出 `missing_value_basis`。
5. `uv` 和 `auto` 均按特征中心化后除以总体标准差，`ddof=0`。常量特征默认导致失败，显式允许排除时只影响模型表。模型视图沿用 `intensity_scale="log2"`，另记标度请求、实际方法和状态。
6. 对模型表执行 PCA。有效秩按最大奇异值乘矩阵最大维度及机器精度判断，最多取样本数减一。主成分不足时返回 `blocked` 并报告数量。核对得分标准差、标准化得分的欧氏距离和阈值，超过距离中位数加 3 × 1.4826 × MAD 的样本仅标记供复核。

## 目录与结果

- 正式 B 调用前创建本步骤的空结果目录并传给 `output_dir`。独立调用也须先创建目标目录。
  若要在 `outputspace/` 下新建一级运行目录，由调用方使用 `src.run_directories.create_run_directory`。
- 三个入口只使用传入位置。目录缺失时抛出 `FileNotFoundError`，路径为空、目标非空、为普通文件或符号链接时抛出 `ValueError`。工具不会另选位置。
- `output_dir` 内的输出布局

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

工具返回三张实际表的路径。B 在本次清单中登记步骤名和计划名，按
`linear_view_csv`、`model_view_csv`、`pre_imputation_view_csv` 解析对应文件。
正式交接以 B 的产物清单和实际文件为准。`feature_views` 数组含三项：
`preprocessing_linear`、`preprocessing_model`、`statistics_input`（`pre_imputation=True`），
每项带 `feature_namespace`、`contrast_id`、`transform_history`，`preprocessing_model` 额外
带 `preprocessing_leakage`，可直接交给 `ArtifactManifest.publish(structured={"feature_views": ...})`。

## 下游交接

仅当六步均成功才写三张消费者表、视图声明与 `method_audit.json`。三张表均排除空白。`linear_view` 为第 3 步正值，`model_view` 为第 5 步标度结果。`pre_imputation_view` 保留过滤、填补之前的特征和值及原始测量状态，用于折内重拟合。处理后累计填补事件单独写入 `_provenance/imputation_events.csv`。不能把全数据拟合的模型表当成折内训练输入。

结果含 `steps`、`status`、`failure`、`audit_path`、`preprocessing_leakage` 和 `downstream_preprocessing_input_dir`。检查各步的输入输出尺度、实际参数、审计与产物路径。步骤返回 `blocked`、`failed` 或 `not_applicable` 时，保留摘要、日志和处理审计，消费者路径为空。路径、参数及输入契约错误可能直接抛异常。
