"""Real model/input boundary for typed matrices and explicit statistical controls."""
import json

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from src.tools import step8_statistical_analysis as s8


def _inputs(tmp_path):
    rng = np.random.default_rng(987)
    samples = [f"S{i:02}" for i in range(18)] + ["QC1", "QC2"]
    values = rng.lognormal(5, .6, (12, len(samples)))
    values[:4, 9:18] *= 2.8
    ids = [f"F{i:03}" for i in range(12)]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "feature_id", ids)
    path = tmp_path / "matrix.csv"
    frame.to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A"] * 9 + ["B"] * 9 + ["QC"] * 2,
                  "Role": ["sample"] * 18 + ["qc"] * 2}).to_csv(metadata, index=False)
    schema = {"schema_version": 1, "orientation": "feature_by_sample",
              "feature_id_column": "feature_id", "sample_columns": samples,
              "feature_roles": dict.fromkeys(ids, "measurement"), "metadata_columns": [],
              "coordinates": None, "provenance": {"intensity_scale": "linear peak area"}}
    return path, metadata, schema, values, ids


@pytest.mark.parametrize("method,groups", [("welch_t", ["a", "b", "c"]),
    ("one_way_anova", ["a", "b"])])
def test_explicit_test_never_changes_with_group_count(method, groups):
    with pytest.raises(ValueError, match="requires"):
        s8._ropls_differential_stats(np.ones((2, len(groups))), np.asarray(groups), test_method=method)


def test_rank_test_ties_and_linear_effect():
    raw = np.array([[1., 1., 2., 3., 3., 4.], [2., 2., 4., 4., 8., 8.]])
    group = np.array(["a"] * 3 + ["b"] * 3)
    stat, p, padj, effect = s8._ropls_differential_stats(
        np.log10(raw), group, test_method="mannwhitney_u", raw=raw,
        effect_size_method="log2_mean_ratio", linear_scale=True)
    expected = stats.mannwhitneyu(np.log10(raw[0, :3]), np.log10(raw[0, 3:]),
        alternative="two-sided", method="asymptotic", use_continuity=True)
    assert p[0] == expected.pvalue
    np.testing.assert_allclose(effect, np.log2(raw[:, 3:].mean(1) / raw[:, :3].mean(1)))
    assert np.isfinite(padj).all()
    with pytest.raises(ValueError, match="proven linear"):
        s8._ropls_differential_stats(raw, group, raw=raw, effect_size_method="log2_mean_ratio")


def test_log10_does_not_impute_or_add_pseudocount():
    values = np.array([[0., 1., 2.], [-1., 4., 5.]])
    original = values.copy()
    with pytest.raises(ValueError, match="strictly positive"):
        s8._ropls_transform(values, "log10")
    np.testing.assert_array_equal(values, original)


@pytest.mark.integration
@pytest.mark.parametrize("model,transform,scale,test_method", [("oplsda", "log10", "pareto", "mannwhitney_u"),
    ("plsda", "log10", "pareto", "mannwhitney_u"), ("oplsda", "none", "center", "welch_t"),
    ("oplsda", "log2p1", "autoscale", "legacy"), ("oplsda", "none", "none", "mannwhitney_u")])
def test_real_ropls_coordinate_free_explicit_controls(tmp_path, model, transform, scale, test_method):
    path, metadata, schema, raw, ids = _inputs(tmp_path)
    output = tmp_path / "out"
    result = s8.statistical_analysis_simca_impl(
        str(path), str(output), str(metadata), model_type=model,
        input_type="quantitative_matrix", matrix_schema=schema,
        transform_method=transform, scale_method=scale, pca_sample_scope="sample_qc",
        ncomp_pca=3, n_permutations=0, test_method=test_method, use_fc_threshold=False,
        effect_size_method="log2_mean_ratio", ortho_components=1 if model == "oplsda" else 0)
    full = pd.read_csv(output / "differential_feature_table.csv").set_index("feature_id").loc[ids]
    assert "mz" not in full and "rt_med" not in full
    transformed_test = s8._ropls_transform(raw, transform)
    expected = [stats.mannwhitneyu(v[:9], v[9:18],
        alternative="two-sided", method="asymptotic", use_continuity=True).pvalue
        if test_method == "mannwhitney_u" else stats.ttest_ind(v[:9], v[9:18], equal_var=False).pvalue
        for v in transformed_test]
    np.testing.assert_allclose(full.pvalue, expected, rtol=1e-12)
    np.testing.assert_allclose(full.log2fc, np.log2(raw[:, 9:18].mean(1) / raw[:, :9].mean(1)))
    pca = pd.read_csv(output / "pca_scores.csv")
    assert len(pca) == 20 and {"QC1", "QC2"} <= set(pca["Sample"])
    scores = pd.read_csv(output / ("oplsda_scores.csv" if model == "oplsda" else "plsda_scores.csv"))
    sample_column = "sample" if model == "oplsda" else "Sample"
    assert len(scores) == 18 and not {"QC1", "QC2"} & set(scores[sample_column])
    audit = json.loads((output / "method_audit.json").read_text())
    assert audit["input_type"] == "quantitative_matrix"
    assert audit["differential_statistics"]["effective_test_method"] == ("welch_t" if test_method == "legacy" else test_method)
    assert audit["differential_statistics"]["use_fc_threshold"] is False
    assert (output / "ropls_model.rds").stat().st_size > 0
    if model == "oplsda":
        assert audit["native_crossvalI"] == 7
        assert audit["effective_crossvalI"] == 3
        assert audit["cv_folds_requested_but_not_applied"] is False
        assert audit["orthogonal_components_used"] == 1
        model_input = pd.read_csv(output / "ropls_model_input.csv").set_index("sample")
        transformed = {"none": lambda v: v, "log10": np.log10,
                       "log2p1": lambda v: np.log2(v + 1)}[transform](raw[:, :18])
        expected_model = transformed.copy()
        if scale != "none":
            expected_model -= transformed.mean(1, keepdims=True)
        if scale in {"autoscale", "pareto"}:
            divisor = transformed.std(1, ddof=1, keepdims=True)
            expected_model /= np.sqrt(divisor) if scale == "pareto" else divisor
        np.testing.assert_allclose(model_input[ids].to_numpy().T, expected_model, rtol=1e-12, atol=1e-12)


