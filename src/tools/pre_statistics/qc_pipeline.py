"""02 pre_statistics 入口 A：``run_qc_pipeline``（recipe ``qc_rlsc_v1``）。

六步固定顺序（契约 §3.2）：

1. 过滤与填补：存在率/空白过滤 + KNN（shared.preprocessing.imputation fit/transform，``intensity_filter=False``）
2. 样本归一化：total_area（``preprocess_feature_matrix_impl``，不重复过滤）
3. 批次/漂移：QC-RLSC 工程变体（log 域 LOWESS，线性输出；共享 ``fit_qc_rlsc_on_log``）
4. 数据变换：对步骤 3 线性正值做唯一一次 log2
5. 标度化：UV/Auto = (log2 - mean) / std
6. 异常复核：PCA 距离诊断（默认不删除样本）

步骤 3 的阻塞条件（契约 §3.1）：QC < 3、缺/重复/非有限进样序、QC 未覆盖全部样本进样序的
首尾、多批次（``batch_column``）→ ``blocked``；不跨批拟合、不做端点外延、不排名或续排。
"""
from __future__ import annotations

from typing import Any

from src.tools.pre_statistics import _pipeline as core

RECIPE = "qc_rlsc_v1"


def run_qc_pipeline(
    input_dir: str,
    output_dir: str,
    *,
    metadata_csv: str,
    recipe: str = "qc_rlsc_v1",
    presence_basis: str = "legacy_finite",
    missing_value_basis: str | None = None,
    zero_policy: str = "error",
    scaling: str = "uv",
    qc_rlsc_frac: float = 0.67,
    qc_rlsc_it: int = 3,
    contrast_id: str,
    injection_order_column: str | None = None,
    presence_filter: bool = True,
    min_presence: float = 0.8,
    presence_scope: str = "all_samples",
    knn_neighbors: int = 5,
    missing_value_policy: str = "preserve_zero",
    exclude_constant_features: bool = False,
    batch_column: str | None = None,
    role_column: str | None = None,
    pca_n_components: int = core.PCA_N_COMPONENTS,
    background_ratio_filter: bool = True,
    blank_ratio_threshold: float = 2.0,
) -> dict[str, Any]:
    """执行 QC-RLSC 六步配方；返回契约 §3.5 的字段（外加真实附加字段）。

    Parameters
    ----------
    input_dir : str
        上游特征表目录（或单个特征表文件）。必须是上游产物，不能是另一次 02 的输出。
    output_dir : str
        调用方须预先创建空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。
    metadata_csv : str
        含样本名与 SampleType/Role（可选 Group/批次/进样序列）的元数据。
    recipe : str
        固定为 ``"qc_rlsc_v1"``；其它取值显式拒绝（不静默替换）。
    presence_basis : str
        ``legacy_finite``（默认；有限值口径，审计标注局限）或需要状态 sidecar 的 detected 口径。
    missing_value_basis : str | None
        ``missing_value_policy="zero_as_missing"`` 时必填的零值依据/显式假设。
    zero_policy : str
        仅 ``"error"``：步骤 4 遇到 ≤0 或非有限值即 failed（禁止加常数往返）。
    scaling : str
        ``"uv"`` 或 ``"auto"``；``auto`` 在消费者视图中解析为 ``uv`` 并在审计记录该映射。
    qc_rlsc_frac : float
        LOWESS 跨度，默认 0.67（``engineering_default``，不声称复现 qcrlscR）。
    qc_rlsc_it : int
        LOWESS 稳健迭代次数，默认 3。
    contrast_id : str
        必需；写入 feature view 的 ``contrast_id`` 与审计。
    injection_order_column : str | None
        进样序所在元数据列；None 时按 ``InjectionOrder``/``injection_order``/``Injection_Order``
        /``RunOrder``/``run_order``/``Sequence``/``AcquisitionOrder``/``injection_sequence`` 查找。值必须是原始有限唯一值。
    background_ratio_filter, blank_ratio_threshold : 按生物样本与空白均值之比过滤，阈值须为正。
    presence_filter, min_presence, presence_scope, knn_neighbors : 步骤 1 参数。
    missing_value_policy : ``preserve_zero``（默认，0 保留为真实观测）或 ``zero_as_missing``。
    exclude_constant_features : bool
        默认 False：UV/Auto 遇零方差特征 → 步骤 5 ``failed``；显式 True 时仅从 model 视图排除，
        linear 视图保留，并在审计记录被排除特征。
    batch_column : str | None
        未指定时检查 Batch、BatchID、batch_id、批次。多个候选列冲突或多批次 → 步骤 3 ``blocked``（QC-RLSC 不跨批拟合）。
    role_column : str | None
        显式指定元数据角色列（默认按别名解析）。
    pca_n_components : int
        步骤 6 的主成分数（默认 2）。
    """
    if recipe != RECIPE:
        raise ValueError(f"run_qc_pipeline 只接受 recipe={RECIPE!r}；收到 {recipe!r}")
    params = core._prepare_common_params(
        output_dir=output_dir, input_dir=input_dir, metadata_csv=metadata_csv,
        role_column=role_column, presence_basis=presence_basis,
        missing_value_basis=missing_value_basis,
        missing_value_policy=missing_value_policy, zero_policy=zero_policy,
        scaling=scaling, contrast_id=contrast_id, presence_filter=presence_filter,
        background_ratio_filter=background_ratio_filter, blank_ratio_threshold=blank_ratio_threshold,
        min_presence=min_presence, presence_scope=presence_scope,
        knn_neighbors=knn_neighbors, exclude_constant_features=exclude_constant_features,
        pca_n_components=pca_n_components, recipe=RECIPE,
        qc_rlsc_frac=qc_rlsc_frac,
        qc_rlsc_it=qc_rlsc_it, injection_order_column=injection_order_column,
        batch_column=batch_column,
    )
    return core._run(RECIPE, params, prepare_qc_recipe)


