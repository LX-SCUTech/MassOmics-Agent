"""ropls multi-class PLS-DA backend tests.

These tests are written but **not executed** by the worker.  Unit tests exercise
the pure Python helpers (parameter contracts, metadata coverage, stratified
folds, script rendering).  The integration test at the bottom runs the real
R/ropls backend and is automatically skipped when Rscript is unavailable; it is
marked ``integration`` because it needs the real R toolchain.

Nothing here monkeypatches a fitted model: the R backend must be real ropls.
"""
import inspect
import json
import re
import shutil

import numpy as np
import pandas as pd
import pytest

import src.tools.ropls_plsda as rp


# ===================== helpers =====================

def _write_feature_table(tmp_path, X, sample_names):
    frame = pd.DataFrame({
        "feature_id": [f"F{i + 1:03d}" for i in range(X.shape[0])],
        "mz": 100.0 + np.arange(X.shape[0]),
        "rt_med": 5.0 + 0.1 * np.arange(X.shape[0]),
    })
    for j, name in enumerate(sample_names):
        frame[name] = X[:, j]
    frame.to_csv(tmp_path / "feature_table_filtered_imputed.csv", index=False)
    return frame


def _write_metadata(tmp_path, samples, groups, roles=None):
    meta = {"Sample": list(samples), "Group": list(groups)}
    if roles is not None:
        meta["sampletype"] = list(roles)
    pd.DataFrame(meta).to_csv(tmp_path / "metadata.csv", index=False)


def _simple_case(tmp_path, X, groups, roles=None):
    samples = [f"S{i + 1:02d}" for i in range(X.shape[1])]
    _write_feature_table(tmp_path, X, samples)
    _write_metadata(tmp_path, samples, groups, roles)
    return samples


def _four_class_case(tmp_path, roles=None):
    rng = np.random.default_rng(7)
    n_features = 6
    X = rng.lognormal(6.0, 0.2, size=(n_features, 12 + (len(roles) - 12 if roles else 0)))
    groups = ["A"] * 3 + ["B"] * 3 + ["C"] * 3 + ["D"] * 3
    if roles is not None:
        groups = groups + ["QC", "QC", "Blank", "Blank"]
    return _simple_case(tmp_path, X, groups, roles)


def _prepare(tmp_path, **overrides):
    kwargs = dict(
        transform_method="log2p1",
        scale_method="autoscale",
        pca_sample_scope="sample",
        group_mapping=None,
        pred_components=2,
        cv_folds=3,
        seed=123,
        ncomp_pca=3,
    )
    kwargs.update(overrides)
    return rp._prepare_inputs(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(tmp_path / "out"),
        **kwargs,
    )


# ===================== parameter contracts =====================

def test_scale_method_maps_to_real_ropls_scaleC():
    assert rp._scale_to_ropls("autoscale") == "standard"
    assert rp._scale_to_ropls("pareto") == "pareto"
    assert rp._scale_to_ropls("center") == "center"
    assert rp._scale_to_ropls("none") == "none"
    with pytest.raises(ValueError, match="scale_method"):
        rp._scale_to_ropls("unit-variance")


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"scale_method": "bogus"}, "scale_method"),
        ({"transform_method": "sqrt"}, "transform_method"),
        ({"pca_sample_scope": "everything"}, "pca_sample_scope"),
        ({"pred_components": 0}, "pred_components"),
        ({"n_permutations": -1}, "n_permutations"),
        ({"cv_folds": 1}, "cv_folds"),
        ({"ncomp_pca": 0}, "ncomp_pca"),
    ],
)
def test_invalid_design_parameters_rejected(tmp_path, kwargs, match):
    # Parameter validation happens before any data access, so the metadata path
    # does not need to exist for these failures.
    with pytest.raises(ValueError, match=match):
        rp.run_ropls_plsda(
            str(tmp_path), str(tmp_path / "out"), str(tmp_path / "missing.csv"),
            **kwargs,
        )


def test_public_signature_defaults_match_general_tool_contract():
    sig = inspect.signature(rp.run_ropls_plsda)
    assert sig.parameters["pred_components"].default == 1
    assert sig.parameters["n_permutations"].default == 100
    assert sig.parameters["vip_threshold"].default == 1.0
    assert sig.parameters["use_fdr"].default is True
    assert sig.parameters["scale_method"].default == "autoscale"
    assert sig.parameters["transform_method"].default == "log2p1"
    assert sig.parameters["pca_sample_scope"].default == "sample"
    assert sig.parameters["vip_strict"].default is False
    assert sig.parameters["cv_folds"].default == 3
    assert sig.parameters["ncomp_pca"].default == 5
    assert sig.parameters["group_mapping"].default is None
    # Component selection is opt-in and must not change the default fixed path.
    assert sig.parameters["component_selection"].default == "fixed"
    assert sig.parameters["max_components"].default is None
    # Fold-local validation is opt-in and must not change the default matrix path.
    assert sig.parameters["validation_scope"].default == "fixed_matrix"
    assert sig.parameters["inner_folds"].default == 2
    assert sig.parameters["preprocessing_config"].default is None
    assert sig.parameters["preprocessing_input_dir"].default is None


