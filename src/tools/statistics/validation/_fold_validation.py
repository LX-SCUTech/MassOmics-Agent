"""Matrix-level fold / nested PLS-DA validation with train-only preprocessing.

This module implements the design D4 ``validation_scope="fold_preprocessing"``
capability.  It is the validation owner for the real R/ropls backend: every
inner/outer split re-fits the *stateful* preprocessing (feature filtering, kNN
imputation donor selection, any learned scale) on the training samples only and
then freezes it to transform the held-out samples.  Model fitting, response
prediction and VIP extraction are performed by the real ``ropls`` backend
(``ropls::opls(orthoI = 0)`` + ``predict()`` + ``getVipVn()``); no sklearn model
is fitted here.

Hard boundaries (not silently downgraded)
-----------------------------------------
- Preprocessing helpers come from the shared imputation module
  (``fit_feature_preprocessor`` / ``transform_feature_preprocessor``).  If they
  are missing this module raises: it never copies a second kNN and never falls
  back to ``fixed_matrix``.
- Measurement state comes from the T1 owner (``load_measurement_state``).
- A fitted preprocessor must report ``train_samples`` and ``donor_samples``.  A
  held-out sample appearing in either is a leakage error.
- ``transform_feature_preprocessor`` has no label/metadata argument, so test
  labels structurally cannot enter the transform.
- Component capacity is bounded by the *real* per-split training rank
  ``min(n_train - 1, n_features_train)``; it is never forced to ``K - 1`` or 4.
- A fold that cannot be split or fitted marks the nested estimate
  ``unavailable`` with the concrete reason instead of fabricating a number.

Nesting
-------
``component_selection="fixed"``: each outer fold re-fits preprocessing and the
fixed component count, predicts the outer test fold.
``component_selection="cv"``: for every outer training set an inner stratified
fold loop (same seed) re-fits preprocessing per inner split; the component count
is chosen by the maximum inner out-of-fold Q2 (first maximum, ties -> smallest
H) and only then is the whole outer training set re-preprocessed and fitted at
the chosen H to predict the outer test fold.  The outer estimate is therefore
not the inner selection score.

Q2 definitions (declared and written to the audit)
--------------------------------------------------
- ``Q2_outer_global``: ``1 - PRESS/SST`` with ``SST`` the globally centred
  one-hot SST over all biological samples (compatibility denominator, same
  family as the legacy fixed-matrix Q2 but here on fold-local preprocessed
  models).
- ``Q2_outer_trainmean``: ``1 - sum(PRESS_f) / sum(PRESS_baseline_f)`` where the
  per-fold baseline is the training-fold class-mean one-hot vector.
The two definitions are never pooled into one column, and neither is ropls'
native ``Q2(cum)``.

Permutation
-----------
Every permutation repeats the full protocol: labels are permuted, stratified
folds are regenerated from the permuted labels with the same seed, and label
dependent preprocessing/selection is re-run.  ``pQ2`` is only reported as
``(1 + #{perm >= observed}) / (n + 1)`` when all ``n`` permutations produced a
valid statistic; failed permutations are kept with their reason and the p-value
stays unavailable.

Backend process reuse
---------------------
The default backend is a single long-lived real R/ropls worker
(``_PersistentRRunner``) started lazily on the first non-empty batch and closed
in a ``finally`` block.  Each batch is still an independent, fully rendered R
script (``_render_fold_script``) that the worker evaluates with
``source(path, local = new.env(parent = globalenv()))``, so no fitted model state
can carry across label realisations; only the R/ropls startup is shared.  Every
batch pins the ropls-internal RNG with ``set.seed(ctx.seed)`` so the reusable
worker and the legacy one-shot ``_run_ropls_fold_backend`` start from the same
state.  An explicitly injected ``backend`` is used unchanged and never starts the
worker.

VIP stability
-------------
VIP is exported from the *outer training models* (never averaged from a single
full model).  The denominator distinguishes "feature not in the training feature
space" from "VIP not computable": a missing feature is never turned into 0.
"""
from __future__ import annotations

import concurrent.futures
import json
import multiprocessing
from pathlib import Path
import os
import signal
import subprocess
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Callable

import numpy as np
import pandas as pd

__all__ = [
    "run_fold_preprocessing_validation",
    "resolve_preprocessing_input",
]

_FOLD_RUNS_SUBDIR = "_plsda_fold_runs"
_FOLD_INPUTS_SUBDIR = "_plsda_fold_inputs"
_R_WORKER_SUBDIR = "_r_worker"

# Line protocol between Python and the long-lived R worker.  The tokens contain
# no "@@" so they cannot be confused with the "unresolved template token" check.
_WORKER_READY_TOKEN = "PLSDARUNNER_READY"
_BATCH_END_TOKEN = "PLSDARUNNER_BATCH_END"

# Bound startup and per-batch waits so a dead worker cannot hang validation.
_R_WORKER_STARTUP_TIMEOUT_SECONDS = 900.0
_R_BATCH_TIMEOUT_SECONDS = 3600.0
_DEAD_WORKER_DRAIN_SECONDS = 0.2


# ---------------------------------------------------------------------------
# dependency resolution (shared preprocessing fit/transform, T1 state loader, real R runner)
# ---------------------------------------------------------------------------

def _resolve_preprocessor(fit=None, transform=None):
    """Resolve the pure shared preprocessing fit/transform helpers or fail loudly."""
    if fit is None or transform is None:
        from src.tools.shared.preprocessing import imputation

        if fit is None:
            fit = getattr(imputation, "fit_feature_preprocessor", None)
        if transform is None:
            transform = getattr(imputation, "transform_feature_preprocessor", None)
    missing = [
        name
        for name, fn in (
            ("fit_feature_preprocessor", fit),
            ("transform_feature_preprocessor", transform),
        )
        if not callable(fn)
    ]
    if missing:
        raise RuntimeError(
            "fold_preprocessing 不可用：共享预处理缺少纯计算 fit/transform helper "
            f"{missing}；拒绝静默降级为 fixed_matrix，也不在本模块复制另一套 kNN。"
        )
    return fit, transform


def _resolve_state_loader(loader=None):
    """Resolve the T1 ``load_measurement_state`` loader or fail loudly."""
    if loader is None:
        try:
            from src import measurement_provenance as mp
        except Exception as exc:  # pragma: no cover - depends on T1 landing
            raise RuntimeError(
                "fold_preprocessing 不可用：无法导入 src.measurement_provenance (T1 "
                "load_measurement_state)。"
            ) from exc
        loader = getattr(mp, "load_measurement_state", None)
    if not callable(loader):
        raise RuntimeError(
            "fold_preprocessing 不可用：measurement_provenance.load_measurement_state 缺失，"
            "无法获得插补前测量状态。"
        )
    return loader


def resolve_preprocessing_input(input_dir: str | None, explicit: str | None) -> str:
    """Resolve the unfiltered matrix from this producer only, never a nearby run."""
    from src.measurement_provenance import STATE_FILE, load_table_views, verified_view_path
    from src.table_contracts import table_sha256

    provided = Path(explicit).resolve() if explicit else None
    if provided and not provided.exists():
        raise FileNotFoundError(f"preprocessing_input_dir 不存在: {provided}")
    root = Path(input_dir or explicit or ".").resolve()
    if root.is_file():
        root = root.parent
    if (root / "pre_statistics").is_dir():
        root = root / "pre_statistics"
    if provided and not (root / "_provenance" / "processing_audit.json").is_file():
        if (root / "feature_table_pre_imputation.csv").exists():
            raise ValueError(f"02 折内验证缺少处理记录: {root}")
        root = provided.parent if provided.is_file() else provided
        if (root / "pre_statistics").is_dir():
            root = root / "pre_statistics"
    audit_path = root / "_provenance" / "processing_audit.json"
    audit = {}
    if audit_path.is_file():
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"折内验证的处理记录损坏: {audit_path}") from exc
        if not isinstance(audit, dict):
            raise ValueError(f"折内验证的处理记录格式错误: {audit_path}")
    if audit.get("tool") != "pre_statistics":
        # Standalone callers may supply raw CSVs without an 02 run.
        if provided and provided.is_file():
            views = load_table_views(provided)
            if (not any(v["kind"].startswith("preprocessing_") for v in views)
                    and not any(v.get("post_knn_matrix") for v in views)
                    and provided.name not in {"feature_table_post_impute.csv", "feature_table_model.csv",
                                              "feature_table_linear.csv",
                                              "feature_table_filtered_imputed.csv",
                                              "feature_table_filtered_preimputation.csv"}):
                return str(provided)
        raise ValueError(f"折内验证缺少可核验的 pre_imputation_view: {audit_path}")

    entries = audit.get("feature_views")
    if not isinstance(entries, list) or not all(isinstance(v, dict) for v in entries):
        raise ValueError("02 处理记录中的数据表声明损坏")
    records = [v for v in entries if v.get("kind") == "statistics_input"]
    if len(records) != 1 or audit.get("status") != "success":
        raise ValueError("02 未发布唯一的折内验证输入")
    record = records[0]
    if (record.get("step") != 0 or record.get("pre_imputation") is not True
            or record.get("post_knn_matrix") is not False or not record.get("sha256")
            or not record.get("processing_audit_path") or not record.get("path")
            or record.get("path") != audit.get("pre_imputation_view")):
        raise ValueError("折内验证必须使用特征过滤、KNN 填补前的真实输入")
    # A materialized supervised input carries the original producer audit.
    producer = Path(record["processing_audit_path"]).resolve().parent.parent
    if producer != root:
        selected = load_table_views(root)
        sources = {Path(v["source_path"]).resolve().parent for v in selected if v.get("source_path")}
        if sources != {producer} or (producer / "_provenance" / "processing_audit.json").read_bytes() != audit_path.read_bytes():
            raise ValueError("折内验证的临时输入与原始生产者不一致")
    if Path(record["processing_audit_path"]).resolve() != producer / "_provenance" / "processing_audit.json":
        raise ValueError("折内验证处理记录位置不一致")
    if record not in load_table_views(producer, require_preprocessing=True):
        raise ValueError("折内验证数据表与来源记录不一致")
    path = verified_view_path(record, producer)
    if provided and provided not in {path, producer, producer.parent}:
        raise ValueError("指定输入与本次折内验证的填补前表不一致")
    state = producer / "_provenance" / STATE_FILE
    if (record.get("measurement_state_sha256") or "") != (table_sha256(state) if state.is_file() else ""):
        raise ValueError("折内验证的原始测量状态缺失或已改变")
    return str(path)


def _check_fold_identity(path, frame, samples, roles):
    from src.measurement_provenance import load_table_views

    for view in load_table_views(path):
        if view.get("pre_imputation") and Path(view["path"]).resolve() == Path(path).resolve():
            if (view["feature_ids"] != frame.feature_id.astype(str).tolist()
                    or view["sample_ids"] != samples
                    or view.get("sample_roles") != {s: roles[s] for s in samples}):
                raise ValueError("折内验证的特征、样本或样本角色与原始输入不一致")


def _onehot(labels, levels: list[str]) -> np.ndarray:
    labels = np.asarray(labels, dtype=object)
    out = np.zeros((len(labels), len(levels)), dtype=float)
    for j, level in enumerate(levels):
        out[:, j] = (labels == level).astype(float)
    return out


def _stratified_folds(groups, n_folds: int, seed: int) -> np.ndarray:
    from src.tools.statistics.supervised._ropls import _stratified_folds as impl

    return impl(groups, n_folds, seed)


def _folds_for_samples(ctx: _PlanContext, samples, labels, n_folds: int) -> np.ndarray:
    if ctx.subject_of_sample is None:
        return _stratified_folds(labels, n_folds, ctx.seed)
    from src.tools.statistics.supervised._ropls import _subject_folds
    subjects = [ctx.subject_of_sample[str(sample)] for sample in samples]
    return _subject_folds(labels, subjects, n_folds, ctx.seed)


