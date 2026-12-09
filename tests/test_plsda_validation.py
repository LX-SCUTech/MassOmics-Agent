"""Behaviour tests for matrix-level ``fold_preprocessing`` PLS-DA validation.

These tests never call R or the real step6 helpers: the step6 fit/transform
boundary and the R backend are injected fakes, so the tests observe the actual
protocol logic (train-only fitting, holdout isolation, nested selection,
permutation accounting, VIP denominators).  One ``integration`` test exercises
the real generated ropls batch script and is skipped without Rscript.

Nothing here asserts a p-value or a Q2 threshold as a pass condition; the point
is that leaks become errors and unavailable evidence stays unavailable.
"""
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from src.tools import plsda_validation as pv


# ===================== fixtures / fakes =====================

LEVELS = ["A", "B", "C", "D"]
BIOS = [f"S{i + 1:02d}" for i in range(12)]
GROUPS = ["A"] * 3 + ["B"] * 3 + ["C"] * 3 + ["D"] * 3


def _write_case(tmp_path, *, n_features=8, seed=11, groups=None):
    groups = list(GROUPS if groups is None else groups)
    assert len(groups) == len(BIOS)
    rng = np.random.default_rng(seed)
    values = rng.lognormal(6.0, 0.25, (n_features, len(BIOS)))
    # a few genuinely missing pre-imputation cells
    values[0, 0] = np.nan
    values[1, 1] = np.nan
    feature_ids = [f"F{i + 1:03d}" for i in range(n_features)]
    frame = pd.DataFrame({
        "feature_id": feature_ids,
        "mz": 100.0 + np.arange(n_features),
        "rt_med": 5.0 + 0.1 * np.arange(n_features),
    })
    for j, sample in enumerate(BIOS):
        frame[sample] = values[:, j]
    pre_path = tmp_path / "pre_imputation.csv"
    frame.to_csv(pre_path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": BIOS, "Group": groups, "sampletype": ["sample"] * len(BIOS)}).to_csv(
        metadata, index=False)
    return str(pre_path), str(metadata), feature_ids


class _FakePreprocessor:
    """Deterministic stand-in for the step6 train-only fit/transform helpers."""

    def __init__(self, feature_ids, *, donor_leak=None, bad_donor_report=False):
        self.feature_ids = list(feature_ids)
        self.donor_leak = donor_leak
        self.bad_donor_report = bad_donor_report
        self.fit_calls = []
        self.transform_calls = []
        self.fit_snapshots = {}

    def fit(self, frame, sample_cols, metadata=None, config=None, states=None):
        sample_cols = [str(s) for s in sample_cols]
        self.fit_calls.append({
            "train": list(sample_cols),
            "meta": [str(s) for s in (metadata["Sample"] if metadata is not None else [])],
            "states": states,
        })
        subset = frame.set_index(frame["feature_id"].astype(str)).loc[self.feature_ids, sample_cols]
        self.fit_snapshots[tuple(sample_cols)] = subset.to_numpy(dtype=float).copy()
        mean = np.nanmean(subset.to_numpy(dtype=float), axis=1)
        if not np.isfinite(mean).all():
            raise ValueError("a training feature is entirely missing")
        donors = list(sample_cols)
        if self.donor_leak is not None and tuple(sample_cols) == self.donor_leak[0]:
            donors = list(sample_cols) + [self.donor_leak[1]]
        result = {
            "feature_ids": list(self.feature_ids),
            "train_samples": list(sample_cols),
            "donor_samples": donors,
            "col_mean": mean.tolist(),
            "col_std": np.ones(len(self.feature_ids)).tolist(),
            "n_neighbors": 2,
            "config": dict(config or {}),
        }
        if self.bad_donor_report:
            result.pop("donor_samples")
        return result

    def transform(self, fitted, frame, sample_cols):
        sample_cols = [str(s) for s in sample_cols]
        self.transform_calls.append({"samples": list(sample_cols)})
        mean = np.asarray(fitted["col_mean"], dtype=float)
        subset = frame.set_index(frame["feature_id"].astype(str)).loc[
            fitted["feature_ids"], sample_cols].to_numpy(dtype=float)
        filled = np.where(np.isfinite(subset), subset, mean[:, None])
        out = frame[["feature_id", "mz", "rt_med"] + sample_cols].copy()
        for j, sample in enumerate(sample_cols):
            out[sample] = filled[:, j]
        return out, {"imputed_mask": ~np.isfinite(subset)}


