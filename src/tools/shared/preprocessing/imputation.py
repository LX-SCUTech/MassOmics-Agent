"""按训练样本拟合过滤与 KNN 参数，变换冻结的特征并记录填补事件。"""
from collections.abc import Mapping, Sequence
from numbers import Integral, Real
import math
import os

import numpy as np
import pandas as pd

from src.table_contracts import sample_name
from src.metadata_roles import (
    METADATA_SAMPLE_COL_ALIASES as _METADATA_SAMPLE_COL_ALIASES,
    METADATA_ROLE_COL_ALIASES as _METADATA_ROLE_COL_ALIASES,
    resolve_metadata_roles as _resolve_metadata_roles,
    roles_for_columns as _roles_for_columns,
)

# T1 shared measurement contract (src/measurement_provenance.py)。缺失时保持 legacy 数值路径可用；
# 只有显式请求状态 basis 的功能才会 fail-closed，不静默用另一种语义替代。
try:  # pragma: no cover - import path depends on integrated checkout
    from src import measurement_provenance as _measurement_provenance
except Exception:  # pragma: no cover
    _measurement_provenance = None

_MEASUREMENT_STATE_VALUES = ("detected", "gap_filled", "missing", "unknown")
_MISSING_PRESENCE_BASIS = "legacy_finite"
_PRESENCE_BASIS_CHOICES = ("legacy_finite", "detected", "detected_or_gapfilled")
_QC_BASIS_CHOICES = ("legacy_finite", "detected", "detected_or_gapfilled")