# ===================== metadata coverage / role scopes =====================

def test_missing_metadata_sample_is_rejected(tmp_path):
    X = np.arange(3 * 6, dtype=float).reshape(3, 6) + 1.0
    samples = [f"S{i + 1:02d}" for i in range(6)]
    _write_feature_table(tmp_path, X, samples)
    # S06 is missing from metadata: must be rejected, never silently dropped.
    _write_metadata(tmp_path, samples[:-1], ["A", "A", "B", "B", "B"])
    with pytest.raises(ValueError, match="未覆盖特征表样本"):
        rp.run_ropls_plsda(
            str(tmp_path), str(tmp_path / "out"),
            str(tmp_path / "metadata.csv"),
            pred_components=1, n_permutations=0, cv_folds=2, ncomp_pca=1,
        )


def test_non_finite_intensity_is_rejected(tmp_path):
    X = np.arange(3 * 6, dtype=float).reshape(3, 6) + 1.0
    X[0, 0] = np.nan
    _simple_case(tmp_path, X, ["A", "A", "A", "B", "B", "B"])
    with pytest.raises(ValueError, match="缺失或非有限"):
        _prepare(
            tmp_path, pred_components=1, cv_folds=2, ncomp_pca=1,
        )


def test_supervised_scope_excludes_qc_and_blank(tmp_path):
    roles = ["sample"] * 12 + ["qc", "qc", "blank", "blank"]
    _four_class_case(tmp_path, roles=roles)
    ctx, state = _prepare(
        tmp_path, pca_sample_scope="sample",
        pred_components=2, cv_folds=3, ncomp_pca=3,
    )
    assert state["bio_mask"].sum() == 12
    assert "qc" not in list(state["roles"][state["bio_mask"]])
    assert "blank" not in list(state["roles"][state["bio_mask"]])
    assert ctx["levels_y"] == ["A", "B", "C", "D"]


def test_pca_scope_sample_qc_includes_qc_but_never_blank(tmp_path):
    roles = ["sample"] * 12 + ["qc", "qc", "blank", "blank"]
    _four_class_case(tmp_path, roles=roles)
    _, state = _prepare(
        tmp_path, pca_sample_scope="sample_qc",
        pred_components=2, cv_folds=3, ncomp_pca=3,
    )
    assert state["pca_mask"].sum() == 14
    assert "blank" not in list(state["roles"][state["pca_mask"]])
    assert list(state["roles"][state["pca_mask"]]).count("qc") == 2


def test_group_mapping_keeps_original_levels_and_analysis_groups(tmp_path):
    X = np.arange(3 * 10, dtype=float).reshape(3, 10) + 1.0
    samples = [f"S{i + 1:02d}" for i in range(10)]
    _write_feature_table(tmp_path, X, samples)
    original = ["DY-1", "DY-1", "DY-2", "DY-2", "DY-3", "DY-3",
                "DY-4", "DY-4", "DY-5", "DY-5"]
    _write_metadata(tmp_path, samples, original)
    mapping = {"DY-1": "Group4", "DY-2": "Group4", "DY-3": "Group2",
               "DY-4": "Group1", "DY-5": "Group3"}
    _, state = _prepare(
        tmp_path, group_mapping=mapping,
        pred_components=1, cv_folds=2, ncomp_pca=1,
    )
    assert list(state["original_groups"]) == original
    assert list(state["analysis_groups"]) == [
        "Group4", "Group4", "Group4", "Group4", "Group2", "Group2",
        "Group1", "Group1", "Group3", "Group3",
    ]
    assert state["sample_cols"] == samples


def test_group_mapping_unknown_group_is_rejected(tmp_path):
    X = np.arange(3 * 6, dtype=float).reshape(3, 6) + 1.0
    _simple_case(tmp_path, X, ["A", "A", "A", "B", "B", "B"])
    with pytest.raises(ValueError, match="不存在"):
        _prepare(
            tmp_path, group_mapping={"NOPE": "X"},
            pred_components=1, cv_folds=2, ncomp_pca=1,
        )


def test_pred_components_cannot_silently_downgrade(tmp_path):
    X = np.arange(3 * 6, dtype=float).reshape(3, 6) + 1.0
    _simple_case(tmp_path, X, ["A", "A", "A", "B", "B", "B"])
    with pytest.raises(ValueError, match="秩上限"):
        _prepare(
            tmp_path, pred_components=10, cv_folds=2, ncomp_pca=1,
        )