def _subject_permutation_eligibility(labels, samples, subject_of_sample, declared: bool) -> dict[str, str]:
    """Check whether declared subject-level exchange supports a permutation."""
    if not declared:
        return {"status": "blocked", "mode": "none",
                "reason": "subject exchangeability was not declared"}
    labels = np.asarray(labels, dtype=object)
    by_subject: dict[str, list[Any]] = {}
    for sample, label in zip(samples, labels):
        by_subject.setdefault(str(subject_of_sample[str(sample)]), []).append(label)
    patterns = [tuple(sorted(pd.Series(values).value_counts().items(), key=lambda item: str(item[0])))
                for values in by_subject.values()]
    if all(len(pattern) == 1 for pattern in patterns):
        strata: dict[int, set[Any]] = {}
        for values in by_subject.values():
            strata.setdefault(len(values), set()).add(values[0])
        if not any(len(levels) > 1 for levels in strata.values()):
            return {"status": "not_applicable", "mode": "subject_block",
                    "reason": "no same-size subject blocks contain different groups to exchange"}
        return {"status": "applicable", "mode": "subject_block",
                "reason": "declared exchange between subjects with equal replicate counts"}
    if patterns and all(pattern == patterns[0] for pattern in patterns) and len(patterns[0]) > 1:
        return {"status": "applicable", "mode": "within_subject",
                "reason": "declared exchange of labels within subjects with matching group counts"}
    return {"status": "not_applicable", "mode": "none",
            "reason": "subjects have different group patterns, so a common exchange unit is not identifiable"}


def _permute_subject_labels(labels, samples, subject_of_sample, seed: int) -> np.ndarray:
    labels = np.asarray(labels, dtype=object)
    samples = [str(sample) for sample in samples]
    subject_ids = [str(subject_of_sample[sample]) for sample in samples]
    if labels.shape != (len(samples),):
        raise ValueError("labels and samples must have the same length")
    unique_subjects = list(dict.fromkeys(subject_ids))
    subject_array = np.asarray(subject_ids, dtype=object)
    eligibility = _subject_permutation_eligibility(labels, samples,
                                                   dict(zip(samples, subject_ids)), True)
    if eligibility["status"] != "applicable":
        raise ValueError(eligibility["reason"])
    rng = np.random.default_rng(int(seed))
    result = labels.copy()
    rows_by_subject = {subject: np.flatnonzero(subject_array == subject)
                       for subject in unique_subjects}
    if eligibility["mode"] == "within_subject":
        for rows in rows_by_subject.values():
            result[rows] = rng.permutation(result[rows])
    else:
        by_size: dict[int, list[str]] = {}
        for subject, rows in rows_by_subject.items():
            by_size.setdefault(len(rows), []).append(subject)
        for subjects_in_stratum in by_size.values():
            original = [labels[rows_by_subject[subject][0]] for subject in subjects_in_stratum]
            permuted = rng.permutation(original)
            for subject, group in zip(subjects_in_stratum, permuted):
                result[rows_by_subject[subject]] = group
    return result


def _read_backend_csv(path: str, columns: list[str]) -> pd.DataFrame:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return pd.DataFrame(columns=columns)
    try:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=columns)
    for column in columns:
        if column not in frame.columns:
            frame[column] = np.nan
    return frame


