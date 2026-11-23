"""Actual R serialization/model boundary; absent orthogonal components are not data."""
import json
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest


def test_r_failure_feedback_preserves_both_streams(monkeypatch, capsys):
    from src.tools import step8_statistical_analysis as statistics

    monkeypatch.setattr(statistics, "_run_r_proc", lambda script: subprocess.CompletedProcess(
        ["Rscript"], 21, stdout="opls error: model input is invalid", stderr="package startup notice"))
    assert statistics._run_r_script_code("script") == 21
    captured = capsys.readouterr().out
    assert "opls error: model input is invalid" in captured
    assert "package startup notice" in captured


@pytest.mark.integration
def test_ropls_without_orthogonal_components_or_permutations(tmp_path, monkeypatch):
    from src.table_contracts import read_table
    from src.tools import step8_statistical_analysis as statistics

    rscript = shutil.which("Rscript")
    if not rscript:
        pytest.skip("Rscript is required for this external integration test")
    monkeypatch.setenv("R_PROFILE_USER", "/dev/null")
    monkeypatch.setenv("R_ENVIRON_USER", "/dev/null")
    monkeypatch.setattr(statistics, "_get_rscript", lambda: rscript)
    rng = np.random.default_rng(42)
    values = rng.lognormal(8, .3, (40, 12))
    values[:12, 6:] *= 4
    samples = [f"S{i:02}" for i in range(12)]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "rt_med", np.arange(40.) + 10)
    frame.insert(0, "mz", np.arange(40.) + 100)
    frame.insert(0, "feature_id", [f"{i:03}" for i in range(40)])
    # Identical decimal values can give R sd() a nonzero rounding residue.
    # Such a column must not become all-NA after log/Pareto scaling.
    constant = frame.iloc[[0]].copy()
    constant["feature_id"] = "constant_decimal"
    constant[samples] = 2049.733333333333
    frame = pd.concat([frame, constant], ignore_index=True)
    frame.to_csv(tmp_path / "feature_table.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A"] * 6 + ["B"] * 6}).to_csv(metadata, index=False)
    output = tmp_path / "result"
    script = statistics._build_ropls_script(str(tmp_path), str(metadata), str(output), 1, 0, 0,
                                           1., .05, .05, .58, True, 42, scale_method="pareto")
    proc = statistics._run_r_proc(script)
    assert proc is not None
    if proc.returncode == 20:
        pytest.skip("R ropls package unavailable")
    assert proc.returncode == 0, proc.stderr
    result = read_table(output / "statistical_analysis_simca_result.csv")
    assert set(result.feature_id) == set(frame.feature_id) - {"constant_decimal"}
    dropped = pd.read_csv(output / "ropls_constant_features.csv")
    assert dropped.feature_id.tolist() == ["constant_decimal"]
    model_input = pd.read_csv(output / "ropls_model_input.csv")
    assert np.isfinite(model_input.iloc[:, 1:].to_numpy()).all()
    summary = read_table(output / "statistical_analysis_simca_model_summary.csv").set_index("metric")
    assert summary.loc["orthogonal_components", "value"] == 0
    assert summary.loc["n_permutations", "value"] == 0
    assert pd.isna(summary.loc["pR2Y", "value"])