def test_cv_folds_cannot_exceed_smallest_class(tmp_path):
    X = np.arange(3 * 5, dtype=float).reshape(3, 5) + 1.0
    _simple_case(tmp_path, X, ["A", "A", "B", "B", "B"])
    with pytest.raises(ValueError, match="cv_folds"):
        _prepare(
            tmp_path, pred_components=1, cv_folds=3, ncomp_pca=1,
        )


# ===================== fixed stratified folds =====================

def test_stratified_folds_cover_every_class_and_are_reproducible():
    groups = np.array(["A"] * 3 + ["B"] * 3 + ["C"] * 3)
    folds_a = rp._stratified_folds(groups, 3, 123)
    folds_b = rp._stratified_folds(groups, 3, 123)
    folds_c = rp._stratified_folds(groups, 3, 999)
    np.testing.assert_array_equal(folds_a, folds_b)
    assert not np.array_equal(folds_a, folds_c)
    for level in ("A", "B", "C"):
        assigned = sorted(folds_a[groups == level].tolist())
        assert assigned == [1, 2, 3]
    assert sorted(set(folds_a.tolist())) == [1, 2, 3]


def test_subject_folds_keep_repeated_rows_together_and_preserve_strata():
    groups = np.array(["A", "A", "A", "A", "B", "B", "B", "B"])
    subjects = np.array(["a1", "a1", "a2", "a2", "b1", "b1", "b2", "b2"])
    folds = rp._subject_folds(groups, subjects, 2, 123)
    for subject in np.unique(subjects):
        assert len(set(folds[subjects == subject].tolist())) == 1
    for group in ("A", "B"):
        assert sorted(set(folds[groups == group].tolist())) == [1, 2]


def test_subject_folds_keep_paired_group_rows_together():
    groups = np.array(["A", "B"] * 4)
    subjects = np.repeat(["s1", "s2", "s3", "s4"], 2)
    folds = rp._subject_folds(groups, subjects, 2, 123)
    for subject in np.unique(subjects):
        assert len(set(folds[subjects == subject].tolist())) == 1
    for group in ("A", "B"):
        assert sorted(set(folds[groups == group].tolist())) == [1, 2]


def test_method_audit_records_subject_permutation_exchangeability(tmp_path):
    ctx = {
        "component_selection": "fixed", "pred_components": 1,
        "transform_method": "log2p1", "scale_method": "autoscale",
        "scale_code": "standard", "pca_sample_scope": "sample",
        "levels_y": ["A", "B"], "cv_folds": 2, "seed": 123,
        "n_permutations": 3, "subject_enabled": True,
        "split_unit": "subject", "subject_permutation_exchangeable": True,
    }
    state = {
        "group_map": {"A": "A", "B": "B"}, "original_groups": ["A", "B"],
        "feature_info": pd.DataFrame({"feature_id": ["f1"]}),
        "extra_metadata_samples": [], "role_present": True,
        "n_dropped_zero_variance": 0,
    }

    rp._write_method_audit(str(tmp_path), ctx, state, {}, {})

    audit = json.loads((tmp_path / "method_audit.json").read_text(encoding="utf-8"))
    assert audit["permutations"]["exchangeability_unit"] == "subject"
    assert audit["permutations"]["subject_permutation_exchangeable"] is True


def test_cv_fold_table_is_written(tmp_path):
    _four_class_case(tmp_path)
    _prepare(tmp_path, pred_components=2, cv_folds=3, ncomp_pca=3)
    folds = pd.read_csv(tmp_path / "out" / "plsda_cv_folds.csv")
    assert list(folds.columns) == ["sample", "fold", "original_group",
                                   "analysis_group", "role"]
    assert len(folds) == 12
    assert sorted(folds["fold"].unique().tolist()) == [1, 2, 3]


# ===================== supervised feature scoping =====================

def _qc_only_varying_feature_case(tmp_path):
    """F1 varies in bio; F2 is constant in bio but varies in QC."""
    samples = [f"S{i + 1:02d}" for i in range(8)]
    X = np.array([
        [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0],   # F1 varies in bio
        [5.0, 5.0, 5.0, 5.0, 9.0, 8.0, 5.0, 5.0],   # F2 constant in bio, varies in QC
    ])
    _write_feature_table(tmp_path, X, samples)
    # roles: 4 bio (A,A,B,B) + 2 QC + 2 blank
    _write_metadata(tmp_path, samples,
                    ["A", "A", "B", "B", "QC", "QC", "Blank", "Blank"],
                    ["sample", "sample", "sample", "sample", "qc", "qc", "blank", "blank"])
    return samples