def test_three_group_anova_and_fc_contract(tmp_path):
    from src.tools.ropls_plsda import _write_full_and_subset
    groups = np.array(["a", "a", "b", "b", "c", "c"])
    values = np.array([[1., 2., 3., 4., 5., 6.], [1., 2., 2., 3., 3., 4.]])
    statistic, pvalue, _, effect = s8._ropls_differential_stats(values, groups, test_method="one_way_anova")
    expected = stats.f_oneway(values[0, :2], values[0, 2:4], values[0, 4:])
    assert pvalue[0] == expected.pvalue and statistic[0] == expected.statistic
    assert np.isnan(effect).all()
    state = dict(X=values, raw=values, bio_mask=np.ones(6, dtype=bool),
        feature_info=pd.DataFrame({"feature_id": ["a", "b"]}), levels_y=["a", "b", "c"],
        analysis_groups=groups, sample_cols=[f"S{i}" for i in range(6)])
    with pytest.raises(ValueError, match="exactly two"):
        _write_full_and_subset(str(tmp_path), state, np.ones(2), 1., False, True,
            .05, .05, .58, test_method="one_way_anova", use_fc_threshold=True)


@pytest.mark.integration
def test_legacy_opls_default_pvalues_and_effect_are_unchanged(tmp_path):
    path, metadata, _, values, ids = _inputs(tmp_path)
    frame = pd.read_csv(path)
    frame.insert(1, "mz", np.arange(len(ids)) + 100.)
    frame.insert(2, "rt_med", np.arange(len(ids)) + 30.)
    frame.to_csv(path, index=False)
    reference = tmp_path / "reference"
    reference.mkdir()
    script = s8._build_ropls_script(str(path), str(metadata), str(reference),
        1, 1, 0, 1., .05, .05, .58, True, 123)
    assert s8._run_r_script_code(script) == 0
    baseline = pd.read_csv(reference / "statistical_analysis_simca_result.csv").set_index("feature_id").sort_index()
    output = tmp_path / "result"
    s8.statistical_analysis_simca_impl(str(path), str(output), str(metadata),
        n_permutations=0, ncomp_pca=3)
    current = pd.read_csv(output / "statistical_analysis_simca_result.csv").set_index("feature_id").sort_index()
    for name in ("vip", "pvalue", "padj", "log2fc", "loading_p1", "pcorr"):
        np.testing.assert_allclose(current[name], baseline[name], rtol=1e-12, atol=1e-14)
    np.testing.assert_array_equal(current.significant, baseline.significant)


@pytest.mark.integration
def test_quantitative_entity_overrides_follow_supervised_and_selected_ids(tmp_path):
    from src.measurement_provenance import load_feature_views
    path, metadata, schema, raw, ids = _inputs(tmp_path)
    frame = pd.read_csv(path)
    frame.loc[frame.feature_id == ids[-1], frame.columns[1:]] = 5.
    frame.to_csv(path, index=False)
    schema["provenance"]["feature_entity"] = {
        "type": "unknown", "source": "unknown", "evidence_ref": "", "by_feature": {
            ids[-1]: {"type": "protein", "source": "declared", "evidence_ref": "source matrix"},
            ids[0]: {"type": "peptide", "source": "declared", "evidence_ref": "source matrix"}}}
    output = tmp_path / "out"
    s8.statistical_analysis_simca_impl(str(path), str(output), str(metadata), model_type="plsda",
        input_type="quantitative_matrix", matrix_schema=schema, n_permutations=0, ncomp_pca=3,
        use_fc_threshold=False)
    views = load_feature_views(output)
    assert views
    for view in views:
        entity = view.get("feature_entity", {})
        assert ids[-1] not in entity.get("by_feature", {})
        assert set(entity.get("by_feature", {})) <= set(view["feature_ids"])
        if ids[0] in view["feature_ids"]:
            assert entity["by_feature"][ids[0]]["type"] == "peptide"
