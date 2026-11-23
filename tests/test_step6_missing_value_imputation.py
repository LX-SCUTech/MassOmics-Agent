"""step6 缺失值填补工具单元测试：KNN / missForest / BPCA。

覆盖公共契约（输入发现、输出产物、参数校验、全 NA 防御、无残留 NaN），
KNN 用纯 numpy/pandas 合成数据；missForest / BPCA 依赖 R（integration 标记，
环境无 Rscript 时自动 skip）。

对应工具:
  - feature_filtering_and_missing_value_imputation_KNN_impl（sklearn KNNImputer）
  - missing_value_imputation_missforest_impl（R missForest）
  - missing_value_imputation_bpca_impl（R pcaMethods BPCA）

实现定位: src/tools/step6_missing_value_imputation.py
"""

import numpy as np
import pandas as pd
import pytest

from src.tools.step6_missing_value_imputation import (
    feature_filtering_and_missing_value_imputation_KNN_impl,
    fit_feature_preprocessor,
    missing_value_imputation_bpca_impl,
    missing_value_imputation_missforest_impl,
    transform_feature_preprocessor,
)

_COLS = ["feature_id", "mz", "rt_med", "sample1", "sample2", "sample3", "sample4"]


def _write_table(path, rows):
    pd.DataFrame(rows, columns=_COLS).to_csv(path, index=False)


def _make_input_dir(tmp_path, n=12, missing_frac=0.2, seed=0, all_na_col=None):
    """构造带缺失的特征表输入目录，返回 input_dir。"""
    rng = np.random.default_rng(seed)
    n_samples = len(_COLS) - 3
    base = rng.lognormal(mean=8.0, sigma=1.0, size=(n, n_samples))
    mask = rng.random((n, n_samples)) < missing_frac
    X = np.where(mask, np.nan, base)
    rows = []
    for i in range(n):
        row = {
            "feature_id": f"F{i+1}",
            "mz": round(100.0 + i * 5.1, 3),
            "rt_med": round(50.0 + i * 7.3, 2),
        }
        for j, c in enumerate(_COLS[3:]):
            row[c] = X[i, j]
        rows.append(row)
    if all_na_col is not None:
        for row in rows:
            row[all_na_col] = np.nan
    in_dir = tmp_path / "in"
    in_dir.mkdir(exist_ok=True)
    _write_table(in_dir / "feature_table.csv", rows)
    return in_dir


def _sample_cols(df):
    return [c for c in df.columns if c not in ("feature_id", "mz", "rt_med")]


# ---------- KNN ----------


def test_knn_smoke(tmp_path):
    in_dir = _make_input_dir(tmp_path)
    out_dir = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out_dir), min_presence=0.0, min_intensity=0.0, n_neighbors=3
    )
    result = pd.read_csv(out_dir / "feature_table_filtered_imputed.csv")
    assert result.shape[0] == 12
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    summary = (out_dir / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "KNN neighbors: 3" in summary
    assert "Missing values imputed: " in summary
    assert "Reference: Troyanskaya et al. 2001" in summary


def test_knn_weights_distance_and_scale(tmp_path):
    in_dir = _make_input_dir(tmp_path)
    out_dir = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out_dir), min_presence=0.0, min_intensity=0.0,
        n_neighbors=3, weights="distance", scale=True,
    )
    result = pd.read_csv(out_dir / "feature_table_filtered_imputed.csv")
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    summary = (out_dir / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "KNN weights: distance" in summary
    assert "Standardized before imputation: True" in summary


def test_knn_all_na_column_kept_and_recorded(tmp_path):
    in_dir = _make_input_dir(tmp_path, all_na_col="sample3")
    out_dir = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out_dir), all_na_policy="zero", min_presence=0.0, min_intensity=0.0, n_neighbors=3
    )
    result = pd.read_csv(out_dir / "feature_table_filtered_imputed.csv")
    # sklearn 默认会静默丢弃全 NA 列；防御逻辑保证列数不变
    assert len(_sample_cols(result)) == 4
    assert result["sample3"].isna().sum() == 0
    summary = (out_dir / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "All-NA columns: 1" in summary
    assert "all_na_policy: zero" in summary


@pytest.mark.parametrize("kwargs", [
    {"n_neighbors": 0},
    {"n_neighbors": -1},
    {"weights": "bad"},
    {"metric": "euclidean"},
])
def test_knn_invalid_params(tmp_path, kwargs):
    in_dir = _make_input_dir(tmp_path)
    with pytest.raises(ValueError):
        feature_filtering_and_missing_value_imputation_KNN_impl(
            str(in_dir), str(tmp_path / "out"), min_presence=0.0, min_intensity=0.0, **kwargs
        )


def test_knn_large_neighbors_uses_available_donors(tmp_path):
    in_dir = _make_input_dir(tmp_path, n=5)
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(tmp_path / "out"), min_presence=0.0, min_intensity=0.0, n_neighbors=10
    )
    result = pd.read_csv(tmp_path / "out" / "feature_table_filtered_imputed.csv")
    assert np.isfinite(result[_sample_cols(result)].to_numpy()).all()


