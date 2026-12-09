# step6 缺失值填补：KNN / missForest / BPCA imputation
import os
import time

import numpy as np
import pandas as pd

from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.tools._shared import _get_rscript, _r_libpaths_prefix
# Keep the existing private imports compatible; all paths share the same parser.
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

class _FeatureDecisions:
    """逐 feature 记录保留/排除原因（不改动矩阵本身）。"""

    def __init__(self, feature_ids, metric_columns=("presence_ratio", "mean_intensity")):
        self._order = [str(f) for f in feature_ids]
        self._metric_columns = list(metric_columns)
        self._excluded: dict[str, list[str]] = {}

    def exclude(self, frame, reason: str) -> None:
        for feature_id in frame["feature_id"].astype(str):
            self._excluded.setdefault(feature_id, []).append(reason)

    def to_frame(self, metrics: dict[str, dict] | None = None) -> pd.DataFrame:
        metrics = metrics or {}
        rows = []
        for feature_id in self._order:
            excluded = self._excluded.get(feature_id)
            row = {
                "feature_id": feature_id,
                "decision": "excluded" if excluded else "keep",
                "reason": "; ".join(excluded) if excluded else "retained",
            }
            row.update(metrics.get(feature_id, {}))
            rows.append(row)
        return pd.DataFrame(
            rows, columns=["feature_id", "decision", "reason", *self._metric_columns]
        )

    def excluded_reasons(self) -> dict[str, list[str]]:
        return self._excluded


def _flatten_reasons(decisions: _FeatureDecisions) -> list[str]:
    counts: dict[str, int] = {}
    for reasons in decisions.excluded_reasons().values():
        for reason in reasons:
            counts[reason] = counts.get(reason, 0) + 1
    return [f"{reason}: {count} feature(s)" for reason, count in sorted(counts.items())]


# ===================== 测量状态 basis helpers =====================
def _validate_basis(value, name, choices):
    if value not in choices:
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
                            qc_measurement_basis, namespace=None, kind="statistics_input", parent_dir=None):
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
                source_path=os.path.join(output_dir, "feature_table_filtered_imputed.csv"),
                parent_dir=parent_dir,
                states=states,
                kind=kind,
                operations=list(operations or []),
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


def inactive_preprocessing_parameters(values: dict) -> list[str]:
    """Read branch consumption without choosing scientific operations."""
    if values.get("preprocessing_mode", "standard") != "standard":
        return []
    defaults = {"qc_zero_ratio_max": .1, "missing_value_policy": "error"}
    return [name for name, default in defaults.items() if values.get(name, default) != default]


def _discover_input_file(input_dir: str) -> str:
    """按优先级在 input_dir 中定位特征表输入文件，未找到抛 FileNotFoundError。"""
    if os.path.isfile(input_dir):
        return input_dir
    # Priority order is intentional:
    #   1. feature_table_redundancy_filtered.csv — pipeline combined output
    #      (CAMERA + mzAnnotation + RAMClust). Must be checked FIRST to
    #      prevent camera/feature_table_filtered.csv (CAMERA-only partial
    #      result) from shadowing the full combined result.
    #   2. feature_table_filtered.csv — standalone CAMERA output
    #   3. camera/feature_table_filtered.csv — CAMERA output in pipeline
    #      subdirectory (fallback when combined result is absent).
    #   4-5. RAMClust outputs (compound-level intensity matrix).
    #   6. feature_table.csv — XCMS peak detection output (no Stage 3).
    input_candidates = [
        "feature_table_redundancy_filtered.csv",           # Stage 3 pipeline combined
        "feature_table_filtered.csv",                      # Stage 3 CAMERA standalone
        "camera/feature_table_filtered.csv",               # Stage 3 CAMERA subdir
        "ramclust_compound_intensities.csv",              # Stage 3 RAMClust standalone
        "ramclust/ramclust_compound_intensities.csv",     # Stage 3 RAMClust subdir
        "feature_table.csv",                              # Stage 1 XCMS fallback
    ]
    for candidate in input_candidates:
        candidate_path = os.path.join(input_dir, candidate)
        if os.path.isfile(candidate_path):
            return candidate_path
    raise FileNotFoundError(
        f"No input file found in {input_dir}. Tried: {input_candidates}"
    )


def _load_feature_table(input_dir: str):
    """读取并规范化特征表，返回 (df, required_cols, sample_cols)。

    样本列数值化；不能解释的文本和缺失的质量/RT 显式拒绝。
    """
    input_file = _discover_input_file(input_dir)
    print(f"  Reading input from: {input_file}")
    df = read_table(input_file)

    # ——— Detect and normalize input format ———
    if "compound" in df.columns:
        # RAMClust format: compound, feature_table_SAMPLE, ...
        # → normalize to XCMS format for downstream Stage 5 compatibility
        df = df.rename(columns={"compound": "feature_id"})
        # Strip 'feature_table_' prefix so sample names match metadata.csv
        rename_map = {}
        for c in df.columns:
            if c.startswith("feature_table_"):
                rename_map[c] = c[len("feature_table_"):]
        if rename_map:
            df = df.rename(columns=rename_map)
            print(f"  Stripped 'feature_table_' prefix from {len(rename_map)} sample columns")
        # Compound-level data lacks per-feature mz/rt — try to recover from
        # ramclust_compound_spectra.csv (written by RAMClust alongside the
        # intensities CSV in the same directory). This file carries mz_med,
        # rt_med, main_peak_mz, and main_peak_rt for every compound.
        if "rt" in df.columns and "rt_med" not in df.columns:
            df = df.rename(columns={"rt": "rt_med"})
        if "mz" not in df.columns or "rt_med" not in df.columns:
            spectra_path = os.path.join(os.path.dirname(input_file), "ramclust_compound_spectra.csv")
            if os.path.isfile(spectra_path):
                spec_df = read_table(spectra_path)
                # Prefer main_peak (best representative ion for the compound);
                # fall back to cluster median when main_peak is absent.
                mz_col = "main_peak_mz" if "main_peak_mz" in spec_df.columns else "mz_med"
                rt_col = "main_peak_rt" if "main_peak_rt" in spec_df.columns else "rt_med"
                merge_df = spec_df[["compound", mz_col, rt_col]].rename(
                    columns={mz_col: "mz", rt_col: "rt_med", "compound": "feature_id"}
                )
                needed = [c for c in ("mz", "rt_med") if c not in df.columns]
                df = df.merge(merge_df[["feature_id", *needed]], on="feature_id", how="left", validate="one_to_one")
                print(f"  Merged mz/rt from ramclust_compound_spectra.csv "
                      f"({len(merge_df)} compounds)")
            else:
                # ramclust_compound_spectra.csv not available — try to recover
                # mz/rt from XCMS feature table via ramclust_clusters.csv mapping.
                clusters_path = os.path.join(os.path.dirname(input_file), "ramclust_clusters.csv")
                feature_table_path = os.path.join(os.path.dirname(input_file), "feature_table.csv")
                if os.path.isfile(clusters_path) and os.path.isfile(feature_table_path):
                    clusters_df = read_table(clusters_path)
                    ft_df, _ = normalize_feature_table(read_table(feature_table_path), require_samples=False)
                    if ("feature_id" in clusters_df.columns and "cluster" in clusters_df.columns
                            and "feature_id" in ft_df.columns
                            and "mz" in ft_df.columns and "rt_med" in ft_df.columns):
                        # Map cluster → median mz/rt via XCMS feature IDs
                        xcms_info = ft_df[["feature_id", "mz", "rt_med"]].copy()
                        xcms_info = xcms_info.merge(
                            clusters_df[["feature_id", "cluster"]],
                            on="feature_id", how="inner"
                        )
                        # Compound IDs use Cxxxx format
                        xcms_info["compound_id"] = xcms_info["cluster"].apply(
                            lambda c: f"C{int(c):04d}"
                        )
                        # Aggregate: median mz/rt per compound (more robust than mean)
                        agg_mz = xcms_info.groupby("compound_id")["mz"].median()
                        agg_rt = xcms_info.groupby("compound_id")["rt_med"].median()
                        merge_df = pd.DataFrame({
                            "feature_id": agg_mz.index,
                            "mz": agg_mz.values,
                            "rt_med": agg_rt.values
                        })
                        needed = [c for c in ("mz", "rt_med") if c not in df.columns]
                        df = df.merge(merge_df[["feature_id", *needed]], on="feature_id", how="left", validate="one_to_one")
                        print(f"  Recovered mz/rt from XCMS feature_table via "
                              f"ramclust_clusters.csv mapping "
                              f"({len(merge_df)} compounds)")
                    else:
                        print("  WARNING: ramclust_clusters.csv or feature_table.csv "
                              "missing required columns; cannot recover mz/rt")
                else:
                    print("  WARNING: ramclust_compound_spectra.csv, "
                          "ramclust_clusters.csv, and feature_table.csv not found; "
                          "cannot recover mz/rt")
            # A compound must retain real mass/RT coordinates; never synthesize zeros.
            if "mz" not in df.columns or "rt_med" not in df.columns:
                raise ValueError("RAMClust 缺少 mz/rt；需要同目录 compound_spectra 或 clusters + feature_table 映射")
    df, sample_cols = normalize_feature_table(df)
    required_cols = ["feature_id", "mz", "rt_med"]
    return df, required_cols, sample_cols