def _normalise_backend_result(result: Any, levels_y: list[str]) -> dict[str, Any]:
    """Normalise a backend result into per-request lookups."""
    if result is None:
        result = {}
    predictions = result.get("predictions")
    if predictions is None or len(predictions) == 0:
        pred_by_request: dict[str, pd.DataFrame] = {}
    else:
        predictions = predictions.copy()
        for column in ("request_id", "test_id", "sample"):
            if column not in predictions.columns:
                raise ValueError(f"R fold predictions 缺少列 {column}")
        missing = [level for level in levels_y if level not in predictions.columns]
        if missing:
            raise ValueError(f"R fold predictions 缺少类别响应列 {missing}")
        pred_by_request = {}
        for request_id, chunk in predictions.groupby("request_id"):
            block = chunk.set_index("sample")
            if block.index.duplicated().any():
                raise ValueError(f"R fold predictions 中 request {request_id} 样本重复")
            pred_by_request[str(request_id)] = block
    vip = result.get("vip")
    if vip is None or len(vip) == 0:
        vip_by_request: dict[str, pd.DataFrame] = {}
    else:
        vip = vip.copy()
        for column in ("request_id", "feature_id", "vip"):
            if column not in vip.columns:
                raise ValueError(f"R fold VIP 缺少列 {column}")
        vip_by_request = {
            str(request_id): chunk.copy()
            for request_id, chunk in vip.groupby("request_id")
        }
    model_audit = result.get("model_audit")
    if model_audit is None:
        model_audit = pd.DataFrame()
    failures = result.get("failures")
    if failures is None:
        failures = pd.DataFrame(columns=["request_id", "reason"])
    return {
        "predictions_by_request": pred_by_request,
        "vip_by_request": vip_by_request,
        "model_audit": model_audit,
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# real R batch backend
# ---------------------------------------------------------------------------

_FOLD_R_COLUMNS = ["request_id", "test_id", "sample"]


def _r_str(value: Any) -> str:
    return json.dumps(str(value).replace(os.sep, "/"))


def _r_vector(values: list[str]) -> str:
    return "c(" + ", ".join(json.dumps(str(v)) for v in values) + ")"


_R_FOLD_TEMPLATE = r'''# =============================================================================
# ropls fold validation batch (real R/ropls; no sklearn, no Python fallback).
# One script fits every requested train matrix at its component count, predicts
# the aligned held-out matrices and exports VIP.  Failures are recorded per
# request and never silently converted into a number.
# =============================================================================
@@LIBPATHS@@
options(rgl.useNULL = TRUE)
@@ROPLS_GUARD@@
suppressPackageStartupMessages(library(ropls))
set.seed(@@SEED@@)

manifest_csv <- @@MANIFEST_CSV@@
outdir <- @@OUTDIR@@
scaleC <- @@SCALE_C@@
levels_y <- @@LEVELS_Y@@
compute_vip <- @@COMPUTE_VIP@@
K <- length(levels_y)

dir.create(outdir, showWarnings = FALSE, recursive = TRUE)

writeLines(c(
  "backend=R/ropls",
  "model=ropls::opls(orthoI=0) PLS2 on one-hot numeric Y (fold batch)",
  "sklearn_used=FALSE",
  paste0("R_version=", R.version.string),
  paste0("ropls_version=", as.character(packageVersion("ropls"))),
  paste0("ropls_path=", find.package("ropls")),
  paste0("libPaths=", paste(.libPaths(), collapse = "|"))
), file.path(outdir, "ropls_fold_runtime_info.txt"))

manifest <- read.csv(manifest_csv, check.names = FALSE, stringsAsFactors = FALSE, na.strings = NULL,
                     colClasses = c(request_id = "character", train_csv = "character",
                                    train_meta_csv = "character", test_ids = "character",
                                    test_csvs = "character"))
if (!all(c("request_id", "h", "train_csv", "train_meta_csv", "test_ids", "test_csvs")
         %in% colnames(manifest))) {
  stop("fold manifest is missing required columns")
}

@@FIT_PREDICT_HELPERS@@

pred_rows <- list(); vip_rows <- list(); audit_rows <- list(); fail_rows <- list()
sm <- function(df, key) {
  v <- df[[key]]
  if (is.null(v) || length(v) == 0) NA_real_ else as.numeric(v[1])
}

for (i in seq_len(nrow(manifest))) {
  rid <- manifest$request_id[i]
  h <- as.integer(manifest$h[i])
  tryCatch({
    train_df <- read.csv(manifest$train_csv[i], check.names = FALSE, na.strings = NULL,
                         colClasses = c(feature_id = "character"), stringsAsFactors = FALSE)
    meta_df <- read.csv(manifest$train_meta_csv[i], check.names = FALSE, na.strings = NULL, stringsAsFactors = FALSE,
                        colClasses = c(Sample = "character", Group = "character"))
    sample_cols <- setdiff(colnames(train_df), c("feature_id", "mz", "rt_med"))
    if (length(sample_cols) < 2) stop("train fold has fewer than two samples")
    feature_ids <- as.character(train_df$feature_id)
    X <- t(as.matrix(train_df[, sample_cols, drop = FALSE]))
    colnames(X) <- feature_ids
    if (any(!is.finite(X))) stop("train matrix contains non-finite values")
    g <- as.character(meta_df$Group[match(sample_cols, meta_df$Sample)])
    if (any(is.na(g))) stop("train metadata does not cover every train sample")
    present <- sort(unique(g))
    if (any(!present %in% levels_y)) stop("train group is outside the declared class levels")
    Yind <- matrix(0, nrow = length(sample_cols), ncol = K)
    colnames(Yind) <- levels_y
    mm <- model.matrix(~ factor(g, levels = present) - 1)
    Yind[, match(present, levels_y)] <- mm
    rank_limit <- min(nrow(X) - 1, ncol(X))
    if (h < 1 || h > rank_limit) {
      stop(sprintf("h=%d exceeds the real training-fold rank limit %d", h, rank_limit))
    }
    fit <- fit_ropls(X, Yind, h)
    probe <- predict_response(fit, X)
    scores_ref <- as.matrix(fit$model@scoreMN)[, seq_len(h), drop = FALSE]
    if (nrow(probe) == nrow(scores_ref) && ncol(probe) == ncol(scores_ref) &&
        isTRUE(all.equal(unname(probe), unname(scores_ref), tolerance = 1e-8))) {
      stop("ropls::predict returned latent scores instead of predicted responses")
    }
    sdf <- fit$model@summaryDF
    audit_rows[[length(audit_rows) + 1]] <- data.frame(
      request_id = rid, h = h, n_train = nrow(X), n_features = ncol(X),
      rank_limit = rank_limit, dropped_x = length(fit$dropped_x),
      dropped_y = length(fit$dropped_y), pre = sm(sdf, "pre"),
      R2X_cum = sm(sdf, "R2X(cum)"), R2Y_cum = sm(sdf, "R2Y(cum)"),
      Q2_cum = sm(sdf, "Q2(cum)"), stringsAsFactors = FALSE)
    if (isTRUE(compute_vip)) {
      vip_raw <- getVipVn(fit$model)
      if (!is.null(dim(vip_raw))) {
        if (ncol(as.matrix(vip_raw)) == 1) {
          vip_raw <- as.matrix(vip_raw)[, 1]
        } else {
          stop("ropls getVipVn returned multiple VIP columns")
        }
      }
      if (is.null(names(vip_raw))) names(vip_raw) <- colnames(fit$Xtr2)
      vip_ids <- names(vip_raw)
      if (length(vip_ids) != ncol(fit$Xtr2) || any(!is.finite(as.numeric(vip_raw)))) {
        stop("ropls getVipVn did not return a finite VIP for every training variable")
      }
      vip_rows[[length(vip_rows) + 1]] <- data.frame(
        request_id = rid, feature_id = vip_ids, vip = as.numeric(vip_raw[vip_ids]),
        stringsAsFactors = FALSE)
    }
    test_ids <- manifest$test_ids[i]
    test_csvs <- manifest$test_csvs[i]
    if (!is.na(test_ids) && nzchar(test_ids) && !is.na(test_csvs) && nzchar(test_csvs)) {
      ids <- strsplit(test_ids, ";", fixed = TRUE)[[1]]
      paths <- strsplit(test_csvs, ";", fixed = TRUE)[[1]]
      if (length(ids) != length(paths)) stop("test ids and test files are not aligned")
      common <- colnames(fit$Xtr2)
      for (j in seq_along(paths)) {
        tdf <- read.csv(paths[j], check.names = FALSE, na.strings = NULL,
                        colClasses = c(feature_id = "character"), stringsAsFactors = FALSE)
        tcols <- setdiff(colnames(tdf), c("feature_id", "mz", "rt_med"))
        if (!all(common %in% as.character(tdf$feature_id))) {
          stop("test matrix does not contain every frozen training feature")
        }
        tt <- as.matrix(tdf[match(common, as.character(tdf$feature_id)), tcols, drop = FALSE])
        Xte <- t(tt)
        colnames(Xte) <- common
        rownames(Xte) <- tcols
        if (any(!is.finite(Xte))) stop("test matrix contains non-finite values")
        pr <- predict_response(fit, Xte)
        pred_rows[[length(pred_rows) + 1]] <- data.frame(
          request_id = rid, test_id = ids[j], sample = tcols, pr,
          check.names = FALSE, stringsAsFactors = FALSE)
      }
    }
  }, error = function(e) {
    fail_rows[[length(fail_rows) + 1]] <<- data.frame(
      request_id = rid, reason = conditionMessage(e), stringsAsFactors = FALSE)
  })
}

write.csv(if (length(pred_rows)) do.call(rbind, pred_rows) else data.frame(
            request_id = character(), test_id = character(), sample = character(),
            stringsAsFactors = FALSE),
          file.path(outdir, "ropls_fold_predictions.csv"), row.names = FALSE)
write.csv(if (length(vip_rows)) do.call(rbind, vip_rows) else data.frame(
            request_id = character(), feature_id = character(), vip = numeric(),
            stringsAsFactors = FALSE),
          file.path(outdir, "ropls_fold_vip.csv"), row.names = FALSE)
write.csv(if (length(audit_rows)) do.call(rbind, audit_rows) else data.frame(
            request_id = character(), h = integer(), n_train = integer(),
            n_features = integer(), rank_limit = integer(), dropped_x = integer(),
            dropped_y = integer(), pre = integer(), R2X_cum = numeric(),
            R2Y_cum = numeric(), Q2_cum = numeric(), stringsAsFactors = FALSE),
          file.path(outdir, "ropls_fold_model_audit.csv"), row.names = FALSE)
write.csv(if (length(fail_rows)) do.call(rbind, fail_rows) else data.frame(
            request_id = character(), reason = character(), stringsAsFactors = FALSE),
          file.path(outdir, "ropls_fold_failures.csv"), row.names = FALSE)
'''


# The one-shot backend runs the whole batch as a fresh Rscript process, so an
# absent ropls package is a clean exit 20.  A persistent worker must not call
# ``quit`` from a sourced batch (that would kill the shared process), so its
# guard raises instead; the startup check already refuses to accept a worker
# without ropls.
_ONE_SHOT_ROPLS_GUARD = 'if (!requireNamespace("ropls", quietly = TRUE)) quit(status = 20)'
_PERSISTENT_ROPLS_GUARD = (
    'if (!requireNamespace("ropls", quietly = TRUE)) '
    'stop("ropls package is not installed in the persistent worker")')


# Long-lived R/ropls worker.  It is started once per validation, loads ropls
# once, then evaluates each coordinator-rendered batch script in a *fresh*
# environment (``local = new.env(parent = globalenv())``) so no fitted model can
# leak between label realisations.  Only the batch script path is ever sent over
# stdin; arbitrary code is never evaluated.
_R_WORKER_TEMPLATE = r'''# =============================================================================
# Persistent ropls worker for src/tools/statistics/validation/_fold_validation.py.  Started once per
# fold validation, ropls loaded once, then one coordinator-rendered batch script
# per line on stdin.  A batch is sourced in a fresh child of globalenv, so its
# fits/state are discarded when the batch returns.
# =============================================================================
@@LIBPATHS@@
options(rgl.useNULL = TRUE)
if (!requireNamespace("ropls", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(ropls))

worker_dir <- @@WORKER_DIR@@
dir.create(worker_dir, showWarnings = FALSE, recursive = TRUE)
writeLines(c(
  "backend=R/ropls",
  "role=persistent_worker",
  paste0("R_version=", R.version.string),
  paste0("ropls_version=", as.character(packageVersion("ropls"))),
  paste0("ropls_path=", find.package("ropls")),
  paste0("libPaths=", paste(.libPaths(), collapse = "|"))
), file.path(worker_dir, "ropls_worker_runtime_info.txt"))

cat("PLSDARUNNER_READY\n")
flush(stdout())

stdin_con <- file("stdin", open = "r")
repeat {
  line <- readLines(stdin_con, n = 1L, warn = FALSE)
  if (length(line) == 0L) break
  line <- line[[1L]]
  if (!nzchar(trimws(line))) next
  parts <- strsplit(line, "\t", fixed = TRUE)[[1L]]
  if (length(parts) < 2L) {
    cat(sprintf("PLSDARUNNER_BATCH_END %s ERROR malformed_worker_command\n", parts[[1L]]))
    flush(stdout())
    next
  }
  token <- parts[[1L]]
  script_path <- parts[[2L]]
  cat(sprintf("PLSDARUNNER_BATCH_BEGIN %s\n", token))
  flush(stdout())
  status <- "OK"
  err_msg <- ""
  tryCatch({
    source(script_path, local = new.env(parent = globalenv()))
  }, error = function(e) {
    status <<- "ERROR"
    err_msg <<- gsub("[\r\n]+", " ", conditionMessage(e))
  })
  cat(sprintf("PLSDARUNNER_BATCH_END %s %s %s\n", token, status, err_msg))
  flush(stdout())
}
close(stdin_con)
'''


def _render_worker_script(worker_dir: str) -> str:
    from src.tools.statistics.supervised._ropls import _r_libpaths_prefix

    script = _R_WORKER_TEMPLATE.replace("@@LIBPATHS@@", _r_libpaths_prefix())
    script = script.replace("@@WORKER_DIR@@", _r_str(worker_dir))
    if "@@" in script:
        leftover = sorted({token for token in script.split("@@")[1::2]})
        raise RuntimeError(f"unresolved worker R template tokens: {leftover}")
    return script


def _render_fold_script(manifest_path: str, outdir: str, scale_code: str,
                        levels_y: list[str], *, seed: int = 1,
                        persistent: bool = False,
                        compute_vip: bool = True) -> str:
    from src.tools.statistics.supervised._ropls import _R_FIT_PREDICT_HELPERS, _r_libpaths_prefix

    replacements = {
        "@@LIBPATHS@@": _r_libpaths_prefix(),
        "@@ROPLS_GUARD@@": (_PERSISTENT_ROPLS_GUARD if persistent
                            else _ONE_SHOT_ROPLS_GUARD),
        "@@SEED@@": json.dumps(int(seed)),
        "@@MANIFEST_CSV@@": _r_str(manifest_path),
        "@@OUTDIR@@": _r_str(outdir),
        "@@SCALE_C@@": json.dumps(str(scale_code)),
        "@@LEVELS_Y@@": _r_vector(levels_y),
        "@@COMPUTE_VIP@@": "TRUE" if compute_vip else "FALSE",
        "@@FIT_PREDICT_HELPERS@@": _R_FIT_PREDICT_HELPERS,
    }
    script = _R_FOLD_TEMPLATE
    for token, value in replacements.items():
        script = script.replace(token, value)
    if "@@" in script:
        leftover = sorted({token for token in script.split("@@")[1::2]})
        raise RuntimeError(f"unresolved fold R template tokens: {leftover}")
    return script


def _fold_manifest(requests: list[dict]) -> pd.DataFrame:
    return pd.DataFrame([
        {
            "request_id": str(request["request_id"]),
            "h": int(request["h"]),
            "train_csv": str(request["train_csv"]),
            "train_meta_csv": str(request["train_meta_csv"]),
            "test_ids": ";".join(request.get("test_ids", [])),
            "test_csvs": ";".join(request.get("test_csvs", [])),
        }
        for request in requests
    ])


def _empty_fold_backend_result() -> dict[str, Any]:
    return {"predictions": pd.DataFrame(columns=_FOLD_R_COLUMNS),
            "vip": pd.DataFrame(columns=["request_id", "feature_id", "vip"]),
            "model_audit": pd.DataFrame(),
            "failures": pd.DataFrame(columns=["request_id", "reason"])}


def _load_fold_backend_outputs(work_dir: str) -> dict[str, Any]:
    """Read and validate the four CSV artifacts of one real ropls batch."""
    runtime: dict[str, str] = {}
    runtime_path = os.path.join(work_dir, "ropls_fold_runtime_info.txt")
    if os.path.isfile(runtime_path):
        with open(runtime_path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if "=" in line:
                    key, value = line.split("=", 1)
                    runtime[key] = value
    if runtime.get("backend") != "R/ropls":
        raise RuntimeError("fold R 运行审计缺失或 backend 非 R/ropls；拒绝把未运行结果当成功")

    predictions = _read_backend_csv(os.path.join(work_dir, "ropls_fold_predictions.csv"),
                                    _FOLD_R_COLUMNS)
    vip = _read_backend_csv(os.path.join(work_dir, "ropls_fold_vip.csv"),
                            ["request_id", "feature_id", "vip"])
    model_audit = _read_backend_csv(
        os.path.join(work_dir, "ropls_fold_model_audit.csv"),
        ["request_id", "h", "n_train", "n_features", "rank_limit", "dropped_x",
         "dropped_y", "pre", "R2X_cum", "R2Y_cum", "Q2_cum"])
    failures = _read_backend_csv(os.path.join(work_dir, "ropls_fold_failures.csv"),
                                 ["request_id", "reason"])
    return {"predictions": predictions, "vip": vip, "model_audit": model_audit,
            "failures": failures, "runtime": runtime,
            "log": os.path.join(work_dir, "ropls_fold.log")}


def _run_ropls_fold_backend(requests: list[dict], work_dir: str, scale_code: str,
                            levels_y: list[str], *, seed: int = 1,
                            compute_vip: bool = True):
    """Reference backend: one fresh real R/ropls process per batch.

    Kept as the reference implementation and as an injectable backend.  The
    persistent worker must match it numerically; ``seed`` pins the ropls-internal
    cross-validation RNG so both paths start every batch from the same state.
    """
    from src.tools.shared.runtime_helpers import _get_rscript

    os.makedirs(work_dir, exist_ok=True)
    if not requests:
        return _empty_fold_backend_result()
    manifest = _fold_manifest(requests)
    manifest_path = os.path.join(work_dir, "ropls_fold_manifest.csv")
    manifest.to_csv(manifest_path, index=False)

    script = _render_fold_script(manifest_path, work_dir, scale_code, levels_y,
                                 seed=seed, compute_vip=compute_vip)
    script_path = os.path.join(work_dir, "ropls_fold.R")
    with open(script_path, "w", encoding="utf-8") as handle:
        handle.write(script)

    try:
        rscript = _get_rscript()
    except FileNotFoundError as exc:
        raise RuntimeError(
            "fold_preprocessing 后端不可用：未找到 Rscript；拒绝回退 Python/sklearn。"
            f"原始错误: {exc}"
        ) from exc
    try:
        timeout = float(os.environ.get("MOA_FOLD_ROPLS_TIMEOUT_SECONDS", "3600"))
    except ValueError as exc:
        raise ValueError("MOA_FOLD_ROPLS_TIMEOUT_SECONDS must be a positive finite number") from exc
    if not np.isfinite(timeout) or timeout <= 0:
        raise ValueError("MOA_FOLD_ROPLS_TIMEOUT_SECONDS must be a positive finite number")
    proc = subprocess.Popen(
        [rscript, script_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", start_new_session=True,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
    log_path = os.path.join(work_dir, "ropls_fold.log")
    with open(log_path, "w", encoding="utf-8") as handle:
        handle.write(f"$ {rscript} {script_path}\n")
        if timed_out:
            handle.write(f"# timeout={timeout}s; SIGKILL process_group={proc.pid}; returncode={proc.returncode}\n")
        else:
            handle.write(f"# exit_code={proc.returncode}\n")
        handle.write(f"## stdout\n{stdout or ''}\n## stderr\n{stderr or ''}\n")
    if timed_out:
        raise RuntimeError(
            f"ropls fold R 脚本超时 ({timeout}s)，已清理进程组；日志: {log_path}"
        )
    if proc.returncode == 20:
        raise RuntimeError(
            "fold_preprocessing 后端不可用：R 包 ropls 未安装（exit 20）；拒绝 Python 回退。"
            f"日志: {log_path}"
        )
    if proc.returncode != 0:
        detail = (stderr or stdout or "").strip()
        raise RuntimeError(
            f"ropls fold R 脚本执行失败 (exit={proc.returncode})；日志: {log_path}；"
            f"末尾输出: {detail[-1500:]}"
        )
    return _load_fold_backend_outputs(work_dir)


def _parse_batch_end(line: str, token: str) -> tuple[str, str]:
    payload = line.strip()
    prefix = f"{_BATCH_END_TOKEN} {token} "
    if payload.startswith(prefix):
        payload = payload[len(prefix):]
    status, _, message = payload.partition(" ")
    status = status.strip() or "ERROR"
    return status, message.strip()


class _RWorkerProcess:
    """One long-lived Rscript process with a line protocol on stdin/stdout.

    Stdout and stderr are drained by daemon reader threads so a chatty worker
    can never fill a pipe and deadlock the parent.  The class only ever touches
    the process it started.
    """

    def __init__(self, argv, *, cwd=None, env=None, popen_factory=None):
        self._argv = [str(item) for item in argv]
        self._cwd = cwd
        self._env = env
        self._popen_factory = popen_factory
        self._proc = None
        self._cond = threading.Condition()
        self._stdout: list[str] = []
        self._stderr: list[str] = []
        self._threads: list[threading.Thread] = []

    def command_text(self) -> str:
        return " ".join(self._argv)

    def start(self):
        if self._proc is not None:
            return self
        factory = self._popen_factory or subprocess.Popen
        self._proc = factory(
            self._argv, cwd=self._cwd, env=self._env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1)
        for stream, sink in ((self._proc.stdout, self._stdout),
                             (self._proc.stderr, self._stderr)):
            thread = threading.Thread(target=self._pump, args=(stream, sink), daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def _pump(self, stream, sink):
        try:
            while True:
                try:
                    line = stream.readline()
                except Exception:
                    break
                if not line:
                    break
                with self._cond:
                    sink.append(line)
                    self._cond.notify_all()
        finally:
            with self._cond:
                self._cond.notify_all()

    def poll(self):
        return None if self._proc is None else self._proc.poll()

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def snapshot(self):
        with self._cond:
            return list(self._stdout), list(self._stderr), len(self._stdout)

    def _exited_message(self) -> str:
        with self._cond:
            tail = "".join(self._stderr[-20:]) or "".join(self._stdout[-20:])
            code = None if self._proc is None else self._proc.poll()
        return (f"R worker exited before completing the batch (exit={code}); "
                f"末尾输出: {tail.strip()[-1500:]}")

    def send(self, line: str) -> None:
        if self._proc is None:
            raise RuntimeError("R worker has not been started")
        if self._proc.poll() is not None:
            raise RuntimeError(self._exited_message())
        try:
            self._proc.stdin.write(line + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise RuntimeError(self._exited_message()) from exc

    def _scan(self, token: str, start: int):
        for index in range(start, len(self._stdout)):
            if token in self._stdout[index]:
                return index
        return None

    def await_token(self, token: str, *, start: int = 0, timeout=None):
        deadline = None if timeout is None else time.monotonic() + float(timeout)
        with self._cond:
            while True:
                found = self._scan(token, start)
                if found is not None:
                    return found, self._stdout[found]
                if self._proc is not None and self._proc.poll() is not None:
                    self._cond.wait(_DEAD_WORKER_DRAIN_SECONDS)
                    found = self._scan(token, start)
                    if found is not None:
                        return found, self._stdout[found]
                    raise RuntimeError(self._exited_message())
                if deadline is None:
                    self._cond.wait(1.0)
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"R worker did not answer {token!r} within {timeout}s")
                self._cond.wait(remaining)

    def close(self, *, term_timeout: float = 10.0) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            deadline = time.monotonic() + term_timeout
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                deadline = time.monotonic() + 5.0
                while proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
        finally:
            for thread in self._threads:
                thread.join(timeout=2.0)


class _PersistentRRunner:
    """Default fold backend built on ONE reusable R/ropls process per validation.

    Every batch is still a fully rendered, independent R script; the worker only
    evaluates it (``source``) in a fresh child of ``globalenv``.  The shared
    resource is the R/ropls startup (library load and package init), which is what
    made the per-call subprocess backend too slow for large permutation budgets.
    The runner is closed in a ``finally`` block so no worker outlives the
    validation.
    """

    def __init__(self, work_root, *, seed: int = 1,
                 startup_timeout: float = _R_WORKER_STARTUP_TIMEOUT_SECONDS,
                 batch_timeout: float = _R_BATCH_TIMEOUT_SECONDS,
                 rscript: str | None = None, popen_factory=None,
                 worker_subdir: str = _R_WORKER_SUBDIR):
        self._work_root = os.path.abspath(str(work_root))
        self._worker_dir = os.path.join(self._work_root, worker_subdir)
        self._seed = int(seed)
        self._startup_timeout = float(startup_timeout)
        self._batch_timeout = float(batch_timeout)
        self._rscript = rscript
        self._popen_factory = popen_factory
        self._worker: _RWorkerProcess | None = None
        self._counter = 0
        self._closed = False

    # -- backend-compatible entry point -------------------------------------
    def run(self, requests: list[dict], work_dir: str, scale_code: str,
            levels_y: list[str], *, compute_vip: bool = True) -> dict[str, Any]:
        if not requests:
            return _empty_fold_backend_result()
        if self._closed:
            raise RuntimeError("persistent ropls runner is already closed")
        os.makedirs(work_dir, exist_ok=True)
        manifest = _fold_manifest(requests)
        manifest_path = os.path.join(work_dir, "ropls_fold_manifest.csv")
        manifest.to_csv(manifest_path, index=False)
        script = _render_fold_script(manifest_path, work_dir, scale_code, levels_y,
                                     seed=self._seed, persistent=True,
                                     compute_vip=compute_vip)
        script_path = os.path.join(work_dir, "ropls_fold.R")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(script)

        worker = self._ensure_worker()
        _stdout, stderr_all, stdout_start = worker.snapshot()
        stderr_start = len(stderr_all)
        token = f"batch{self._counter:06d}"
        self._counter += 1
        end_token = f"{_BATCH_END_TOKEN} {token} "
        log_path = os.path.join(work_dir, "ropls_fold.log")
        try:
            worker.send(token + "\t" + script_path)
            index, line = worker.await_token(end_token, start=stdout_start,
                                             timeout=self._batch_timeout)
        except Exception as exc:
            self._record_batch_log(worker, work_dir, token, "WORKER_FAILURE",
                                   stdout_start, stderr_start, str(exc))
            raise RuntimeError(
                f"ropls fold persistent worker 在批次 {token} 失败；日志: {log_path}；"
                f"原因: {exc}"
            ) from exc
        status, message = _parse_batch_end(line, token)
        self._record_batch_log(worker, work_dir, token, status,
                               stdout_start, stderr_start, message, end_index=index)
        if status != "OK":
            raise RuntimeError(
                f"ropls fold R 批次 {token} 执行失败；日志: {log_path}；"
                f"末尾输出: {message[-1500:]}"
            )
        return _load_fold_backend_outputs(work_dir)

    # -- worker lifecycle ----------------------------------------------------
    def _ensure_worker(self) -> _RWorkerProcess:
        if self._worker is not None:
            return self._worker
        os.makedirs(self._worker_dir, exist_ok=True)
        rscript = self._rscript
        if rscript is None:
            from src.tools.shared.runtime_helpers import _get_rscript
            try:
                rscript = _get_rscript()
            except FileNotFoundError as exc:
                raise RuntimeError(
                    "fold_preprocessing 后端不可用：未找到 Rscript；拒绝回退 "
                    f"Python/sklearn。原始错误: {exc}"
                ) from exc
        script_path = os.path.join(self._worker_dir, "ropls_worker.R")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(_render_worker_script(self._worker_dir))
        worker_env = dict(os.environ)
        for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
                     "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
            worker_env.setdefault(_var, "1")
        worker = _RWorkerProcess([rscript, script_path],
                                 env=worker_env,
                                 popen_factory=self._popen_factory)
        worker.start()
        try:
            worker.await_token(_WORKER_READY_TOKEN, timeout=self._startup_timeout)
        except Exception as exc:
            self._write_worker_logs(worker, startup_only=True)
            exit_code = worker.poll()
            worker.close()
            self._write_worker_logs(worker)
            startup_log = os.path.join(self._worker_dir, "ropls_worker_startup.log")
            if exit_code == 20:
                raise RuntimeError(
                    "fold_preprocessing 后端不可用：R 包 ropls 未安装（worker exit 20）；"
                    f"拒绝 Python 回退。日志: {startup_log}"
                ) from exc
            raise RuntimeError(
                "ropls persistent worker 启动失败；日志: "
                f"{startup_log}；原因: {exc}"
            ) from exc
        self._worker = worker
        self._write_worker_logs(worker, startup_only=True)
        return worker

    def _write_worker_logs(self, worker: _RWorkerProcess,
                           *, startup_only: bool = False) -> None:
        os.makedirs(self._worker_dir, exist_ok=True)
        stdout_all, stderr_all, _ = worker.snapshot()
        body = (f"$ {worker.command_text()}\n"
                "## stdout\n" + "".join(stdout_all)
                + "## stderr\n" + "".join(stderr_all))
        name = "ropls_worker_startup.log" if startup_only else "ropls_worker.log"
        with open(os.path.join(self._worker_dir, name), "w",
                  encoding="utf-8") as handle:
            handle.write(body)

    def _record_batch_log(self, worker: _RWorkerProcess, work_dir: str, token: str,
                          status: str, stdout_start: int, stderr_start: int,
                          message: str, *, end_index: int | None = None) -> None:
        stdout_all, stderr_all, _ = worker.snapshot()
        stdout_stop = len(stdout_all) if end_index is None else end_index + 1
        stdout_slice = "".join(stdout_all[stdout_start:stdout_stop])
        stderr_slice = "".join(stderr_all[stderr_start:])
        log_path = os.path.join(work_dir, "ropls_fold.log")
        with open(log_path, "w", encoding="utf-8") as handle:
            handle.write(f"$ persistent ropls worker {worker.command_text()}\n")
            handle.write(f"# batch={token} status={status}\n")
            if message:
                handle.write(f"# message={message}\n")
            handle.write("## stdout\n" + stdout_slice)
            handle.write("\n## stderr\n" + stderr_slice + "\n")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        worker = self._worker
        if worker is None:
            return
        self._write_worker_logs(worker)
        worker.close()
        self._write_worker_logs(worker)


# ---------------------------------------------------------------------------
# plan context
# ---------------------------------------------------------------------------

@dataclass
class _PlanContext:
    frame: pd.DataFrame
    feature_ids_all: list[str]
    bio_samples: list[str]
    levels_y: list[str]
    group_of: dict[str, str]
    fit: Callable
    transform: Callable
    loader: Callable
    input_dir: str
    output_dir: str
    inputs_dir: str
    config: dict
    transform_method: str
    transform_applied: bool
    scale_code: str
    scale_applied: bool
    backend: Callable
    pred_components: int
    component_selection: str
    max_components: int | None
    cv_folds: int
    inner_folds: int
    seed: int
    vip_threshold: float
    vip_strict: bool
    subject_of_sample: dict[str, str] | None = None
    meta: dict = field(default_factory=dict)

    def vip_ok(self, values: np.ndarray) -> np.ndarray:
        return (values > self.vip_threshold) if self.vip_strict else (
            values >= self.vip_threshold)


def _frame_meta(frame: pd.DataFrame) -> pd.DataFrame:
    meta = frame[["feature_id", "mz", "rt_med"]].copy()
    meta["feature_id"] = meta["feature_id"].astype(str)
    if meta["feature_id"].duplicated().any():
        raise ValueError("插补前矩阵 feature_id 重复")
    return meta.set_index("feature_id")


def _write_matrix_csv(path: str, feature_ids: list[str], values: np.ndarray,
                      samples: list[str], meta: pd.DataFrame) -> None:
    block = meta.reindex(feature_ids)
    out = pd.DataFrame({
        "feature_id": feature_ids,
        "mz": block["mz"].to_numpy(),
        "rt_med": block["rt_med"].to_numpy(),
    })
    for j, sample in enumerate(samples):
        out[sample] = values[:, j]
    out.to_csv(path, index=False)


def _write_meta_csv(path: str, samples: list[str], group_of: dict[str, str]) -> None:
    pd.DataFrame({
        "Sample": samples,
        "Group": [group_of[s] for s in samples],
    }).to_csv(path, index=False)


def _values_for(frame: pd.DataFrame, feature_ids: list[str], samples: list[str],
                label: str) -> np.ndarray:
    working = frame.copy()
    working["_fid"] = working["feature_id"].astype(str)
    if working["_fid"].duplicated().any():
        raise ValueError(f"{label} 输出 feature_id 重复")
    indexed = working.set_index("_fid")
    missing_features = [f for f in feature_ids if f not in indexed.index]
    if missing_features:
        raise ValueError(f"{label} 缺少训练特征空间中的 {missing_features[:5]}")
    missing_samples = [s for s in samples if s not in indexed.columns]
    if missing_samples:
        raise ValueError(f"{label} 缺少样本列 {missing_samples[:5]}")
    return indexed.loc[feature_ids, samples].to_numpy(dtype=float)


# ---------------------------------------------------------------------------
# split preparation (train-only fit/transform)
# ---------------------------------------------------------------------------

def _prepare_split(ctx: _PlanContext, train_samples: list[str],
                   test_samples: list[str], group_of: dict[str, str]) -> dict[str, Any]:
    """Fit preprocessing on train only, freeze it, transform train and test."""
    meta_frame = ctx.meta["role_frame"]
    train_meta = (meta_frame.set_index("Sample").reindex(train_samples).reset_index()
                  .loc[:, ["Sample", "Group", "Role"]])
    if set(train_meta["Sample"].astype(str)) != set(train_samples):
        raise ValueError("训练元数据未覆盖全部训练样本")
    train_meta["Group"] = [group_of[s] for s in train_samples]

    states, _ = ctx.loader(ctx.input_dir, ctx.feature_ids_all, list(train_samples))
    # The fit frame is restricted to the training columns so a held-out value is
    # structurally unavailable during fit, not merely unused by convention.
    train_frame = ctx.frame[["feature_id", "mz", "rt_med"] + list(train_samples)].copy()
    fitted = ctx.fit(train_frame, list(train_samples), metadata=train_meta,
                     config=ctx.config, states=states)
    if not isinstance(fitted, dict):
        raise TypeError("fit_feature_preprocessor 必须返回 dict")

    fit_samples = [str(s) for s in (fitted.get("train_samples") or [])]
    if not fit_samples:
        raise ValueError("fitted state 未返回 train_samples；无法证明只用了训练样本")
    if set(fit_samples) != set(train_samples):
        raise ValueError("fit 使用了 train_samples 之外的样本（泄漏）")
    donor_raw = fitted.get("donor_samples")
    if donor_raw is None:
        raise ValueError("fitted state 未返回 donor_samples；无法证明测试样本未做 donor")
    donors = {str(s) for s in donor_raw}
    if donors & set(test_samples):
        raise ValueError("测试样本出现在 kNN donor 中（holdout 泄漏）")

    feature_ids = [str(f) for f in (fitted.get("feature_ids") or [])]
    if not feature_ids:
        raise ValueError("fitted state 未返回 feature_ids")

    train_out, train_audit = ctx.transform(fitted, ctx.frame, list(train_samples))
    test_out, test_audit = ctx.transform(fitted, ctx.frame, list(test_samples))

    train_values = _values_for(train_out, feature_ids, train_samples, "train transform")
    test_values = _values_for(test_out, feature_ids, test_samples, "test transform")

    if not ctx.transform_applied:
        if ctx.transform_method == "log2p1":
            train_values = np.log2(train_values + 1.0)
            test_values = np.log2(test_values + 1.0)
        elif ctx.transform_method != "none":
            raise ValueError("transform_method must be 'log2p1' or 'none'")
    if not np.isfinite(train_values).all() or not np.isfinite(test_values).all():
        raise ValueError("预处理后矩阵含非有限值；拒绝静默填补")

    rank_limit = int(min(len(train_samples) - 1, len(feature_ids)))
    return {
        "train_samples": list(train_samples),
        "test_samples": list(test_samples),
        "train_values": train_values,
        "test_values": test_values,
        "feature_ids": feature_ids,
        "rank_limit": rank_limit,
        "n_neighbors": fitted.get("n_neighbors"),
        "train_audit": train_audit,
        "test_audit": test_audit,
    }


def _make_request(ctx: _PlanContext, split: dict[str, Any], group_of: dict[str, str],
                  h: int, request_id: str, kind: str, outer_fold: int,
                  inner_fold: int | None, test_id: str) -> dict[str, Any]:
    request_dir = os.path.join(ctx.inputs_dir, request_id)
    os.makedirs(request_dir, exist_ok=True)
    meta = _frame_meta(ctx.frame)
    train_csv = os.path.join(request_dir, "train.csv")
    train_meta_csv = os.path.join(request_dir, "train_meta.csv")
    test_csv = os.path.join(request_dir, "test.csv")
    _write_matrix_csv(train_csv, split["feature_ids"], split["train_values"],
                      split["train_samples"], meta)
    _write_meta_csv(train_meta_csv, split["train_samples"], group_of)
    _write_matrix_csv(test_csv, split["feature_ids"], split["test_values"],
                      split["test_samples"], meta)
    return {
        "request_id": request_id,
        "kind": kind,
        "outer_fold": int(outer_fold),
        "inner_fold": inner_fold,
        "h": int(h),
        "train_samples": list(split["train_samples"]),
        "test_samples": list(split["test_samples"]),
        "train_csv": train_csv,
        "train_meta_csv": train_meta_csv,
        "test_ids": [test_id],
        "test_csvs": [test_csv],
    }


# ---------------------------------------------------------------------------
# one label realisation (observed or permuted)
# ---------------------------------------------------------------------------

def _execute(ctx: _PlanContext, requests: list[dict], name: str,
             *, compute_vip: bool = True) -> dict[str, Any]:
    if not requests:
        return _normalise_backend_result({}, ctx.levels_y)
    work_dir = os.path.join(ctx.output_dir, _FOLD_RUNS_SUBDIR, name)
    if getattr(ctx.backend, "__func__", None) is _REAL_PERSISTENT_RUN:
        result = ctx.backend(requests, work_dir, ctx.scale_code, ctx.levels_y,
                             compute_vip=compute_vip)
    else:
        result = ctx.backend(requests, work_dir, ctx.scale_code, ctx.levels_y)
    return _normalise_backend_result(result, ctx.levels_y)


def _run_plan(ctx: _PlanContext, labels, tag: str,
              *, compute_vip: bool = True) -> dict[str, Any]:
    labels = np.asarray(labels, dtype=object)
    folds = _folds_for_samples(ctx, ctx.bio_samples, labels, ctx.cv_folds)
    group_of = {sample: str(group) for sample, group in zip(ctx.bio_samples, labels)}
    failures: list[dict[str, Any]] = []

    outer_splits: dict[int, dict[str, Any] | None] = {}
    inner_splits: dict[int, list[tuple[int, dict[str, Any], list[int]]]] = {}
    for fold_id in range(1, ctx.cv_folds + 1):
        train = [ctx.bio_samples[i] for i in np.flatnonzero(folds != fold_id)]
        test = [ctx.bio_samples[i] for i in np.flatnonzero(folds == fold_id)]
        try:
            split = _prepare_split(ctx, train, test, group_of)
        except Exception as exc:
            failures.append({"stage": "outer_preprocess", "outer_fold": fold_id,
                             "reason": str(exc)})
            outer_splits[fold_id] = None
            continue
        outer_splits[fold_id] = split
        if ctx.component_selection != "cv":
            continue
        train_labels = np.array([group_of[s] for s in train], dtype=object)
        try:
            inner_folds = _folds_for_samples(ctx, train, train_labels, ctx.inner_folds)
        except ValueError as exc:
            failures.append({"stage": "inner_split", "outer_fold": fold_id,
                             "reason": f"外层训练集无法形成有效内层折: {exc}"})
            inner_splits[fold_id] = []
            continue
        prepared: list[tuple[int, dict[str, Any], list[int]]] = []
        for inner_id in range(1, ctx.inner_folds + 1):
            inner_train = [train[i] for i in np.flatnonzero(inner_folds != inner_id)]
            inner_test = [train[i] for i in np.flatnonzero(inner_folds == inner_id)]
            try:
                inner_split = _prepare_split(ctx, inner_train, inner_test, group_of)
            except Exception as exc:
                failures.append({"stage": "inner_preprocess", "outer_fold": fold_id,
                                 "inner_fold": inner_id, "reason": str(exc)})
                continue
            bound = inner_split["rank_limit"]
            if ctx.max_components is not None:
                bound = min(bound, int(ctx.max_components))
            candidates = list(range(1, bound + 1))
            if not candidates:
                failures.append({"stage": "inner_rank", "outer_fold": fold_id,
                                 "inner_fold": inner_id,
                                 "reason": "no feasible component in this inner training fold"})
                continue
            prepared.append((inner_id, inner_split, candidates))
        inner_splits[fold_id] = prepared

    inner_requests: list[dict] = []
    for fold_id, prepared in inner_splits.items():
        for inner_id, inner_split, candidates in prepared:
            for h in candidates:
                rid = f"{tag}_of{fold_id}_if{inner_id}_h{h}"
                inner_requests.append(_make_request(
                    ctx, inner_split, group_of, h, rid, "inner", fold_id,
                    inner_id, f"of{fold_id}_if{inner_id}"))
    inner_result = _execute(ctx, inner_requests, f"{tag}_inner", compute_vip=False)
    for _, row in inner_result["failures"].iterrows():
        failures.append({"stage": "r_backend_inner", "request_id": str(row.get("request_id")),
                         "reason": str(row.get("reason"))})
    inner_pred = inner_result["predictions_by_request"]

    y_all = _onehot(labels, ctx.levels_y)
    sst_global = float(np.sum((y_all - y_all.mean(axis=0, keepdims=True)) ** 2))

    chosen_h: dict[int, int | None] = {}
    inner_curve_rows: list[dict[str, Any]] = []
    inner_prediction_rows: list[dict[str, Any]] = []
    for fold_id, prepared in inner_splits.items():
        if len(prepared) != ctx.inner_folds:
            chosen_h[fold_id] = None
            continue
        common: set[int] | None = None
        for _, _, candidates in prepared:
            common = set(candidates) if common is None else (common & set(candidates))
        common_sorted = sorted(common or [])
        if not common_sorted:
            failures.append({"stage": "inner_selection", "outer_fold": fold_id,
                             "reason": "no component feasible in every inner split"})
            chosen_h[fold_id] = None
            continue
        rows: list[dict[str, Any]] = []
        for h in common_sorted:
            samples: list[str] = []
            truth: list[str] = []
            predictions: list[np.ndarray] = []
            valid = True
            for inner_id, inner_split, _candidates in prepared:
                rid = f"{tag}_of{fold_id}_if{inner_id}_h{h}"
                frame = inner_pred.get(rid)
                if frame is None:
                    valid = False
                    break
                for sample in inner_split["test_samples"]:
                    if sample not in frame.index:
                        valid = False
                        break
                    predictions.append(frame.loc[sample, ctx.levels_y].to_numpy(dtype=float))
                    samples.append(sample)
                    truth.append(group_of[sample])
                if not valid:
                    break
            if not valid:
                continue
            matrix = np.vstack(predictions)
            press = float(np.sum((_onehot(truth, ctx.levels_y) - matrix) ** 2))
            q2 = 1.0 - press / sst_global if sst_global > 0 else float("nan")
            rows.append({"outer_fold": fold_id, "component": h, "Q2": q2,
                         "n_test": len(samples)})
            predicted_class = [ctx.levels_y[int(i)] for i in np.argmax(matrix, axis=1)]
            for sample, group, cls, prow in zip(samples, truth, predicted_class, matrix):
                record = {"outer_fold": fold_id, "component": h, "sample": sample,
                          "group": group, "predicted_group": cls}
                for j, level in enumerate(ctx.levels_y):
                    record[f"pred_{level}"] = float(prow[j])
                inner_prediction_rows.append(record)
        best_h = None
        best_q2 = -np.inf
        for row in rows:
            if np.isfinite(row["Q2"]) and row["Q2"] > best_q2:
                best_q2 = row["Q2"]
                best_h = row["component"]
        chosen_h[fold_id] = best_h
        for row in rows:
            row["chosen"] = bool(best_h is not None and row["component"] == best_h)
        inner_curve_rows.extend(rows)
        if best_h is None:
            failures.append({"stage": "inner_selection", "outer_fold": fold_id,
                             "reason": "no valid inner Q2 over feasible components"})

    outer_requests: list[dict] = []
    outer_h: dict[int, int] = {}
    for fold_id, split in outer_splits.items():
        if split is None:
            continue
        if ctx.component_selection == "fixed":
            h = int(ctx.pred_components)
        else:
            h = chosen_h.get(fold_id)
            if h is None:
                continue
        if h > split["rank_limit"]:
            failures.append({
                "stage": "outer_rank", "outer_fold": fold_id,
                "reason": (f"h={h} exceeds the real training-fold rank limit "
                           f"{split['rank_limit']}"),
            })
            continue
        rid = f"{tag}_of{fold_id}_outer_h{h}"
        outer_requests.append(_make_request(
            ctx, split, group_of, h, rid, "outer", fold_id, None, f"of{fold_id}"))
        outer_h[fold_id] = h
    outer_result = _execute(ctx, outer_requests, f"{tag}_outer", compute_vip=compute_vip)
    for _, row in outer_result["failures"].iterrows():
        failures.append({"stage": "r_backend_outer", "request_id": str(row.get("request_id")),
                         "reason": str(row.get("reason"))})
    outer_pred = outer_result["predictions_by_request"]

    fold_rows: list[dict[str, Any]] = []
    prediction_rows: list[dict[str, Any]] = []
    press_total = 0.0
    baseline_total = 0.0
    available = True
    for fold_id in sorted(outer_splits):
        split = outer_splits[fold_id]
        if split is None or fold_id not in outer_h:
            available = False
            continue
        rid = f"{tag}_of{fold_id}_outer_h{outer_h[fold_id]}"
        frame = outer_pred.get(rid)
        if frame is None:
            available = False
            failures.append({"stage": "outer_prediction", "outer_fold": fold_id,
                             "reason": "outer test predictions missing"})
            continue
        samples = split["test_samples"]
        truth = [group_of[s] for s in samples]
        if any(s not in frame.index for s in samples):
            available = False
            failures.append({"stage": "outer_prediction", "outer_fold": fold_id,
                             "reason": "outer predictions do not cover the test fold"})
            continue
        y_true = _onehot(truth, ctx.levels_y)
        pred = np.vstack([frame.loc[s, ctx.levels_y].to_numpy(dtype=float) for s in samples])
        press = float(np.sum((y_true - pred) ** 2))
        train_labels = np.array([group_of[s] for s in split["train_samples"]], dtype=object)
        baseline = _onehot(train_labels, ctx.levels_y).mean(axis=0)
        baseline_press = float(np.sum((y_true - baseline) ** 2))
        sst_fold = float(np.sum((y_true - y_all.mean(axis=0, keepdims=True)) ** 2))
        press_total += press
        baseline_total += baseline_press
        predicted_class = [ctx.levels_y[int(i)] for i in np.argmax(pred, axis=1)]
        fold_rows.append({
            "outer_fold": fold_id,
            "chosen_h": outer_h[fold_id],
            "n_train": len(split["train_samples"]),
            "n_test": len(samples),
            "n_features": len(split["feature_ids"]),
            "rank_limit": split["rank_limit"],
            "n_neighbors": split["n_neighbors"],
            **{
                f"{side}_{key}": audit[key]
                for side in ("train", "test")
                for audit in [split[f"{side}_audit"]]
                if isinstance(audit, dict)
                for key in ("all_na_policy", "all_na_samples", "knn_imputed_cells", "zero_filled_cells")
                if key in audit
            },
            "press": press,
            "sst_fold_global": sst_fold,
            "q2_global": (1.0 - press / sst_fold) if sst_fold > 0 else float("nan"),
            "baseline_press_trainmean": baseline_press,
            "q2_trainmean": (1.0 - press / baseline_press) if baseline_press > 0 else float("nan"),
        })
        for sample, group, cls, row in zip(samples, truth, predicted_class, pred):
            record = {"sample": sample, "group": group, "outer_fold": fold_id,
                      "chosen_h": outer_h[fold_id], "predicted_group": cls}
            for j, level in enumerate(ctx.levels_y):
                record[f"pred_{level}"] = float(row[j])
            prediction_rows.append(record)

    aggregate: dict[str, Any] = {
        "q2_outer_global": (1.0 - press_total / sst_global) if sst_global > 0 else None,
        "q2_outer_trainmean": (1.0 - press_total / baseline_total) if baseline_total > 0 else None,
        "press_total": press_total,
        "baseline_press_total": baseline_total,
        "sst_global": sst_global,
        "n_folds_evaluated": len(fold_rows),
    }
    if not available or len(fold_rows) != ctx.cv_folds:
        aggregate["q2_outer_global"] = None
        aggregate["q2_outer_trainmean"] = None

    return {
        "labels": list(labels),
        "folds": folds,
        "group_of": group_of,
        "fold_metrics": pd.DataFrame(fold_rows),
        "outer_predictions": pd.DataFrame(prediction_rows),
        "inner_curves": pd.DataFrame(inner_curve_rows, columns=[
            "outer_fold", "component", "Q2", "n_test", "chosen"]),
        "inner_predictions": pd.DataFrame(inner_prediction_rows, columns=[
            "outer_fold", "component", "sample", "group", "predicted_group",
            *(f"pred_{level}" for level in ctx.levels_y)]),
        "chosen_h": chosen_h,
        "outer_h": outer_h,
        "vip_by_request": outer_result["vip_by_request"],
        "outer_request_ids": {fold_id: f"{tag}_of{fold_id}_outer_h{outer_h[fold_id]}"
                              for fold_id in outer_h},
        "model_audit": outer_result["model_audit"],
        "failures": failures,
        "aggregate": aggregate,
        "available": bool(available and len(fold_rows) == ctx.cv_folds),
        "sst_global": sst_global,
    }


# ---------------------------------------------------------------------------
# VIP stability
# ---------------------------------------------------------------------------

def _vip_stability(ctx: _PlanContext, plan: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    folds = sorted(plan["outer_h"])
    n_folds = len(folds)
    stats: dict[str, dict[str, Any]] = {
        feature: {"n_in_training_space": 0, "n_vip_computable": 0,
                  "vip_sum": 0.0, "vip_values": [], "n_above_threshold": 0}
        for feature in ctx.feature_ids_all
    }
    selected_sets: dict[int, set[str]] = {}
    for fold_id in folds:
        rid = plan["outer_request_ids"].get(fold_id)
        vip_frame = plan["vip_by_request"].get(rid) if rid else None
        if vip_frame is None or len(vip_frame) == 0:
            continue
        frame = vip_frame.copy()
        frame["feature_id"] = frame["feature_id"].astype(str)
        frame["vip"] = pd.to_numeric(frame["vip"], errors="coerce")
        present = set(frame["feature_id"])
        for feature in present:
            entry = stats.setdefault(feature, {
                "n_in_training_space": 0, "n_vip_computable": 0,
                "vip_sum": 0.0, "vip_values": [], "n_above_threshold": 0})
            entry["n_in_training_space"] += 1
        finite = frame[np.isfinite(frame["vip"].to_numpy(dtype=float))]
        for feature, value in zip(finite["feature_id"], finite["vip"]):
            entry = stats[feature]
            entry["n_vip_computable"] += 1
            entry["vip_sum"] += float(value)
            entry["vip_values"].append(float(value))
        selected_sets[fold_id] = set(finite.loc[
            ctx.vip_ok(finite["vip"].to_numpy(dtype=float)), "feature_id"])
    rows = []
    for feature, entry in stats.items():
        values = np.asarray(entry["vip_values"], dtype=float)
        n_vip = entry["n_vip_computable"]
        above = int(np.count_nonzero(ctx.vip_ok(values))) if n_vip else 0
        rows.append({
            "feature_id": feature,
            "n_outer_folds": n_folds,
            "n_in_training_space": entry["n_in_training_space"],
            "inclusion_frequency": (entry["n_in_training_space"] / n_folds) if n_folds else np.nan,
            "n_vip_computable": n_vip,
            "vip_mean": float(values.mean()) if n_vip else np.nan,
            "vip_sd": float(values.std(ddof=1)) if n_vip > 1 else np.nan,
            "vip_min": float(values.min()) if n_vip else np.nan,
            "vip_max": float(values.max()) if n_vip else np.nan,
            "n_above_threshold": above,
            "freq_above_threshold": (above / n_vip) if n_vip else np.nan,
            "vip_denominator_note": (
                "not_in_training_space" if entry["n_in_training_space"] == 0
                else ("vip_not_computable" if n_vip == 0 else "computable")),
        })
    stability = pd.DataFrame(rows).sort_values(
        ["inclusion_frequency", "vip_mean"], ascending=[False, False],
        na_position="last").reset_index(drop=True)

    jaccard_rows = []
    for i, fold_a in enumerate(folds):
        for fold_b in folds[i + 1:]:
            set_a = selected_sets.get(fold_a, set())
            set_b = selected_sets.get(fold_b, set())
            union = set_a | set_b
            jaccard_rows.append({
                "fold_a": fold_a,
                "fold_b": fold_b,
                "n_selected_a": len(set_a),
                "n_selected_b": len(set_b),
                "n_intersection": len(set_a & set_b),
                "n_union": len(union),
                "jaccard": (len(set_a & set_b) / len(union)) if union else np.nan,
            })
    return stability, pd.DataFrame(jaccard_rows)


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------

def _validate_run_parameters(
    *, pred_components, component_selection, max_components, cv_folds,
    inner_folds, seed, n_permutations, vip_threshold, vip_strict,
    preprocessor_applies_transform, preprocessor_applies_scale,
    subject_permutation_exchangeable,
) -> None:
    integer_values = {
        "pred_components": (pred_components, 1, None),
        "cv_folds": (cv_folds, 2, None),
        "inner_folds": (inner_folds, 2, None),
        "n_permutations": (n_permutations, 0, None),
        "seed": (seed, 0, 2**31 - 1),
    }
    if max_components is not None:
        integer_values["max_components"] = (max_components, 1, None)
    for name, (value, minimum, maximum) in integer_values.items():
        if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
            raise TypeError(f"{name} must be an integer (booleans are not accepted)")
        if value < minimum or (maximum is not None and value > maximum):
            bound = f"{minimum}..{maximum}" if maximum is not None else f">= {minimum}"
            raise ValueError(f"{name} must be {bound}")
    for name, value in {
        "vip_strict": vip_strict,
        "preprocessor_applies_transform": preprocessor_applies_transform,
        "preprocessor_applies_scale": preprocessor_applies_scale,
        "subject_permutation_exchangeable": subject_permutation_exchangeable,
    }.items():
        if not isinstance(value, bool):
            raise TypeError(f"{name} must be a bool")
    if isinstance(vip_threshold, (bool, np.bool_)) or not isinstance(
        vip_threshold, (int, float, np.integer, np.floating)
    ):
        raise TypeError("vip_threshold must be a finite real number")
    if not 0 <= vip_threshold <= np.finfo(float).max:
        raise ValueError("vip_threshold must be finite and >= 0")
    if not isinstance(component_selection, str) or component_selection not in {"fixed", "cv"}:
        raise ValueError("component_selection must be 'fixed' or 'cv'")



_REAL_PERSISTENT_RUN = _PersistentRRunner.run


def _resolve_permutation_workers(n_permutations: int) -> int:
    """Auto-detect usable CPU cores for independent permutation workers."""
    if n_permutations <= 1:
        return 1
    env_cap = os.environ.get("MOA_FOLD_MAX_WORKERS", "").strip()
    if env_cap:
        try:
            parsed = int(env_cap)
        except ValueError:
            parsed = 1
        return max(1, min(n_permutations, parsed))
    try:
        available = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        available = os.cpu_count() or 1
    if available <= 2:
        workers = 1
    elif available < 8:
        workers = available - 1
    else:
        # Use half of available cores on high-core shared hosts (e.g. 32 on 64-core)
        # to stay fast without starving the web server or co-tenants.
        workers = max(4, available // 2)
    # Optional fixed hard ceiling (uncomment and tune if you want a strict upper bound):
    # workers = min(workers, 16)
    return max(1, min(n_permutations, workers))


def _evaluate_permutation_result(index: int, plan: dict[str, Any]) -> tuple[dict[str, Any], float | None]:
    if plan["available"] and plan["aggregate"]["q2_outer_global"] is not None:
        value = float(plan["aggregate"]["q2_outer_global"])
        return {"permutation": index, "Q2_global": value, "status": "ok", "reason": ""}, value
    reasons = "; ".join(
        f"{item.get('stage')}: {item.get('reason')}"
        for item in plan["failures"][:3]
    )
    return {"permutation": index, "Q2_global": np.nan, "status": "unavailable", "reason": reasons}, None


def _run_permutation_chunk_spawn(
    ctx_fields: dict[str, Any],
    runs_dir: str,
    seed: int,
    worker_id: int,
    chunk: list[tuple[int, np.ndarray]],
) -> list[tuple[int, dict[str, Any], float | None]]:
    for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
                 "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ.setdefault(_var, "1")
    fit, transform = _resolve_preprocessor(None, None)
    loader = _resolve_state_loader(None)
    base_ctx = _PlanContext(
        **ctx_fields,
        fit=fit,
        transform=transform,
        loader=loader,
        backend=None,
    )
    return _run_permutation_chunk(base_ctx, runs_dir, seed, worker_id, chunk)


def _run_permutation_chunk(
    base_ctx: _PlanContext,
    runs_dir: str,
    seed: int,
    worker_id: int,
    chunk: list[tuple[int, np.ndarray]],
) -> list[tuple[int, dict[str, Any], float | None]]:
    runner = _PersistentRRunner(
        runs_dir, seed=seed, worker_subdir=f"_r_worker_p{worker_id}")
    worker_ctx = replace(base_ctx, backend=runner.run)
    results: list[tuple[int, dict[str, Any], float | None]] = []
    try:
        for index, permuted in chunk:
            try:
                plan = _run_plan(worker_ctx, permuted, f"perm{index}", compute_vip=False)
                row, valid_q2 = _evaluate_permutation_result(index, plan)
                results.append((index, row, valid_q2))
            except Exception as exc:  # backend/runtime failure must stay visible
                results.append((
                    index,
                    {"permutation": index, "Q2_global": np.nan,
                     "status": "failed", "reason": str(exc)},
                    None,
                ))
    finally:
        runner.close()
    return results


def run_fold_preprocessing_validation(
    output_dir: str,
    *,
    input_dir: str | None = None,
    metadata_csv: str,
    preprocessing_input_dir: str | None = None,
    transform_method: str = "log2p1",
    scale_method: str = "autoscale",
    group_mapping=None,
    pred_components: int = 1,
    component_selection: str = "fixed",
    max_components: int | None = None,
    cv_folds: int = 3,
    inner_folds: int = 2,
    seed: int = 123,
    n_permutations: int = 0,
    vip_threshold: float = 1.0,
    vip_strict: bool = False,
    preprocessing_config: dict | None = None,
    preprocessor_applies_transform: bool = False,
    preprocessor_applies_scale: bool = False,
    fit_preprocessor: Callable | None = None,
    transform_preprocessor: Callable | None = None,
    state_loader: Callable | None = None,
    backend: Callable | None = None,
    subject_column: str | None = None,
    subject_permutation_exchangeable: bool = False,
) -> dict[str, Any]:
    """Run the ``fold_preprocessing`` matrix-level validation.

    All stateful learning is re-fit per split through the shared preprocessing helpers; the
    real R/ropls backend performs every fit/predict/VIP call.  The returned dict
    summarises the observed outer estimate, the nested selection, permutations
    and VIP stability.
    """
    from src.tools.statistics.supervised._ropls import _scale_to_ropls

    _validate_run_parameters(
        pred_components=pred_components, component_selection=component_selection,
        max_components=max_components, cv_folds=cv_folds, inner_folds=inner_folds,
        seed=seed, n_permutations=n_permutations, vip_threshold=vip_threshold,
        vip_strict=vip_strict,
        preprocessor_applies_transform=preprocessor_applies_transform,
        preprocessor_applies_scale=preprocessor_applies_scale,
        subject_permutation_exchangeable=subject_permutation_exchangeable,
    )
    if component_selection == "fixed" and max_components is not None:
        raise ValueError("max_components is only meaningful with component_selection='cv'")

    fit, transform = _resolve_preprocessor(fit_preprocessor, transform_preprocessor)
    loader = _resolve_state_loader(state_loader)
    # An explicitly injected backend is used exactly as given (the behaviour
    # tests inject Python fakes, and a caller may inject the one-shot R backend).
    # Only the default path gets the reusable real-R worker, which is started
    # lazily on the first non-empty batch and closed in the finally below.
    persistent_runner: _PersistentRRunner | None = None
    if backend is None:
        persistent_runner = _PersistentRRunner(
            os.path.join(output_dir, _FOLD_RUNS_SUBDIR), seed=int(seed))
        backend = persistent_runner.run
    scale_code = "none" if preprocessor_applies_scale else _scale_to_ropls(scale_method)

    if input_dir is None and preprocessing_input_dir is None:
        raise ValueError(
            "fold_preprocessing 需要 input_dir（用于查找 _provenance/processing_audit.json）"
            " 或显式 preprocessing_input_dir"
        )
    resolved_input = resolve_preprocessing_input(
        input_dir or os.path.dirname(os.path.abspath(preprocessing_input_dir)), preprocessing_input_dir)
    frame, sample_cols = _load_preimputation_frame(resolved_input)

    from src.metadata_roles import statistical_metadata
    from src.tool_capabilities import parse_group_mapping
    role_frame, _role_present = statistical_metadata(metadata_csv)
    role_frame = role_frame.copy()
    role_frame["Sample"] = role_frame["Sample"].astype(str)
    if role_frame["Sample"].duplicated().any():
        raise ValueError("metadata 包含重复样本名")
    missing = [s for s in sample_cols if s not in set(role_frame["Sample"])]
    if missing:
        raise ValueError(f"metadata 未覆盖插补前矩阵样本: {missing[:20]}")

    role_by_sample = dict(zip(role_frame["Sample"], role_frame["Role"]))
    _check_fold_identity(resolved_input, frame, sample_cols, role_by_sample)
    group_by_sample = dict(zip(role_frame["Sample"], role_frame["Group"]))
    bio_samples = [s for s in sample_cols if role_by_sample.get(s) == "sample"]
    if not bio_samples:
        raise ValueError("metadata 中没有 Role=='sample' 的生物样本")

    subject_of_sample = None
    if subject_column is not None:
        from src.tools.statistics.supervised._ropls import _read_subject_map
        subject_of_sample = _read_subject_map(metadata_csv, subject_column, bio_samples)

    original_groups = np.array([group_by_sample[s] for s in bio_samples], dtype=object)
    group_map = parse_group_mapping(group_mapping, np.unique(original_groups))
    labels = np.array([group_map[str(g)] for g in original_groups], dtype=object)
    permutation_eligibility = (
        _subject_permutation_eligibility(labels, bio_samples, subject_of_sample,
                                         subject_permutation_exchangeable)
        if subject_of_sample is not None and int(n_permutations) > 0 else
        {"status": "not_requested", "mode": "none", "reason": "no permutation requested"}
    )
    levels_y = sorted(pd.unique(labels).tolist())
    if len(levels_y) < 2:
        raise ValueError(f"PLS-DA 需要至少 2 个分析组；实际 {levels_y}")
    class_counts = {level: int(np.count_nonzero(labels == level)) for level in levels_y}
    if min(class_counts.values()) < 2:
        raise ValueError(f"每个分析组至少需要 2 个生物样本；实际 {class_counts}")
    if int(cv_folds) > min(class_counts.values()):
        raise ValueError(
            f"cv_folds={cv_folds} 超过最小分析组样本数 {min(class_counts.values())}；"
            "分层折无法保证每折覆盖每组"
        )
    if component_selection == "fixed" and int(pred_components) > len(bio_samples) - 1:
        raise ValueError("pred_components 超过可用生物样本秩上限")

    os.makedirs(output_dir, exist_ok=True)
    inputs_dir = os.path.join(output_dir, _FOLD_INPUTS_SUBDIR)
    os.makedirs(inputs_dir, exist_ok=True)

    # Transformation is applied below and scaling belongs to the R training
    # model. The shared preprocessing fit contract accepts only its own filter/imputation keys.
    if preprocessing_config is not None and not isinstance(preprocessing_config, Mapping):
        raise ValueError("preprocessing_config 必须是 Mapping")
    config = {} if preprocessing_config is None else dict(preprocessing_config)
    ctx = _PlanContext(
        frame=frame,
        feature_ids_all=[str(f) for f in frame["feature_id"].astype(str)],
        bio_samples=bio_samples,
        levels_y=levels_y,
        group_of={s: group_map[str(group_by_sample[s])] for s in bio_samples},
        fit=fit,
        transform=transform,
        loader=loader,
        input_dir=resolved_input,
        output_dir=output_dir,
        inputs_dir=inputs_dir,
        config=config,
        transform_method=transform_method,
        transform_applied=bool(preprocessor_applies_transform),
        scale_code=scale_code,
        scale_applied=bool(preprocessor_applies_scale),
        backend=backend,
        pred_components=int(pred_components),
        component_selection=component_selection,
        max_components=int(max_components) if max_components is not None else None,
        cv_folds=int(cv_folds),
        inner_folds=int(inner_folds),
        seed=int(seed),
        vip_threshold=float(vip_threshold),
        vip_strict=bool(vip_strict),
        subject_of_sample=subject_of_sample,
        meta={"role_frame": role_frame, "class_counts": class_counts,
              "group_map": group_map,
              "original_groups": [str(g) for g in original_groups],
              "split_unit": "subject" if subject_of_sample is not None else "sample",
              "subject_permutation_exchangeable": bool(subject_permutation_exchangeable),
              "subject_permutation_eligibility": permutation_eligibility,
              "backend_mode": ("persistent_worker" if persistent_runner is not None
                               else "injected_backend")},
    )

    print("[fold] 矩阵级 fold_preprocessing 验证（每个 inner/outer split 重新 fit 预处理）...")
    try:
        observed = _run_plan(ctx, labels, "observed", compute_vip=True)
        stability, jaccard = _vip_stability(ctx, observed)

        permutation_rows: list[dict[str, Any]] = []
        permutation_stats: list[float] = []
        permutation_indices = range(1, int(n_permutations) + 1)
        if (ctx.subject_of_sample is not None
                and permutation_eligibility["status"] != "applicable"):
            status = permutation_eligibility["status"]
            for index in permutation_indices:
                permutation_rows.append({"permutation": index, "Q2_global": np.nan,
                                         "status": status,
                                         "reason": permutation_eligibility["reason"]})
            permutation_indices = ()

        perm_tasks: list[tuple[int, np.ndarray]] = []
        for index in permutation_indices:
            if ctx.subject_of_sample is None:
                rng = np.random.default_rng(ctx.seed * 100003 + index)
                permuted = labels[rng.permutation(len(labels))]
            else:
                permuted = _permute_subject_labels(
                    labels, ctx.bio_samples, ctx.subject_of_sample,
                    ctx.seed * 100003 + index)
            perm_tasks.append((index, permuted))

        n_workers = _resolve_permutation_workers(len(perm_tasks))
        use_parallel = (
            persistent_runner is not None
            and type(persistent_runner) is _PersistentRRunner
            and len(perm_tasks) > 1
            and n_workers > 1
        )
        if use_parallel:
            # Release the observed worker before starting parallel permutation workers.
            persistent_runner.close()
            runs_dir = os.path.join(output_dir, _FOLD_RUNS_SUBDIR)
            chunks = [perm_tasks[i::n_workers] for i in range(n_workers)]
            chunks = [c for c in chunks if c]
            collected: list[tuple[int, dict[str, Any], float | None]] = []
            use_spawn = (
                fit_preprocessor is None
                and transform_preprocessor is None
                and state_loader is None
                and _PersistentRRunner.run is _REAL_PERSISTENT_RUN
            )
            if use_spawn:
                # Spawn avoids both GIL contention in _prepare_split and fork() deadlocks
                # inside multi-threaded asyncio/MCP servers.
                print(
                    f"[fold] 启用多核多进程并行置换：{len(perm_tasks)} 次置换 / "
                    f"{len(chunks)} 个独立 Python+R 工作进程（跳过置换轮冗余 VIP 写出）"
                )
                ctx_fields = {
                    k: v for k, v in ctx.__dict__.items()
                    if k not in {"fit", "transform", "loader", "backend"}
                }
                mp_ctx = multiprocessing.get_context("spawn")
                with concurrent.futures.ProcessPoolExecutor(
                    max_workers=len(chunks), mp_context=mp_ctx
                ) as pool:
                    futures = [
                        pool.submit(
                            _run_permutation_chunk_spawn, ctx_fields, runs_dir, int(seed), wid, chunk
                        )
                        for wid, chunk in enumerate(chunks)
                    ]
                    for fut in concurrent.futures.as_completed(futures):
                        collected.extend(fut.result())
            else:
                print(
                    f"[fold] 启用多核并行置换：{len(perm_tasks)} 次置换 / "
                    f"{len(chunks)} 个独立 R 工作进程（跳过置换轮冗余 VIP 写出）"
                )
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(chunks)) as pool:
                    futures = [
                        pool.submit(_run_permutation_chunk, ctx, runs_dir, int(seed), wid, chunk)
                        for wid, chunk in enumerate(chunks)
                    ]
                    for fut in concurrent.futures.as_completed(futures):
                        collected.extend(fut.result())
            collected.sort(key=lambda item: item[0])
            for _idx, row, valid_q2 in collected:
                permutation_rows.append(row)
                if valid_q2 is not None:
                    permutation_stats.append(valid_q2)
        else:
            for index, permuted in perm_tasks:
                tag = f"perm{index}"
                try:
                    plan = _run_plan(ctx, permuted, tag, compute_vip=False)
                except Exception as exc:  # backend/runtime failure must stay visible
                    permutation_rows.append({"permutation": index, "Q2_global": np.nan,
                                             "status": "failed", "reason": str(exc)})
                    continue
                row, valid_q2 = _evaluate_permutation_result(index, plan)
                permutation_rows.append(row)
                if valid_q2 is not None:
                    permutation_stats.append(valid_q2)
        permutation_frame = pd.DataFrame(permutation_rows, columns=["permutation", "Q2_global", "status", "reason"])
        observed_q2 = observed["aggregate"]["q2_outer_global"]
        permutation_complete = (int(n_permutations) > 0
                                and len(permutation_stats) == int(n_permutations))
        p_q2 = None
        if permutation_complete and observed_q2 is not None:
            n_done = len(permutation_stats)
            p_q2 = (1 + sum(value >= observed_q2 for value in permutation_stats)) / (n_done + 1)
    finally:
        # The shared R worker must never outlive one validation.
        if persistent_runner is not None:
            persistent_runner.close()

    _write_fold_outputs(ctx, observed, stability, jaccard, permutation_frame,
                        observed_q2, p_q2, permutation_complete)
    summary = {
        "validation_scope": "fold_preprocessing",
        "component_selection": component_selection,
        "available": bool(observed["available"]),
        "q2_outer_global": observed_q2,
        "q2_outer_trainmean": observed["aggregate"]["q2_outer_trainmean"],
        "n_outer_folds": ctx.cv_folds,
        "inner_folds": ctx.inner_folds,
        "chosen_h_by_fold": {int(k): int(v) for k, v in observed["outer_h"].items()},
        "n_permutations_requested": int(n_permutations),
        "n_permutations_valid": len(permutation_stats),
        "split_unit": "subject" if subject_of_sample is not None else "sample",
        "subject_permutation_eligibility": permutation_eligibility,
        "pQ2": p_q2,
        "failures": observed["failures"],
    }
    print(f"[fold] 完成：available={summary['available']}, "
          f"Q2_outer_global={observed_q2}, pQ2={p_q2}")
    return summary


def _load_preimputation_frame(path: str):
    from src.table_contracts import normalize_feature_table, read_table
    from src.tools.shared.artifact_resolve import resolve_feature_table_csv

    source = path if os.path.isfile(path) else resolve_feature_table_csv(path)
    frame, sample_cols = normalize_feature_table(read_table(source))
    frame.attrs["source_path"] = str(source)
    frame.attrs["sample_columns"] = sample_cols
    sample_cols = [str(s) for s in frame.attrs["sample_columns"]]
    if not sample_cols:
        raise ValueError("插补前矩阵未找到样本列")
    if len(set(sample_cols)) != len(sample_cols):
        raise ValueError("插补前矩阵样本列名去后缀后重复")
    for column in ("feature_id", "mz", "rt_med"):
        if column not in frame.columns:
            raise ValueError(f"插补前矩阵缺少 {column}")
    return frame, sample_cols


def _write_fold_outputs(ctx: _PlanContext, observed: dict[str, Any],
                        stability: pd.DataFrame, jaccard: pd.DataFrame,
                        permutations: pd.DataFrame, observed_q2, p_q2: float | None,
                        permutation_complete: bool) -> None:
    out = ctx.output_dir
    folds = pd.DataFrame({
        "sample": ctx.bio_samples,
        "group": [observed["group_of"][s] for s in ctx.bio_samples],
        "outer_fold": [int(observed["folds"][i]) for i in range(len(ctx.bio_samples))],
        "role": ["sample"] * len(ctx.bio_samples),
    })
    if ctx.subject_of_sample is not None:
        folds["subject"] = [ctx.subject_of_sample[sample] for sample in ctx.bio_samples]
    folds.to_csv(os.path.join(out, "plsda_fold_validation_folds.csv"), index=False)
    observed["fold_metrics"].to_csv(
        os.path.join(out, "plsda_fold_validation_metrics.csv"), index=False)
    observed["outer_predictions"].to_csv(
        os.path.join(out, "plsda_fold_validation_predictions.csv"), index=False)
    observed["inner_curves"].to_csv(
        os.path.join(out, "plsda_nested_component_selection.csv"), index=False)
    observed["inner_predictions"].to_csv(
        os.path.join(out, "plsda_fold_validation_inner_predictions.csv"), index=False)
    stability.to_csv(os.path.join(out, "plsda_vip_stability.csv"), index=False)
    jaccard.to_csv(os.path.join(out, "plsda_vip_stability_jaccard.csv"), index=False)
    permutations.to_csv(os.path.join(out, "plsda_fold_permutation.csv"), index=False)

    class_rows = []
    if len(observed["outer_predictions"]):
        pred = observed["outer_predictions"]
        confusion = pd.crosstab(pred["group"], pred["predicted_group"])
        for level in ctx.levels_y:
            truth = pred["group"] == level
            n_true = int(truth.sum())
            recall = (float((pred.loc[truth, "predicted_group"] == level).sum() / n_true)
                      if n_true else float("nan"))
            class_rows.append({"class": level, "n_true": n_true, "recall": recall})
        confusion.to_csv(os.path.join(out, "plsda_fold_confusion_matrix.csv"))
        if class_rows:
            pd.DataFrame(class_rows).to_csv(
                os.path.join(out, "plsda_fold_class_metrics.csv"), index=False)
            balanced = float(np.nanmean([row["recall"] for row in class_rows]))
        else:
            balanced = None
    else:
        balanced = None

    if permutation_complete and p_q2 is not None:
        perm_line = f"pQ2={p_q2} (complete over {len(permutations)} permutations)"
    elif int(len(permutations)) == 0:
        perm_line = "pQ2=NA (no permutation requested)"
    else:
        perm_line = ("pQ2=unavailable (permutation budget incomplete; failures kept, "
                     "denominator not changed)")

    audit = [
        "validation_scope=fold_preprocessing",
        "backend=R/ropls (ropls::opls orthoI=0 PLS2 + predict + getVipVn); sklearn_used=FALSE",
        ("backend_process=single reusable R/ropls worker for the whole validation "
         "(one R startup; every batch is a separate script sourced in a fresh env, "
         "so no fit state carries across label realisations)"
         if ctx.meta.get("backend_mode") == "persistent_worker" else
         "backend_process=caller-injected backend (the default per-validation R worker was not started)"),
        "backend_rng=every batch starts from set.seed(ctx.seed) so the reusable worker and "
        "the legacy one-shot backend share the same ropls-internal RNG state",
        "preprocessing=shared preprocessing fit/transform helper; every inner/outer split re-fits on train only",
        "fit_frame=restricted to the training sample columns, so held-out values are structurally unavailable at fit time",
        "test_isolation=transform has no label argument; fitted train_samples and donor_samples checked disjoint from test",
        "feature_capacity=min(real n_train-1, real n_features_train); no K-1 or 4 component cap",
        f"component_selection={ctx.component_selection}",
        (f"nesting=inner_folds={ctx.inner_folds}; H chosen by max inner out-of-fold Q2 "
         "(first max, ties -> smallest H); outer training set re-preprocessed and refit at chosen H"
         if ctx.component_selection == "cv" else
         "nesting=none (fixed capacity); each outer fold refit and predicted"),
        "final_model=the full-sample discovery model is produced separately by run_ropls_plsda; "
        "outer VIPs are NOT averaged into the final VIP",
        "Q2_outer_global=1 - PRESS/SST(globally centred one-hot over all biological samples)",
        "Q2_outer_trainmean=1 - sum(PRESS_f)/sum(PRESS_baseline_f); baseline = training-fold class-mean one-hot",
        "native_ropls_Q2(cum)=reported separately in the fold model audit; never used as the outer Q2",
        "prediction_api=real ropls::predict; latent-score returns are rejected",
        "permutation_protocol=folds regenerated from permuted labels with the same seed; "
        "all label-dependent preprocessing and selection re-run per permutation",
        f"split_unit={ctx.meta.get('split_unit', 'sample')}",
        f"subject_permutation_eligibility={ctx.meta.get('subject_permutation_eligibility')}",
        perm_line,
        "vip_stability=outer training models; features absent from a training space are not counted as VIP=0",
        f"permutation_cost_note=n_permutations={len(permutations)}; each permutation repeats the full "
        f"inner selection and outer fit pipeline, so cost scales with "
        f"n_permutations * (inner_folds * candidates + 1) R model fits (plus the observed run)",
        "preprocessing_input=" + ctx.input_dir,
        "conditional_raw_dictionary=the shared raw peak/alignment feature dictionary and any whole-dataset "
        "QC correction remain conditional upstream inputs; matrix-level learning is isolated but this is not "
        "a claim of raw full-chain or new-cohort independence",
        "qc_correction=not refit inside the folds; if a global QC model was applied upstream it stays a "
        "declared upstream condition, not a fold-local step",
        "sklearn_used=FALSE",
    ]
    with open(os.path.join(out, "plsda_fold_validation_audit.txt"), "w",
              encoding="utf-8") as handle:
        handle.write("\n".join(audit) + "\n")

    audit_json = {
        "validation_scope": "fold_preprocessing",
        "component_selection": ctx.component_selection,
        "inner_folds": ctx.inner_folds,
        "cv_folds": ctx.cv_folds,
        "seed": ctx.seed,
        "levels_y": ctx.levels_y,
        "class_counts": ctx.meta.get("class_counts"),
        "group_map": {str(k): str(v) for k, v in (ctx.meta.get("group_map") or {}).items()},
        "preprocessing": {
            "input_dir": ctx.input_dir,
            "transform_method": ctx.transform_method,
            "preprocessor_applies_transform": ctx.transform_applied,
            "scale_method": None if ctx.scale_applied else ctx.scale_code,
            "ropls_scaleC": ctx.scale_code,
            "preprocessor_applies_scale": ctx.scale_applied,
            "config": ctx.config,
        },
        "fit_scope": ("train samples only; the fit frame is restricted to the training columns and "
                      "the metadata passed to fit is restricted to train samples"),
        "donor_scope": "donor_samples must be a subset of train_samples; test donors are a hard error",
        "split_unit": ctx.meta.get("split_unit", "sample"),
        "subject_permutation_exchangeability": ctx.meta.get("subject_permutation_eligibility"),
        "capacity": "min(real n_train-1, real n_features_train) per split",
        "q2_definitions": {
            "outer_global": "1 - PRESS/SST (globally centred one-hot over all biological samples)",
            "outer_trainmean": "1 - sum(PRESS_f)/sum(baseline_press_f) with training-fold class-mean baseline",
            "native_ropls_Q2": "separate; never pooled",
        },
        "permutation": {
            "requested": int(len(permutations)),
            "valid": int((permutations["status"] == "ok").sum()) if len(permutations) else 0,
            "complete": bool(permutation_complete),
            "observed_q2": observed_q2,
            "pQ2": p_q2,
            "protocol": "regenerate stratified folds from permuted labels with the same seed; "
                        "repeat every label-dependent step",
            "subject_eligibility": ctx.meta.get("subject_permutation_eligibility"),
        },
        "observed": {
            "available": bool(observed["available"]),
            "aggregate": observed["aggregate"],
            "chosen_h_by_fold": {int(k): int(v) for k, v in observed["outer_h"].items()},
            "balanced_accuracy": balanced,
            "n_failures": len(observed["failures"]),
        },
        "failures": observed["failures"],
        "vip_stability_denominator": {
            "n_outer_folds": len(observed["outer_h"]),
            "note": "n_in_training_space / n_vip_computable / freq_above_threshold; "
                    "missing feature is not 0",
        },
        "limitations": [
            "Small folds (e.g. one sample per class) give very weak evidence; feasibility is reported honestly.",
            "Any whole-dataset QC correction or shared raw feature dictionary is an upstream conditional input.",
            "Nested permutation cost scales with permutations * (inner_folds * candidates + 1) * R model fits.",
            "This module does not create the full-sample discovery model or its statistics; those stay in run_ropls_plsda.",
        ],
    }
    with open(os.path.join(out, "plsda_fold_validation_audit.json"), "w",
              encoding="utf-8") as handle:
        json.dump(audit_json, handle, ensure_ascii=False, indent=2, default=str, allow_nan=False)