def test_knn_uses_neighbouring_samples_and_preserves_observations(tmp_path):
    source = tmp_path / "feature_table.csv"
    frame = pd.DataFrame({
        "feature_id": ["anchor", "target", "unobserved"],
        "mz": [100., 200., 300.], "rt_med": [1., 2., 3.],
        "s1": [0., 10., np.nan], "s2": [1., np.nan, np.nan],
        "s3": [100., 1000., np.nan],
    })
    frame.to_csv(source, index=False)
    output = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(source), str(output), n_neighbors=1,
        presence_filter=False, intensity_filter=False,
    )
    result = pd.read_csv(output / "feature_table_filtered_imputed.csv").set_index("feature_id")
    assert result.index.tolist() == ["anchor", "target"]
    assert result.loc["target", "s2"] == 10.
    for feature in result.index:
        for sample in ("s1", "s2", "s3"):
            observed = frame.set_index("feature_id").loc[feature, sample]
            if np.isfinite(observed):
                assert result.loc[feature, sample] == observed
    decisions = pd.read_csv(output / "feature_filtering_and_missing_value_imputation_feature_decisions.csv")
    assert decisions.set_index("feature_id").loc["unobserved", "reason"] == "all_biological_samples_missing"


def test_knn_filtering_drops_sparse_features(tmp_path):
    """80% 规则：整行缺失率高的特征应被过滤掉。"""
    rows = []
    for i in range(8):
        row = {"feature_id": f"F{i+1}", "mz": 100.0 + i, "rt_med": 10.0 + i}
        vals = [1000.0 + i * 10] * 4
        if i == 0:  # 第 1 行只出现 1/4 样本 → 被 80% 规则过滤
            vals = [np.nan, np.nan, np.nan, 1000.0]
        for j, c in enumerate(_COLS[3:]):
            row[c] = vals[j]
        rows.append(row)
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    _write_table(in_dir / "feature_table.csv", rows)
    out_dir = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out_dir), min_presence=0.8, min_intensity=0.0, n_neighbors=2
    )
    result = pd.read_csv(out_dir / "feature_table_filtered_imputed.csv")
    assert "F1" not in result["feature_id"].tolist()
    assert result.shape[0] == 7


def test_knn_roles_filter_background_before_imputation_and_exclude_blanks(tmp_path):
    from src.table_contracts import normalize_feature_table

    input_csv = tmp_path / "feature_table.csv"
    pd.DataFrame({
        "feature_id": ["keep", "background", "boundary", "sparse", "low"],
        "mz": [100., 101., 102., 103., 104.], "rt_med": [1.] * 5,
        "bio1": [100., 100., 100., 100., 4.],
        "bio2": [100., 100., 100., np.nan, 4.],
        "qc1": [np.nan, 300., 100., 100., 100000.],
        "blank1": [0., 80., 50., 0., 0.],
        "blank2": [np.nan, np.nan, 50., 0., 0.],
        "datafile:blank1.mzML:rt": [1.] * 5,
    }).to_csv(input_csv, index=False)
    metadata_csv = tmp_path / "metadata.csv"
    pd.DataFrame({
        "Sample": ["bio1.raw", "bio2.raw", "qc1.raw", "blank1.raw", "blank2.raw"],
        "SampleType": ["Sample", "Sample", "QC", "Blank", "Blank"],
    }).to_csv(metadata_csv, index=False)
    output = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(output), metadata_csv=str(metadata_csv),
        min_presence=0.8, min_intensity=10., n_neighbors=1, blank_ratio_threshold=2.)
    result, samples = normalize_feature_table(pd.read_csv(output / "feature_table_filtered_imputed.csv"))
    assert result.feature_id.tolist() == ["keep", "boundary"]
    assert samples == ["bio1", "bio2", "qc1"]
    assert not any("blank" in c for c in result.columns)
    assert np.isfinite(result[samples].to_numpy()).all()
    summary = (output / "feature_filtering_and_missing_value_imputation_summary.txt").read_text()
    assert "Biological samples: 2" in summary
    assert "Blank samples: 2" in summary
    assert "Background ratio threshold: 2" in summary
    assert "Blank columns excluded" in summary