def test_features_constant_in_bio_excluded_from_supervised_scope(tmp_path):
    _qc_only_varying_feature_case(tmp_path)
    ctx, state = _prepare(
        tmp_path, pred_components=1, cv_folds=2, ncomp_pca=1,
    )
    assert state["feature_info"]["feature_id"].tolist() == ["F001"]
    assert state["n_total_features"] == 2
    assert state["n_dropped_supervised_constant"] == 1
    # The R feature view keeps both features (PCA is not narrowed) ...
    feature_view = pd.read_csv(tmp_path / "out" / "_ropls_inputs" / "ropls_features.csv")
    assert feature_view["feature_id"].tolist() == ["F001", "F002"]
    # ... while the supervised list is explicit about the exclusion.
    sup = (tmp_path / "out" / "_ropls_inputs" / "ropls_supervised_features.txt").read_text()
    assert sup.split() == ["F001"]


def test_score_frame_requires_metadata_and_counts_only_numeric_components():
    frame = pd.DataFrame({
        "Sample": ["S1", "S2"],
        "Group": ["A", "B"],
        "OriginalGroup": ["A", "B"],
        "Role": ["sample", "sample"],
        "comp1": [0.1, 0.2],
        "comp2": [0.3, 0.4],
    })
    rp._require_score_frame(frame, "plsda_scores.csv", ["S1", "S2"], 2, "comp")
    # A non-numeric extra column must not be mistaken for a fitted component.
    frame["note"] = ["x", "y"]
    rp._require_score_frame(frame, "plsda_scores.csv", ["S1", "S2"], 2, "comp")
    with pytest.raises(ValueError, match="成分数"):
        rp._require_score_frame(frame, "plsda_scores.csv", ["S1", "S2"], 3, "comp")
    del frame["Role"]
    with pytest.raises(ValueError, match="Role"):
        rp._require_score_frame(frame, "plsda_scores.csv", ["S1", "S2"], 2, "comp")


# ===================== generated R script =====================

def _script(tmp_path, **overrides):
    ctx, _ = _prepare(tmp_path, **overrides)
    ctx.setdefault("vip_threshold", 1.2)
    ctx.setdefault("vip_strict", False)
    return rp._build_ropls_script(ctx)


def test_script_uses_real_ropls_backend_and_no_sklearn(tmp_path):
    _four_class_case(tmp_path)
    script = _script(
        tmp_path, pred_components=4, n_permutations=200, cv_folds=3, ncomp_pca=3,
    )
    assert "library(ropls)" in script
    assert "requireNamespace(\"ropls\"" in script
    assert "opls(x = Xtr2, y = Ytr2" in script
    assert "orthoI = 0" in script
    assert "permI = 0" in script
    assert "getVipVn" in script
    assert "saveRDS" in script
    assert "sessionInfo()" in script
    assert "predict(fit$model, newdata = newdata)" in script
    # No Python/sklearn model is allowed to sneak in.
    assert "sklearn_used=FALSE" in script
    assert "PLSRegression" not in script
    assert "sklearn.cross_decomposition" not in script
    assert "from sklearn" not in script


def test_script_uses_onehot_multi_response_and_real_scaleC(tmp_path):
    _four_class_case(tmp_path)
    script = _script(tmp_path, scale_method="pareto")
    assert "model.matrix(~ Ygroup - 1)" in script
    assert 'scaleC <- "pareto"' in script
    assert "plsda_metrics.csv" in script
    assert "plsda_permutation.csv" in script
    assert "plsda_validation_audit.txt" in script
    assert "ropls_model.rds" in script


def test_script_encodes_requested_components_and_permutations(tmp_path):
    _four_class_case(tmp_path)
    script = _script(
        tmp_path, pred_components=4, n_permutations=200, cv_folds=3, ncomp_pca=3,
    )
    assert "predI <- 4" in script
    assert "nPerm <- 200" in script
    assert "cvFolds <- 3" in script
    assert "native_permI=0" in script
    assert "n_permutations + 1" in script
    assert "plsda_permutation_plot.png" in script
    assert "plsda_score_plot.png" in script


def test_script_paths_are_json_quoted(tmp_path):
    _four_class_case(tmp_path)
    ctx, _ = _prepare(tmp_path, pred_components=2, cv_folds=3, ncomp_pca=3)
    script = rp._build_ropls_script(ctx)
    assert 'feature_csv <- "' in script
    assert 'outdir <- "' in script
    # The rendered script must not keep any template token.
    assert "@@" not in script


def test_subject_script_requires_declared_exchangeability_and_uses_valid_blocks(tmp_path):
    _four_class_case(tmp_path)
    ctx, _ = _prepare(tmp_path, pred_components=2, cv_folds=3, ncomp_pca=3,
                      n_permutations=2)
    ctx["subject_enabled"] = True
    ctx["subject_permutation_exchangeable"] = True
    script = rp._build_ropls_script(ctx)
    assert "subjectExchangeable <- TRUE" in script
    assert "subjectPermutationMode <- \"within_subject\"" in script
    assert "subjectPermutationMode <- \"subject_block\"" in script
    assert "subject label permutation is blocked" in script
    assert "a subject is split across CV folds" in script