class _MeanImputer:
    """Minimal train-only preprocessor so the real R fold backend can be exercised
    before/without the step6 helpers landing (injected, not a copied kNN)."""

    def __init__(self, feature_ids):
        self.feature_ids = [str(f) for f in feature_ids]

    def fit(self, frame, sample_cols, metadata=None, config=None, states=None):
        sample_cols = [str(s) for s in sample_cols]
        subset = frame.set_index(frame["feature_id"].astype(str)).loc[self.feature_ids, sample_cols]
        mean = np.nanmean(subset.to_numpy(dtype=float), axis=1)
        return {"feature_ids": list(self.feature_ids), "train_samples": list(sample_cols),
                "donor_samples": list(sample_cols), "col_mean": mean.tolist(),
                "col_std": np.ones(len(self.feature_ids)).tolist(), "n_neighbors": 1}

    def transform(self, fitted, frame, sample_cols):
        sample_cols = [str(s) for s in sample_cols]
        mean = np.asarray(fitted["col_mean"], dtype=float)
        subset = frame.set_index(frame["feature_id"].astype(str)).loc[
            fitted["feature_ids"], sample_cols].to_numpy(dtype=float)
        filled = np.where(np.isfinite(subset), subset, mean[:, None])
        out = frame[["feature_id", "mz", "rt_med"] + sample_cols].copy()
        for j, sample in enumerate(sample_cols):
            out[sample] = filled[:, j]
        return out, {"imputed_mask": ~np.isfinite(subset)}


@pytest.mark.integration
def test_real_ropls_fold_preprocessing_scope(tmp_path, monkeypatch):
    """End-to-end fold scope with the real R/ropls backend and injected step6 helpers."""
    if not shutil.which("Rscript"):
        pytest.skip("Rscript is required for this external integration test")
    monkeypatch.setenv("R_PROFILE_USER", "/dev/null")
    monkeypatch.setenv("R_ENVIRON_USER", "/dev/null")

    from src.tools import plsda_validation as pv

    rng = np.random.default_rng(5)
    groups = ["A"] * 6 + ["B"] * 6
    samples = [f"S{i:02d}" for i in range(12)]
    values = rng.lognormal(7, 0.2, (8, 12))
    values[:, :3] += 1.5
    values[0, 0] = np.nan
    frame = pd.DataFrame({"feature_id": [f"F{i:02d}" for i in range(8)],
                          "mz": 100.0 + np.arange(8), "rt_med": 5.0 + np.arange(8)})
    for j, sample in enumerate(samples):
        frame[sample] = values[:, j]
    pre_path = tmp_path / "pre_imputation.csv"
    frame.to_csv(pre_path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": groups}).to_csv(metadata, index=False)

    def state_loader(input_dir, feature_ids, sample_ids):
        return pd.DataFrame({"feature_id": list(feature_ids)}), {"sample_ids": list(sample_ids)}

    out = tmp_path / "out"
    preprocessor = _MeanImputer(frame["feature_id"].tolist())
    summary = pv.run_fold_preprocessing_validation(
        str(out), input_dir=str(tmp_path), metadata_csv=str(metadata),
        preprocessing_input_dir=str(pre_path),
        pred_components=1, component_selection="cv", max_components=2,
        cv_folds=3, inner_folds=2, seed=123, n_permutations=0,
        vip_threshold=1.0, fit_preprocessor=preprocessor.fit,
        transform_preprocessor=preprocessor.transform, state_loader=state_loader,
    )
    assert summary["validation_scope"] == "fold_preprocessing"
    assert summary["available"] is True, summary["failures"]
    assert summary["q2_outer_global"] is not None
    for name in ("plsda_fold_validation_metrics.csv",
                 "plsda_fold_validation_predictions.csv",
                 "plsda_nested_component_selection.csv",
                 "plsda_vip_stability.csv",
                 "plsda_fold_validation_audit.json"):
        assert (out / name).is_file(), name
    runtime = out / "_plsda_fold_runs" / "observed_outer" / "ropls_fold_runtime_info.txt"
    assert runtime.is_file()
    assert "R/ropls" in runtime.read_text(encoding="utf-8")
    stability = pd.read_csv(out / "plsda_vip_stability.csv")
    assert "n_vip_computable" in stability.columns
    assert len(stability) == 8


@pytest.mark.integration
def test_real_ropls_with_production_preprocessor(tmp_path, monkeypatch):
    """Exercise the actual step6 fit/transform and R backend together."""
    if not shutil.which("Rscript"):
        pytest.skip("Rscript is required for this external integration test")
    monkeypatch.setenv("R_PROFILE_USER", "/dev/null")
    monkeypatch.setenv("R_ENVIRON_USER", "/dev/null")
    from src.tools import plsda_validation as pv

    rng = np.random.default_rng(29)
    samples = [f"S{i:02d}" for i in range(12)]
    values = rng.lognormal(8, .2, (12, 12))
    values[0, 0] = np.nan
    frame = pd.DataFrame({"feature_id": [f"F{i:02d}" for i in range(12)],
                          "mz": 100. + np.arange(12), "rt_med": 10. + np.arange(12)})
    for i, sample in enumerate(samples):
        frame[sample] = values[:, i]
    source = tmp_path / "pre_imputation.csv"
    frame.to_csv(source, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A"] * 6 + ["B"] * 6,
                  "SampleType": ["sample"] * 12}).to_csv(metadata, index=False)
    summary = pv.run_fold_preprocessing_validation(
        str(tmp_path / "out"), input_dir=str(tmp_path), metadata_csv=str(metadata),
        preprocessing_input_dir=str(source), component_selection="cv", max_components=2,
        cv_folds=3, inner_folds=2, n_permutations=0,
        preprocessing_config={"presence_filter": False, "intensity_filter": False,
                              "background_ratio_filter": False, "n_neighbors": 2},
    )
    assert summary["available"] is True, summary["failures"]
    assert np.isfinite(summary["q2_outer_global"])
    audit = json.loads((tmp_path / "out" / "plsda_fold_validation_audit.json").read_text())
    assert "transform_method" not in audit["preprocessing"]["config"]
    assert audit["observed"]["n_failures"] == 0