def _state_loader(input_dir, feature_ids, sample_ids):
    return (pd.DataFrame({"feature_id": list(feature_ids),
                          "sample_ids": [",".join(map(str, sample_ids))] * len(feature_ids)}),
            {"loader_calls": [list(map(str, sample_ids))]})


def _perfect_backend(sample_group, vip_values=None, fail_pred_ids=()):
    """Backend that predicts each test sample's true class (inner/outer alike)."""
    def backend(requests, work_dir, scale_code, levels_y):
        preds, vips, audits, fails = [], [], [], []
        for request in requests:
            rid = str(request["request_id"])
            if rid in fail_pred_ids:
                fails.append({"request_id": rid, "reason": "synthetic request failure"})
                continue
            test = pd.read_csv(request["test_csvs"][0], dtype={"feature_id": str})
            samples = [c for c in test.columns if c not in ("feature_id", "mz", "rt_med")]
            for sample in samples:
                group = sample_group[sample]
                row = {"request_id": rid, "test_id": request["test_ids"][0], "sample": sample}
                for level in levels_y:
                    row[level] = 1.0 if level == group else 0.0
                preds.append(row)
            train = pd.read_csv(request["train_csv"], dtype={"feature_id": str})
            for feature in train["feature_id"].astype(str):
                if vip_values is not None and feature not in vip_values:
                    continue
                value = 1.0 if vip_values is None else float(vip_values.get(feature, np.nan))
                vips.append({"request_id": rid, "feature_id": feature, "vip": value})
            audits.append({
                "request_id": rid, "h": request["h"], "n_train": len(request["train_samples"]),
                "n_features": len(train),
                "rank_limit": min(len(request["train_samples"]) - 1, len(train)),
                "dropped_x": 0, "dropped_y": 0, "pre": request["h"],
                "R2X_cum": 0.5, "R2Y_cum": 0.6, "Q2_cum": 0.4,
            })
        return {"predictions": pd.DataFrame(preds), "vip": pd.DataFrame(vips),
                "model_audit": pd.DataFrame(audits), "failures": pd.DataFrame(fails)}
    return backend


def _run(tmp_path, *, component_selection="fixed", groups=None, n_features=8, **overrides):
    groups = list(GROUPS if groups is None else groups)
    pre_path, metadata, feature_ids = _write_case(tmp_path, n_features=n_features, groups=groups)
    preprocessor = overrides.pop("preprocessor", None) or _FakePreprocessor(feature_ids)
    sample_group = {sample: group for sample, group in zip(BIOS, groups)}
    vip_values = overrides.pop("vip_values", None)
    backend = overrides.pop("backend", None) or _perfect_backend(sample_group, vip_values)
    n_permutations = overrides.pop("n_permutations", 0)
    out = tmp_path / "out"
    summary = pv.run_fold_preprocessing_validation(
        out,
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=2,
        component_selection=component_selection,
        cv_folds=3,
        inner_folds=2,
        seed=123,
        n_permutations=n_permutations,
        fit_preprocessor=preprocessor.fit,
        transform_preprocessor=preprocessor.transform,
        state_loader=_state_loader,
        backend=backend,
        **overrides,
    )
    return out, preprocessor, summary


# ===================== dependency honesty =====================

def test_missing_transform_helper_is_a_hard_error_not_a_downgrade():
    with pytest.raises(RuntimeError, match="transform_feature_preprocessor"):
        pv._resolve_preprocessor(fit=lambda *args, **kwargs: {}, transform=object())


def test_explicit_helpers_are_used_without_touching_step6():
    fit, transform = pv._resolve_preprocessor(fit=lambda *a, **k: {}, transform=lambda *a, **k: {})
    assert callable(fit) and callable(transform)


def test_preprocessing_input_resolution_prefers_explicit_path(tmp_path):
    frame = tmp_path / "pre.csv"
    frame.write_text("feature_id,mz,rt_med,S1\nF1,1,1,1\n", encoding="utf-8")
    assert pv.resolve_preprocessing_input(None, str(frame)) == str(frame)