def test_script_rejects_unresolved_tokens(tmp_path):
    _four_class_case(tmp_path)
    ctx, _ = _prepare(tmp_path, pred_components=2, cv_folds=3, ncomp_pca=3)
    ctx.pop("folds_csv")
    with pytest.raises(KeyError):
        rp._build_ropls_script(ctx)


# ===================== component selection (fixed vs cv) =====================

@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"component_selection": "auto"}, "component_selection"),
        ({"component_selection": "fixed", "max_components": 3}, "max_components"),
        ({"component_selection": "cv", "max_components": 0}, "max_components"),
    ],
)
def test_component_selection_parameter_contract(tmp_path, kwargs, match):
    # Contract validation happens before any data access.
    with pytest.raises(ValueError, match=match):
        rp.run_ropls_plsda(
            str(tmp_path), str(tmp_path / "out"), str(tmp_path / "missing.csv"),
            **kwargs,
        )


@pytest.mark.parametrize(
    "kwargs, match",
    [
        ({"validation_scope": "bogus"}, "validation_scope"),
        ({"validation_scope": "fixed_matrix", "preprocessing_config": {"k": 1}},
         "preprocessing_config"),
        ({"validation_scope": "fixed_matrix", "preprocessing_input_dir": "/nope"},
         "preprocessing_input_dir"),
        ({"validation_scope": "fold_preprocessing", "inner_folds": 1}, "inner_folds"),
    ],
)
def test_validation_scope_parameter_contract(tmp_path, kwargs, match):
    with pytest.raises(ValueError, match=match):
        rp.run_ropls_plsda(
            str(tmp_path), str(tmp_path / "out"), str(tmp_path / "missing.csv"),
            **kwargs,
        )


def test_fold_scope_dispatches_to_validator_after_legacy_pipeline(tmp_path, monkeypatch):
    """The new scope must actually call the validator, keeping the matrix path intact."""
    _four_class_case(tmp_path)
    calls = {}

    def fake_fold(*args, **kwargs):
        calls["fold"] = kwargs
        return {"validation_scope": "fold_preprocessing", "available": True}

    # The legacy R pipeline is not run here: patch the R runner and the audit
    # writer so the dispatch itself is observed without R.
    monkeypatch.setattr(rp, "_run_ropls_script", lambda script, out: str(out))
    monkeypatch.setattr(rp, "_read_component_selection",
                        lambda out, ctx: int(ctx["pred_components"]))
    monkeypatch.setattr(rp, "_read_vip", lambda out, ids: np.ones(len(ids)))
    monkeypatch.setattr(rp, "_write_full_and_subset", lambda *a, **k: {
        "n_features": 6, "n_significant": 0, "n_vip_only": 0, "n_selected": 0, "n_groups": 4})
    # The mocked writer supplies empty selection artifacts to its real scope
    # consumer. The dispatch test still does not fabricate model predictions.
    out = tmp_path / "out"
    out.mkdir()
    for name in ("vip_selected_features.csv", "statistical_analysis_simca_differential.csv"):
        (out / name).write_text("feature_id,mz,rt_med,vip\n")
    monkeypatch.setattr(rp, "_write_simca_summary", lambda *a, **k: None)
    monkeypatch.setattr(rp, "_validate_outputs", lambda *a, **k: None)
    import src.tools.plsda_validation as pv

    monkeypatch.setattr(pv, "run_fold_preprocessing_validation", fake_fold)

    result = rp.run_ropls_plsda(
        str(tmp_path), str(tmp_path / "out"), str(tmp_path / "metadata.csv"),
        pred_components=2, n_permutations=0, cv_folds=3, ncomp_pca=3,
        validation_scope="fold_preprocessing",
        preprocessing_input_dir=str(tmp_path / "pre.csv"),
    )
    assert result["validation_scope"] == "fold_preprocessing"
    assert calls["fold"]["preprocessing_input_dir"] == str(tmp_path / "pre.csv")
    assert calls["fold"]["component_selection"] == "fixed"
    assert result["fold_validation"]["available"] is True


