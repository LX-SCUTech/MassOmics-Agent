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

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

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
    single_batch_declaration: dict | None = None,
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
        /``RunOrder``/``run_order``/``Sequence``/``AcquisitionOrder``/``injection_sequence`` 查找。无声明时可使用完整时间戳核验的相对顺序。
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
        batch_column=batch_column, single_batch_declaration=single_batch_declaration,
    )
    return core._run(RECIPE, params, prepare_qc_recipe)


def prepare_qc_recipe(params, frame, samples, metadata, role_by_col):
    """推导步骤 3 参数；条件不满足时返回步骤 3 的 blocked（不静默改配方）。"""
    samples = params["numeric_samples"]
    qc = [s for s in samples if role_by_col.get(s) == "qc"]
    from src.tools.shared.acquisition import metadata_series, resolve_order
    audit = params["effective_parameters"]
    try:
        proof = params.get("single_batch_declaration")
        if proof:
            from src.tools.shared.acquisition import valid_batch_proof
            if not valid_batch_proof(proof, params["metadata_csv"]):
                raise ValueError("单批声明与当前样本表不符")
        column, values = metadata_series(metadata, samples, "batch", params["batch_column"], partial_batch=True)
        complete = len(values) == len(samples)
        batches = sorted(set(values.values()))
        if len(batches) > 1:
            raise ValueError(f"QC-RLSC 不跨批拟合，检测到 {len(batches)} 个批次")
        if not complete and not proof:
            reason = "批次字段未覆盖全部非空白样本" if column else "缺少批次字段"
            raise ValueError(f"metadata {reason}，且无与本样本表绑定的单批声明")
        audit.update(batch_column=column, batch_ids=batches, batch_verified=True,
                     batch_source="metadata" if complete else "user_declaration",
                     single_batch_declaration=proof)
        order_column, injection, basis = resolve_order(
            metadata, samples, source=params.get("source"), requested=params["injection_order_column"])
        audit.update(qc_sample_ids=qc, injection_order_column=order_column, order_source=basis)
        if not injection:
            raise ValueError("没有可核验的进样序，需提供 injection_order_column 或完整采集时间")
    except (OSError, ValueError) as exc:
        return {"blocked": {"step": 3, "status": "blocked", "reason": str(exc),
                            "audit": dict(audit)}}
    params.update(injection_positions=injection, qc_samples=qc)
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

def qc_observations(params, frame, qc, step):
    """Select observations before statistical imputation, in exactly the fitted row order."""
    from src.measurement_provenance import load_measurement_state

    ids = frame.feature_id.tolist()
    raw = params["qc_original"].set_index("feature_id").loc[ids, qc]
    observed = np.isfinite(raw) & (raw > 0)
    states, meta = load_measurement_state(params["source"], ids, qc)
    known = meta["status"] != "absent" and not states.eq("unknown").all().all()
    usable = observed & states.eq("detected") if known else observed
    from src.tools.shared.preprocessing.feature_matrix import retained_imputation_events
    prior = retained_imputation_events([Path(params["source"]).parent], ids, qc, params["feature_namespace"])
    prior = prior[["feature_id", "sample_id"]].drop_duplicates()
    for sample, events in prior.groupby("sample_id"):
        usable.loc[events.feature_id, sample] = False
    step["audit"].update(
        qc_prior_imputed_cells=len(prior),
        qc_observation_basis="detected" if known else "pre_imputation_positive_unverified_detection",
        qc_gap_filled_cells=int(states.eq("gap_filled").sum().sum()),
        qc_missing_or_nonpositive=int((~observed).sum().sum()),
        qc_statistical_imputations=int((raw.isna() | ((raw == 0) & (params["missing_value_policy"] == "zero_as_missing"))).sum().sum()),
        qc_state_counts=meta["state_counts"],
        qc_under_three_detected=int((usable.sum(axis=1) < 3).sum()) if known else None)
    return usable.to_numpy(dtype=bool).T


def record_qc_evaluation(frame, observations, fitted, step, out_dir):
    """Record the candidate separately from what may actually be published."""
    diagnostics = fitted["diagnostics"]
    audit = step["audit"]
    audit["qc_validation"] = diagnostics
    status = fitted["fit_status"]
    errors = fitted["feature_errors"]
    paired = fitted["paired_improvement"]
    corrected = int((status == "corrected").sum())
    allowed = corrected > 0 and diagnostics["validation"] == "improved"
    table = pd.DataFrame({"feature_id": frame.feature_id, "observations": observations.sum(axis=0),
                          "holdout_pairs": np.nan_to_num(paired[:, 0]).astype(int),
                          "mean_paired_improvement": paired[:, 1], "paired_standard_error": paired[:, 2],
                          "assessment": np.where((status == "corrected") & (not allowed), "withheld_global_review", status),
                          "median_absolute_log_error": errors[:, 0],
                          "median_baseline_log_error": errors[:, 1],
                          "applied": (status == "corrected") & allowed})
    path = out_dir / "qc_feature_evaluation.csv"
    table.to_csv(path, index=False)
    step["artifact_paths"]["qc_feature_evaluation"] = str(path)
    audit["qc_summary"] = dict(observation_basis=audit["qc_observation_basis"],
                               corrected_features=corrected if allowed else 0,
                               baseline_features=len(status) - (corrected if allowed else 0),
                               assessment_counts=table.assessment.value_counts().to_dict(),
                               screen="median error lower and mean paired gain above one SE (descriptive only)",
                               scope="retained linear features before scaling",
                               feature_evaluation=str(path), sha256=core._sha256(path))
    if not allowed:
        audit["qc_warning"] = "校正未获留出证据支持，可调整参数重评或选择已授权的未校正路线"
        core._mark(step, "not_applicable", f'{audit["qc_warning"]}（{diagnostics["validation"]}，'
                   f'逐点拟合风险 {diagnostics["interpolation_risk_features"]}，可校正 {corrected}）')
    elif corrected < len(status):
        audit["qc_warning"] = "部分特征保留未校正基准，参见逐特征评价。留出结果仅供内部诊断。"
    return allowed