def test_knn_metadata_without_roles_preserves_default_behavior(tmp_path):
    in_dir = _make_input_dir(tmp_path)
    metadata_csv = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": _COLS[3:], "Group": ["A"] * 4}).to_csv(metadata_csv, index=False)
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(tmp_path / "out"), metadata_csv=str(metadata_csv),
        min_presence=0., min_intensity=0., n_neighbors=3)
    result = pd.read_csv(tmp_path / "out" / "feature_table_filtered_imputed.csv")
    assert len(result) == 12
    assert set(_COLS[3:]) <= set(result.columns)


# ---------- missForest / BPCA（R 依赖） ----------

def test_knn_auto_neighbors_records_label_free_selection(tmp_path):
    source = _make_input_dir(tmp_path, missing_frac=0.0)
    out = tmp_path / "auto"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(source), str(out), min_presence=0., min_intensity=0., auto_neighbors=True)
    audit = pd.read_csv(out / "knn_neighbor_selection.csv")
    assert audit.n_neighbors.tolist() == [1, 2, 3]
    assert audit.normalized_mse.ge(0).all()
    original = pd.read_csv(source / "feature_table.csv")
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    np.testing.assert_allclose(result[_COLS[3:]], original[_COLS[3:]])
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text()
    best = audit.sort_values(["normalized_mse", "n_neighbors"]).iloc[0].n_neighbors
    assert f"KNN neighbors: {int(best)}" in summary


def _rscript_or_skip():
    from src.tools._shared import _get_rscript

    try:
        return _get_rscript()
    except FileNotFoundError as e:
        pytest.skip(f"Rscript unavailable: {e}")


@pytest.mark.integration
def test_missforest_smoke(tmp_path):
    _rscript_or_skip()
    in_dir = _make_input_dir(tmp_path, n=12, missing_frac=0.2)
    out_dir = tmp_path / "out"
    missing_value_imputation_missforest_impl(
        str(in_dir), str(out_dir), maxiter=2, ntree=5, seed=1
    )
    result = pd.read_csv(out_dir / "missing_value_imputation_missforest_result.csv")
    assert result.shape[0] == 12
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    summary = (out_dir / "missing_value_imputation_missforest_summary.txt").read_text(encoding="utf-8")
    assert "OOB error (NRMSE):" in summary
    assert "Reference: Stekhoven & Bühlmann 2012" in summary


@pytest.mark.integration
def test_bpca_smoke(tmp_path):
    _rscript_or_skip()
    in_dir = _make_input_dir(tmp_path, n=12, missing_frac=0.2)
    out_dir = tmp_path / "out"
    missing_value_imputation_bpca_impl(
        str(in_dir), str(out_dir), n_components=2, max_steps=20, threshold=1e-4, seed=1
    )
    result = pd.read_csv(out_dir / "missing_value_imputation_bpca_result.csv")
    assert result.shape[0] == 12
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    summary = (out_dir / "missing_value_imputation_bpca_summary.txt").read_text(encoding="utf-8")
    assert "Components actually used:" in summary
    assert "Reference: Oba et al. 2003" in summary


@pytest.mark.integration
def test_r_methods_invalid_params(tmp_path):
    _rscript_or_skip()
    in_dir = _make_input_dir(tmp_path, n=12)
    with pytest.raises(ValueError):
        missing_value_imputation_missforest_impl(str(in_dir), str(tmp_path / "o1"), maxiter=0)
    with pytest.raises(ValueError):
        missing_value_imputation_bpca_impl(str(in_dir), str(tmp_path / "o2"), max_steps=0)
    with pytest.raises(ValueError):
        missing_value_imputation_bpca_impl(str(in_dir), str(tmp_path / "o3"), threshold=-1)