def test_cv_selection_resolves_default_max_to_fold_feasible_rank(tmp_path):
    _four_class_case(tmp_path)                       # 12 bio samples, 6 features
    ctx, _ = _prepare(
        tmp_path, component_selection="cv", pred_components=1,
        cv_folds=3, ncomp_pca=3,
    )
    # 3 folds over 12 samples: largest fold 4 -> smallest training fold 8.
    expected = min(12 - 1, 6, 8 - 1)
    assert ctx["component_selection"] == "cv"
    assert ctx["max_components"] == expected == 6
    # The fixed path keeps the explicit requested capacity and never selects.
    fixed_ctx, _ = _prepare(
        tmp_path, component_selection="fixed", pred_components=2,
        cv_folds=3, ncomp_pca=3,
    )
    assert fixed_ctx["max_components"] == 2
    assert fixed_ctx["selected_components"] == 2


def test_cv_selection_honours_explicit_max_components(tmp_path):
    _four_class_case(tmp_path)
    ctx, _ = _prepare(
        tmp_path, component_selection="cv", max_components=2,
        pred_components=1, cv_folds=3, ncomp_pca=3,
    )
    assert ctx["max_components"] == 2


def test_cv_selection_rejects_infeasible_max_components(tmp_path):
    _four_class_case(tmp_path)
    with pytest.raises(ValueError, match="可行上限|rank"):
        _prepare(
            tmp_path, component_selection="cv", max_components=100,
            pred_components=1, cv_folds=3, ncomp_pca=3,
        )


def test_script_encodes_component_selection_mode(tmp_path):
    _four_class_case(tmp_path)
    fixed_script = _script(tmp_path, component_selection="fixed", pred_components=2)
    assert 'selectionMode <- "fixed"' in fixed_script
    assert "maxComp <- 2" in fixed_script

    cv_script = _script(
        tmp_path, component_selection="cv", max_components=3,
        pred_components=1, cv_folds=3, ncomp_pca=3,
    )
    assert 'selectionMode <- "cv"' in cv_script
    assert "maxComp <- 3" in cv_script
    assert "plsda_component_selection.csv" in cv_script
    # Candidate scoring must be fold-local and use the same ropls backend.
    assert "exceeds ropls PLS rank limit" in cv_script
    assert "PRESS_sel" in cv_script


def _write_selection_curve(out_dir, rows):
    pd.DataFrame(rows).to_csv(out_dir / "plsda_component_selection.csv", index=False)


def test_read_component_selection_uses_chosen_candidate(tmp_path):
    out = tmp_path / "cv"
    out.mkdir()
    _write_selection_curve(out, {
        "component": [1, 2, 3],
        "R2X": [0.4, 0.5, 0.55],
        "R2Y": [0.5, 0.6, 0.61],
        "Q2": [0.2, 0.4, 0.35],
        "chosen": [False, True, False],
    })
    assert rp._read_component_selection(str(out), {
        "component_selection": "cv", "pred_components": 1}) == 2
    # The fixed path never reads the candidate curve.
    assert rp._read_component_selection(str(out), {
        "component_selection": "fixed", "pred_components": 3}) == 3


def test_read_component_selection_rejects_inconsistent_candidates(tmp_path):
    inconsistent = tmp_path / "inconsistent"
    inconsistent.mkdir()
    _write_selection_curve(inconsistent, {
        "component": [1, 2], "R2X": [0.4, 0.5], "R2Y": [0.5, 0.6],
        "Q2": [0.4, 0.2], "chosen": [False, True],
    })
    with pytest.raises(ValueError, match="最大 Q2"):
        rp._read_component_selection(str(inconsistent), {
            "component_selection": "cv", "pred_components": 1})

    double = tmp_path / "double"
    double.mkdir()
    _write_selection_curve(double, {
        "component": [1, 2], "R2X": [0.4, 0.5], "R2Y": [0.5, 0.6],
        "Q2": [0.4, 0.2], "chosen": [True, True],
    })
    with pytest.raises(ValueError, match="恰好标记"):
        rp._read_component_selection(str(double), {
            "component_selection": "cv", "pred_components": 1})

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="缺少组件选择产物"):
        rp._read_component_selection(str(empty), {
            "component_selection": "cv", "pred_components": 1})


# ===================== integration (real R/ropls; not run here) =====================

_RSCRIPT_AVAILABLE = shutil.which("Rscript") is not None