def _resolve_qc_column(metadata, samples, requested, aliases, *, numeric=False):
    """只自动采用唯一列或对参与者取值一致的列。显式列名优先。"""
    if requested is not None and requested in metadata.columns:
        return requested
    names = aliases if requested is None else {str(requested).strip().casefold()}
    candidates = [col for col in metadata.columns if str(col).strip().casefold() in names]
    if not candidates:
        return None
    if len(candidates) > 1:
        def values(col):
            raw, _ = core._column_values(metadata, col, samples)
            return {s: core._finite_number(v) if numeric else str(v) for s, v in raw.items()}

        first = values(candidates[0])
        if any(values(col) != first for col in candidates[1:]):
            raise ValueError(f"候选列 {candidates} 的值不一致")
    return candidates[0]


# ============================================================ recipe 前置判定
def prepare_qc_recipe(params, frame, samples, metadata, role_by_col):
    """推导步骤 3 参数；条件不满足时返回步骤 3 的 blocked（不静默改配方）。"""
    samples = params["numeric_samples"]
    qc = [s for s in samples if role_by_col.get(s) == "qc"]
    try:
        batch_column = _resolve_qc_column(
            metadata, samples, params["batch_column"], {"batch", "批次", "batch_id", "batchid"},
        )
    except ValueError as exc:
        return {"blocked": {"step": 3, "status": "blocked", "reason": f"{exc}，请指定 batch_column"}}
    if params["batch_column"] is not None and batch_column is None:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"batch_column={params['batch_column']!r} 不存在于 metadata 列: "
                          f"{list(metadata.columns)}",
            }
        }
    if batch_column is not None:
        batch_values, missing = core._column_values(metadata, batch_column, samples)
        batch_ids = sorted({str(v) for v in batch_values.values()})
        params["effective_parameters"].update(batch_column=batch_column, batch_ids=batch_ids)
        single_batch = len(batch_ids) == 1 and not missing
        if not single_batch:
            return {
                "blocked": {
                    "step": 3,
                    "status": "blocked",
                    "reason": (
                        f"QC-RLSC 不跨批拟合：数据含 {len(batch_ids)} 个批次"
                        f"{'（另有缺失批次标签的样本）' if missing else ''}（列 {batch_column!r}）；"
                        "请核对批次列，或按实际设计重新选择处理方法"
                    ),
                    "audit": {
                        "batch_column": batch_column,
                        "batch_ids": batch_ids,
                        "samples_missing_batch": missing,
                        "qc_rlsc_cross_batch_fitting": "refused",
                    },
                }
            }
    try:
        order_column = _resolve_qc_column(
            metadata, samples, params["injection_order_column"],
            {"injectionorder", "injection_order", "runorder", "run_order",
             "sequence", "acquisitionorder", "injection_sequence"}, numeric=True,
        )
    except ValueError as exc:
        return {"blocked": {"step": 3, "status": "blocked",
                            "reason": f"{exc}，请指定 injection_order_column"}}
    raw, missing_order = core._column_values(metadata, order_column, samples)
    injection: dict[str, float] = {}
    invalid: list[str] = []
    for sample, value in raw.items():
        number = core._finite_number(value)
        if number is None:
            invalid.append(sample)
        else:
            injection[sample] = number
    params["injection_positions"] = injection
    params["qc_samples"] = qc
    params["effective_parameters"].update(
        {
            "qc_sample_ids": qc,
            "injection_order_column": order_column,
            "injection_order_missing_samples": missing_order,
            "injection_order_invalid_samples": invalid,
        }
    )
    if order_column is None:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": "metadata 没有进样序列（显式 injection_order_column 或已知列名）；"
                          "QC-RLSC 需要原始有限唯一进样序，不排名、不续排",
                "audit": {"injection_order_column": None},
            }
        }
    if missing_order or invalid:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"进样序缺失 {missing_order} 或非有限 {invalid}；不能排名或续排",
                "audit": {"injection_order_column": order_column},
            }
        }
    if len(set(injection.values())) != len(injection):
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": "进样序存在重复值；QC-RLSC 要求原始有限唯一进样序",
                "audit": {"injection_order_column": order_column,
                          "injection_order": dict(injection)},
            }
        }
    if len(qc) < 3:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"QC-RLSC 需要至少 3 个 QC 样本（当前 {len(qc)}）；"
                          "3 项仅为工程可计算下限，不构成统计充分性",
                "audit": {"qc_sample_ids": qc},
            }
        }
    first = min(injection[s] for s in samples)
    last = max(injection[s] for s in samples)
    qc_first = min(injection[s] for s in qc)
    qc_last = max(injection[s] for s in qc)
    if qc_first != first or qc_last != last:
        return {
            "blocked": {
                "step": 3,
                "status": "blocked",
                "reason": f"QC 未覆盖全部保留样本进样序首尾（整体 {first:g}..{last:g}，"
                          f"QC {qc_first:g}..{qc_last:g}）；不端点外延",
                "audit": {
                    "injection_min": first,
                    "injection_max": last,
                    "qc_injection_min": qc_first,
                    "qc_injection_max": qc_last,
                },
            }
        }
    return {}