def test_knn_keep_empty_features_param(tmp_path):
    """keep_empty_features 参数可显式关闭（官方默认 False），结果仍无残留 NaN。"""
    in_dir = _make_input_dir(tmp_path, all_na_col="sample3")
    out_dir = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out_dir), all_na_policy="zero", min_presence=0.0, min_intensity=0.0,
        n_neighbors=3, keep_empty_features=False,
    )
    result = pd.read_csv(out_dir / "feature_table_filtered_imputed.csv")
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    summary = (out_dir / "feature_filtering_and_missing_value_imputation_summary.txt").read_text(encoding="utf-8")
    assert "KNN keep_empty_features: False" in summary


@pytest.mark.integration
def test_missforest_variablewise_oob(tmp_path):
    _rscript_or_skip()
    in_dir = _make_input_dir(tmp_path, n=12, missing_frac=0.2)
    out_dir = tmp_path / "out"
    missing_value_imputation_missforest_impl(
        str(in_dir), str(out_dir), maxiter=2, ntree=5, seed=1, variablewise=True
    )
    summary = (out_dir / "missing_value_imputation_missforest_summary.txt").read_text(encoding="utf-8")
    per_col = [ln for ln in summary.splitlines() if ln.startswith("OOB error per column")]
    assert len(per_col) == 1
    assert len(per_col[0].split(":")[1].split(",")) == len(_COLS) - 3  # 逐列 OOB 向量


@pytest.mark.integration
def test_bpca_outputs_scores_loadings(tmp_path):
    _rscript_or_skip()
    in_dir = _make_input_dir(tmp_path, n=12, missing_frac=0.2)
    out_dir = tmp_path / "out"
    missing_value_imputation_bpca_impl(
        str(in_dir), str(out_dir), n_components=2, max_steps=20, threshold=1e-4, seed=1
    )
    scores = pd.read_csv(out_dir / "missing_value_imputation_bpca_scores.csv", index_col=0)
    loadings = pd.read_csv(out_dir / "missing_value_imputation_bpca_loadings.csv", index_col=0)
    assert scores.shape == (12, 2)   # 特征数 × nPcs
    assert loadings.shape == (4, 2)  # 样本数 × nPcs
    assert list(loadings.index) == _COLS[3:]  # loadings 行名为样本名
    summary = (out_dir / "missing_value_imputation_bpca_summary.txt").read_text(encoding="utf-8")
    assert "Scores output:" in summary and "Loadings output:" in summary


# ===================== 测量状态 basis（D1/T3） =====================

def _states(tmp_path, name, feature_ids, sample_cols, values):
    frame = pd.DataFrame(values, index=feature_ids, columns=sample_cols)
    frame.index.name = "feature_id"
    path = tmp_path / name
    frame.to_csv(path)
    return pd.read_csv(path, index_col=0)


def test_knn_presence_basis_detected_uses_states(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    pd.DataFrame({
        "feature_id": ["F_detected", "F_gap", "F_mixed", "F_unknown"],
        "mz": [100., 101., 102., 103.], "rt_med": [1., 2., 3., 4.],
        "s1": [100., 100., 100., 100.], "s2": [110., 110., 110., 110.],
        "s3": [120., 120., 120., 120.], "s4": [130., 130., 130., 130.],
    }).to_csv(input_csv, index=False)
    ids = ["F_detected", "F_gap", "F_mixed", "F_unknown"]
    cols = ["s1", "s2", "s3", "s4"]
    states = _states(tmp_path, "states.csv", ids, cols, [
        ["detected", "detected", "detected", "detected"],
        ["gap_filled", "gap_filled", "gap_filled", "gap_filled"],
        ["detected", "detected", "gap_filled", "unknown"],
        ["unknown", "unknown", "unknown", "unknown"],
    ])

    legacy_out = tmp_path / "legacy"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(legacy_out), presence_filter=True, intensity_filter=False,
        min_presence=0.75, n_neighbors=2, all_na_policy="keep",
    )
    legacy = pd.read_csv(legacy_out / "feature_table_filtered_imputed.csv")
    assert legacy["feature_id"].tolist() == ids  # legacy finite 不区分状态
    legacy_summary = (legacy_out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text()
    assert "Presence basis: legacy_finite" in legacy_summary
    assert "LIMITATION: legacy_finite" in legacy_summary

    detected_out = tmp_path / "detected"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(detected_out), presence_filter=True, intensity_filter=False,
        min_presence=0.75, n_neighbors=2, all_na_policy="keep",
        presence_basis="detected", measurement_states=states,
    )
    detected = pd.read_csv(detected_out / "feature_table_filtered_imputed.csv")
    assert detected["feature_id"].tolist() == ["F_detected"]
    # 原 finite 值不被 imputer 改写
    assert detected.loc[0, "s1"] == 100.0

    gap_out = tmp_path / "gap"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(gap_out), presence_filter=True, intensity_filter=False,
        min_presence=0.75, n_neighbors=2, all_na_policy="keep",
        presence_basis="detected_or_gapfilled", measurement_states=states,
    )
    gap = pd.read_csv(gap_out / "feature_table_filtered_imputed.csv")
    assert gap["feature_id"].tolist() == ["F_detected", "F_gap", "F_mixed"]