@pytest.mark.integration
def test_persistent_worker_matches_one_shot_on_the_real_fold_scope(tmp_path, monkeypatch):
    """The reusable R worker must reproduce the one-shot backend numerically.

    One nested (cv) run with ``n_permutations=3`` is executed twice on the same
    tiny matrix: once with the default per-validation worker and once with the
    legacy one-process-per-batch backend (same seed).  Outer predictions, VIP and
    the permutation Q2 must agree, and the default run may start exactly one R
    worker process.
    """
    if not shutil.which("Rscript"):
        pytest.skip("Rscript is required for this external integration test")
    monkeypatch.setenv("R_PROFILE_USER", "/dev/null")
    monkeypatch.setenv("R_ENVIRON_USER", "/dev/null")

    from src.tools import plsda_validation as pv

    rng = np.random.default_rng(17)
    groups = ["A"] * 6 + ["B"] * 6
    samples = [f"S{i:02d}" for i in range(12)]
    values = rng.lognormal(7, 0.2, (6, 12))
    values[:, :3] += 1.5
    values[0, 0] = np.nan
    frame = pd.DataFrame({"feature_id": [f"F{i:02d}" for i in range(6)],
                          "mz": 100.0 + np.arange(6), "rt_med": 5.0 + np.arange(6)})
    for j, sample in enumerate(samples):
        frame[sample] = values[:, j]
    source = tmp_path / "pre_imputation.csv"
    frame.to_csv(source, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": groups}).to_csv(metadata, index=False)

    def state_loader(input_dir, feature_ids, sample_ids):
        return pd.DataFrame({"feature_id": list(feature_ids)}), {"sample_ids": list(sample_ids)}

    common = dict(
        input_dir=str(tmp_path), metadata_csv=str(metadata),
        preprocessing_input_dir=str(source),
        component_selection="cv", max_components=2,
        cv_folds=3, inner_folds=2, seed=123, n_permutations=3,
        vip_threshold=1.0, state_loader=state_loader,
    )

    # Count only the long-lived worker startup (the one-shot backend writes
    # ropls_fold.R, never ropls_worker.R, so it is not counted).
    starts = []
    real_popen = subprocess.Popen

    def counting_popen(argv, *args, **kwargs):
        if (isinstance(argv, (list, tuple)) and len(argv) >= 2
                and str(argv[1]).endswith("ropls_worker.R")):
            starts.append(list(argv))
        return real_popen(argv, *args, **kwargs)

    monkeypatch.setattr(pv.subprocess, "Popen", counting_popen)

    out_persistent = tmp_path / "persistent"
    persistent_preprocessor = _MeanImputer(frame["feature_id"].tolist())
    summary_persistent = pv.run_fold_preprocessing_validation(
        str(out_persistent),
        fit_preprocessor=persistent_preprocessor.fit,
        transform_preprocessor=persistent_preprocessor.transform,
        **common,
    )
    assert summary_persistent["available"] is True, summary_persistent["failures"]
    assert summary_persistent["n_permutations_valid"] == 3, summary_persistent["failures"]
    assert len(starts) == 1, starts

    def one_shot(requests, work_dir, scale_code, levels_y):
        return pv._run_ropls_fold_backend(requests, work_dir, scale_code, levels_y, seed=123)

    out_one_shot = tmp_path / "one_shot"
    one_shot_preprocessor = _MeanImputer(frame["feature_id"].tolist())
    summary_one_shot = pv.run_fold_preprocessing_validation(
        str(out_one_shot),
        fit_preprocessor=one_shot_preprocessor.fit,
        transform_preprocessor=one_shot_preprocessor.transform,
        backend=one_shot,
        **common,
    )
    assert summary_one_shot["available"] is True, summary_one_shot["failures"]

    assert summary_persistent["q2_outer_global"] == pytest.approx(
        summary_one_shot["q2_outer_global"], abs=1e-9)
    assert summary_persistent["q2_outer_trainmean"] == pytest.approx(
        summary_one_shot["q2_outer_trainmean"], abs=1e-9)
    assert summary_persistent["chosen_h_by_fold"] == summary_one_shot["chosen_h_by_fold"]

    pred_persistent = pd.read_csv(out_persistent / "plsda_fold_validation_predictions.csv")
    pred_one_shot = pd.read_csv(out_one_shot / "plsda_fold_validation_predictions.csv")
    assert list(pred_persistent["sample"]) == list(pred_one_shot["sample"])
    assert list(pred_persistent["chosen_h"]) == list(pred_one_shot["chosen_h"])
    assert list(pred_persistent["predicted_group"]) == list(pred_one_shot["predicted_group"])
    for column in ("pred_A", "pred_B"):
        np.testing.assert_allclose(pred_persistent[column], pred_one_shot[column],
                                   rtol=1e-9, atol=1e-12)

    vip_persistent = pd.read_csv(
        out_persistent / "plsda_vip_stability.csv").set_index("feature_id")
    vip_one_shot = pd.read_csv(
        out_one_shot / "plsda_vip_stability.csv").set_index("feature_id")
    assert list(vip_persistent.index) == list(vip_one_shot.index)
    np.testing.assert_allclose(vip_persistent["vip_mean"], vip_one_shot["vip_mean"],
                               rtol=1e-9, atol=1e-12, equal_nan=True)

    perm_persistent = pd.read_csv(out_persistent / "plsda_fold_permutation.csv")
    perm_one_shot = pd.read_csv(out_one_shot / "plsda_fold_permutation.csv")
    assert list(perm_persistent["status"]) == list(perm_one_shot["status"])
    np.testing.assert_allclose(perm_persistent["Q2_global"], perm_one_shot["Q2_global"],
                               rtol=1e-9, atol=1e-12, equal_nan=True)

    # The persistent run must leave an auditable worker startup record.
    worker_log = out_persistent / "_plsda_fold_runs" / "_r_worker" / "ropls_worker.log"
    assert worker_log.is_file()
    assert "role=persistent_worker" in (
        out_persistent / "_plsda_fold_runs" / "_r_worker"
        / "ropls_worker_runtime_info.txt").read_text(encoding="utf-8")
