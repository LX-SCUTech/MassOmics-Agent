"""Real R proof for the explicitly allowed degenerate permutation-fold predictor."""

import subprocess
import json

import numpy as np
import pandas as pd

import pytest

from src.tools import ropls_plsda as rp


def run_helper_r(tmp_path, body):
    script = tmp_path / "helper_contract.R"
    script.write_text(
        rp._r_libpaths_prefix() + "\n" + rp._R_FIT_PREDICT_HELPERS + "\n" + r'''
levels_y <- c("B", "A", "C")
K <- length(levels_y)
scaleC <- "none"
Xtr <- cbind(F1 = 1:4, F2 = c(1, 3, 2, 5))
Ytr <- cbind(B = rep(1, 4), A = rep(0, 4), C = rep(0, 4))
''' + body,
        encoding="utf-8",
    )
    process = subprocess.run([rp._get_rscript(), str(script)], capture_output=True,
                             text=True, timeout=90)
    (tmp_path / "helper_contract.stdout.log").write_text(process.stdout)
    (tmp_path / "helper_contract.stderr.log").write_text(process.stderr)
    assert process.returncode == 0, process.stdout + process.stderr


@pytest.mark.integration
def test_permutation_only_constant_response_predictor_uses_training_mean(tmp_path):
    run_helper_r(tmp_path, r'''
fit <- fit_ropls(Xtr, Ytr, 1L, allow_constant_response = TRUE)
stopifnot(is.null(fit$model), isTRUE(fit$constant_response),
          identical(fit$prediction_method, "training_response_mean"),
          fit$effective_components == 0L)
test_x <- cbind(F1 = c(10, 20), F2 = c(30, 40))
pred <- predict_response(fit, test_x)
changed <- predict_response(fit, test_x * 1e12 + 123)
expected <- matrix(rep(colMeans(Ytr), each = 2L), nrow = 2L,
                   dimnames = list(NULL, levels_y))
stopifnot(identical(dim(pred), c(2L, 3L)), identical(colnames(pred), levels_y),
          isTRUE(all.equal(pred, expected)), isTRUE(all.equal(pred, changed)))
''')


@pytest.mark.integration
def test_constant_response_permission_does_not_relax_other_fit_errors(tmp_path):
    run_helper_r(tmp_path, r'''
expect_error <- function(expr, pattern = NULL) {
  message <- tryCatch({force(expr); NA_character_}, error = function(e) conditionMessage(e))
  stopifnot(!is.na(message), !grepl("unused argument", message))
  if (!is.null(pattern)) stopifnot(grepl(pattern, message))
}
expect_error(fit_ropls(Xtr, Ytr, 1L), "no non-constant one-hot response")
constant_x <- Xtr * 0 + 1
expect_error(fit_ropls(constant_x, Ytr, 1L, allow_constant_response = TRUE),
             "all X columns are constant")
for (bad_value in c(NA_real_, NaN, Inf)) {
  invalid_y <- Ytr
  invalid_y[1L, 1L] <- bad_value
  expect_error(fit_ropls(Xtr, invalid_y, 1L, allow_constant_response = TRUE))
}
for (invalid_y in list(Ytr * 2, Ytr * 0, Ytr + .2)) {
  expect_error(fit_ropls(Xtr, invalid_y, 1L, allow_constant_response = TRUE))
}
''')


@pytest.mark.integration
@pytest.mark.parametrize("selection_mode", ["fixed", "cv"])
def test_real_ropls_keeps_all_permutations_when_a_training_fold_has_one_class(tmp_path, selection_mode):
    # R sample.int with seed=13 makes the FIRST permutation's second training
    # fold single-class under the actual production stratified split. This seed
    # was selected solely to exercise that boundary, before examining p-values.
    seed, n_permutations = 13, 10
    samples = [f"S{i}" for i in range(8)]
    groups = ["A"] * 2 + ["B"] * 4 + ["C"] * 2
    values = np.random.default_rng(42).lognormal(6., .4, (16, 8))
    frame = pd.DataFrame({"feature_id": [f"F{i:02d}" for i in range(16)],
                          "mz": 100. + np.arange(16), "rt_med": 10. + np.arange(16)})
    for i, sample in enumerate(samples):
        frame[sample] = values[:, i]
    frame.to_csv(tmp_path / "feature_table_filtered_imputed.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": groups, "Role": "sample"}).to_csv(metadata, index=False)
    output = tmp_path / "output"
    kwargs = {"max_components": 2} if selection_mode == "cv" else {}

    rp.run_ropls_plsda(str(tmp_path), str(output), str(metadata), pred_components=1,
                      n_permutations=n_permutations, cv_folds=2, seed=seed,
                      ncomp_pca=2, component_selection=selection_mode, **kwargs)

    permutations = pd.read_csv(output / "plsda_permutation.csv")
    assert permutations.columns.tolist() == ["permutation", "R2Y_last_component", "Q2_last_component"]
    assert permutations["permutation"].tolist() == list(range(1, n_permutations + 1))
    assert np.isfinite(permutations.to_numpy(dtype=float)).all()
    audit = pd.read_csv(output / "plsda_permutation_fold_audit.csv")
    assert audit.columns.tolist() == ["permutation", "fold", "component", "n_train", "n_test",
                                      "prediction_method", "effective_components", "training_class_count"]
    assert len(audit) == n_permutations * 2 * (2 if selection_mode == "cv" else 1)
    assert not audit.duplicated(["permutation", "fold", "component"]).any()
    degenerate = audit.loc[audit["prediction_method"] == "training_response_mean"]
    normal = audit.loc[audit["prediction_method"] == "ropls"]
    assert len(degenerate) > 0
    assert ((degenerate["permutation"] == 1) & (degenerate["fold"] == 2)).any()
    assert degenerate["effective_components"].eq(0).all()
    assert degenerate["training_class_count"].eq(1).all()
    assert len(normal) > 0
    assert normal["effective_components"].eq(normal["component"]).all()
    assert normal["training_class_count"].gt(1).all()
    assert len(degenerate) + len(normal) == len(audit)
    metrics = pd.read_csv(output / "plsda_metrics.csv").iloc[-1]
    for statistic, pvalue in [("R2Y", "pR2Y"), ("Q2", "pQ2")]:
        expected = (1 + (permutations[f"{statistic}_last_component"] >= metrics[statistic]).sum()) / (n_permutations + 1)
        assert metrics[pvalue] == pytest.approx(expected)
    scores = pd.read_csv(output / "plsda_scores.csv")
    vip = pd.read_csv(output / "vip_scores.csv")
    assert len(scores) == 8
    score_components = scores.filter(regex=r"^comp\d+$")
    assert score_components.shape[1] >= 1
    assert np.isfinite(score_components.to_numpy(dtype=float)).all()
    assert len(vip) == 16 and np.isfinite(vip["VIP"]).all()
    assert (output / "ropls_model.rds").stat().st_size > 0
    assert "backend=R/ropls" in (output / "ropls_runtime_info.txt").read_text()
    (tmp_path / "permutation_contract_result.json").write_text(json.dumps({
        "selection_mode": selection_mode, "seed": seed, "n_permutations": n_permutations,
        "permutation_rows": len(permutations), "fold_audit_rows": len(audit),
        "degenerate_fold_fits": len(degenerate), "normal_ropls_fold_fits": len(normal),
        "pvalue_denominator": n_permutations + 1, "score_rows": len(scores), "vip_rows": len(vip),
    }, indent=2) + "\n")