def _run_r_script(r_script: str) -> None:
    """把 R 脚本写入临时文件并用 Rscript 执行，返回码非 0 时抛 RuntimeError。"""
    import subprocess
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False) as f:
        f.write(r_script)
        r_file = f.name
    try:
        result = subprocess.run(
            [_get_rscript(), r_file],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.stdout:
            print(result.stdout.rstrip())
        if result.returncode != 0:
            raise RuntimeError(
                f"R script failed (exit code {result.returncode}):\n"
                f"{result.stderr[-3000:]}"
            )
    finally:
        os.unlink(r_file)


def _run_imputation(
    sample_df: pd.DataFrame,
    r_core_lines: str,
    seed: int,
    meta_lines: list[str] | None = None,
    extra_files: list[tuple[str, str]] | None = None,
) -> tuple[np.ndarray, dict[str, str], dict[str, pd.DataFrame]]:
    """把样本矩阵交 R 填补：写中间 CSV → 执行 R → 读回填补矩阵（ndarray）。

    r_core_lines 为 R 语句，约定读取对象 xmis、写出对象 ximp。
    meta_lines：可选的 R 标量表达式列表（如 'paste0("OOBerror=", x)'），每个
    表达式的结果写入临时 meta 文件一行（key=value），随返回值带回，用于把
    OOB 误差等诊断写进 summary。
    extra_files：可选的 (R 表达式, 临时文件名) 列表，R 侧把表达式求值结果用
    write.csv(..., row.names=TRUE) 写出（保留行名，如 BPCA loadings 的样本名），
    随返回值以 {临时文件名(去扩展): DataFrame} 带回。
    返回 (imputed, meta_dict, extra_dict)。
    """
    import tempfile

    meta: dict[str, str] = {}
    extra: dict[str, pd.DataFrame] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        in_csv = os.path.join(tmpdir, "xmis.csv")
        out_csv = os.path.join(tmpdir, "ximp.csv")
        sample_df.to_csv(in_csv, index=False, na_rep="NA")
        in_csv_r = in_csv.replace(os.sep, "/")
        out_csv_r = out_csv.replace(os.sep, "/")
        r_lines = [
            _r_libpaths_prefix(),
            f"set.seed({seed})",
            f'xmis <- read.csv("{in_csv_r}", header=TRUE, '
            f'check.names=FALSE, stringsAsFactors=FALSE)',
            "xmis <- as.matrix(xmis)",
            'storage.mode(xmis) <- "numeric"',
            r_core_lines,
            f'write.csv(ximp, "{out_csv_r}", row.names=FALSE)',
        ]
        if meta_lines:
            meta_csv = os.path.join(tmpdir, "ximp_meta.txt")
            meta_csv_r = meta_csv.replace(os.sep, "/")
            r_lines.append(
                f'writeLines(c({", ".join(meta_lines)}), "{meta_csv_r}")'
            )
        if extra_files:
            for var_expr, fname in extra_files:
                csv_path = os.path.join(tmpdir, fname).replace(os.sep, "/")
                r_lines.append(
                    f'write.csv({var_expr}, "{csv_path}", row.names=TRUE)'
                )
        _run_r_script("\n".join(r_lines))
        imputed = pd.read_csv(out_csv).to_numpy()
        if meta_lines:
            meta_csv = os.path.join(tmpdir, "ximp_meta.txt")
            if os.path.isfile(meta_csv):
                for line in open(meta_csv, encoding="utf-8"):
                    line = line.strip()
                    if not line:
                        continue
                    key, _, value = line.partition("=")
                    meta[key] = value
        if extra_files:
            for _var_expr, fname in extra_files:
                csv_path = os.path.join(tmpdir, fname)
                if os.path.isfile(csv_path):
                    extra[fname.rpartition(".")[0]] = pd.read_csv(csv_path, index_col=0)
    return imputed, meta, extra


def _handle_all_na_columns(df: pd.DataFrame, sample_cols) -> list:
    """全 NA 样本列置 0 并记录（R 填补算法无法处理全 NA 列）。返回置零的列名列表。"""
    all_na_cols = [c for c in sample_cols if df[c].isna().all()]
    if all_na_cols:
        df[all_na_cols] = 0.0
        print(f"  WARNING: {len(all_na_cols)} sample column(s) all-NA set to 0: "
              f"{all_na_cols}")
    return all_na_cols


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
        if errors:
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
    if config is None:
        config = {}
    unknown = sorted(set(config) - set(_PREPROCESSOR_CONFIG_DEFAULTS))
    if unknown:
        raise ValueError(f"未知 preprocessor config 键: {unknown}")
    resolved = {**_PREPROCESSOR_CONFIG_DEFAULTS, **dict(config)}
    _validate_basis(resolved["presence_basis"], "presence_basis", _PRESENCE_BASIS_CHOICES)
    if resolved["neighbor_scope"] not in {"all_nonblank", "sample_only"}:
        raise ValueError("neighbor_scope must be all_nonblank or sample_only")
    if resolved["presence_scope"] not in {"all_samples", "any_group"}:
        raise ValueError("presence_scope must be all_samples or any_group")
    if resolved["all_na_policy"] not in {"error", "zero", "keep"}:
        raise ValueError("all_na_policy must be error, zero or keep")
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
            if resolved["presence_scope"] == "any_group":
                if "Group" not in metadata.columns:
                    raise ValueError("presence_scope=any_group requires explicit metadata Group")
                groups_by_sample = dict(
                    zip(metadata[sample_col].map(sample_name), metadata["Group"].astype(str))
                )
                for column in filtering_cols:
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
                df = df.loc[background_keep].copy()

    _check_state_preconditions(states_norm, sample_cols, filtering_cols, [], resolved)
    excluded_reasons: dict[str, list[str]] = {}

    def _exclude(excluded_frame, reason):
        for feature_id in excluded_frame["feature_id"]:
            excluded_reasons.setdefault(feature_id, []).append(reason)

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

    n_neighbors = int(resolved["n_neighbors"])
    auto_scores = []
    if resolved["auto_neighbors"]:
        scaled = (donor_matrix - col_mean) / col_std if resolved["scale"] else donor_matrix
        chosen_k, auto_scores = _select_knn_neighbors(
            scaled, weights=resolved["weights"], metric=resolved["metric"]
        )
        if chosen_k is not None:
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
        "scale": bool(resolved["scale"]),
        "keep_empty_features": bool(resolved["keep_empty_features"]),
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
            "background_ratio_filter": bool(blank_cols) and bool(resolved["background_ratio_filter"]),
        },
    }
    return fitted