@pytest.mark.integration
@pytest.mark.skipif(not _RSCRIPT_AVAILABLE, reason="Rscript is not available")
def test_real_ropls_end_to_end(tmp_path):
    """Real four-class + QC/blank run: canonical artifacts and invariants.

    This is the integration gate the main agent runs in the fixed R profile.
    It requires a real ropls installation; a missing backend must raise rather
    than fall back to Python.
    """
    roles = ["sample"] * 12 + ["qc", "qc", "blank", "blank"]
    _four_class_case(tmp_path, roles=roles)
    out = tmp_path / "out"
    result = rp.run_ropls_plsda(
        str(tmp_path), str(out), str(tmp_path / "metadata.csv"),
        pred_components=4, n_permutations=5, cv_folds=3, ncomp_pca=3,
        pca_sample_scope="sample_qc", vip_threshold=1.0,
    )
    assert result["backend"] == "R/ropls"

    metrics = pd.read_csv(out / "plsda_metrics.csv")
    assert list(metrics.columns) == ["component", "R2X", "R2Y", "Q2", "pR2Y", "pQ2"]
    assert len(metrics) == 4                       # 4 components actually fitted
    last = metrics.iloc[-1]
    for value in (last["pR2Y"], last["pQ2"]):
        assert 0.0 <= value <= 1.0

    perm = pd.read_csv(out / "plsda_permutation.csv")
    assert list(perm.columns) == ["permutation", "R2Y_last_component", "Q2_last_component"]
    assert len(perm) == 5                          # exactly n_permutations, no observed row

    vip = pd.read_csv(out / "vip_scores.csv", dtype={"Feature": str})
    selected = pd.read_csv(out / "vip_selected_features.csv", dtype={"feature_id": str})
    assert list(selected.columns) == ["feature_id", "mz", "rt_med", "vip"]
    assert set(selected["feature_id"]).issubset(set(vip["Feature"]))

    pls_scores = pd.read_csv(out / "plsda_scores.csv")
    assert len(pls_scores) == 12                    # supervised scope only
    assert [c for c in pls_scores.columns if re.fullmatch(r"comp\d+", c)] == [
        f"comp{i}" for i in range(1, 5)]
    assert set(pls_scores["Group"]) == {"A", "B", "C", "D"}
    assert set(pls_scores["Role"]) == {"sample"}
    assert "OriginalGroup" in pls_scores.columns
    pca_scores = pd.read_csv(out / "pca_scores.csv")
    assert len(pca_scores) == 14                    # bio + QC, no blank
    assert [c for c in pca_scores.columns if re.fullmatch(r"PC\d+", c)] == [
        f"PC{i}" for i in range(1, 4)]
    assert "blank" not in set(pca_scores["Role"].str.lower())

    for name in ("plsda_score_plot.png", "plsda_permutation_plot.png",
                 "ropls_model.rds", "ropls_plsda.R", "ropls_plsda.log",
                 "sessionInfo.txt", "method_audit.json",
                 "statistical_analysis_simca_result.csv",
                 "statistical_analysis_simca_differential.csv",
                 "differential_feature_table.csv",
                 "heatmap_differential_matrix.csv",
                 "heatmap_top_vip_matrix.csv"):
        assert (out / name).is_file()


@pytest.mark.integration
@pytest.mark.skipif(not _RSCRIPT_AVAILABLE, reason="Rscript is not available")
def test_real_ropls_paired_subject_folds_and_permutation(tmp_path):
    rng = np.random.default_rng(891)
    samples = [f"S{i + 1:02d}" for i in range(12)]
    groups = ["A", "B"] * 6
    _simple_case(tmp_path, rng.lognormal(6.0, 0.3, size=(6, 12)), groups)
    metadata = pd.read_csv(tmp_path / "metadata.csv")
    metadata["Subject"] = [f"P{i // 2 + 1}" for i in range(12)]
    metadata.to_csv(tmp_path / "metadata.csv", index=False)

    out = tmp_path / "paired-out"
    rp.run_ropls_plsda(
        str(tmp_path / "feature_table_filtered_imputed.csv"), str(out),
        str(tmp_path / "metadata.csv"), pred_components=1, n_permutations=3,
        cv_folds=3, ncomp_pca=3, subject_column="Subject",
        subject_permutation_exchangeable=True,
    )
    folds = pd.read_csv(out / "plsda_cv_folds.csv")
    assert folds.groupby("subject")["fold"].nunique().eq(1).all()
    audit = json.loads((out / "method_audit.json").read_text(encoding="utf-8"))
    assert audit["folds"]["split_unit"] == "subject"
    assert audit["permutations"]["eligibility"]["status"] == "applicable"
    assert audit["permutations"]["exchange_mode"] == "within_subject"
    assert len(pd.read_csv(out / "plsda_permutation.csv")) == 3