def _validate_basis(value, name, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{name} must be one of {choices}, got {value!r}")


def _require_measurement_provenance():
    if _measurement_provenance is None:
        raise RuntimeError(
            "状态感知的 presence/QC basis 需要 src.measurement_provenance（T1 共享契约）；"
            "当前 checkout 不可用。legacy_finite 路径不依赖该模块。"
        )
    return _measurement_provenance


def _normalize_states(states, feature_ids, sample_cols):
    """把外部状态表对齐为 feature_ids × sample_cols（按 ID 连接，不按行序）。

    身份缺失/重复、未知状态 token 都直接失败；不把无法识别的值当作 observed。
    """
    frame = pd.DataFrame(states).copy()
    if "feature_id" in frame.columns:
        frame["feature_id"] = frame["feature_id"].astype(str)
        frame = frame.set_index("feature_id")
    frame.index = [str(i) for i in frame.index]
    if frame.index.duplicated().any():
        duplicate = sorted(set(frame.index[frame.index.duplicated()]))
        raise ValueError(f"measurement_states 特征索引重复: {duplicate[:10]}")
    ids = [str(f) for f in feature_ids]
    missing_features = [f for f in ids if f not in frame.index]
    if missing_features:
        raise ValueError(
            f"measurement_states 缺少特征身份: {missing_features[:10]} (共 {len(missing_features)})"
        )
    missing_samples = [s for s in sample_cols if s not in frame.columns]
    if missing_samples:
        raise ValueError(f"measurement_states 缺少样本列: {missing_samples}")
    aligned = frame.loc[ids, list(sample_cols)].copy()
    for column in aligned.columns:
        tokens = {str(v).strip().casefold() for v in aligned[column]}
        unknown = tokens - set(_MEASUREMENT_STATE_VALUES)
        if unknown:
            raise ValueError(f"measurement_states 含未知状态 token: {sorted(unknown)}")
        aligned[column] = aligned[column].map(lambda v: str(v).strip().casefold())
    return aligned


def _state_observed_frame(df, sample_cols, states, basis):
    """返回 index=feature_id、columns=sample_cols 的布尔表；legacy_finite 返回 None。"""
    if basis == _MISSING_PRESENCE_BASIS:
        return None
    if states is None:
        raise RuntimeError(f"basis={basis!r} 需要测量状态，但未提供 states")
    aligned = _normalize_states(states, df["feature_id"].astype(str).tolist(), sample_cols)
    if basis == "detected":
        return aligned.eq("detected")
    return aligned.isin(("detected", "gap_filled"))


def _observed_indicator(df, cols, override):
    """观测指示：legacy 用 finite；有 basis 时 finite 且状态属于该 basis 的 observed 集合。"""
    finite = df[list(cols)].notna()
    if override is None:
        return finite
    mask = override.loc[df["feature_id"].astype(str).tolist(), list(cols)]
    mask.index = df.index
    return finite & mask


def _resolve_measurement_states(df, sample_cols, measurement_states, input_dir, *, need_state):
    if measurement_states is not None:
        result = _normalize_states(
            measurement_states, df["feature_id"].astype(str).tolist(), sample_cols
        )
        result.attrs["measurement_state_metadata"] = {"status": "provided"}
        return result
    if not need_state:
        return None
    module = _require_measurement_provenance()
    states, _meta = module.load_measurement_state(
        input_dir, df["feature_id"].astype(str).tolist(), list(sample_cols)
    )
    if states is None:
        raise RuntimeError(
            "状态 basis 已请求，但 load_measurement_state 未返回测量状态；"
            "不能把有限值冒认成 detected。"
        )
    result = _normalize_states(states, df["feature_id"].astype(str).tolist(), sample_cols)
    result.attrs["measurement_state_metadata"] = _meta
    return result


def _check_state_preconditions(states, sample_cols, biological_cols, qc_cols, parameters):
    from src.measurement_provenance import measurement_state_availability
    from src.tool_capabilities import preprocessing_state_precondition_issues
    evidence = states if states is not None else pd.DataFrame(
        "unknown", index=[], columns=list(sample_cols))
    facts = measurement_state_availability(evidence,
        scopes={"biological": biological_cols, "qc": qc_cols},
        metadata=(states.attrs.get("measurement_state_metadata") if states is not None else {"status": "absent"}))
    issues = preprocessing_state_precondition_issues(parameters, state_facts=facts)
    if issues:
        raise ValueError("data_precondition: " + str(issues))
    return facts


def _write_state_provenance(pre_frame, final_frame, sample_cols, output_dir, *, states,
                            imputed_mask, operations, source_path, presence_basis,
                            qc_measurement_basis, namespace=None, kind="statistics_input", parent_dir=None,
                            final_path=None):
    """写插补前 matrix view 与状态/事件/fit 前 provenance；返回 (paths, note or None)。

    legacy 调用没有 states 时也保留插补前 view，但状态 sidecar 由共享模块决定/省略。
    """
    provenance_dir = os.path.join(output_dir, "_provenance")
    os.makedirs(provenance_dir, exist_ok=True)
    pre_path = os.path.join(provenance_dir, "feature_table_filtered_preimputation.csv")
    pre_frame.to_csv(pre_path, index=False)
    paths = {"preimputation_matrix": pre_path}
    note = None
    module = _measurement_provenance
    if module is not None:
        try:
            sidecars = module.write_measurement_provenance(
                final_frame, list(sample_cols), output_dir,
                source_path=final_path or os.path.join(output_dir, "feature_table_filtered_imputed.csv"),
                parent_dir=parent_dir,
                states=states,
                kind=kind,
                operations=operations or [],
                imputed_mask=imputed_mask,
                namespace=namespace,
            )
            if isinstance(sidecars, dict):
                paths.update({str(k): str(v) for k, v in sidecars.items() if str(k).endswith("_path")})
        except Exception as exc:
            raise RuntimeError("Preprocessing measurement provenance contract failed") from exc
    else:
        note = "src.measurement_provenance unavailable: state/event sidecars written by fallback only"
        if imputed_mask is not None:
            rows = []
            for feature_id, row in imputed_mask.iterrows():
                for sample, flag in row.items():
                    if bool(flag):
                        rows.append({
                            "feature_id": str(feature_id),
                            "sample_id": str(sample),
                            "method": "knn_or_declared_missing_policy",
                            "presence_basis": presence_basis,
                            "qc_measurement_basis": qc_measurement_basis,
                        })
            events_path = os.path.join(provenance_dir, "imputation_events.csv")
            pd.DataFrame(rows, columns=[
                "feature_id", "sample_id", "method", "presence_basis", "qc_measurement_basis",
            ]).to_csv(events_path, index=False)
            paths["imputation_events"] = events_path
    return paths, note


def _select_knn_neighbors(X_select, *, weights, metric, seed=123, repeats=3, max_k=10):
    """纯训练矩阵上的 label-free K 选择；返回 (n_neighbors or None, scores)。

    只在传入矩阵（调用方保证是训练 donor 集合）内遮蔽已观测单元并比较重建误差，
    不使用任何外部标签或测试样本。
    """
    from sklearn.impute import KNNImputer

    X_select = np.asarray(X_select, dtype=float)
    if X_select.ndim != 2 or X_select.shape[0] < 3:
        return None, []
    rng = np.random.default_rng(seed)
    trials = []
    for repeat in range(repeats):
        masked = X_select.copy()
        hidden = []
        candidates = np.argwhere(np.isfinite(X_select))
        rng.shuffle(candidates)
        budget = max(1, len(candidates) // 20)
        for sample_idx, feature_idx in candidates:
            if len(hidden) >= budget:
                break
            if (np.isfinite(masked[:, feature_idx]).sum() > 1
                    and np.isfinite(masked[sample_idx]).sum() > 1):
                masked[sample_idx, feature_idx] = np.nan
                hidden.append((sample_idx, feature_idx))
        if hidden:
            trials.append((repeat, masked, np.asarray(hidden)))
    choices = range(1, min(int(max_k), X_select.shape[0] - 1) + 1)
    scores = []
    for k in choices:
        errors = []
        for _repeat, masked, hidden in trials:
            predicted = KNNImputer(n_neighbors=k, weights=weights,
                                   metric=metric).fit_transform(masked)
            actual = X_select[hidden[:, 0], hidden[:, 1]]
            residuals = predicted[hidden[:, 0], hidden[:, 1]] - actual
            # Normalize per feature so high-abundance compounds do not select k
            # merely through their measurement scale.
            sd = np.nanstd(X_select, axis=0)[hidden[:, 1]]
            sd[sd == 0] = 1
            errors.extend((residuals / sd) ** 2)
        if errors and np.isfinite(np.mean(errors)):
            scores.append({"n_neighbors": k,
                           "normalized_mse": float(np.mean(errors)),
                           "masked_cells": len(errors)})
    if not scores:
        return None, []
    n_neighbors = min(scores, key=lambda row: (row["normalized_mse"], row["n_neighbors"]))["n_neighbors"]
    return n_neighbors, scores


# ===================== 纯 fit / transform 预处理（供 T4 fold 验证复用） =====================
_PREPROCESSOR_CONFIG_DEFAULTS = {
    "min_presence": 0.8,
    "min_intensity": 1000.0,
    "presence_filter": True,
    "intensity_filter": True,
    "presence_scope": "all_samples",
    "presence_basis": "legacy_finite",
    "background_ratio_filter": True,
    "blank_ratio_threshold": 2.0,
    "neighbor_scope": "all_nonblank",
    "n_neighbors": 5,
    "auto_neighbors": False,
    "weights": "uniform",
    "metric": "nan_euclidean",
    "scale": False,
    "keep_empty_features": True,
    "all_na_policy": "keep",
    "sample_column": None,
    "role_column": None,
    "sample_aliases": None,
    "role_aliases": None,
}


def _resolve_config(config):
    if config is None:
        config = {}
    if not isinstance(config, Mapping):
        raise ValueError("preprocessor config 必须是参数映射")
    unknown = sorted(set(config) - set(_PREPROCESSOR_CONFIG_DEFAULTS), key=str)
    if unknown:
        raise ValueError(f"未知 preprocessor config 键: {unknown}")
    resolved = {**_PREPROCESSOR_CONFIG_DEFAULTS, **config}
    for name in ("presence_filter", "intensity_filter", "background_ratio_filter",
                 "auto_neighbors", "scale", "keep_empty_features"):
        if not isinstance(resolved[name], bool):
            raise ValueError(f"{name} 必须为布尔值")
    k = resolved["n_neighbors"]
    if isinstance(k, bool) or not isinstance(k, Integral) or k < 1:
        raise ValueError("n_neighbors 必须为正整数")
    resolved["n_neighbors"] = int(k)
    for name in ("min_presence", "min_intensity", "blank_ratio_threshold"):
        value = resolved[name]
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
            raise ValueError(f"{name} 必须为有限实数")
    if not 0 <= resolved["min_presence"] <= 1:
        raise ValueError("min_presence 必须在 [0, 1] 内")
    if resolved["min_intensity"] < 0:
        raise ValueError("min_intensity 不能为负")
    if resolved["blank_ratio_threshold"] <= 0:
        raise ValueError("blank_ratio_threshold 必须大于 0")
    for name, choices in (
        ("presence_basis", _PRESENCE_BASIS_CHOICES),
        ("presence_scope", ("all_samples", "any_group")),
        ("neighbor_scope", ("all_nonblank", "sample_only")),
        ("weights", ("uniform", "distance")),
        ("metric", ("nan_euclidean",)),
        ("all_na_policy", ("error", "zero", "keep")),
    ):
        _validate_basis(resolved[name], name, choices)
    for name in ("sample_column", "role_column"):
        value = resolved[name]
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{name} 必须是非空列名")
    for name in ("sample_aliases", "role_aliases"):
        aliases = resolved[name]
        if aliases is None:
            continue
        if (isinstance(aliases, (str, bytes)) or not isinstance(aliases, Sequence)
                or not aliases or any(not isinstance(a, str) or not a.strip() for a in aliases)):
            raise ValueError(f"{name} 必须是非空列名序列")
        resolved[name] = tuple(aliases)
    return resolved


def fit_feature_preprocessor(frame, sample_cols, metadata=None, config=None, states=None):
    """在**训练样本**上冻结特征筛选、kNN autoK/尺度/donor，返回可复用的 fitted 字典。

    参数
    ----
    frame : pd.DataFrame
        含 feature_id 的矩阵；`sample_cols` 必须是训练样本列（本函数不会读取其他样本）。
    sample_cols : Sequence[str]
        训练样本列名；只在其中学习 presence/intensity/背景比值、autoK、scale、donor。
    metadata : pd.DataFrame | None
        训练样本的 SampleType/Group；presence_scope=any_group 只用训练标签。
    config : Mapping | None
        见 _PREPROCESSOR_CONFIG_DEFAULTS；未知键直接报错，避免静默忽略。
    states : pd.DataFrame | None
        测量状态（index=feature_id, columns=样本）；presence_basis 非 legacy 时必需。

    返回 fitted（dict，纯内存，不落盘）
    --------------------------------
    feature_ids, train_samples, donor_samples, donor_matrix (n_donor × n_feature, raw),
    col_mean, col_std, n_neighbors, weights, metric, scale, keep_empty_features,
    all_na_policy, config, role_by_col, excluded_reasons, audit, states
    """
    resolved = _resolve_config(config)
    if resolved["presence_filter"] and resolved["presence_basis"] != _MISSING_PRESENCE_BASIS and states is None:
        raise RuntimeError(
            "fit_feature_preprocessor 的 presence_basis 非 legacy 时必须显式提供 states；"
            "训练范围不能靠测试分布推断检测状态。"
        )

    df = frame.copy()
    df["feature_id"] = df["feature_id"].astype(str)
    sample_cols = [str(c) for c in sample_cols]
    missing_cols = [c for c in sample_cols if c not in df.columns]
    if missing_cols:
        raise ValueError(f"训练矩阵缺少样本列: {missing_cols}")
    if df["feature_id"].duplicated().any():
        raise ValueError("fit_feature_preprocessor 要求 feature_id 唯一")
    states_norm = (
        _normalize_states(states, df["feature_id"].tolist(), sample_cols)
        if states is not None else None
    )
    presence_override = (_state_observed_frame(df, sample_cols, states_norm, resolved["presence_basis"])
                         if resolved["presence_filter"] else None)

    excluded_reasons: dict[str, list[str]] = {}

    def _exclude(excluded_frame, reason):
        for feature_id in excluded_frame["feature_id"]:
            excluded_reasons.setdefault(feature_id, []).append(reason)

    role_by_col = {}
    blank_cols = []
    group_columns = {}
    filtering_cols = list(sample_cols)
    if metadata is not None:
        roles, sample_col, _role_col = _resolve_metadata_roles(
            metadata, sample_cols,
            sample_column=resolved["sample_column"], role_column=resolved["role_column"],
            sample_aliases=tuple(resolved["sample_aliases"] or _METADATA_SAMPLE_COL_ALIASES),
            role_aliases=tuple(resolved["role_aliases"] or _METADATA_ROLE_COL_ALIASES),
        )
        if roles is not None:
            role_by_col, missing_roles = _roles_for_columns(sample_cols, roles)
            if missing_roles:
                raise ValueError(f"训练样本缺少明确 SampleType (sample/QC/blank): {missing_roles}")
            filtering_cols = [c for c in sample_cols if role_by_col[c] == "sample"]
            if not filtering_cols:
                raise ValueError("训练 metadata 未标记任何 biological/sample 样本")
            if resolved["presence_filter"] and resolved["presence_scope"] == "any_group":
                if "Group" not in metadata.columns:
                    raise ValueError("presence_scope=any_group requires explicit metadata Group")
                groups_by_sample = dict(
                    zip(metadata[sample_col].map(sample_name), metadata["Group"].fillna("").astype(str).str.strip())
                )
                for column in filtering_cols:
                    if not groups_by_sample[column]:
                        raise ValueError(f"presence_scope=any_group 缺少生物样本 {column} 的 Group")
                    group_columns.setdefault(groups_by_sample[column], []).append(column)
            blank_cols = [c for c in sample_cols if role_by_col[c] == "blank"]
            if blank_cols and resolved["background_ratio_filter"]:
                sample_mean = df[filtering_cols].mean(axis=1, skipna=True)
                blank_mean = df[blank_cols].mean(axis=1, skipna=True)
                background_keep = (sample_mean > 0) & (blank_mean.isna() | (blank_mean <= 0))
                background_keep |= (
                    (blank_mean > 0)
                    & (sample_mean / blank_mean >= resolved["blank_ratio_threshold"])
                )
                _exclude(df.loc[~background_keep], f"background_ratio_below_{resolved['blank_ratio_threshold']:g}")
                df = df.loc[background_keep].copy()
                if df.empty:
                    raise ValueError(
                        f"背景过滤后没有剩余特征（blank_ratio_threshold={resolved['blank_ratio_threshold']:g}）"
                    )

    _check_state_preconditions(states_norm, sample_cols, filtering_cols, [], resolved)
    if resolved["presence_filter"]:
        if group_columns:
            presence_ratio = pd.concat(
                [_observed_indicator(df, cols, presence_override).mean(axis=1)
                 for cols in group_columns.values()],
                axis=1,
            ).max(axis=1)
        else:
            presence_ratio = (
                _observed_indicator(df, filtering_cols, presence_override).sum(axis=1)
                / len(filtering_cols)
            )
        _exclude(df[presence_ratio < resolved["min_presence"]], f"presence_below_{resolved['min_presence']:g}")
        df = df.loc[presence_ratio >= resolved["min_presence"]].copy()
    if resolved["intensity_filter"]:
        mean_intensity = df[filtering_cols].mean(axis=1, skipna=True)
        _exclude(df[mean_intensity < resolved["min_intensity"]], f"mean_intensity_below_{resolved['min_intensity']:g}")
        df = df.loc[mean_intensity >= resolved["min_intensity"]].copy()

    all_na_features = df[filtering_cols].isna().all(axis=1)
    _exclude(df[all_na_features], "all_biological_samples_missing")
    df = df.loc[~all_na_features].copy()
    if df.empty:
        raise ValueError("训练筛选后没有剩余特征；不静默放宽阈值")

    train_samples = [c for c in sample_cols if c not in set(blank_cols)]
    if resolved["neighbor_scope"] == "sample_only":
        if not role_by_col:
            raise ValueError("neighbor_scope=sample_only requires explicit metadata sample roles")
        donor_samples = [c for c in train_samples if role_by_col.get(c) == "sample"]
    else:
        donor_samples = list(train_samples)
    if not donor_samples:
        raise ValueError("没有可用的训练 donor 样本")

    feature_ids = df["feature_id"].tolist()
    donor_matrix = df[donor_samples].to_numpy(dtype=float).T
    col_mean = np.nanmean(donor_matrix, axis=0)
    col_std = np.nanstd(donor_matrix, axis=0)
    col_std[col_std == 0] = 1.0

    n_neighbors = resolved["n_neighbors"]
    auto_scores = []
    if resolved["auto_neighbors"]:
        scaled = (donor_matrix - col_mean) / col_std if resolved["scale"] else donor_matrix
        chosen_k, auto_scores = _select_knn_neighbors(
            scaled, weights=resolved["weights"], metric=resolved["metric"]
        )
        if chosen_k is None or not auto_scores:
            raise ValueError("auto_neighbors=True 时训练样本不足或没有可用的遮蔽重建得分，无法选择 K")
        n_neighbors = chosen_k

    fitted = {
        "feature_ids": feature_ids,
        "train_samples": train_samples,
        "donor_samples": donor_samples,
        "donor_matrix": donor_matrix,
        "col_mean": col_mean,
        "col_std": col_std,
        "n_neighbors": n_neighbors,
        "weights": resolved["weights"],
        "metric": resolved["metric"],
        "scale": resolved["scale"],
        "keep_empty_features": resolved["keep_empty_features"],
        "all_na_policy": resolved["all_na_policy"],
        "config": resolved,
        "role_by_col": role_by_col,
        "excluded_reasons": excluded_reasons,
        "states": states_norm,
        "audit": {
            "input_features": int(frame.shape[0]),
            "kept_features": len(feature_ids),
            "train_samples": train_samples,
            "donor_samples": donor_samples,
            "presence_basis": resolved["presence_basis"],
            "presence_scope": resolved["presence_scope"],
            "neighbor_scope": resolved["neighbor_scope"],
            "auto_neighbor_scores": auto_scores,
            "background_ratio_filter": bool(blank_cols) and resolved["background_ratio_filter"],
        },
    }
    return fitted


def transform_feature_preprocessor(fitted, frame, sample_cols):
    """用冻结的 fitted 变换新样本；只使用训练 donor/尺度，测试样本互不充当 donor。

    返回 (out_frame, audit)。out_frame 保留输入的非样本列与冻结特征（按 fitted 顺序）；
    audit['imputed_mask'] 为 index=feature_id、columns=sample_cols 的布尔事件表，包含 KNN 和显式置零。
    """
    if not isinstance(fitted, dict) or "feature_ids" not in fitted:
        raise ValueError("fitted 必须是 fit_feature_preprocessor 返回的字典")
    sample_cols = [str(c) for c in sample_cols]
    df = frame.copy()
    df["feature_id"] = df["feature_id"].astype(str)
    if df["feature_id"].duplicated().any():
        raise ValueError("transform_feature_preprocessor 要求 feature_id 唯一")
    feature_ids = [str(f) for f in fitted["feature_ids"]]
    position = {f: i for i, f in enumerate(feature_ids)}
    available_features = set(df["feature_id"])
    present = [f for f in feature_ids if f in available_features]
    missing_features = [f for f in feature_ids if f not in available_features]
    if not present:
        raise ValueError("测试矩阵不含任何冻结特征；不能悄悄改用测试自身特征空间")
    missing_cols = [c for c in sample_cols if c not in df.columns]
    if missing_cols:
        raise ValueError(f"测试矩阵缺少样本列: {missing_cols}")
    df = df.set_index("feature_id").loc[present].reset_index()
    positions = [position[f] for f in present]

    donor_matrix = np.asarray(fitted["donor_matrix"], dtype=float)[:, positions]
    col_mean = np.asarray(fitted["col_mean"], dtype=float)[positions]
    col_std = np.asarray(fitted["col_std"], dtype=float)[positions]

    observed = df[sample_cols].to_numpy(dtype=float).T  # samples × features
    policy = fitted["all_na_policy"]
    all_na = np.isnan(observed).all(axis=1)
    empty_samples = [name for name, empty in zip(sample_cols, all_na) if empty]
    if empty_samples and policy == "error":
        raise ValueError(f"all_na_policy=error，冻结特征中全缺失的样本为 {empty_samples}")

    # 全缺失样本没有可用于计算距离的观测，不能让 KNN 按训练均值回填。
    X_imp = observed.copy()
    if policy == "zero":
        X_imp[all_na] = 0.0
    if (~all_na).any():
        from sklearn.impute import KNNImputer

        values = observed[~all_na]
        if fitted["scale"]:
            values = (values - col_mean) / col_std
            donor_matrix = (donor_matrix - col_mean) / col_std
        imputer = KNNImputer(
            n_neighbors=fitted["n_neighbors"],
            weights=fitted["weights"],
            metric=fitted["metric"],
            keep_empty_features=fitted["keep_empty_features"],
        )
        filled = imputer.fit(donor_matrix).transform(values)
        if fitted["scale"]:
            filled = filled * col_std + col_mean
        X_imp[~all_na] = filled
        finite = np.isfinite(observed)
        X_imp[finite] = observed[finite]

    out = df.copy()
    out[sample_cols] = X_imp.T
    imputed = np.isnan(observed) & ~np.isnan(X_imp)
    audit = {
        "feature_ids": present,
        "missing_features": missing_features,
        "sample_cols": sample_cols,
        "donor_samples": list(fitted["donor_samples"]),
        "n_neighbors": fitted["n_neighbors"],
        "scale": fitted["scale"],
        "all_na_policy": policy,
        "all_na_samples": empty_samples,
        "knn_imputed_cells": int(imputed[~all_na].sum()),
        "zero_filled_cells": int(imputed[all_na].sum()),
        "imputed_cells": int(imputed.sum()),
        "imputed_mask": pd.DataFrame(imputed.T, index=present, columns=sample_cols),
        "test_samples_used_as_donors": [],
    }
    return out, audit