def test_preprocessing_input_missing_view_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="pre_imputation_view"):
        pv.resolve_preprocessing_input(str(tmp_path), None)


# ===================== train-only isolation (AC-2) =====================

def test_holdout_perturbation_cannot_change_any_fit_input(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    frame = pd.read_csv(pre_path)
    sample_group = {sample: group for sample, group in zip(BIOS, GROUPS)}

    def run_once(frame_values, out_name):
        preprocessor = _FakePreprocessor(feature_ids)
        working = tmp_path / out_name
        working.mkdir()
        local_pre = working / "pre.csv"
        frame_values.to_csv(local_pre, index=False)
        pv.run_fold_preprocessing_validation(
            str(working / "out"),
            input_dir=str(working),
            metadata_csv=metadata,
            preprocessing_input_dir=str(local_pre),
            pred_components=2, component_selection="fixed",
            cv_folds=3, inner_folds=2, seed=123,
            fit_preprocessor=preprocessor.fit,
            transform_preprocessor=preprocessor.transform,
            state_loader=_state_loader,
            backend=_perfect_backend(sample_group),
        )
        return preprocessor

    baseline = run_once(frame, "baseline")
    perturbed_frame = frame.copy()
    perturbed_frame["S01"] = perturbed_frame["S01"].to_numpy(dtype=float) * 3.0 + 7.0
    perturbed = run_once(perturbed_frame, "perturbed")

    assert baseline.fit_snapshots.keys() == perturbed.fit_snapshots.keys()
    held_out_keys = [key for key in baseline.fit_snapshots if "S01" not in key]
    assert held_out_keys, "S01 must be held out in exactly one outer fold"
    for key in held_out_keys:
        # The fold where S01 is test must not see the perturbed S01 at all.
        np.testing.assert_array_equal(baseline.fit_snapshots[key], perturbed.fit_snapshots[key])
    # The folds where S01 is a training sample do see the changed column, which
    # proves the snapshot comparison itself is sensitive.
    assert any(
        not np.array_equal(baseline.fit_snapshots[key], perturbed.fit_snapshots[key])
        for key in baseline.fit_snapshots if "S01" in key
    )


def test_fit_metadata_and_states_only_cover_training_samples(tmp_path):
    out, preprocessor, _ = _run(tmp_path)
    for call in preprocessor.fit_calls:
        assert set(call["train"]) == set(call["meta"])
        assert isinstance(call["states"], pd.DataFrame)


def test_test_sample_as_imputation_donor_is_a_visible_failure(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)

    class Leaky(_FakePreprocessor):
        def fit(self, frame, sample_cols, metadata=None, config=None, states=None):
            result = super().fit(frame, sample_cols, metadata=metadata, config=config, states=states)
            donors = set(result["donor_samples"])
            donors.add("S01")  # S01 is the test sample in exactly one outer fold
            result["donor_samples"] = sorted(donors)
            return result

    leaky = Leaky(feature_ids)
    summary = pv.run_fold_preprocessing_validation(
        str(tmp_path / "out"),
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=2, component_selection="fixed", cv_folds=3, inner_folds=2,
        seed=123,
        fit_preprocessor=leaky.fit,
        transform_preprocessor=leaky.transform,
        state_loader=_state_loader,
        backend=_perfect_backend({s: g for s, g in zip(BIOS, GROUPS)}),
    )
    assert summary["available"] is False
    assert any("donor" in failure["reason"] for failure in summary["failures"])


def test_missing_donor_report_is_rejected(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    preprocessor = _FakePreprocessor(feature_ids, bad_donor_report=True)
    summary = pv.run_fold_preprocessing_validation(
        str(tmp_path / "out"),
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=2, component_selection="fixed", cv_folds=3, inner_folds=2,
        seed=123,
        fit_preprocessor=preprocessor.fit,
        transform_preprocessor=preprocessor.transform,
        state_loader=_state_loader,
        backend=_perfect_backend({s: g for s, g in zip(BIOS, GROUPS)}),
    )
    assert summary["available"] is False
    assert any("donor_samples" in failure["reason"] for failure in summary["failures"])


# ===================== nested selection (AC-3) =====================

def test_inner_selection_uses_inner_q2_and_outer_is_reported_separately(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    sample_group = {sample: group for sample, group in zip(BIOS, GROUPS)}

    def backend(requests, work_dir, scale_code, levels_y):
        preds, vips, fails = [], [], []
        for request in requests:
            rid = str(request["request_id"])
            test = pd.read_csv(request["test_csvs"][0], dtype={"feature_id": str})
            samples = [c for c in test.columns if c not in ("feature_id", "mz", "rt_med")]
            inner = request["kind"] == "inner"
            good = inner and request["h"] >= 2
            for sample in samples:
                row = {"request_id": rid, "test_id": request["test_ids"][0], "sample": sample}
                for level in levels_y:
                    if good:
                        row[level] = 1.0 if level == sample_group[sample] else 0.0
                    else:
                        row[level] = 1.0 if level == levels_y[0] else 0.0
                preds.append(row)
            train = pd.read_csv(request["train_csv"], dtype={"feature_id": str})
            for feature in train["feature_id"].astype(str):
                vips.append({"request_id": rid, "feature_id": feature, "vip": 1.5})
        return {"predictions": pd.DataFrame(preds), "vip": pd.DataFrame(vips),
                "model_audit": pd.DataFrame(), "failures": pd.DataFrame(fails)}

    out, _, summary = _run(
        tmp_path, component_selection="cv", max_components=3,
        preprocessor=_FakePreprocessor(feature_ids), backend=backend)
    curve = pd.read_csv(out / "plsda_nested_component_selection.csv")
    assert set(curve["component"].unique()) == {1, 2, 3}
    chosen = curve.loc[curve["chosen"].astype(bool)]
    assert len(chosen) == 3
    assert set(chosen["component"]) == {2}
    inner_best = float(curve.loc[curve["component"] == 2, "Q2"].min())
    assert inner_best == pytest.approx(1.0)
    assert summary["chosen_h_by_fold"] == {1: 2, 2: 2, 3: 2}
    # The outer estimate is not the inner selection score.
    assert summary["q2_outer_global"] is not None
    assert summary["q2_outer_global"] < inner_best


def test_capacity_is_bounded_by_real_train_rank_not_k_minus_1(tmp_path):
    # Binary classes -> K-1 = 1; the real inner-training rank must still allow
    # more candidates when the training fold supports them.
    binary = ["A"] * 6 + ["B"] * 6
    out, _, _ = _run(
        tmp_path, component_selection="cv", groups=binary, n_features=12,
        backend=_perfect_backend({s: g for s, g in zip(BIOS, binary)}))
    curve = pd.read_csv(out / "plsda_nested_component_selection.csv")
    assert curve["component"].max() > len(set(binary)) - 1


def test_infeasible_fixed_capacity_is_unavailable_with_reason(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    preprocessor = _FakePreprocessor(feature_ids)
    summary = pv.run_fold_preprocessing_validation(
        str(tmp_path / "out"),
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=9, component_selection="fixed", cv_folds=3, inner_folds=2,
        seed=123,
        fit_preprocessor=preprocessor.fit,
        transform_preprocessor=preprocessor.transform,
        state_loader=_state_loader,
        backend=_perfect_backend({s: g for s, g in zip(BIOS, GROUPS)}),
    )
    assert summary["available"] is False
    assert summary["q2_outer_global"] is None
    assert any(failure.get("stage") == "outer_rank" for failure in summary["failures"])


# ===================== Q2 definitions =====================

def test_perfect_outer_predictions_give_q2_one_for_both_declared_denominators(tmp_path):
    out, _, summary = _run(tmp_path)
    assert summary["q2_outer_global"] == pytest.approx(1.0)
    assert summary["q2_outer_trainmean"] == pytest.approx(1.0)
    metrics = pd.read_csv(out / "plsda_fold_validation_metrics.csv")
    assert {"q2_global", "q2_trainmean", "press", "baseline_press_trainmean"} <= set(metrics.columns)
    audit = (out / "plsda_fold_validation_audit.txt").read_text(encoding="utf-8")
    assert "Q2_outer_global" in audit
    assert "Q2_outer_trainmean" in audit
    assert "native_ropls_Q2" in audit


# ===================== permutation protocol =====================

def test_incomplete_permutation_budget_keeps_failures_and_no_pvalue(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    sample_group = {sample: group for sample, group in zip(BIOS, GROUPS)}
    base = _perfect_backend(sample_group)

    def backend(requests, work_dir, scale_code, levels_y):
        if any(str(r["request_id"]).startswith("perm") for r in requests):
            raise RuntimeError("synthetic permutation backend failure")
        return base(requests, work_dir, scale_code, levels_y)

    out = tmp_path / "out"
    summary = pv.run_fold_preprocessing_validation(
        str(out),
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=2, component_selection="fixed", cv_folds=3, inner_folds=2,
        seed=123, n_permutations=2,
        fit_preprocessor=_FakePreprocessor(feature_ids).fit,
        transform_preprocessor=_FakePreprocessor(feature_ids).transform,
        state_loader=_state_loader,
        backend=backend,
    )
    assert summary["n_permutations_requested"] == 2
    assert summary["n_permutations_valid"] == 0
    assert summary["pQ2"] is None
    perm = pd.read_csv(out / "plsda_fold_permutation.csv")
    assert len(perm) == 2
    assert set(perm["status"]) == {"failed"}


def test_complete_permutation_budget_yields_declared_pvalue(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    out = tmp_path / "out"
    summary = pv.run_fold_preprocessing_validation(
        str(out),
        input_dir=str(tmp_path),
        metadata_csv=metadata,
        preprocessing_input_dir=pre_path,
        pred_components=2, component_selection="fixed", cv_folds=3, inner_folds=2,
        seed=123, n_permutations=3,
        fit_preprocessor=_FakePreprocessor(feature_ids).fit,
        transform_preprocessor=_FakePreprocessor(feature_ids).transform,
        state_loader=_state_loader,
        backend=_perfect_backend({s: g for s, g in zip(BIOS, GROUPS)}),
    )
    assert summary["n_permutations_valid"] == 3
    # observed Q2 == 1.0 and a permuted label set cannot reach it with the fake
    # perfect predictor, so the declared formula gives 1/(3+1).
    assert summary["pQ2"] == pytest.approx(1.0 / 4.0)
    audit = (out / "plsda_fold_validation_audit.txt").read_text(encoding="utf-8")
    assert "pQ2=" in audit


def test_subject_permutation_broadcasts_one_label_per_subject():
    samples = ["S1", "S2", "S3", "S4"]
    subjects = {"S1": "P1", "S2": "P1", "S3": "P2", "S4": "P2"}
    labels = np.array(["A", "A", "B", "B"], dtype=object)
    permuted = pv._permute_subject_labels(labels, samples, subjects, 123)
    assert permuted[0] == permuted[1]
    assert permuted[2] == permuted[3]
    assert sorted(permuted.tolist()) == sorted(labels.tolist())


def test_paired_subject_folds_and_permutation_keep_subject_blocks():
    samples = [f"S{i}" for i in range(8)]
    subjects = {sample: f"P{i // 2}" for i, sample in enumerate(samples)}
    labels = np.array(["A", "B"] * 4, dtype=object)
    # Set context subject mapping without constructing unrelated pipeline fields.
    ctx = pv._PlanContext.__new__(pv._PlanContext)
    ctx.subject_of_sample = subjects
    ctx.seed = 123
    folds = pv._folds_for_samples(ctx, samples, labels, 2)
    for subject in set(subjects.values()):
        assert len({folds[i] for i, sample in enumerate(samples) if subjects[sample] == subject}) == 1
    permuted = pv._permute_subject_labels(labels, samples, subjects, 123)
    for i in range(0, len(samples), 2):
        assert sorted(permuted[i:i + 2].tolist()) == ["A", "B"]


def test_subject_permutation_eligibility_blocks_undeclared_or_mixed_patterns():
    samples = ["a1", "a2", "b1", "b2"]
    labels = np.array(["A", "B", "A", "B"], dtype=object)
    paired = {"a1": "a", "a2": "a", "b1": "b", "b2": "b"}
    assert pv._subject_permutation_eligibility(labels, samples, paired, False)["status"] == "blocked"
    assert pv._subject_permutation_eligibility(labels, samples, paired, True)["status"] == "applicable"
    mixed_labels = np.array(["A", "B", "A", "A"], dtype=object)
    assert pv._subject_permutation_eligibility(
        mixed_labels, samples, paired, True
    )["status"] == "not_applicable"


def test_unpermitted_subject_permutations_are_reported_blocked(tmp_path):
    groups = ["A", "B"] * 6
    pre_path, metadata, feature_ids = _write_case(tmp_path, groups=groups)
    meta = pd.read_csv(metadata)
    meta["Subject"] = [f"P{i // 2}" for i in range(len(meta))]
    meta.to_csv(metadata, index=False)
    preprocessor = _FakePreprocessor(feature_ids)
    sample_group = dict(zip(BIOS, groups))
    summary = pv.run_fold_preprocessing_validation(
        str(tmp_path / "out"), input_dir=str(tmp_path), metadata_csv=metadata,
        preprocessing_input_dir=pre_path, pred_components=2, cv_folds=2, inner_folds=2,
        n_permutations=2, subject_column="Subject",
        fit_preprocessor=preprocessor.fit, transform_preprocessor=preprocessor.transform,
        state_loader=_state_loader, backend=_perfect_backend(sample_group),
    )
    rows = pd.read_csv(tmp_path / "out" / "plsda_fold_permutation.csv")
    assert rows["status"].tolist() == ["blocked", "blocked"]
    assert rows["Q2_global"].isna().all()
    assert summary["pQ2"] is None
    assert summary["subject_permutation_eligibility"]["status"] == "blocked"


# ===================== VIP stability denominator =====================

def test_vip_stability_denominator_never_turns_missing_into_zero(tmp_path):
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    # F001 never receives a VIP row (never in a training feature space);
    # F002 is always NaN (not computable); F003..F008 are finite 1.5.
    vip_values = {fid: 1.5 for fid in feature_ids[2:]}
    vip_values[feature_ids[1]] = np.nan
    out, _, _ = _run(
        tmp_path, preprocessor=_FakePreprocessor(feature_ids),
        backend=_perfect_backend({s: g for s, g in zip(BIOS, GROUPS)}, vip_values=vip_values))
    stability = pd.read_csv(out / "plsda_vip_stability.csv", dtype={"feature_id": str}).set_index("feature_id")
    absent = stability.loc[feature_ids[0]]
    assert absent["n_in_training_space"] == 0
    assert np.isnan(float(absent["vip_mean"]))
    assert absent["vip_denominator_note"] == "not_in_training_space"
    not_computable = stability.loc[feature_ids[1]]
    assert not_computable["n_in_training_space"] == 3
    assert not_computable["n_vip_computable"] == 0
    assert not_computable["vip_denominator_note"] == "vip_not_computable"
    computable = stability.loc[feature_ids[2]]
    assert computable["n_in_training_space"] == 3
    assert computable["n_vip_computable"] == 3
    assert computable["freq_above_threshold"] == pytest.approx(1.0)
    jaccard = pd.read_csv(out / "plsda_vip_stability_jaccard.csv")
    assert len(jaccard) == 3


# ===================== outputs / audit =====================

def test_scope_outputs_and_audit_marker_exist(tmp_path):
    out, _, summary = _run(tmp_path)
    for name in ("plsda_fold_validation_folds.csv",
                 "plsda_fold_validation_metrics.csv",
                 "plsda_fold_validation_predictions.csv",
                 "plsda_fold_validation_inner_predictions.csv",
                 "plsda_nested_component_selection.csv",
                 "plsda_vip_stability.csv",
                 "plsda_vip_stability_jaccard.csv",
                 "plsda_fold_validation_audit.txt",
                 "plsda_fold_validation_audit.json"):
        assert (out / name).is_file(), name
    audit = (out / "plsda_fold_validation_audit.txt").read_text(encoding="utf-8")
    assert "validation_scope=fold_preprocessing" in audit
    assert "no K-1 or 4 component cap" in audit
    assert "sklearn_used=FALSE" in audit
    folds = pd.read_csv(out / "plsda_fold_validation_folds.csv")
    assert set(folds["sample"]) == set(BIOS)
    predictions = pd.read_csv(out / "plsda_fold_validation_predictions.csv")
    assert {"sample", "group", "outer_fold", "chosen_h", "predicted_group"} <= set(
        predictions.columns)
    assert {"pred_A", "pred_B", "pred_C", "pred_D"} <= set(predictions.columns)


# ===================== persistent R worker plumbing =====================

_FAKE_R_WORKER = r'''
import os
import re
import sys


def _outdir_from_script(script):
    match = re.search(r'outdir <- "([^"]*)"', script)
    if match is None:
        raise RuntimeError("no outdir token in the batch script")
    return match.group(1)


def main():
    sys.stdout.write("PLSDARUNNER_READY\n")
    sys.stdout.flush()
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        token, _, script_path = line.rstrip("\n").partition("\t")
        if not token:
            continue
        sys.stdout.write("PLSDARUNNER_BATCH_BEGIN %s\n" % token)
        sys.stdout.flush()
        try:
            with open(script_path, encoding="utf-8") as handle:
                outdir = _outdir_from_script(handle.read())
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, "ropls_fold_runtime_info.txt"), "w",
                      encoding="utf-8") as handle:
                handle.write("backend=R/ropls\nworker=fake-python-emulator\n")
            for name in ("ropls_fold_predictions.csv", "ropls_fold_vip.csv",
                         "ropls_fold_model_audit.csv", "ropls_fold_failures.csv"):
                with open(os.path.join(outdir, name), "w", encoding="utf-8"):
                    pass
            status, message = "OK", ""
        except Exception as exc:  # pragma: no cover - test scaffolding
            status, message = "ERROR", str(exc).replace("\n", " ")
        sys.stdout.write("PLSDARUNNER_BATCH_END %s %s %s\n" % (token, status, message))
        sys.stdout.flush()


if __name__ == "__main__":
    main()
'''


def _fake_worker_factory(tmp_path, starts):
    emulator = tmp_path / "fake_worker.py"
    emulator.write_text(_FAKE_R_WORKER, encoding="utf-8")

    def factory(argv, **kwargs):
        starts.append(list(argv))
        return subprocess.Popen([sys.executable, str(emulator)], **kwargs)

    return factory


def _minimal_request(tmp_path, request_id="observed_of1_outer_h1"):
    return {
        "request_id": request_id,
        "h": 1,
        "train_csv": str(tmp_path / f"{request_id}_train.csv"),
        "train_meta_csv": str(tmp_path / f"{request_id}_meta.csv"),
        "test_ids": ["of1"],
        "test_csvs": [str(tmp_path / f"{request_id}_test.csv")],
    }


def test_persistent_render_swaps_the_quit_guard_and_pins_the_seed():
    one_shot = pv._render_fold_script("/m.csv", "/o", "standard", ["A", "B"])
    persistent = pv._render_fold_script("/m.csv", "/o", "standard", ["A", "B"],
                                        seed=7, persistent=True)
    assert "quit(status = 20)" in one_shot
    assert "quit(status = 20)" not in persistent
    assert "set.seed(1)" in one_shot
    assert "set.seed(7)" in persistent


def test_worker_script_renders_without_leftover_tokens(tmp_path):
    script = pv._render_worker_script(str(tmp_path))
    assert "@@" not in script
    assert "PLSDARUNNER_READY" in script
    assert "local = new.env(parent = globalenv())" in script


def test_persistent_runner_reuses_a_single_process_for_many_batches(tmp_path):
    starts = []
    runner = pv._PersistentRRunner(
        str(tmp_path / "runs"), seed=5, popen_factory=_fake_worker_factory(tmp_path, starts),
        rscript="/fake/Rscript")
    try:
        first = runner.run([_minimal_request(tmp_path)],
                           str(tmp_path / "runs" / "observed_outer"), "standard", ["A", "B"])
        second = runner.run([_minimal_request(tmp_path, "perm1_of1_outer_h1")],
                            str(tmp_path / "runs" / "perm1_outer"), "standard", ["A", "B"])
    finally:
        runner.close()
    assert len(starts) == 1, starts
    assert first["runtime"]["backend"] == "R/ropls"
    assert second["runtime"]["backend"] == "R/ropls"
    worker_log = tmp_path / "runs" / "_r_worker" / "ropls_worker.log"
    assert worker_log.is_file()
    batch_log = (tmp_path / "runs" / "observed_outer" / "ropls_fold.log").read_text(encoding="utf-8")
    assert "status=OK" in batch_log
    # Two batches must have been dispatched to the one worker.
    assert "batch000000" in batch_log


def test_persistent_runner_startup_failure_is_visible(tmp_path):
    def factory(argv, **kwargs):
        return subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(3)"], **kwargs)

    runner = pv._PersistentRRunner(
        str(tmp_path / "runs"), popen_factory=factory, rscript="/fake/Rscript")
    with pytest.raises(RuntimeError, match="启动失败"):
        runner.run([_minimal_request(tmp_path)], str(tmp_path / "runs" / "x"),
                   "standard", ["A", "B"])


def test_injected_backend_never_starts_the_default_r_worker(tmp_path, monkeypatch):
    created = []

    def boom(*args, **kwargs):
        created.append(args)
        raise AssertionError("the default persistent worker must not be created")

    monkeypatch.setattr(pv, "_PersistentRRunner", boom)
    _out, _preprocessor, summary = _run(tmp_path, n_permutations=1)
    assert created == []
    assert summary["n_permutations_valid"] == 1


def test_default_run_closes_the_worker_when_the_plan_raises(tmp_path, monkeypatch):
    """A crash inside the validation must still stop the shared R worker."""
    closed = []

    class _RecordingRunner:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, requests, work_dir, scale_code, levels_y):
            raise RuntimeError("synthetic backend crash")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(pv, "_PersistentRRunner", _RecordingRunner)
    pre_path, metadata, feature_ids = _write_case(tmp_path)
    with pytest.raises(RuntimeError, match="synthetic backend crash"):
        pv.run_fold_preprocessing_validation(
            str(tmp_path / "out"), input_dir=str(tmp_path), metadata_csv=metadata,
            preprocessing_input_dir=pre_path,
            pred_components=2, component_selection="fixed", cv_folds=3, inner_folds=2,
            seed=123, fit_preprocessor=_FakePreprocessor(feature_ids).fit,
            transform_preprocessor=_FakePreprocessor(feature_ids).transform,
            state_loader=_state_loader,
        )
    assert closed == [True]


# ===================== real R backend integration =====================

@pytest.mark.integration
def test_real_ropls_fold_backend_batch(tmp_path):
    import shutil

    if not shutil.which("Rscript"):
        pytest.skip("Rscript is required for the real ropls fold backend")
    rng = np.random.default_rng(3)
    levels = ["A", "B"]
    train = pd.DataFrame({"feature_id": [f"F{i:02d}" for i in range(6)],
                          "mz": 100.0 + np.arange(6), "rt_med": 5.0 + np.arange(6)})
    for j, sample in enumerate(["T1", "T2", "T3", "T4"]):
        train[sample] = rng.lognormal(7, 0.2, 6) + (2.0 if sample in {"T3", "T4"} else 0.0)
    train.to_csv(tmp_path / "train.csv", index=False)
    pd.DataFrame({"Sample": ["T1", "T2", "T3", "T4"],
                  "Group": ["A", "A", "B", "B"]}).to_csv(tmp_path / "train_meta.csv", index=False)
    test = train.copy()
    test[["T1", "T2", "T3", "T4"]] = rng.lognormal(7, 0.2, (6, 4))
    test.to_csv(tmp_path / "test.csv", index=False)
    request = {
        "request_id": "of1_outer_h2", "kind": "outer", "outer_fold": 1, "inner_fold": None,
        "h": 2, "train_samples": ["T1", "T2", "T3", "T4"],
        "test_samples": ["T1", "T2", "T3", "T4"],
        "train_csv": str(tmp_path / "train.csv"),
        "train_meta_csv": str(tmp_path / "train_meta.csv"),
        "test_ids": ["of1"], "test_csvs": [str(tmp_path / "test.csv")],
    }
    bad = dict(request, request_id="of1_outer_h99", h=99)
    result = pv._run_ropls_fold_backend(
        [request, bad], str(tmp_path / "r"), "standard", levels)
    predictions = result["predictions"]
    assert len(predictions) == 4
    assert {"request_id", "test_id", "sample", "A", "B"} <= set(predictions.columns)
    assert set(predictions["sample"]) == {"T1", "T2", "T3", "T4"}
    vip = result["vip"]
    assert len(vip) == 6
    assert np.isfinite(pd.to_numeric(vip["vip"])).all()
    # The infeasible component request must be an explicit failure, not a number.
    failures = result["failures"]
    assert len(failures) == 1
    assert "rank" in str(failures.iloc[0]["reason"])
    assert (tmp_path / "r" / "ropls_fold_runtime_info.txt").is_file()