def test_knn_measurement_states_reject_unknown_token(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    pd.DataFrame({
        "feature_id": ["F1", "F2"], "mz": [100., 101.], "rt_med": [1., 2.],
        "s1": [100., 100.], "s2": [100., 100.],
    }).to_csv(input_csv, index=False)
    bad = pd.DataFrame([["detected", "maybe"], ["detected", "detected"]],
                       index=["F1", "F2"], columns=["s1", "s2"])
    with pytest.raises(ValueError, match="未知状态"):
        feature_filtering_and_missing_value_imputation_KNN_impl(
            str(input_csv), str(tmp_path / "out"), presence_filter=False, intensity_filter=False,
            presence_basis="detected", measurement_states=bad,
        )


def test_knn_legacy_default_numeric_unchanged(tmp_path):
    in_dir = _make_input_dir(tmp_path, seed=3)
    kwargs = dict(min_presence=0.0, min_intensity=0.0, n_neighbors=3)
    default_out = tmp_path / "default"
    explicit_out = tmp_path / "explicit"
    feature_filtering_and_missing_value_imputation_KNN_impl(str(in_dir), str(default_out), **kwargs)
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(explicit_out), presence_basis="legacy_finite",
        qc_measurement_basis="legacy_finite", **kwargs,
    )
    a = pd.read_csv(default_out / "feature_table_filtered_imputed.csv")
    b = pd.read_csv(explicit_out / "feature_table_filtered_imputed.csv")
    pd.testing.assert_frame_equal(a, b)


def test_knn_writes_preimputation_view_and_events(tmp_path):
    in_dir = _make_input_dir(tmp_path, n=8, missing_frac=0.3, seed=5)
    out = tmp_path / "out"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(in_dir), str(out), min_presence=0.0, min_intensity=0.0, n_neighbors=3,
    )
    pre = pd.read_csv(out / "_provenance" / "feature_table_filtered_preimputation.csv")
    result = pd.read_csv(out / "feature_table_filtered_imputed.csv")
    assert pre[_sample_cols(pre)].isna().sum().sum() > 0
    assert result[_sample_cols(result)].isna().sum().sum() == 0
    pre_idx, res_idx = pre.set_index("feature_id"), result.set_index("feature_id")
    for fid in pre_idx.index:
        for col in _sample_cols(pre):
            value = pre_idx.loc[fid, col]
            if np.isfinite(value):
                assert np.isclose(res_idx.loc[fid, col], value)
    summary = (out / "feature_filtering_and_missing_value_imputation_summary.txt").read_text()
    assert "Pre-imputation matrix view:" in summary
    assert "Imputation events (cells actually changed):" in summary


