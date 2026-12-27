# 共享前处理

## 模块与调用边界

- `__init__.py` 导出两个纯数值函数。输入为样本行、特征列的二维数组。正式六步入口负责元数据、设计检查、文件输出和下游交接。
- `imputation.py` 提供 `fit_feature_preprocessor` 与 `transform_feature_preprocessor`。六步第 1 步按角色做背景比判断、检出率过滤和 KNN。仅背景比较可用空白强度，空白不进入邻居或变换结果。折内验证只用训练样本拟合，再分别变换训练和验证样本。
- `feature_matrix.py` 提供 `preprocess_feature_matrix_impl`。第 2 步只对非空白样本做 `total_area`，用保留特征的列和作分母。拒绝重复归一化、非法分母和正值下溢为零。按 `role_column` 解析角色。独立调用仍支持过滤及 `min_fraction` 填补，须明确填补参考范围。六步不启用这两个独立分支。
- 第 3 步按路线直接使用包内的 QC 漂移或批次比例校正函数。通用路线跳过校正。

## 共享填补

配置须以参数映射传入。开关只接受布尔值，`n_neighbors` 为正整数，`min_presence` 在 [0, 1] 内，`min_intensity` 非负，`blank_ratio_threshold` 为正。所有阈值必须有限。`auto_neighbors=True` 只用训练样本遮蔽已观测值并比较重建误差。训练样本不足、无可遮蔽单元或没有有效得分时明确失败。

冻结特征中整列缺失的样本不送入 KNN。`all_na_policy` 取 `error` 时报告样本名并失败，取 `keep` 时保留缺失，取 `zero` 时在原始量纲置零。共享函数默认 `keep`，正式六步第 1 步固定为 `error`。折内验证仍要求进入模型的矩阵为有限值。

变换审计中的 `all_na_samples` 记录全缺失样本，`all_na_policy` 记录策略。`knn_imputed_cells` 和 `zero_filled_cells` 分别计数，`imputed_cells` 和 `imputed_mask` 记录两者合计。

## QC 漂移

`fit_qc_rlsc_on_log(log_values, qc_mask, injection, *, frac=0.67, it=3, validation_features=None, observed_qc=None)` 接受有限的自然对数值、布尔 QC 掩码及有限唯一的进样序。仅用 QC 逐特征拟合 LOWESS，在各样本进样位置插值。正式入口先核验单批条件与首尾覆盖，避免端点外延。

`ref` 是 QC 位置趋势的中位数。校正结果为 `corrected_log = log_values - trend + ref`，再取指数得到 `corrected_linear`。返回字典含趋势、参考值、两种结果、拟合位置与参数。`frac` 须在 (0, 1] 内，值为 0.67 时按工程默认值记录，其余为显式值。`it` 为非负整数。该工程实现不承诺复现其他软件的自动选参。

正式入口传入 QC 行 × 特征的布尔掩码 `observed_qc`。有测量状态时只使用填补前为正的 detected 观测。无可用状态的直接矩阵限于填补前正观测并记录状态未核验。不传掩码的纯数值接口只用于拟合诊断。逐点复现非线性观测、缺端点或检出不足时保持原值。

留出每个特征至多 9 个内部 QC，使用其余 QC 拟合并与同折训练 QC 对数中位数比较。模型绝对误差中位数须降低，配对绝对误差改善均值须超过一个标准误。各折共享训练数据，规则仅用于筛选。归一化和上游筛选已使用整体数据，不能据此声称独立外部验证。全局无改善或无合格特征时，六步入口不发布校正结果。

## 批次比例

`batch_ratio_correct(values, batch_ids, *, sample_ids=None)` 使用传入的全部样本，要求测值有限且严格为正，标签非空且无缺失。`sample_ids` 是用于审计的行号到样本名映射。正式入口先按生物样本核对设计，再传入生物样本和 QC。

逐特征取所有样本池化中位数作为参考值，分别除以各批次中位数。用所属批次的乘数乘原测值。字典返回 `corrected`、`reference_median`、`batch_median`、`multiplier`、`batch_ids`、`fit_sample_ids` 与 `parameters`。正式入口独立复核公式并写 `batch_ratio_audit.csv`。

## 状态和事件

`carry_imputation_events` 按特征空间、保留的特征与样本合并上游和本次的填补记录。根目录事件表记录当步新增，`_provenance/imputation_events.csv` 记录累计事件。原始测量状态保留给过滤填补前的输入。详见[六步输出约定](../../pre_statistics/README.md)。