def transform_feature_preprocessor(fitted, frame, sample_cols):
    """用冻结的 fitted 变换新样本；只使用训练 donor/尺度，测试样本互不充当 donor。

    返回 (out_frame, audit)。out_frame 保留输入的非样本列与冻结特征（按 fitted 顺序）；
    audit['imputed_mask'] 为 index=feature_id、columns=sample_cols 的布尔事件表。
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
    X = observed.copy()
    if fitted["scale"]:
        X = (X - col_mean) / col_std
        donor_scaled = (donor_matrix - col_mean) / col_std
    else:
        donor_scaled = donor_matrix

    from sklearn.impute import KNNImputer

    imputer = KNNImputer(
        n_neighbors=fitted["n_neighbors"],
        weights=fitted["weights"],
        metric=fitted["metric"],
        keep_empty_features=fitted["keep_empty_features"],
    )
    X_imp = imputer.fit(donor_scaled).transform(X)
    if fitted["scale"]:
        X_imp = X_imp * col_std + col_mean
    # 已观测（finite）原值保持不变，插补只填缺失单元。
    X_imp[np.isfinite(observed)] = observed[np.isfinite(observed)]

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
        "imputed_cells": int(imputed.sum()),
        "imputed_mask": pd.DataFrame(imputed.T, index=present, columns=sample_cols),
        "test_samples_used_as_donors": [],
    }
    return out, audit


def feature_filtering_and_missing_value_imputation_KNN_impl(
    input_dir: str,
    output_dir: str,
    min_presence: float = 0.8,  # filtering (80% rule: keep features present in ≥80% of samples)
    min_intensity: float = 1000.0,  # filtering (minimum mean integrated peak area)
    n_neighbors: int = 5,  # KNN（sklearn KNNImputer 官方默认 n_neighbors=5）
    weights: str = "uniform",  # KNNImputer 官方参数：uniform / distance
    metric: str = "nan_euclidean",  # KNNImputer 官方参数（含 NaN 时官方仅支持 nan_euclidean）
    scale: bool = False,  # 官方文档建议距离类填补前标准化；True 时按列标准化后填补再逆变换
    keep_empty_features: bool = True,  # KNNImputer 官方参数（默认 True 防静默丢全 NA 列）
    metadata_csv: str | None = None,
    blank_ratio_threshold: float = 2.0,
    presence_filter: bool = True,
    intensity_filter: bool = True,
    background_ratio_filter: bool = True,
    impute_missing: bool = True,
    all_na_policy: str = "error",
    sample_column: str | None = None,
    role_column: str | None = None,
    preprocessing_mode: str = "standard",
    auto_neighbors: bool = False,
    neighbor_scope: str = "all_nonblank",
    presence_scope: str = "all_samples",
    qc_rsd_max: float | None = None,
    qc_detection_min: float | None = None,
    background_subtract: float | None = None,
    negative_to_zero: bool = True,
    drop_all_zero_features: bool = True,
    qc_zero_ratio_max: float = 0.1,
    missing_value_policy: str = "error",
    presence_basis: str = "legacy_finite",
    qc_measurement_basis: str = "legacy_finite",
    measurement_states: pd.DataFrame | None = None,
):
    """
    Feature filtering and missing value imputation (sklearn KNNImputer).

    依据官方文档: scikit-learn KNNImputer
    https://scikit-learn.org/stable/modules/generated/sklearn.impute.KNNImputer.html
    方法学原始论文: Troyanskaya et al. 2001, Bioinformatics 17(6):520-525
    ("Missing value estimation methods for DNA microarrays").

    Input feature table format:
    feature_id,mz,rt_med,sample1,sample2,...

    Parameters
    ----------
    input_dir : str
        Path to the input directory containing the feature table.

    output_dir : str
        Path to the output directory to save the filtered and imputed feature table.

    min_presence : float
        Minimum fraction of non-missing samples required (default 0.8, i.e. the
        "80% rule": keep features present in at least 80% of samples).

    min_intensity : float
        Minimum mean integrated peak area threshold (default 1000.0).  Features
        whose mean intensity across samples falls below this value are discarded
        as noise.  This should be tuned to the instrument; 0 disables the filter.

    n_neighbors : int
        Number of neighbors for KNN imputation (default 5, 官方默认值).

    weights : str
        KNNImputer 权重方案: "uniform"（等权，官方默认）或 "distance"
        （按 nan_euclidean 距离倒数加权）。

    metric : str
        距离度量。官方 KNNImputer 支持自定义 metric，但输入含 NaN 时只有
        "nan_euclidean"（官方默认）可用，其余会报错。

    scale : bool
        KNNImputer 官方文档建议距离类方法在填补前对特征做标准化。True 时按列
        (mean/std, 忽略 NaN) 标准化后填补、再逆变换回原尺度；False 保持原始
        尺度（默认，与历史行为一致）。

    keep_empty_features : bool
        KNNImputer 官方参数。官方默认 False 会静默丢弃全 NA 列；本实现默认
        True（配合前置的全 NA 列置 0 防御，保证输出列数与输入一致）。

    metadata_csv : str | None
        含 Sample 与 SampleType 的元数据可启用背景比值过滤；检出率与强度仅按
        biological/sample/subject 样本计算，QC 保留，blank 从填补和输出中排除。

    blank_ratio_threshold : float
        填补前生物样本均值 / 空白均值最低比值，默认 2；不是逐值减去空白强度。

    presence_filter : bool
        是否执行检出率过滤（默认 True，保持既有行为）。False 时跳过 `min_presence`，
        并在摘要记录 "presence filter disabled"。

    intensity_filter : bool
        是否执行强度过滤（默认 True，保持既有行为）。False 时跳过 `min_intensity`。

    background_ratio_filter : bool
        是否在提供 SampleType 角色时执行背景比值过滤（默认 True）。False 时不做空白
        比值过滤、也不排除空白列；角色解析本身仍按 metadata 列名执行。

    impute_missing : bool
        是否执行 KNN 填补（默认 True，保持既有行为）。False 时不填补、不改写缺失值，
        输出保留过滤后的原始 NaN（供下游显式选择处理方法）。

    all_na_policy : str
        全 NA 样本列在填补前的处理策略：
        - "error"（默认）：直接报错，交回 Agent 明确选择，不再静默置 0；
        - "zero"：沿用历史行为置 0，并在摘要/trace 记录；
        - "keep"：保持全 NA，交由后续环节处理，不做兜底填 0；全 NA 列会先排除出 KNN
          （sklearn 的 keep_empty_features=True 会把全缺失特征返回为 0），填补后按原
          列顺序保持 NA，scale=True 时也不会被列均值替换。
        历史上无条件"残留 NaN 置 0"的兜底已移除，任何置 0 都必须由调用方显式选择。

    sample_column / role_column : str | None
        显式指定 metadata 的样本名列与角色列；None 时按列名别名映射。列名不存在直接报错。

    presence_basis : str
        检出/缺失过滤口径，默认 "legacy_finite"：
        - "legacy_finite"：沿用历史 finite（非 NaN）口径，保证旧调用数值不变，摘要标注
          legacy limitation（有限值不等于原始 detected）；
        - "detected"：presence 只统计测量状态为 detected 的单元，gap_filled/unknown 不计为
          原始观测；
        - "detected_or_gapfilled"：detected 与 gap_filled 都算 presence 支持。
        非 legacy 口径必须提供 measurement_states 或可由 T1 共享 API 从输入目录读取。

    qc_measurement_basis : str
        QC 检出/精度过滤口径，默认 "legacy_finite"（同 presence_basis 语义）。非 legacy
        时 qc_detection_min/qc_rsd_max 只在对应状态的 QC 观测上计算，unknown 不冒认。

    measurement_states : pd.DataFrame | None
        显式测量状态（index=feature_id，columns=样本，值 detected/gap_filled/missing/unknown）。
        None 且 basis 非 legacy 时尝试 load_measurement_state(input_dir, ...)。

    产物
    ----
    - feature_table_filtered_imputed.csv：过滤/填补后的特征表（文件名与历史一致）。
    - feature_filtering_and_missing_value_imputation_summary.txt：摘要。
    - feature_filtering_and_missing_value_imputation_feature_decisions.csv：逐 feature
      保留/排除原因（feature_id, decision, reason, presence_ratio, mean_intensity）。
    - _provenance/feature_table_filtered_preimputation.csv：插补前矩阵 view，供 fold 模式重学。
    - _provenance/feature_measurement_state.csv、imputation_events.csv、processing_audit.json：
      由 src.measurement_provenance.write_measurement_provenance 写出的状态/事件/审计 sidecar。
    """

    _validate_basis(presence_basis, "presence_basis", _PRESENCE_BASIS_CHOICES)
    _validate_basis(qc_measurement_basis, "qc_measurement_basis", _QC_BASIS_CHOICES)
    if isinstance(background_subtract, (bool, np.bool_)):
        raise ValueError("background_subtract requires an explicit numeric intensity, not a boolean switch")
    if neighbor_scope not in {"all_nonblank", "sample_only"}:
        raise ValueError("neighbor_scope must be all_nonblank or sample_only")
    if presence_scope not in {"all_samples", "any_group"}:
        raise ValueError("presence_scope must be all_samples or any_group")
    if qc_rsd_max is not None and (not np.isfinite(qc_rsd_max) or qc_rsd_max <= 0):
        raise ValueError("qc_rsd_max must be a positive finite ratio (not percent)")
    if qc_detection_min is not None and not 0 <= qc_detection_min <= 1:
        raise ValueError("qc_detection_min must be a fraction in [0,1]")
    standard_only = (neighbor_scope != "all_nonblank" or presence_scope != "all_samples"
                     or qc_rsd_max is not None or qc_detection_min is not None)
    if preprocessing_mode == "fixed_background_qc" and standard_only:
        raise ValueError(
            "neighbor_scope/presence_scope/qc_rsd_max/qc_detection_min apply only to standard preprocessing"
        )
    if preprocessing_mode not in {"standard", "fixed_background_qc"}:
        raise ValueError("preprocessing_mode must be standard or fixed_background_qc")
    inactive = inactive_preprocessing_parameters({
        "preprocessing_mode": preprocessing_mode, "background_subtract": background_subtract,
        "negative_to_zero": negative_to_zero, "drop_all_zero_features": drop_all_zero_features,
        "qc_zero_ratio_max": qc_zero_ratio_max, "missing_value_policy": missing_value_policy})
    if inactive:
        raise ValueError("background_subtract/negative_to_zero/drop_all_zero_features/qc_zero_ratio_max/"
                         "missing_value_policy nondefaults require explicit preprocessing_mode=fixed_background_qc")
    if preprocessing_mode == "fixed_background_qc":
        if background_subtract is None:
            raise ValueError("fixed_background_qc requires an explicit background_subtract from the selected method")
        if any((presence_filter, intensity_filter, background_ratio_filter, impute_missing)):
            raise ValueError("fixed_background_qc requires presence_filter/intensity_filter/"
                             "background_ratio_filter/impute_missing=False; method operations must be explicit")
        return lcms_preprocessing_si_impl(
            input_dir, output_dir, metadata_csv, background_subtract=background_subtract,
            negative_to_zero=negative_to_zero, drop_all_zero_features=drop_all_zero_features,
            qc_zero_ratio_max=qc_zero_ratio_max, sample_column=sample_column, role_column=role_column,
            missing_value_policy=missing_value_policy, measurement_states=measurement_states,
        )

    print("\nFiltering features and performing KNN missing value imputation...")

    # ——— 参数校验（对齐 sklearn KNNImputer 官方约束） ———
    if not isinstance(n_neighbors, int) or n_neighbors < 1:
        raise ValueError(f"n_neighbors must be a positive integer, got {n_neighbors!r}")
    if weights not in ("uniform", "distance"):
        raise ValueError(
            f"Invalid weights '{weights}'. KNNImputer supports: uniform, distance."
        )
    if metric != "nan_euclidean":
        raise ValueError(
            f"Invalid metric '{metric}'. With missing values, KNNImputer only "
            f"supports the official default 'nan_euclidean'."
        )
    if not isinstance(keep_empty_features, bool):
        raise ValueError(f"keep_empty_features must be bool, got {keep_empty_features!r}")
    if not np.isfinite(blank_ratio_threshold) or blank_ratio_threshold <= 0:
        raise ValueError("blank_ratio_threshold must be finite and greater than zero")
    for name, value in (
        ("presence_filter", presence_filter),
        ("intensity_filter", intensity_filter),
        ("background_ratio_filter", background_ratio_filter),
        ("impute_missing", impute_missing),
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be bool, got {value!r}")
    if all_na_policy not in ("error", "zero", "keep"):
        raise ValueError(
            f"Invalid all_na_policy '{all_na_policy}'. Expected one of: error, zero, keep."
        )

    t0 = time.perf_counter()

    os.makedirs(output_dir, exist_ok=True)
    summary_txt = os.path.join(output_dir, "feature_filtering_and_missing_value_imputation_summary.txt")

    df, _required_cols, sample_cols = _load_feature_table(input_dir)

    # Fold learning requires the unfiltered dictionary, not only a matrix that
    # has already used all labels/samples to filter features.
    raw_validation_dir = os.path.join(output_dir, "_provenance", "preprocessing_input")
    os.makedirs(raw_validation_dir, exist_ok=True)
    raw_validation_path = os.path.join(raw_validation_dir, "feature_table.csv")
    df.to_csv(raw_validation_path, index=False)
    if _measurement_provenance is not None:
        _measurement_provenance.write_measurement_provenance(
            df, sample_cols, raw_validation_dir, source_path=raw_validation_path,
            parent_dir=input_dir, kind="statistics_input",
            operations={"purpose": "unfiltered matrix-level validation input"},
        )

    qc_filter_active = qc_rsd_max is not None or qc_detection_min is not None
    need_state = ((presence_filter and presence_basis != _MISSING_PRESENCE_BASIS)
                  or (qc_filter_active and qc_measurement_basis != _MISSING_PRESENCE_BASIS))
    states = _resolve_measurement_states(
        df, sample_cols, measurement_states, input_dir, need_state=need_state
    )
    presence_override = (_state_observed_frame(df, sample_cols, states, presence_basis)
                         if presence_filter else None)
    qc_override = (_state_observed_frame(df, sample_cols, states, qc_measurement_basis)
                   if qc_filter_active else None)

    n_before = df.shape[0]
    decisions = _FeatureDecisions(df["feature_id"].tolist())
    filtering_cols = sample_cols
    role_by_col = {}
    group_columns = {}
    qc_cols = []
    role_notes = []
    if background_subtract is not None:
        if not np.isfinite(background_subtract) or background_subtract < 0:
            raise ValueError("background_subtract must be a finite nonnegative explicitly selected intensity")
        # Explicit constant subtraction is independent from blank-ratio
        # filtering and KNN. Preserve missing measurements and native UNKNOWN
        # states; no background amount is inferred or filled by the program.
        values = df[sample_cols] - float(background_subtract)
        if negative_to_zero:
            values = values.clip(lower=0)
        df[sample_cols] = values
        if drop_all_zero_features:
            all_zero = df[sample_cols].notna().all(axis=1) & df[sample_cols].eq(0).all(axis=1)
            decisions.exclude(df.loc[all_zero], "all_zero_after_explicit_background_subtraction")
            df = df.loc[~all_zero].copy()
        role_notes.append(
            f"Explicit constant background subtraction: {float(background_subtract):g}; "
            f"negative_to_zero={negative_to_zero}; drop_all_zero_features={drop_all_zero_features}; "
            "missing measurements preserved; no drift/QC correction implied"
        )
    if metadata_csv:
        metadata = read_table(metadata_csv)
        roles, _sample_col, _role_col = _resolve_metadata_roles(
            metadata, sample_cols,
            sample_column=sample_column, role_column=role_column,
        )
        if roles is None:
            role_notes.append("No semantic metadata roles (SampleType/Role): background filtering not applied")
        else:
            role_by_col, missing_roles = _roles_for_columns(sample_cols, roles)
            if missing_roles:
                raise ValueError(
                    f"KNN 样本缺少明确 SampleType (sample/QC/blank): {missing_roles}"
                )
            filtering_cols = [c for c in sample_cols if role_by_col[c] == "sample"]
            if presence_scope == "any_group":
                if "Group" not in metadata.columns:
                    raise ValueError("presence_scope=any_group requires explicit metadata Group")
                groups_by_sample = dict(zip(metadata[_sample_col].map(sample_name), metadata["Group"].astype(str)))
                for column in filtering_cols:
                    group_columns.setdefault(groups_by_sample[column], []).append(column)
            blank_cols = [c for c in sample_cols if role_by_col[c] == "blank"]
            qc_cols = [c for c in sample_cols if role_by_col[c] == "qc"]
            if not filtering_cols:
                raise ValueError("KNN SampleType 未标记任何生物样本，无法计算检出率和背景比值")
            role_notes.extend([
                f"Biological samples: {len(filtering_cols)}",
                f"QC samples retained: {len(qc_cols)}",
                f"Blank samples: {len(blank_cols)}",
                "Presence and intensity filters use biological samples only",
            ])
            if blank_cols and background_ratio_filter:
                sample_mean = df[filtering_cols].mean(axis=1, skipna=True)
                blank_mean = df[blank_cols].mean(axis=1, skipna=True)
                # 缺失不是测得的零；仅有观测的空白参与均值。空白全未检出时无可扣背景。
                background_keep = ((sample_mean > 0) & (blank_mean.isna() | (blank_mean <= 0)))
                background_keep |= ((blank_mean > 0)
                                    & (sample_mean / blank_mean >= blank_ratio_threshold))
                decisions.exclude(
                    df.loc[~background_keep],
                    f"background_ratio_below_{blank_ratio_threshold:g}",
                )
                df = df.loc[background_keep].copy()
                role_notes.extend([
                    f"Background ratio threshold: {blank_ratio_threshold:g}",
                    f"Features before/after background ratio filtering: {n_before}/{len(df)}",
                    "Background means use observed values; missing values are not replaced by zero",
                    "No observed positive blank signal: retain features with positive biological mean",
                    "Background handling is ratio filtering, not numeric blank subtraction",
                ])
            elif blank_cols:
                role_notes.append(
                    "Background ratio filter disabled (background_ratio_filter=False): "
                    "no ratio-based feature exclusion; blank columns are still excluded"
                )
            else:
                role_notes.append("No blank samples: background ratio filtering not applied")
            if blank_cols:
                # blank 始终不是待填补/输出样本；开关只控制背景比值过滤本身。
                native_blank_cols = [c for c in df.columns if c.startswith("datafile:")
                                     and sample_name(c.split(":", 2)[1]) in blank_cols]
                df = df.drop(columns=blank_cols + native_blank_cols)
                sample_cols = [c for c in sample_cols if c not in blank_cols]
                role_notes.append(f"Blank columns excluded from imputation and output: {blank_cols}")

    if neighbor_scope == "sample_only" and not role_by_col:
        raise ValueError("neighbor_scope=sample_only requires explicit metadata sample roles")
    if presence_scope == "any_group" and not group_columns:
        raise ValueError("presence_scope=any_group requires explicit metadata biological groups and roles")

    state_facts = _check_state_preconditions(states, sample_cols, filtering_cols, qc_cols,
        {"presence_filter": presence_filter, "presence_basis": presence_basis,
         "qc_rsd_max": qc_rsd_max, "qc_detection_min": qc_detection_min,
         "qc_measurement_basis": qc_measurement_basis})

    # 逐 feature 指标（保留/排除原因旁路），在过滤前基于生物样本/可用样本列计算
    metric_cols = filtering_cols or sample_cols
    if metric_cols:
        _observed_metric = _observed_indicator(df, metric_cols, presence_override)
        _pr = _observed_metric.sum(axis=1) / max(1, len(metric_cols))
        _mi = df[metric_cols].mean(axis=1, skipna=True)
    else:
        _pr = pd.Series(np.zeros(len(df)), index=df.index)
        _mi = pd.Series(np.full(len(df), np.nan), index=df.index)
    metrics = {
        str(fid): {
            "presence_ratio": round(float(pr), 6),
            "mean_intensity": (None if pd.isna(mi) else round(float(mi), 6)),
        }
        for fid, pr, mi in zip(df["feature_id"], _pr, _mi)
    }

    # ============================= missing ratio filtering =============================
    presence_ratio = (
        _observed_indicator(df, filtering_cols, presence_override).sum(axis=1)
        / len(filtering_cols)
    )
    if presence_scope == "any_group":
        presence_ratio = pd.concat(
            [_observed_indicator(df, columns, presence_override).mean(axis=1)
             for columns in group_columns.values()],
            axis=1,
        ).max(axis=1)
    role_notes.append(f"Presence scope: {presence_scope}")
    role_notes.append(f"Presence basis: {presence_basis}")
    if presence_basis == _MISSING_PRESENCE_BASIS or qc_measurement_basis == _MISSING_PRESENCE_BASIS:
        role_notes.append(
            "LIMITATION: legacy_finite basis counts finite values, not original detected; "
            "gap-filled/unknown cells cannot be distinguished from detected under this basis"
        )
    if states is not None:
        state_counts = states.stack().value_counts().to_dict()
        role_notes.append(
            "Measurement states loaded: "
            + ", ".join(f"{k}={int(v)}" for k, v in sorted(state_counts.items()))
        )
        role_notes.append(
            "Presence/QC observed sets use explicit measurement states; unknown never counts as observed"
        )

    if presence_filter:
        decisions.exclude(
            df[presence_ratio < min_presence],
            f"presence_below_{min_presence:g}",
        )
        df = df[presence_ratio >= min_presence].copy()
        role_notes.append(f"Presence filter: enabled (min_presence={min_presence:g})")
    else:
        role_notes.append("Presence filter: disabled (presence_filter=False)")

    n_after_presence = df.shape[0]

    # ============================= intensity filtering =============================
    mean_intensity = df[filtering_cols].mean(
        axis=1,
        skipna=True
    )

    if intensity_filter:
        decisions.exclude(
            df[mean_intensity < min_intensity],
            f"mean_intensity_below_{min_intensity:g}",
        )
        df = df[mean_intensity >= min_intensity].copy()
        role_notes.append(f"Intensity filter: enabled (min_intensity={min_intensity:g})")
    else:
        role_notes.append("Intensity filter: disabled (intensity_filter=False)")

    n_after_intensity = df.shape[0]

    if qc_rsd_max is not None or qc_detection_min is not None:
        if len(qc_cols) < 2:
            raise ValueError("Explicit QC precision filtering requires at least two metadata QC samples")
        finite_qc = pd.DataFrame(
            np.isfinite(df[qc_cols].to_numpy(dtype=float)) & df[qc_cols].notna().to_numpy(),
            index=df.index, columns=qc_cols,
        )
        if qc_override is not None:
            finite_qc &= _observed_indicator(df, qc_cols, qc_override)
        observed_qc = df[qc_cols].where(finite_qc)
        qc_n = observed_qc.notna().sum(axis=1)
        qc_mean = observed_qc.mean(axis=1)
        qc_rsd = observed_qc.std(axis=1, ddof=1) / qc_mean.where(qc_mean > 0)
        qc_keep = pd.Series(True, index=df.index)
        if qc_detection_min is not None:
            detection_keep = qc_n / len(qc_cols) >= qc_detection_min
            decisions.exclude(df.loc[~detection_keep], f"observed_qc_detection_below_{qc_detection_min:g}")
            qc_keep &= detection_keep
        if qc_rsd_max is not None:
            precision_keep = (qc_n >= 2) & (qc_mean > 0) & (qc_rsd <= qc_rsd_max)
            decisions.exclude(df.loc[~precision_keep], f"observed_qc_rsd_above_{qc_rsd_max:g}_or_unavailable")
            qc_keep &= precision_keep
        df = df.loc[qc_keep].copy()
        role_notes.append(
            f"QC filter BEFORE imputation: rsd_max={qc_rsd_max}, "
            f"detection_min={qc_detection_min}; retained={len(df)}"
        )
        role_notes.append(
            f"QC measurement basis: {qc_measurement_basis}"
            + (" (detected/gap_filled restricted)" if qc_override is not None else " (legacy finite)")
        )

    # ============================= KNN imputation =============================
    # Count missing values before imputation

    # A feature with no observed biological intensity cannot be reconstructed
    # by KNN.  Remove it explicitly instead of allowing a degenerate row to
    # become a copy of a global/column average.
    all_na_features = df[filtering_cols].isna().all(axis=1)
    n_all_na_features = int(all_na_features.sum())
    if n_all_na_features:
        decisions.exclude(df.loc[all_na_features], "all_biological_samples_missing")
        df = df.loc[~all_na_features].copy()
        role_notes.append(
            f"All-NA biological features excluded before imputation: {n_all_na_features}"
        )
    missing_before = int(df[sample_cols].isna().sum().sum())

    if df.empty:
        import json
        decisions_path = os.path.join(output_dir, "feature_filtering_and_missing_value_imputation_feature_decisions.csv")
        decisions.to_frame(metrics).to_csv(decisions_path, index=False)
        diagnostic = {"status": "zero_features_after_filtering", "features_before": n_before,
            "features_after_presence": n_after_presence, "features_after_intensity": n_after_intensity,
            "features_after_qc_and_all_missing": 0, "measurement_state": state_facts,
            "feature_decisions": decisions_path,
            "note": "No retained features; this is not evidence of originally all-NA sample columns. Thresholds are unchanged."}
        with open(os.path.join(output_dir, "filtering_diagnostic.json"), "w", encoding="utf-8") as stream:
            json.dump(diagnostic, stream, ensure_ascii=False, indent=2)
        raise ValueError("zero_features_after_filtering: no features retained; see filtering_diagnostic.json; not all-NA sample columns")

    # 插补前矩阵 view：保留给 fold 模式重学；插补只改数值，不改原提取状态。
    pre_imputation = df.copy()
    pre_matrix = pre_imputation[sample_cols].to_numpy(dtype=float, copy=True)

    # 全 NA 样本列：默认不再静默置 0，必须由调用方显式选择策略（见 all_na_policy）。
    all_na_cols = [c for c in sample_cols if df[c].isna().all()]
    force_filled = 0
    if impute_missing:
        if all_na_cols:
            if all_na_policy == "error":
                raise ValueError(
                    "KNN 填补前检测到全 NA 样本列: "
                    f"{all_na_cols}；不会静默置 0。请显式选择 all_na_policy='zero'"
                    "（置 0 并在摘要/trace 记录）、all_na_policy='keep'（保留缺失交由下游）"
                    "，或先修正输入。"
                )
            if all_na_policy == "zero":
                df[all_na_cols] = 0.0
                role_notes.append(
                    f"All-NA columns set to 0 by explicit all_na_policy='zero': {all_na_cols}"
                )
            else:
                role_notes.append(
                    f"All-NA columns kept as NaN by explicit all_na_policy='keep': {all_na_cols}"
                    "（这些列已从 KNN 输入中排除，不会因 sklearn keep_empty_features 被隐式置 0）"
                )

        # keep 策略下把全 NA 列排除在 KNN 之外：sklearn 的 keep_empty_features=True 会把
        # 全缺失特征返回为 0（即静默填零），因此不能交给 KNNImputer；填补后这些列保持 NA，
        # 且因为不重排、不插列，列顺序与输入一致。
        impute_cols = (
            [c for c in sample_cols if c not in set(all_na_cols)]
            if all_na_policy == "keep" else list(sample_cols)
        )

        if df.shape[0] < 1:
            raise ValueError("No features left after filtering — nothing to impute.")
        if not impute_cols:
            role_notes.append(
                "All sample columns are all-NA; KNN skipped under all_na_policy='keep'"
            )
        else:
            from sklearn.impute import KNNImputer

            # KNNImputer treats rows as observations.  The feature table is
            # feature x sample, so transpose to find neighbouring samples and
            # transpose back after imputation.
            observed = df[impute_cols].to_numpy(dtype=float).T
            X = observed.copy()
            donor_indices = [i for i, column in enumerate(impute_cols)
                             if neighbor_scope == "all_nonblank" or role_by_col.get(column) == "sample"]
            if not donor_indices:
                raise ValueError("No observed donor samples in the requested neighbor_scope")
            role_notes.append(f"KNN donor scope: {neighbor_scope}; donors={len(donor_indices)}")
            role_notes.append("QC quality after imputation is not raw observed QC precision")
            if scale:
                # 官方文档建议距离类方法先标准化；NaN 存在时 sklearn StandardScaler
                # 无法使用，故手动按列 mean/std（忽略 NaN，零方差列退化为不缩放）。
                # 只在真正参与填补的列上估计均值/方差，避免全 NA 列污染 scale=True。
                col_mean = np.nanmean(X[donor_indices], axis=0)
                col_std = np.nanstd(X[donor_indices], axis=0)
                col_std[col_std == 0] = 1.0
                X = (X - col_mean) / col_std

            X_select = X[donor_indices]
            if auto_neighbors:
                chosen_k, scores = _select_knn_neighbors(
                    X_select, weights=weights, metric=metric, seed=123
                )
                if chosen_k is not None:
                    n_neighbors = chosen_k
                    pd.DataFrame(scores).to_csv(
                        os.path.join(output_dir, "knn_neighbor_selection.csv"), index=False)
                    role_notes.append("KNN neighbor source: current-data masked-cell validation; seed=123; repeats=3")

            imputer = KNNImputer(
                n_neighbors=n_neighbors,
                weights=weights,
                metric=metric,
                keep_empty_features=keep_empty_features,
            )

            X_imp = imputer.fit(X[donor_indices]).transform(X)

            if scale:
                X_imp = X_imp * col_std + col_mean
            X_imp[np.isfinite(observed)] = observed[np.isfinite(observed)]

            # 仅当调用方显式选择 all_na_policy='zero' 时才允许置 0；否则保留残留 NaN。
            residual = int(np.isnan(X_imp).sum())
            if residual and all_na_policy == "zero":
                X_imp = np.where(np.isnan(X_imp), 0.0, X_imp)
                force_filled = residual
            df[impute_cols] = X_imp.T
    else:
        role_notes.append(
            "Imputation disabled (impute_missing=False): missing values preserved unchanged"
        )

    # Count missing values after imputation
    missing_after = int(df[sample_cols].isna().sum().sum())
    missing_imputed = missing_before - missing_after
    elapsed = time.perf_counter() - t0

    # 插补事件 mask：只记录本阶段实际改变数值的单元，不改提取状态。
    post_matrix = df[sample_cols].to_numpy(dtype=float)
    event_mask = np.isnan(pre_matrix) & ~np.isnan(post_matrix)
    imputed_mask = pd.DataFrame(
        event_mask, index=df["feature_id"].astype(str), columns=sample_cols
    )
    operations = [{
        "op": "presence_filter", "basis": presence_basis, "min_presence": min_presence,
        "applied": bool(presence_filter),
    }, {
        "op": "intensity_filter", "min_intensity": min_intensity, "applied": bool(intensity_filter),
    }, {
        "op": "qc_precision_filter", "basis": qc_measurement_basis,
        "rsd_max": qc_rsd_max, "detection_min": qc_detection_min,
    }, {
        "op": "knn_imputation", "imputed": bool(impute_missing), "n_neighbors": n_neighbors,
        "weights": weights, "metric": metric, "scale": bool(scale),
        "donor_scope": neighbor_scope, "auto_neighbors": bool(auto_neighbors),
    }]
    provenance_paths, provenance_note = _write_state_provenance(
        pre_imputation, df, sample_cols, output_dir,
        states=states, imputed_mask=imputed_mask, operations=operations,
        source_path=_discover_input_file(input_dir),
        presence_basis=presence_basis, qc_measurement_basis=qc_measurement_basis,
        parent_dir=input_dir,
    )
    audit_path = os.path.join(output_dir, "_provenance", "processing_audit.json")
    if os.path.isfile(audit_path):
        import json
        with open(audit_path, encoding="utf-8") as handle:
            processing_audit = json.load(handle)
        processing_audit["pre_imputation_view"] = raw_validation_path
        processing_audit["validation_input_scope"] = "unfiltered input before all-sample feature selection"
        processing_audit["parameters"] = {
            "presence_basis": presence_basis, "qc_measurement_basis": qc_measurement_basis,
            "presence_scope": presence_scope, "neighbor_scope": neighbor_scope,
            "background": "ratio_filter" if background_ratio_filter else "none",
            "background_subtract": background_subtract,
            "blank_ratio_threshold": blank_ratio_threshold, "min_presence": min_presence,
            "min_intensity": min_intensity, "n_neighbors": n_neighbors,
            "qc_rsd_max": qc_rsd_max, "qc_detection_min": qc_detection_min,
            "impute_missing": impute_missing, "auto_neighbors": auto_neighbors,
        }
        with open(audit_path, "w", encoding="utf-8") as handle:
            json.dump(processing_audit, handle, ensure_ascii=False, indent=2)

    # ============================= save =============================
    result_csv = os.path.join(output_dir, "feature_table_filtered_imputed.csv")
    decisions_csv = os.path.join(
        output_dir,
        "feature_filtering_and_missing_value_imputation_feature_decisions.csv",
    )
    df.to_csv(result_csv, index=False)
    decisions.to_frame(metrics).to_csv(decisions_csv, index=False)

    # ============================= summary =============================
    summary_lines = [
        "Feature Filtering Summary (KNN imputation)",
        "==========================================",
        "Method: sklearn KNNImputer (nan_euclidean distance)",
        *role_notes,
        "Reference: Troyanskaya et al. 2001, Bioinformatics 17(6):520-525",
        f"Input features: {n_before}",
        f"After presence filtering: {n_after_presence}",
        f"After intensity filtering: {n_after_intensity}",
        f"Final features after all selected filters: {len(df)}",
        f"min_presence: {min_presence}",
        f"min_intensity: {min_intensity}",
        f"presence_filter: {presence_filter}",
        f"intensity_filter: {intensity_filter}",
        f"background_ratio_filter: {background_ratio_filter}",
        f"impute_missing: {impute_missing}",
        f"all_na_policy: {all_na_policy}",
        f"KNN neighbors: {n_neighbors}",
        f"Auto neighbors: {auto_neighbors}",
        f"KNN weights: {weights}",
        f"KNN metric: {metric}",
        "KNN observation axis: samples; variable axis: features",
        f"Standardized before imputation: {scale}",
        f"KNN keep_empty_features: {keep_empty_features}",
        f"All-NA columns: {len(all_na_cols)}",
        f"All-NA biological features excluded: {n_all_na_features}",
        f"Force-filled remaining NaN with 0: {force_filled}",
        f"Missing values before imputation: {missing_before}",
        f"Missing values after imputation: {missing_after}",
        f"Missing values imputed: {missing_imputed}",
        f"Missing rate before imputation: {missing_before / max(1, df.shape[0] * len(sample_cols)):.4f}",
        f"Elapsed seconds: {elapsed:.2f}",
        f"Presence basis: {presence_basis}",
        f"QC measurement basis: {qc_measurement_basis}",
        f"Imputation events (cells actually changed): {int(event_mask.sum())}",
        "Pre-imputation matrix view: " + str(provenance_paths.get("preimputation_matrix")),
        "Provenance sidecars: " + ", ".join(f"{k}={v}" for k, v in provenance_paths.items()),
        "Imputation method: KNN",
        "Per-feature decisions: " + decisions_csv,
    ]
    if provenance_note:
        summary_lines.append(f"PROVENANCE NOTE: {provenance_note}")
    excluded_summary = _flatten_reasons(decisions)
    if excluded_summary:
        summary_lines.append("Exclusion reasons:")
        summary_lines.extend(f"  - {line}" for line in excluded_summary)
    if missing_before == 0:
        summary_lines.append("NOTE: Retained sample matrix has no missing values; no imputation was needed. "
                             "Feature filtering is recorded separately above.")
    if not impute_missing:
        summary_lines.append("NOTE: Imputation explicitly disabled; NaN in output are intentional.")
    summary_lines.append(f"Final output: {result_csv}")

    with open(summary_txt, "w") as f:
        f.write("\n".join(summary_lines))

    print(
        f"✅ Filtering & imputation complete:\n"
        f"   {result_csv}"
    )

    print(
        f"Features retained: "
        f"{len(df)}/{n_before}"
    )


def missing_value_imputation_missforest_impl(
    input_dir: str,
    output_dir: str,
    maxiter: int = 10,  # missForest 迭代上限（官方默认 10）
    ntree: int = 100,  # missForest 每轮随机森林树数（官方默认 100）
    mtry: int | None = None,  # 每棵树的随机变量数（None → 官方默认 floor(sqrt(p))）
    verbose: bool = False,  # missForest 官方默认 verbose=FALSE
    variablewise: bool = False,  # 官方参数：逐变量返回 OOB 误差向量（默认 FALSE = 整体误差）
    seed: int = 123,  # 可复现性种子
) -> None:
    """
    Missing value imputation with R missForest (iterative random forest).

    依据官方文档: CRAN missForest 包
    https://cran.r-project.org/web/packages/missForest/missForest.pdf
    原始论文: Stekhoven & Bühlmann 2012, Bioinformatics 28(1):112-118
    ("MissForest—non-parametric missing value imputation for mixed-type data").

    Fills NA values in the sample columns of the feature table via
    missForest::missForest(). All-NA columns are set to 0 (missForest cannot
    impute a column with no observed values).

    Parameters
    ----------
    input_dir : str
        Directory containing the feature table (same discovery logic as KNN).
    output_dir : str
        Directory to save the imputed table and summary.
    maxiter : int
        Maximum number of missForest iterations (default 10, 官方默认).
    ntree : int
        Number of trees per random forest (default 100, 官方默认).
    mtry : int or None
        Number of variables randomly sampled at each split
        (default None → 官方默认 floor(sqrt(p)), p = 样本列数).
    verbose : bool
        missForest 迭代过程输出（官方默认 FALSE）。
    variablewise : bool
        missForest 官方参数（默认 FALSE）：TRUE 时 OOBerror 为逐变量误差向量
        （每个样本列一个 NRMSE），写入 summary 的 "OOB error per column" 行。
    seed : int
        Random seed for reproducible imputation (default 123).
    """

    print("\nPerforming missing value imputation with missForest...")

    # ——— 参数校验（对齐 missForest 官方约束） ———
    if not isinstance(maxiter, int) or maxiter < 1:
        raise ValueError(f"maxiter must be a positive integer, got {maxiter!r}")
    if not isinstance(ntree, int) or ntree < 1:
        raise ValueError(f"ntree must be a positive integer, got {ntree!r}")
    if mtry is not None and (not isinstance(mtry, int) or mtry < 1):
        raise ValueError(f"mtry must be a positive integer or None, got {mtry!r}")
    if not isinstance(variablewise, bool):
        raise ValueError(f"variablewise must be bool, got {variablewise!r}")

    t0 = time.perf_counter()

    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "missing_value_imputation_missforest_result.csv")
    summary_txt = os.path.join(output_dir, "missing_value_imputation_missforest_summary.txt")

    df, _required_cols, sample_cols = _load_feature_table(input_dir)

    if len(sample_cols) < 2:
        raise ValueError(
            f"At least 2 sample columns are required for missForest imputation. "
            f"Found {len(sample_cols)}."
        )

    # 全 NA 列防御：missForest 无法处理，先置 0 并记录
    all_na_cols = _handle_all_na_columns(df, sample_cols)

    missing_before = int(df[sample_cols].isna().sum().sum())

    mtry_r = "NULL" if mtry is None else str(int(mtry))
    r_core_lines = "\n".join([
        'suppressMessages(library(missForest))',
        f'res <- missForest(xmis, maxiter={maxiter}, ntree={ntree}, '
        f'mtry={mtry_r}, verbose={str(verbose).upper()}, '
        f'variablewise={str(variablewise).upper()})',
        'ximp <- res$ximp',
        # 全数值数据时 OOBerror 即 NRMSE（论文 3.1 节定义）；
        # variablewise=TRUE 时为逐列误差向量
        'cat("missForest OOB error (NRMSE):", res$OOBerror, "\\n")',
    ])
    meta_lines = ['paste0("OOBerror=", paste(round(res$OOBerror, 6), collapse=","))']
    imputed, meta, _extra = _run_imputation(
        df[sample_cols], r_core_lines, seed, meta_lines=meta_lines
    )

    # 兜底：极端情况下（如整行全 NA）仍有 NaN 则置 0
    force_filled = int(np.isnan(imputed).sum())
    imputed = np.where(np.isnan(imputed), 0.0, imputed)
    df[sample_cols] = imputed

    missing_after = int(df[sample_cols].isna().sum().sum())
    elapsed = time.perf_counter() - t0

    df.to_csv(result_csv, index=False)

    oob_error = meta.get("OOBerror", "N/A")
    oob_vals = [v.strip() for v in str(oob_error).split(",")]
    summary_lines = [
        "Missing Value Imputation Summary (missForest)",
        "=============================================",
        "Method: missForest (iterative random forest)",
        "Reference: Stekhoven & Bühlmann 2012, Bioinformatics 28(1):112-118",
        f"maxiter: {maxiter}",
        f"ntree: {ntree}",
        f"mtry: {mtry_r} (None → R 官方默认 floor(sqrt(p)))",
        f"verbose: {verbose}",
        f"variablewise: {variablewise}",
        f"seed: {seed}",
        (f"OOB error per column (NRMSE): {oob_error}"
         if variablewise and len(oob_vals) > 1 else
         f"OOB error (NRMSE): {oob_error}"),
        f"Missing values before imputation: {missing_before}",
        f"Missing values after imputation: {missing_after}",
        f"All-NA columns set to 0: {len(all_na_cols)}",
        f"Force-filled remaining NaN with 0: {force_filled}",
        f"Elapsed seconds: {elapsed:.2f}",
        f"Final output: {result_csv}",
    ]
    if missing_before == 0:
        summary_lines.append("NOTE: Input data has no missing values — imputation is a no-op.")
    with open(summary_txt, "w") as f:
        f.write("\n".join(summary_lines))

    print(
        f"✅ missForest imputation complete:\n"
        f"   {result_csv}"
    )


def missing_value_imputation_bpca_impl(
    input_dir: str,
    output_dir: str,
    n_components: int = 5,  # BPCA 主成分数（R 侧会截断到合法上界；pcaMethods 官方默认 2）
    scale: str = "none",  # pcaMethods scaling: none / pareto / vector / uv（官方默认 none）
    max_steps: int = 100,  # bpca 官方默认 maxSteps=100
    threshold: float = 1e-4,  # bpca 官方默认收敛阈值 threshold=1e-4
    seed: int = 123,  # 可复现性种子
) -> None:
    """
    Missing value imputation with R pcaMethods BPCA (Bayesian PCA).

    依据官方文档: Bioconductor pcaMethods 包
    https://www.bioconductor.org/packages/release/bioc/html/pcaMethods.html
    原始论文: Oba et al. 2003, Bioinformatics 19(16):2088-2096
    ("A Bayesian missing value estimation method for gene expression profile data").

    Fills NA values in the sample columns via pcaMethods::pca(x, method="bpca").
    All-NA columns are set to 0 (BPCA cannot impute a column with no observed
    values).

    Parameters
    ----------
    input_dir : str
        Directory containing the feature table (same discovery logic as KNN).
    output_dir : str
        Directory to save the imputed table and summary.
    n_components : int
        Number of principal components for BPCA (default 5; pcaMethods 官方
        nPcs 默认 2，本实现默认保持 5，R 侧截断到合法上界)。
    scale : str
        Scaling method for pcaMethods: one of "none", "pareto", "vector", "uv"
        (default "none"). Forced to "none" when a zero-variance column exists.
    max_steps : int
        bpca 最大迭代步数（官方默认 100）。
    threshold : float
        bpca 收敛阈值（官方默认 1e-4）。
    seed : int
        Random seed for reproducible imputation (default 123).
    """

    print("\nPerforming missing value imputation with BPCA...")

    if scale not in ("none", "pareto", "vector", "uv"):
        raise ValueError(
            f"Invalid scale '{scale}'. Expected one of: none, pareto, vector, uv."
        )
    if not isinstance(max_steps, int) or max_steps < 1:
        raise ValueError(f"max_steps must be a positive integer, got {max_steps!r}")
    if threshold <= 0:
        raise ValueError(f"threshold must be positive, got {threshold!r}")

    t0 = time.perf_counter()

    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "missing_value_imputation_bpca_result.csv")
    summary_txt = os.path.join(output_dir, "missing_value_imputation_bpca_summary.txt")

    df, _required_cols, sample_cols = _load_feature_table(input_dir)

    if len(sample_cols) < 2:
        raise ValueError(
            f"At least 2 sample columns are required for BPCA imputation. "
            f"Found {len(sample_cols)}."
        )

    # 全 NA 列防御：BPCA 无法处理，先置 0 并记录
    all_na_cols = _handle_all_na_columns(df, sample_cols)

    missing_before = int(df[sample_cols].isna().sum().sum())

    r_core_lines = "\n".join([
        'suppressMessages(library(pcaMethods))',
        f'nPcs <- min({n_components}, nrow(xmis) - 1, ncol(xmis))',
        'if (nPcs < 1) nPcs <- 1',
        f'scale <- "{scale}"',
        # 存在零方差列（如全 NA 已置 0 的列）时 scaling 会产生 NaN，退回 none
        'if (scale != "none") {',
        '  if (any(apply(xmis, 2, function(c) {',
        '    s <- sd(c, na.rm=TRUE); is.na(s) || s == 0',
        '  }))) {',
        '    scale <- "none"',
        '    cat("WARNING: zero-variance column detected; scale forced to \'none\'\\n")',
        '  }',
        '}',
        f'res <- pca(xmis, method="bpca", nPcs=nPcs, scale=scale, center=TRUE, '
        f'completeObs=TRUE, maxSteps={max_steps}, threshold={threshold})',
        'ximp <- completeObs(res)',
        'cat("BPCA components:", nPcs, "\\n")',
    ])
    meta_lines = ['paste0("nPcs=", nPcs)']
    # pcaMethods 官方 pcaRes 标准组成: completeObs / scores / loadings
    # （R2cum 对 bpca 恒为 0, 实测确认, 不输出）; write.csv row.names=TRUE
    # 保留 loadings 的行名（样本名）与 scores 的行序（特征顺序）。
    extra_files = [("scores(res)", "bpca_scores.csv"), ("loadings(res)", "bpca_loadings.csv")]
    imputed, meta, extra = _run_imputation(
        df[sample_cols], r_core_lines, seed,
        meta_lines=meta_lines, extra_files=extra_files,
    )

    # 兜底：极端情况下（如整行全 NA）仍有 NaN 则置 0
    force_filled = int(np.isnan(imputed).sum())
    imputed = np.where(np.isnan(imputed), 0.0, imputed)
    df[sample_cols] = imputed

    missing_after = int(df[sample_cols].isna().sum().sum())
    elapsed = time.perf_counter() - t0

    df.to_csv(result_csv, index=False)

    # 保存官方 pcaRes 的 scores（特征在主成分上的得分）与 loadings（样本载荷）
    scores_csv = os.path.join(output_dir, "missing_value_imputation_bpca_scores.csv")
    loadings_csv = os.path.join(output_dir, "missing_value_imputation_bpca_loadings.csv")
    if "bpca_scores" in extra:
        extra["bpca_scores"].to_csv(scores_csv, index=True)
    if "bpca_loadings" in extra:
        extra["bpca_loadings"].to_csv(loadings_csv, index=True)

    used_npcs = meta.get("nPcs", "N/A")
    summary_lines = [
        "Missing Value Imputation Summary (BPCA)",
        "========================================",
        "Method: pcaMethods::pca(method=\"bpca\")",
        "Reference: Oba et al. 2003, Bioinformatics 19(16):2088-2096",
        f"n_components: {n_components}",
        f"Components actually used: {used_npcs}",
        f"scale: {scale}",
        f"max_steps: {max_steps}",
        f"threshold: {threshold}",
        f"seed: {seed}",
        f"Missing values before imputation: {missing_before}",
        f"Missing values after imputation: {missing_after}",
        f"All-NA columns set to 0: {len(all_na_cols)}",
        f"Force-filled remaining NaN with 0: {force_filled}",
        f"Elapsed seconds: {elapsed:.2f}",
        f"Final output: {result_csv}",
        f"Scores output: {scores_csv}",
        f"Loadings output: {loadings_csv}",
    ]
    if missing_before == 0:
        summary_lines.append("NOTE: Input data has no missing values — imputation is a no-op.")
    with open(summary_txt, "w") as f:
        f.write("\n".join(summary_lines))

    print(
        f"✅ BPCA imputation complete:\n"
        f"   {result_csv}"
    )


def lcms_preprocessing_si_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    background_subtract: float = 1000.0,
    negative_to_zero: bool = True,
    drop_all_zero_features: bool = True,
    qc_zero_ratio_max: float = 0.1,
    sample_column: str | None = None,
    role_column: str | None = None,
    missing_value_policy: str = "error",
    measurement_states: pd.DataFrame | None = None,
):
    """LC-MS 论文 SI 前处理：固定背景扣除 + 负值置零 + 删全零 + QC 零比例过滤，不填补。

    依据论文 SI Section 4（DOI 10.1016/j.fochx.2026.103843）：样本/QC 信号减 1000 →
    负值置零 → 删除全零特征 → 保留 QC 零值比例严格 < 0.1 的特征；随后交由 metNor 校正。
    本函数只做这一步前处理，**不执行任何缺失值填补**；空白（blank）样本不参与计算且
    从输出中排除，其缺失值也不阻塞 sample+QC 的处理（NA/Inf 只对参与运算的列拒绝）。

    与 KNN 工具的区别：背景处理是"固定强度扣除"而非"生物/空白均值比"，且要求输入矩阵
    完整（NA/Inf 明确拒绝，交回 Agent 决定填补方式），不做静默置 0。

    Parameters
    ----------
    input_dir : str
        特征表所在目录或特征表文件路径。
    output_dir : str
        输出目录。
    metadata_csv : str
        必需。按列名映射样本与角色（sample/QC/blank），不依赖列位置。
    background_subtract : float
        每个样本/QC 值扣除的固定背景强度，默认 1000（论文 SI 值）。
    negative_to_zero : bool
        扣除后负值是否置 0，默认 True（论文 SI 行为）。
    drop_all_zero_features : bool
        是否删除扣除后 sample/QC 全为 0 的特征，默认 True。
    qc_zero_ratio_max : float
        QC 零值比例上限，严格小于该值才保留（默认 0.1）。5 个 QC 下 <0.1 表示不能有零值。
    sample_column / role_column : str | None
        显式指定 metadata 的样本名列与角色列；None 时按列名别名映射。

    产物
    ----
    - feature_table_lcms_preprocessed.csv：SI 前处理后的特征表（仅 sample+QC 列）。
    - lcms_preprocessing_si_summary.txt：摘要。
    - lcms_preprocessing_si_feature_decisions.csv：逐 feature 保留/排除原因
      （feature_id, decision, reason, qc_zero_ratio）。
    """
    print("\nLC-MS SI 前处理（固定背景扣除 + 全零删除 + QC 零比例过滤，不填补）...")

    if (isinstance(background_subtract, (bool, np.bool_))
            or not np.isfinite(background_subtract) or background_subtract < 0):
        raise ValueError(f"background_subtract 必须是显式有限非负常数c，执行x-c，got {background_subtract!r}")
    if not np.isfinite(qc_zero_ratio_max) or not (0.0 <= qc_zero_ratio_max <= 1.0):
        raise ValueError("qc_zero_ratio_max 必须在 [0, 1] 内")
    for name, value in (("negative_to_zero", negative_to_zero),
                        ("drop_all_zero_features", drop_all_zero_features)):
        if not isinstance(value, bool):
            raise ValueError(f"{name} must be bool, got {value!r}")
    if not metadata_csv:
        raise ValueError("lcms_preprocessing_si 需要 metadata_csv 以按列名映射 sample/QC/blank")
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")

    t0 = time.perf_counter()
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "feature_table_lcms_preprocessed.csv")
    summary_txt = os.path.join(output_dir, "lcms_preprocessing_si_summary.txt")
    decisions_csv = os.path.join(output_dir, "lcms_preprocessing_si_feature_decisions.csv")

    df, _required_cols, sample_cols = _load_feature_table(input_dir)
    n_before = df.shape[0]
    decisions = _FeatureDecisions(df["feature_id"].tolist(), metric_columns=("qc_zero_ratio",))

    metadata = read_table(metadata_csv)
    roles, sample_col, role_col = _resolve_metadata_roles(
        metadata, sample_cols, sample_column=sample_column, role_column=role_column
    )
    if roles is None:
        raise ValueError(
            "metadata 缺少 SampleType/Role 列，无法按列名映射 sample/QC/blank；"
            f"实际列: {list(metadata.columns)}"
        )
    role_by_col, missing = _roles_for_columns(sample_cols, roles)
    if missing:
        raise ValueError(f"metadata 未标注以下特征表样本的角色 (sample/QC/blank): {missing}")
    sample_keep = [c for c in sample_cols if role_by_col[c] == "sample"]
    qc_keep = [c for c in sample_cols if role_by_col[c] == "qc"]
    blank_cols = [c for c in sample_cols if role_by_col[c] == "blank"]
    if not sample_keep:
        raise ValueError("metadata 未标记任何 biological/sample 样本")
    if not qc_keep:
        raise ValueError("metadata 未标记任何 QC 样本；QC 零比例过滤需要 QC")

    # SI 流程不做填补：只检查真正参与运算的 sample+QC。blank 已明确排除，
    # 其缺失/未检出值不参与固定背景扣除、也不进入输出，因此不应阻塞 SI 流程。
    treated = sample_keep + qc_keep
    provenance = _require_measurement_provenance()
    if measurement_states is not None:
        source_states = _normalize_states(measurement_states, df["feature_id"].astype(str).tolist(), treated)
    else:
        source_states, source_state_metadata = provenance.load_measurement_state(
            input_dir, df["feature_id"].astype(str).tolist(), treated)
        if source_state_metadata.get("status") != "observed":
            source_states = provenance.measurement_state_from_frame(df, treated)
    if missing_value_policy not in {"error", "mzmine_not_detected_zero"}:
        raise ValueError("missing_value_policy must be error or mzmine_not_detected_zero")
    absence_records = []
    if missing_value_policy == "mzmine_not_detected_zero":
        # MZmine FeatureStatus.UNKNOWN = Peak was not found. This is an explicit
        # export interpretation, not a generic NaN imputer or an author-reported step.
        # 显式 measurement_states 优先；否则回退到原生 datafile:*:feature_state 列。
        explicit_states = None
        state_source = "native_datafile_feature_state_columns"
        if measurement_states is not None:
            explicit_states = _normalize_states(
                measurement_states, df["feature_id"].astype(str).tolist(), treated
            )
            state_source = "explicit_measurement_states"
        for column in treated:
            if explicit_states is not None:
                unknown = (explicit_states[column].to_numpy() == "unknown")
                absent = df[column].isna().to_numpy() & unknown
            else:
                states = [c for c in df if c.startswith("datafile:") and c.endswith(":feature_state")
                          and sample_name(c.split(":", 2)[1]) == column]
                if len(states) != 1:
                    if df[column].isna().any():
                        raise ValueError(f"Cannot encode missing {column}: unique MZmine feature_state evidence required")
                    continue
                absent = (df[column].isna() & df[states[0]].astype(str).str.upper().eq("UNKNOWN")).to_numpy()
            for feature_id in df.loc[absent, "feature_id"]:
                absence_records.append({"feature_id": str(feature_id), "sample": column,
                                        "source_state": "UNKNOWN", "encoded_value": 0,
                                        "state_source": state_source})
            df.loc[absent, column] = 0.0
        pd.DataFrame(absence_records, columns=["feature_id", "sample", "source_state", "encoded_value",
                                               "state_source"]).to_csv(
            os.path.join(output_dir, "not_detected_encoding.csv"), index=False)
    problem_cols = [
        c for c in treated
        if not np.isfinite(df[c].to_numpy(dtype=float)).all()
    ]
    if problem_cols:
        raise ValueError(
            "SI 前处理不做缺失值填补；参与运算的 sample/QC 列含缺失(NaN)/无限值(Inf)，明确拒绝。"
            f"问题样本列: {problem_cols}。请先由 Agent 明确选择缺失值处理方式。"
        )

    df[treated] = df[treated].to_numpy(dtype=float) - float(background_subtract)
    negative_count = int((df[treated] < 0).to_numpy().sum())
    if negative_to_zero:
        df[treated] = df[treated].clip(lower=0.0)

    all_zero_mask = (df[treated] == 0).all(axis=1)
    n_all_zero = int(all_zero_mask.sum())
    if drop_all_zero_features:
        decisions.exclude(df[all_zero_mask], "all_zero_after_background_subtraction")
        df = df.loc[~all_zero_mask].copy()
    else:
        n_all_zero = 0

    qc_zero_ratio = (df[qc_keep] == 0).sum(axis=1) / len(qc_keep)
    metrics = {
        str(fid): {"qc_zero_ratio": round(float(ratio), 6)}
        for fid, ratio in zip(df["feature_id"], qc_zero_ratio)
    }
    qc_excluded_mask = qc_zero_ratio >= qc_zero_ratio_max  # 严格小于才保留
    n_qc_excluded = int(qc_excluded_mask.sum())
    decisions.exclude(
        df[qc_excluded_mask], f"qc_zero_ratio_not_below_{qc_zero_ratio_max:g}"
    )
    df = df.loc[~qc_excluded_mask].copy()

    native_blank_cols = [
        c for c in df.columns
        if c.startswith("datafile:") and sample_name(c.split(":", 2)[1]) in blank_cols
    ]
    df = df.drop(columns=blank_cols + native_blank_cols)
    # Export the canonical quantitative matrix. Native optional annotations
    # (e.g. fwhm, asymmetry, MS2 distance) legitimately contain blanks and remain
    # in the untouched input, not in the no-missing-intensities output contract.
    df = df[["feature_id", "mz", "rt_med", *treated]].copy()
    output_columns = list(df.columns)

    df.to_csv(result_csv, index=False)
    provenance.write_measurement_provenance(
        df, treated, output_dir, source_path=result_csv, parent_dir=input_dir,
        states=source_states, kind="statistics_input",
        operations={"op": "fixed_background_qc", "background_subtract": background_subtract,
                    "negative_to_zero": negative_to_zero, "drop_all_zero_features": drop_all_zero_features,
                    "qc_zero_ratio_max": qc_zero_ratio_max, "qc_comparison": "<",
                    "impute_missing": False, "missing_value_policy": missing_value_policy,
                    "not_detected_cells_encoded": len(absence_records),
                    "quantity": "background-subtracted intensity"},
    )
    decisions.to_frame(metrics).to_csv(decisions_csv, index=False)
    import json
    with open(os.path.join(output_dir, "preprocessing_method_audit.json"), "w", encoding="utf-8") as handle:
        json.dump({"tool": "feature_filtering_and_missing_value_imputation_knn",
                   "preprocessing_mode": "fixed_background_qc", "background_subtract": background_subtract,
                   "negative_to_zero": negative_to_zero, "drop_all_zero_features": drop_all_zero_features,
                   "qc_zero_ratio_max": qc_zero_ratio_max, "qc_comparison": "<", "impute_missing": False,
                   "missing_value_policy": missing_value_policy, "not_detected_cells_encoded": len(absence_records),
                   "state_source": (state_source if missing_value_policy == "mzmine_not_detected_zero" else "not_applicable"),
                   "input_features": n_before, "output_features": len(df),
                   "input_table": _discover_input_file(input_dir),
                   "output_schema": "feature_id,mz,rt_med and sample/QC intensities; optional native annotations retained in input",
                   "sample_columns": treated, "blank_columns_excluded": blank_cols,
                   "implementation_repair": "sample columns mapped by metadata; data1.csv/data.csv handoff uses this output"},
                  handle, ensure_ascii=False, indent=2)
    elapsed = time.perf_counter() - t0

    summary_lines = [
        "LC-MS SI 前处理摘要（不填补）",
        f"Explicit missing value policy: {missing_value_policy}; not-detected cells encoded: {len(absence_records)}",
        "MZmine UNKNOWN-to-zero is an explicit export interpretation, not an author-reported SI step.",
        "=" * 40,
        "依据: 论文 SI Section 4（DOI 10.1016/j.fochx.2026.103843）",
        f"样本列映射列: {sample_col}；角色列: {role_col}",
        f"Biological/sample 样本: {len(sample_keep)} {sample_keep}",
        f"QC 样本: {len(qc_keep)} {qc_keep}",
        f"Blank 样本（排除，不参与背景/QC 过滤）: {len(blank_cols)} {blank_cols}",
        f"输入特征数: {n_before}",
        f"固定背景扣除: {background_subtract:g}（样本+QC）",
        f"negative_to_zero: {negative_to_zero}（扣除后负值数: {negative_count}）",
        f"drop_all_zero_features: {drop_all_zero_features}（删除全零特征数: {n_all_zero}）",
        f"QC 零值比例阈值: 严格 < {qc_zero_ratio_max:g}（删除特征数: {n_qc_excluded}）",
        "Imputation: none（SI 前处理不做填补；NA/Inf 输入被明确拒绝）",
        f"输出特征数: {df.shape[0]}",
        f"输出列: {output_columns}",
        f"逐 feature 决策: {decisions_csv}",
        f"Elapsed seconds: {elapsed:.2f}",
        f"Final output: {result_csv}",
    ]
    excluded_summary = _flatten_reasons(decisions)
    if excluded_summary:
        summary_lines.append("Exclusion reasons:")
        summary_lines.extend(f"  - {line}" for line in excluded_summary)
    with open(summary_txt, "w") as f:
        f.write("\n".join(summary_lines))

    print(f"✅ SI 前处理完成:\n   {result_csv}")