def test_knn_qc_detection_basis_uses_measurement_states(tmp_path):
    input_csv = tmp_path / "feature_table.csv"
    pd.DataFrame({
        "feature_id": ["keep", "gap_in_qc"], "mz": [100., 101.], "rt_med": [1., 2.],
        "bio1": [100., 100.], "bio2": [100., 100.],
        "qc1": [100., 100.], "qc2": [100., 100.],
    }).to_csv(input_csv, index=False)
    metadata_csv = tmp_path / "metadata.csv"
    pd.DataFrame({
        "Sample": ["bio1", "bio2", "qc1", "qc2"],
        "SampleType": ["Sample", "Sample", "QC", "QC"],
    }).to_csv(metadata_csv, index=False)
    states = pd.DataFrame([
        ["detected", "detected", "detected", "detected"],
        ["detected", "detected", "detected", "gap_filled"],
    ], index=["keep", "gap_in_qc"], columns=["bio1", "bio2", "qc1", "qc2"])
    common = dict(
        metadata_csv=str(metadata_csv), presence_filter=False, intensity_filter=False,
        background_ratio_filter=False, qc_detection_min=1.0, n_neighbors=2, all_na_policy="keep",
    )
    legacy_out = tmp_path / "legacy"
    feature_filtering_and_missing_value_imputation_KNN_impl(str(input_csv), str(legacy_out), **common)
    legacy = pd.read_csv(legacy_out / "feature_table_filtered_imputed.csv")
    assert set(legacy["feature_id"]) == {"keep", "gap_in_qc"}

    detected_out = tmp_path / "detected"
    feature_filtering_and_missing_value_imputation_KNN_impl(
        str(input_csv), str(detected_out), qc_measurement_basis="detected",
        measurement_states=states, **common,
    )
    detected = pd.read_csv(detected_out / "feature_table_filtered_imputed.csv")
    assert detected["feature_id"].tolist() == ["keep"]


# ===================== 纯 fit / transform（供 T4 fold 验证） =====================

def _fit_fixture():
    train = pd.DataFrame({
        "feature_id": ["F1", "F2", "F3"], "mz": [100., 101., 102.], "rt_med": [1., 2., 3.],
        "t1": [10., 20., 30.], "t2": [11., 22., 33.], "t3": [12., 24., 36.],
    })
    return train


def test_fit_transform_does_not_use_test_samples_as_donors():
    train = _fit_fixture()
    fitted = fit_feature_preprocessor(
        train, ["t1", "t2", "t3"],
        config=dict(presence_filter=False, intensity_filter=False, n_neighbors=1),
    )
    assert fitted["donor_samples"] == ["t1", "t2", "t3"]
    test = pd.DataFrame({
        "feature_id": ["F1", "F2", "F3"], "mz": [100., 101., 102.], "rt_med": [1., 2., 3.],
        "x1": [np.nan, 200., 300.], "x2": [13., 26., 39.],
    })
    out, audit = transform_feature_preprocessor(fitted, test, ["x1", "x2"])
    assert audit["test_samples_used_as_donors"] == []
    assert audit["donor_samples"] == ["t1", "t2", "t3"]
    imputed = out.set_index("feature_id").loc["F1", "x1"]
    assert np.isclose(imputed, 12.0)  # 最近训练 donor t3

    # 扰动测试样本 x2 不改变 x1 的填补值（测试样本互不充当 donor）
    perturbed = test.copy()
    perturbed.loc[perturbed["feature_id"].isin(["F2", "F3"]), "x2"] = 1e9
    out2, _ = transform_feature_preprocessor(fitted, perturbed, ["x1", "x2"])
    assert np.isclose(out2.set_index("feature_id").loc["F1", "x1"], imputed)


def test_transform_preserves_finite_values_and_frozen_features():
    train = _fit_fixture()
    fitted = fit_feature_preprocessor(
        train, ["t1", "t2", "t3"],
        config=dict(presence_filter=False, intensity_filter=False, n_neighbors=1),
    )
    test = pd.DataFrame({
        "feature_id": ["F1", "F2", "F4"], "mz": [100., 101., 104.], "rt_med": [1., 2., 4.],
        "x1": [7.0, np.nan, 5.0], "x2": [13., 26., 39.],
    })
    out, audit = transform_feature_preprocessor(fitted, test, ["x1", "x2"])
    assert out["feature_id"].tolist() == ["F1", "F2"]
    assert audit["missing_features"] == ["F3"]
    # 已观测 finite 原值保持不变
    assert out.set_index("feature_id").loc["F1", "x1"] == 7.0


def test_fit_detected_basis_requires_states():
    train = _fit_fixture()
    with pytest.raises(RuntimeError, match="states"):
        fit_feature_preprocessor(
            train, ["t1", "t2", "t3"], config=dict(presence_basis="detected"),
        )


def test_fit_rejects_unknown_config_key():
    train = _fit_fixture()
    with pytest.raises(ValueError, match="未知 preprocessor config"):
        fit_feature_preprocessor(train, ["t1", "t2", "t3"], config=dict(not_a_param=1))

