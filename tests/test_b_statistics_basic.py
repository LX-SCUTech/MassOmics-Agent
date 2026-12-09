"""P05 独立单变量（univariate）与无监督（unsupervised）方法的行为测试。

覆盖：
- 数值真实：Welch / Mann–Whitney / one-way ANOVA / Kruskal–Wallis 与 scipy 原生参考一致；
- BH-FDR 复用 canonical 实现，对全背景（全部特征）校正；
- 组数/对比方向：两组只收 2 组、多组只收 >=3 组，不静默改检验；
- 不重复处理：输入矩阵原样使用（不 log、不标度），只读拷贝不被修改；
- PCA 独立执行：不调用 PLS/PLS-DA 或综合统计入口；scaled 视图不重复标度；
- 常数特征 / 无效设计 / 非有限值负向用例。

所有数据为固定小矩阵，无需随机种子。
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sp_stats

import src.tools.step8_statistical_analysis as s8
from src.tools.statistics.univariate.multi_group import run_multi_group_test
from src.tools.statistics.univariate.two_group import run_two_group_test
from src.tools.statistics.unsupervised.hca import run_hca
from src.tools.statistics.unsupervised.pca import run_pca

NS = "test:ns"
CID = "A_vs_B"


# ---------------------------------------------------------------- helpers

def _two_group_data():
    # samples x features（样本为行）
    values = np.array([
        [10.0, 1.0, 5.0],
        [11.0, 2.0, 5.2],
        [9.5, 3.0, 4.9],
        [10.5, 4.0, 5.1],
        [20.0, 5.0, 5.0],
        [22.0, 6.0, 5.3],
        [19.0, 7.0, 4.8],
        [21.0, 8.0, 5.0],
    ])
    rows = ["A"] * 4 + ["B"] * 4
    features = ["F1", "F2", "F3"]
    samples = [f"S{i + 1}" for i in range(values.shape[0])]
    return values, features, samples, rows


def _multi_group_data():
    values = np.array([
        [1.0, 10.0, 5.0],
        [1.2, 10.5, 5.1],
        [0.9, 9.7, 5.2],
        [5.0, 11.0, 5.0],
        [5.3, 10.8, 5.1],
        [4.8, 11.2, 4.9],
        [9.0, 20.0, 5.0],
        [9.4, 19.5, 5.1],
        [8.7, 20.5, 4.9],
        [13.0, 30.0, 5.0],
        [12.6, 30.5, 5.1],
        [13.2, 29.5, 4.9],
    ])
    rows = ["A"] * 3 + ["B"] * 3 + ["C"] * 3 + ["D"] * 3
    features = ["F1", "F2", "F3"]
    samples = [f"S{i + 1}" for i in range(values.shape[0])]
    return values, features, samples, rows


def _run_two(values, rows, method="welch_t", **kwargs):
    features = [f"F{i + 1}" for i in range(values.shape[1])]
    samples = [f"S{i + 1}" for i in range(values.shape[0])]
    return run_two_group_test(
        values, features, rows=rows, sample_ids=samples,
        test_method=method, feature_namespace=NS, contrast_id=CID, **kwargs,
    )


def _run_multi(values, rows, method="one_way_anova", **kwargs):
    features = [f"F{i + 1}" for i in range(values.shape[1])]
    samples = [f"S{i + 1}" for i in range(values.shape[0])]
    return run_multi_group_test(
        values, features, rows=rows, sample_ids=samples,
        test_method=method, feature_namespace=NS, contrast_id=CID, **kwargs,
    )


# ---------------------------------------------------------------- two-group numbers

def test_welch_matches_scipy_reference():
    values, features, _, rows = _two_group_data()
    table, meta = _run_two(values, rows, "welch_t")
    labels = np.asarray(rows)
    for j, fid in enumerate(features):
        ref = sp_stats.ttest_ind(values[labels == "B", j], values[labels == "A", j],
                                 equal_var=False)
        rec = table.loc[table.feature_id == fid].iloc[0]
        assert rec["test_method"] == "welch_t"
        assert rec["statistic"] == pytest.approx(ref.statistic, rel=1e-10)
        assert rec["pvalue"] == pytest.approx(ref.pvalue, rel=1e-10)
        # 方向：group1=A(control)，group2=B，差值为 mean(B)-mean(A) > 0
        expected = values[labels == "B", j].mean() - values[labels == "A", j].mean()
        assert rec["group1_mean_minus_group2_mean"] == pytest.approx(expected, rel=1e-12)
    assert meta["group1"] == "A" and meta["group2"] == "B"
    assert meta["method_family"] == "univariate_two_group_independent"
    assert meta["pls_called"] is False
    assert meta["supervised_model_called"] is False


def test_mann_whitney_matches_scipy_reference():
    values, features, _, rows = _two_group_data()
    table, meta = _run_two(values, rows, "mannwhitney_u")
    labels = np.asarray(rows)
    for j, fid in enumerate(features):
        ref = sp_stats.mannwhitneyu(values[labels == "A", j], values[labels == "B", j],
                                    alternative="two-sided")
        rec = table.loc[table.feature_id == fid].iloc[0]
        assert rec["statistic"] == pytest.approx(ref.statistic, rel=1e-10)
        assert rec["pvalue"] == pytest.approx(ref.pvalue, rel=1e-10)
        assert rec["test_method"] == "mannwhitney_u"
    assert meta["method"] == "mannwhitney_u"


def test_two_group_explicit_direction_flips_sign():
    values, _, _, rows = _two_group_data()
    forward, meta_f = _run_two(values, rows, "welch_t")
    reverse, meta_r = _run_two(values, rows, "welch_t", group1="B", group2="A")
    pd.testing.assert_series_equal(
        forward["pvalue"], reverse["pvalue"], check_names=False
    )
    assert np.allclose(forward["group1_mean_minus_group2_mean"],
                       -reverse["group1_mean_minus_group2_mean"])
    assert meta_f["group1"] == "A" and meta_r["group1"] == "B"


def test_two_group_fdr_is_bh_over_full_background():
    values, _, _, rows = _two_group_data()
    table, meta = _run_two(values, rows, "welch_t")
    expected = s8._bh_fdr(table["pvalue"].to_numpy())
    assert np.allclose(table["padj"].to_numpy(), expected, equal_nan=True)
    # 与独立手算的 BH 对齐（R p.adjust(method="fdr") 定义）。
    p = np.sort(table["pvalue"].to_numpy())
    m = len(p)
    manual = np.minimum.accumulate((p * m / np.arange(1, m + 1))[::-1])[::-1]
    manual = np.minimum(manual, 1.0)
    assert np.allclose(np.sort(table["padj"].to_numpy()), manual)
    assert meta["fdr_scope"] == "all tested features"
    assert meta["fdr_method"] == "fdr_bh"


def test_two_group_fc_is_not_proven_without_linear_view():
    values, _, _, rows = _two_group_data()
    _, meta = _run_two(values, rows, "welch_t")
    assert meta["fc_provided"] is False
    assert meta["fc_status"] == "not_proven"
    assert "not_proven" in meta["effect_sizes"]["fc"]
    _, meta_lin = _run_two(values, rows, "welch_t", linear_view=True)
    assert meta_lin["fc_status"] == "declared_provable"


# ---------------------------------------------------------------- multi-group numbers

def test_anova_matches_scipy_reference():
    values, features, _, rows = _multi_group_data()
    table, meta = _run_multi(values, rows, "one_way_anova")
    labels = np.asarray(rows)
    for j, fid in enumerate(features):
        ref = sp_stats.f_oneway(*[values[labels == g, j] for g in ("A", "B", "C", "D")])
        rec = table.loc[table.feature_id == fid].iloc[0]
        assert rec["statistic"] == pytest.approx(ref.statistic, rel=1e-10)
        assert rec["pvalue"] == pytest.approx(ref.pvalue, rel=1e-10)
    assert meta["n_groups"] == 4
    assert meta["method_family"] == "univariate_multi_group_independent"
    assert meta["pls_called"] is False


def test_kruskal_wallis_matches_scipy_reference():
    values, features, _, rows = _multi_group_data()
    table, meta = _run_multi(values, rows, "kruskal_wallis")
    labels = np.asarray(rows)
    for j, fid in enumerate(features):
        ref = sp_stats.kruskal(*[values[labels == g, j] for g in ("A", "B", "C", "D")])
        rec = table.loc[table.feature_id == fid].iloc[0]
        assert rec["statistic"] == pytest.approx(ref.statistic, rel=1e-10)
        assert rec["pvalue"] == pytest.approx(ref.pvalue, rel=1e-10)
    assert meta["method"] == "kruskal_wallis"


def test_multi_group_never_reports_directional_fc():
    values, _, _, rows = _multi_group_data()
    table, meta = _run_multi(values, rows, "one_way_anova")
    assert set(table["fc_definition"]) == {"not_applicable"}
    assert meta["fc_provided"] is False
    expected = s8._bh_fdr(table["pvalue"].to_numpy())
    assert np.allclose(table["padj"].to_numpy(), expected, equal_nan=True)


# ---------------------------------------------------------------- design negatives

def test_three_groups_rejected_by_two_group_test():
    values, _, _, _ = _multi_group_data()
    rows = ["A"] * 3 + ["B"] * 3 + ["C"] * 6
    with pytest.raises(ValueError, match="正好 2 个组"):
        _run_two(values, rows, "welch_t")


def test_two_groups_rejected_by_multi_group_test_without_fallback():
    values, _, _, rows = _two_group_data()
    with pytest.raises(ValueError, match="不会静默改用两组检验"):
        _run_multi(values, rows, "one_way_anova")


def test_single_group_rejected():
    values, _, _, _ = _two_group_data()
    with pytest.raises(ValueError, match="至少需要 2 个不同的组"):
        _run_two(values, ["A"] * values.shape[0], "welch_t")


def test_welch_requires_two_per_group():
    values = np.array([[1.0], [2.0], [3.0], [4.0]])
    rows = ["A", "B", "B", "B"]
    with pytest.raises(ValueError, match="每组至少 2 个样本"):
        _run_two(values, rows, "welch_t")


def test_unknown_test_method_rejected():
    values, _, _, rows = _two_group_data()
    with pytest.raises(ValueError, match="test_method"):
        _run_two(values, rows, "t")
    with pytest.raises(ValueError, match="test_method"):
        _run_multi(np.vstack([values, values]), rows * 2, "anova")


def test_namespace_and_contrast_required():
    values, rows = np.array([[1.0], [2.0], [3.0], [4.0]]), ["A", "A", "B", "B"]
    with pytest.raises(ValueError, match="feature_namespace"):
        run_two_group_test(values, ["F1"], rows=rows, feature_namespace=" ",
                           contrast_id=CID)
    with pytest.raises(ValueError, match="contrast_id"):
        run_two_group_test(values, ["F1"], rows=rows, feature_namespace=NS,
                           contrast_id="")


def test_nonfinite_values_rejected_not_imputed():
    values, _, _, rows = _two_group_data()
    broken = values.copy()
    broken[2, 1] = np.nan
    with pytest.raises(ValueError, match="缺失或非有限值"):
        _run_two(broken, rows, "welch_t")
    with pytest.raises(ValueError, match="缺失或非有限值"):
        _run_multi(np.vstack([broken, broken]), rows * 2, "one_way_anova")


def test_shape_mismatch_rejected():
    values, _, _, rows = _two_group_data()
    with pytest.raises(ValueError, match="行数"):
        run_two_group_test(values, ["F1", "F2", "F3"], rows=rows[:-1],
                           feature_namespace=NS, contrast_id=CID)
    with pytest.raises(ValueError, match="列数"):
        run_two_group_test(values, ["F1"], rows=rows, feature_namespace=NS,
                           contrast_id=CID)


# ---------------------------------------------------------------- no double transform

def test_univariate_does_not_transform_or_mutate_input():
    values, _, _, rows = _two_group_data()
    snapshot = values.copy()
    table, meta = _run_two(values, rows, "welch_t")
    assert np.array_equal(values, snapshot)
    labels = np.asarray(rows)
    # mean_group1/2 是原输入列的算术均值（未 log、未标度）
    assert table.loc[table.feature_id == "F1", "mean_group1"].iloc[0] == pytest.approx(
        snapshot[labels == "A", 0].mean())
    assert table.loc[table.feature_id == "F1", "mean_group2"].iloc[0] == pytest.approx(
        snapshot[labels == "B", 0].mean())
    assert meta["transform_applied"].startswith("none")


def test_univariate_single_feature_statistic_equals_direct_scipy():
    # 单特征矩阵与直接 scipy 调用一致，证明没有外部变换。
    one = np.array([[3.0], [4.0], [5.0], [10.0], [11.0], [12.0]])
    rows = ["A", "A", "A", "B", "B", "B"]
    table, _ = _run_two(one, rows, "welch_t")
    ref = sp_stats.ttest_ind(one[3:].ravel(), one[:3].ravel(), equal_var=False)
    assert table["statistic"].iloc[0] == pytest.approx(ref.statistic, rel=1e-12)


# ---------------------------------------------------------------- PCA

def _pca_data():
    # 6 样本 x 4 特征，样本为行
    values = np.array([
        [1.0, 2.0, 3.0, 4.0],
        [2.0, 1.0, 4.0, 3.0],
        [5.0, 6.0, 7.0, 8.0],
        [6.0, 5.0, 8.0, 7.0],
        [9.0, 8.0, 7.0, 6.0],
        [8.0, 9.0, 6.0, 7.0],
    ])
    features = ["F1", "F2", "F3", "F4"]
    samples = [f"S{i + 1}" for i in range(values.shape[0])]
    return values, features, samples


def test_pca_scores_match_numpy_svd_reference_scaled_view():
    values, features, samples = _pca_data()
    # 已标度化视图：调用方声明已 UV 标度，这里用已标准化矩阵模拟。
    centered = (values - values.mean(axis=0)) / values.std(axis=0, ddof=1)
    out = run_pca(centered, features, sample_ids=samples, n_components=3,
                  view="scaled", scale="none", feature_namespace=NS)
    scores = out["scores"].to_numpy()
    # 参考：row-centered（特征中心化）后对样本 x 特征做 SVD
    ref_centered = centered - centered.mean(axis=0)
    u, s, _ = np.linalg.svd(ref_centered, full_matrices=False)
    ref_scores = u * s
    # 符号不可唯一确定：对每一列按符号对齐
    for k in range(scores.shape[1]):
        sign = np.sign(np.dot(scores[:, k], ref_scores[:, k])) or 1.0
        assert np.allclose(scores[:, k], sign * ref_scores[:, k], atol=1e-10)
    ratio = out["explained_variance"]["explained_variance_ratio"].to_numpy()
    assert ratio.sum() <= 1.0 + 1e-12
    assert list(out["scores"].columns) == ["PC1", "PC2", "PC3"]
    assert list(out["scores"].index) == samples
    assert list(out["loadings"].index) == features


def test_pca_does_not_call_supervised_or_composite_entrypoints(monkeypatch):
    values, features, samples = _pca_data()

    def _boom(*args, **kwargs):
        raise AssertionError("PCA must not call supervised/composite statistics")

    for name in ("_fit_plsda", "_fit_pca_unused", "statistical_analysis_sklearn_impl",
                 "statistical_analysis_mixomics_impl", "statistical_analysis_simca_impl",
                 "statistical_analysis_metax_impl", "statistical_analysis_dl_impl"):
        if hasattr(s8, name):
            monkeypatch.setattr(s8, name, _boom)
    out = run_pca(values, features, sample_ids=samples, n_components=2,
                  view="linear", scale="uv", feature_namespace=NS)
    assert out["meta"]["supervised_model_called"] is False
    assert out["meta"]["pls_called"] is False
    assert out["meta"]["n_components"] == 2


def test_pca_scaled_view_refuses_rescaling():
    values, features, samples = _pca_data()
    with pytest.raises(ValueError, match="不得再次标度"):
        run_pca(values, features, sample_ids=samples, view="scaled", scale="uv",
                feature_namespace=NS)


def test_pca_linear_uv_is_applied_once_and_recorded():
    values, features, samples = _pca_data()
    out = run_pca(values, features, sample_ids=samples, view="linear", scale="uv",
                  n_components=2, feature_namespace=NS)
    audit = out["meta"]["scaling_audit"]
    assert audit["scaling"] == "uv" and audit["center"] is True
    # 记录的均值/标准差就是原输入（不是二次标度后）的统计量
    assert np.allclose(audit["feature_means"], values.mean(axis=0))
    assert np.allclose(audit["feature_sds"], values.std(axis=0, ddof=1))
    assert np.array_equal(values, _pca_data()[0])   # 输入未被修改


def test_pca_invalid_view_and_constant_feature_uv():
    values, features, samples = _pca_data()
    with pytest.raises(ValueError, match="view"):
        run_pca(values, features, view="log2", feature_namespace=NS)
    const = values.copy()
    const[:, 3] = 7.0
    with pytest.raises(ValueError, match="零方差特征"):
        run_pca(const, features, view="linear", scale="uv", feature_namespace=NS)
    # scale="none" 时可保留常数特征（仅中心化），不伪造方差
    out = run_pca(const, features, view="linear", scale="none",
                  n_components=2, feature_namespace=NS)
    assert out["meta"]["scaling_audit"]["constant_features_excluded"] == 0


def test_pca_rejects_nonfinite_input():
    values, features, _ = _pca_data()
    broken = values.copy()
    broken[0, 0] = np.inf
    with pytest.raises(ValueError, match="缺失或非有限值"):
        run_pca(broken, features, view="scaled", scale="none", feature_namespace=NS)


# ---------------------------------------------------------------- HCA

def test_hca_recovers_obvious_three_clusters():
    # 三簇各两样本
    values = np.array([
        [1.0, 1.0], [1.2, 0.9],
        [10.0, 10.0], [10.2, 9.8],
        [20.0, 20.0], [20.1, 19.9],
    ])
    samples = ["S1", "S2", "S3", "S4", "S5", "S6"]
    features = ["F1", "F2"]
    out = run_hca(values, features, sample_ids=samples, view="scaled", scale="none",
                  feature_namespace=NS, n_clusters=3)
    labels = out["labels"].set_index("sample_id")["cluster"]
    assert labels["S1"] == labels["S2"]
    assert labels["S3"] == labels["S4"]
    assert labels["S5"] == labels["S6"]
    assert len(set(labels.values)) == 3
    assert out["meta"]["n_clusters_formed"] == 3
    assert out["meta"]["supervised_model_called"] is False
    assert out["linkage"].shape[0] == len(samples) - 1


def test_hca_scaled_view_and_cut_requirement():
    values, features, samples = _pca_data()
    with pytest.raises(ValueError, match="不得再次标度"):
        run_hca(values, features, sample_ids=samples, view="scaled", scale="uv",
                feature_namespace=NS, n_clusters=2)
    with pytest.raises(ValueError, match="只能给出一个"):
        run_hca(values, features, sample_ids=samples, view="scaled", scale="none",
                feature_namespace=NS)
    with pytest.raises(ValueError, match="只能给出一个"):
        run_hca(values, features, sample_ids=samples, view="scaled", scale="none",
                feature_namespace=NS, n_clusters=2, height=1.0)
    with pytest.raises(ValueError, match="ward"):
        run_hca(values, features, sample_ids=samples, view="scaled", scale="none",
                feature_namespace=NS, n_clusters=2, metric="cityblock")


def test_hca_constant_feature_uv_rejected():
    values, features, samples = _pca_data()
    const = values.copy()
    const[:, 0] = 3.0
    with pytest.raises(ValueError, match="零方差特征"):
        run_hca(const, features, sample_ids=samples, view="linear", scale="uv",
                feature_namespace=NS, n_clusters=2)
