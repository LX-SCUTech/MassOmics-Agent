"""02 pre_statistics 入口 B：``run_batch_pipeline``（recipe ``batch_ratio_v1``）。

六步固定顺序（契约 §3.2）：

1. 过滤与填补：存在率/空白过滤 + KNN（step6 fit/transform，``intensity_filter=False``）
2. 样本归一化：total_area（``preprocess_feature_matrix_impl``，不重复过滤）
3. 批次/漂移：批内正峰比例校正（共享 ``batch_ratio_correct``，线性输出）
4. 数据变换：对步骤 3 线性正值做唯一一次 log2
5. 标度化：UV/Auto = (log2 - mean) / std
6. 异常复核：PCA 距离诊断（默认不删除样本）

步骤 3 的设计前提（契约 §3.1）：

- ``batch_effect_assumption="multiplicative"``：调用方声明批次主要表现为乘性变化；
  ``batch_effect_evidence`` 必须非空（声明依据写进审计）。
- ``batch_effect_assumption="none_declared"``：调用方声明无需批次校正；步骤 3
  ``status="not_applicable"``，整体 **不** 是 ``success``，不发布消费者视图，也不冒充六步成功。
- 缺少批次列/分组列、完全混杂（某分组的全部样本在同一批次）、某批只含一个有效分组 →
  ``blocked``；正向中位数/乘数非法 → ``failed``。
- 参考中位数 = **池化所有批次正测值后取中位数**（不是批中位数再取中位数）；审计里逐特征
  复核该公式与 ``multiplier=ref/meas``、``P_corr=P*multiplier``。
"""
from __future__ import annotations

import time
from typing import Any

from src.tools.pre_statistics import _pipeline as core

RECIPE = "batch_ratio_v1"
BATCH_ASSUMPTIONS = ("multiplicative", "none_declared")


def run_batch_pipeline(
    input_dir: str,
    output_dir: str,
    *,
    metadata_csv: str,
    recipe: str = "batch_ratio_v1",
    presence_basis: str = "legacy_finite",
    missing_value_basis: str | None = None,
    zero_policy: str = "error",
    scaling: str = "uv",
    batch_column: str,
    group_column: str | None = None,
    batch_effect_assumption: str,
    batch_effect_evidence: str,
    contrast_id: str,
    presence_filter: bool = True,
    min_presence: float = 0.8,
    presence_scope: str = "all_samples",
    knn_neighbors: int = 5,
    missing_value_policy: str = "preserve_zero",
    exclude_constant_features: bool = False,
    role_column: str | None = None,
    pca_n_components: int = core.PCA_N_COMPONENTS,
) -> dict[str, Any]:
    """执行批内比例校正六步配方；返回契约 §3.5 的字段（外加真实附加字段）。

    Parameters
    ----------
    input_dir : str
        上游特征表目录（或单个特征表文件）；不能是另一次 02 的输出。
    output_dir : str
        ``create_run_directory`` 分配的运行目录；非空即拒绝。
    metadata_csv : str
        含样本名、SampleType/Role、批次列（与可选分组列）的元数据。
    recipe : str
        固定为 ``"batch_ratio_v1"``。
    presence_basis : str
        ``legacy_finite``（默认）或 detected 口径（需状态 sidecar）。
    missing_value_basis : str | None
        ``zero_as_missing`` 时的零值依据/显式假设。
    zero_policy : str
        仅 ``"error"``。
    scaling : str
        ``"uv"`` 或 ``"auto"``（消费者视图中解析为 uv）。
    batch_column : str
        批次列（必需）。只允许一个批次时步骤 3 ``blocked``。
    group_column : str | None
        生物分组列；``multiplicative`` 时必须能核验“批次与分组不完全混杂”。
    batch_effect_assumption : str
        ``"multiplicative"`` 或 ``"none_declared"``。
    batch_effect_evidence : str
        声明依据，必须非空。
    contrast_id : str
        必需；写入 feature view 与审计。
    presence_filter, min_presence, presence_scope, knn_neighbors, missing_value_policy,
    exclude_constant_features, role_column, pca_n_components
        同 ``run_qc_pipeline``。
    """
    started = time.time()
    if recipe != RECIPE:
        raise ValueError(f"run_batch_pipeline 只接受 recipe={RECIPE!r}；收到 {recipe!r}")
    core._choice(presence_basis, "presence_basis", core.PRESENCE_BASES)
    core._choice(zero_policy, "zero_policy", core.ZERO_POLICIES)
    core._choice(scaling, "scaling", core.SCALING_CHOICES)
    core._choice(missing_value_policy, "missing_value_policy", ("preserve_zero", "zero_as_missing"))
    core._choice(presence_scope, "presence_scope", ("all_samples", "any_group"))
    core._choice(batch_effect_assumption, "batch_effect_assumption", BATCH_ASSUMPTIONS)
    if missing_value_policy == "zero_as_missing" and not (
        isinstance(missing_value_basis, str) and missing_value_basis.strip()
    ):
        raise ValueError("zero_as_missing requires missing_value_basis evidence or explicit assumption")
    if not isinstance(batch_column, str) or not batch_column.strip():
        raise ValueError("batch_column is required and must name a metadata column")
    if not isinstance(batch_effect_evidence, str) or not batch_effect_evidence.strip():
        raise ValueError("batch_effect_evidence is required: 声明依据不能为空")
    if not isinstance(contrast_id, str) or not contrast_id.strip():
        raise ValueError("contrast_id is required and must be a non-empty string")
    if batch_effect_assumption == "multiplicative" and not (
        isinstance(group_column, str) and group_column.strip()
    ):
        raise ValueError(
            "batch_effect_assumption='multiplicative' requires group_column："
            "必须核验批次与生物分组不完全混杂"
        )
    params: dict[str, Any] = {
        "output_dir": output_dir,
        "input_dir": input_dir,
        "metadata_csv": metadata_csv,
        "role_column": role_column,
        "presence_basis": presence_basis,
        "missing_value_basis": missing_value_basis,
        "missing_value_policy": missing_value_policy,
        "zero_policy": zero_policy,
        "scaling": scaling,
        "batch_column": batch_column,
        "group_column": group_column,
        "batch_effect_assumption": batch_effect_assumption,
        "batch_effect_evidence": batch_effect_evidence,
        "contrast_id": contrast_id,
        "presence_filter": bool(presence_filter),
        "min_presence": float(min_presence),
        "presence_scope": presence_scope,
        "knn_neighbors": int(knn_neighbors),
        "intensity_filter": False,
        "exclude_constant_features": bool(exclude_constant_features),
        "pca_n_components": int(pca_n_components),
        "started_at_utc": core._utc_timestamp(),
        "started_at_seconds": started,
    }
    params["effective_parameters"] = core._base_effective_parameters(params, RECIPE)
    return core._run(RECIPE, params, prepare_batch_recipe)