@pytest.mark.integration
@pytest.mark.skipif(not _RSCRIPT_AVAILABLE, reason="Rscript is not available")
def test_real_ropls_cv_component_selection_curve_and_audit(tmp_path):
    """CV selection must produce a candidate curve, a consistent chosen capacity
    and an honestly labelled selection-biased audit."""
    roles = ["sample"] * 12 + ["qc", "qc", "blank", "blank"]
    _four_class_case(tmp_path, roles=roles)
    out = tmp_path / "out"
    result = rp.run_ropls_plsda(
        str(tmp_path), str(out), str(tmp_path / "metadata.csv"),
        pred_components=1, n_permutations=3, cv_folds=3, ncomp_pca=3,
        component_selection="cv", max_components=3,
    )
    assert result["component_selection"] == "cv"

    curve = pd.read_csv(out / "plsda_component_selection.csv")
    assert list(curve.columns) == ["component", "R2X", "R2Y", "Q2", "chosen"]
    assert curve["component"].tolist() == [1, 2, 3]
    assert int(curve["chosen"].sum()) == 1
    chosen = int(curve.loc[curve["chosen"].astype(bool), "component"].iloc[0])
    assert result["components_used"] == chosen

    metrics = pd.read_csv(out / "plsda_metrics.csv")
    assert len(metrics) == chosen                 # fitted capacity == chosen
    scores = pd.read_csv(out / "plsda_scores.csv")
    assert [c for c in scores.columns if re.fullmatch(r"comp\d+", c)] == [
        f"comp{i}" for i in range(1, chosen + 1)]
    # Display axes are independent of capacity: the score plot must exist even
    # when a single component is selected.
    assert (out / "plsda_score_plot.png").is_file()

    audit = (out / "plsda_validation_audit.txt").read_text()
    assert "SELECTION-BIASED" in audit
    assert "candidate_curve=plsda_component_selection.csv" in audit
    assert "accounts for selection" in audit
    method_audit = json.loads((out / "method_audit.json").read_text())
    assert method_audit["component_selection"] == "cv"
    assert method_audit["predictive_components_used"] == chosen
    assert "SELECTION-BIASED" in method_audit["component_selection_details"]["validation_bias"]


@pytest.mark.integration
@pytest.mark.skipif(not _RSCRIPT_AVAILABLE, reason='Rscript is not available')
def test_real_ropls_class_renaming_preserves_validation(tmp_path):
    """Reordering class names must not turn classification into ordinal regression."""
    _four_class_case(tmp_path)
    meta = tmp_path/'metadata.csv'
    common = dict(pred_components=4, n_permutations=0, cv_folds=3, ncomp_pca=3)
    rp.run_ropls_plsda(str(tmp_path/'feature_table_filtered_imputed.csv'), str(tmp_path/'first'), str(meta), **common)
    frame = pd.read_csv(meta)
    frame['Group'] = frame['Group'].map({'A':'Z','B':'Q','C':'M','D':'A'})
    renamed = tmp_path/'renamed.csv'
    frame.to_csv(renamed,index=False)
    rp.run_ropls_plsda(str(tmp_path/'feature_table_filtered_imputed.csv'), str(tmp_path/'renamed'), str(renamed), **common)
    for filename, columns in [('vip_scores.csv',['VIP']), ('plsda_metrics.csv',['R2X','R2Y','Q2'])]:
        a = pd.read_csv(tmp_path/'first'/filename)
        b = pd.read_csv(tmp_path/'renamed'/filename)
        if 'Feature' in a:
            a = a.sort_values('Feature')
            b = b.sort_values('Feature')
        # NIPALS convergence is numerical; no ordinal label effect is acceptable.
        np.testing.assert_allclose(a[columns], b[columns], atol=1e-3, rtol=1e-3)


def test_strict_vip_boundary_and_empty_subsets(tmp_path):
    _four_class_case(tmp_path)
    _, state = _prepare(tmp_path)
    vip = np.array([1.2, 1.20001, 0.9, 1.4, 1.0, 0.8])
    kwargs = dict(vip_strict=True, use_fdr=False, pvalue_threshold=1.,
                  padj_threshold=1., log2fc_threshold=0.)
    out = tmp_path/'out'
    rp._write_full_and_subset(str(out), state, vip, vip_threshold=1.2, **kwargs)
    selected = pd.read_csv(out/'vip_selected_features.csv')
    assert set(selected.feature_id) == {'F002','F004'}
    rp._write_full_and_subset(str(out), state, vip, vip_threshold=100., **kwargs)
    assert pd.read_csv(out/'vip_selected_features.csv').empty
    assert pd.read_csv(out/'statistical_analysis_simca_differential.csv').empty
    assert len(pd.read_csv(out/'differential_feature_table.csv')) == 6


def test_supervised_near_zero_variance_matches_ropls_machine_epsilon(tmp_path):
    samples = _qc_only_varying_feature_case(tmp_path)
    X = np.array([[1.,2.,3.,4.,5.,6.,7.,8.], [5.,5.+1e-10,5.,5.,9.,8.,5.,5.]])
    _write_feature_table(tmp_path, X, samples)
    ctx, state = _prepare(tmp_path, pred_components=1, cv_folds=2, ncomp_pca=1)
    assert state['feature_info']['feature_id'].tolist() == ['F001']
    assert state['n_dropped_supervised_constant'] == 1
    assert 'xsd^2 >= .Machine[["double.eps"]]' in rp._build_ropls_script(ctx)