# ============================================================ recipe 前置判定
def prepare_batch_recipe(params, frame, samples, metadata, role_by_col):
    """推导步骤 1/3 参数；条件不满足时返回步骤 3 的 blocked/not_applicable。"""
    samples = [sample for sample in samples if role_by_col.get(sample) != "blank"]
    params["fit_samples"] = core._knn_config(params)
    params["effective_parameters"]["step2_sample_ids"] = core._step2_scope(params, role_by_col)
    batch_column = core._resolve_column(metadata, params["batch_column"])
    if batch_column is None:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"batch_column={params['batch_column']!r} 不存在于 metadata 列: "
                          f"{list(metadata.columns)}",
                "audit": {"batch_column": params["batch_column"], "metadata_columns": list(metadata.columns)},
            }
        }
    group_column = core._resolve_column(metadata, params["group_column"])
    if params["group_column"] is not None and group_column is None:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"group_column={params['group_column']!r} 不存在于 metadata 列: "
                          f"{list(metadata.columns)}；无法核验设计可比性",
                "audit": {"group_column": params["group_column"]},
            }
        }
    batch_values, missing_batch = core._column_values(metadata, batch_column, samples)
    if missing_batch:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"样本缺少批次标签: {missing_batch}；不给缺失批次编造 batch id",
                "audit": {"batch_column": batch_column, "samples_without_batch": missing_batch},
            }
        }
    group_values: dict[str, Any] = {}
    missing_group: list[str] = []
    if group_column is not None:
        group_values, missing_group = core._column_values(metadata, group_column, samples)
    params["batch_column"] = batch_column
    params["group_column"] = group_column
    params["batch_values"] = batch_values
    params["group_values"] = group_values
    params["effective_parameters"].update(
        {
            "batch_column": batch_column,
            "group_column": group_column,
            "batch_ids": sorted({str(v) for v in batch_values.values()}),
            "samples_without_group": missing_group,
        }
    )
    if params["batch_effect_assumption"] == "none_declared":
        return {
            "blocked": {
                "step": 3,
                "status": "not_applicable",
                "reason": "调用方声明批次效应无需校正（batch_effect_assumption='none_declared'）；"
                          "步骤 3 不适用，本入口不冒充六步成功",
                "audit": {
                    "batch_effect_assumption": "none_declared",
                    "batch_effect_evidence": params["batch_effect_evidence"],
                    "batch_ids": sorted({str(v) for v in batch_values.values()}),
                    "correction_applied": False,
                },
            }
        }
    if missing_group:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"样本缺少生物分组标签: {missing_group}；无法核验批次与分组不完全混杂",
                "audit": {"group_column": group_column, "samples_without_group": missing_group},
            }
        }
    return {}
