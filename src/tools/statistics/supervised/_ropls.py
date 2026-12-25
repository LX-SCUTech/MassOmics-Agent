"""ropls multi-class PLS-DA backend (real R/ropls, no sklearn).

Public entry point :func:`run_ropls_plsda`.  It is the canonical, non-sklearn
PLS-DA backend used for the four-class (plus QC/blank) LC-MS reproduction:
the full model, the fixed-fold cross validation and nondegenerate permutation
folds are fitted by the *same* R ``ropls`` backend. A single-class permutation
training fold has zero response variance and uses its training response mean
as an explicitly audited zero-component prediction, without dropping the fold.

Official sources
----------------
- Thevenot EA, Roux A, Xu Y, Ezan E, Junot C. "Analysis of the Human Adult
  Urinary Metabolome Variations with Age, Body Mass Index, and Gender by
  Implementing a Comprehensive Workflow for Liquid Chromatography Coupled to
  High Resolution Mass Spectrometry." J Proteome Res 14(8):3322-3335, 2015.
  doi:10.1021/acs.jproteome.5b00354
- ropls 1.38.0 help/vignette (Bioconductor 3.20).

Why one-hot multi-response ropls PLS (and not ordinal or factor response)
------------------------------------------------------------------------
``ropls::opls`` with ``orthoI = 0`` performs PLS.  A multi-class outcome is fed
as a *one-hot numeric indicator matrix* (``model.matrix(~ Ygroup - 1)``), so the
fit is a genuine multi-response PLS2 (PLS-DA).  This keeps class identities
symmetric: renaming / reordering the classes only permutes the indicator
columns and does not introduce an artificial ordinal regression.

Backend honesty
---------------
If Rscript, ``ropls`` or any required capability is missing, this function
raises a clear error.  It never silently falls back to a Python/sklearn
approximation (the caller decides how to substitute a backend).  No sklearn
model is fitted anywhere in this module or in the generated R script.

Metric definitions (all computed by the R script, in the one-hot space)
----------------------------------------------------------------------
- ``R2Y(h) = 1 - SSE_h / SST`` where ``SSE_h`` is the in-sample residual of the
  ropls PLS prediction of the one-hot indicator using the first ``h``
  components and ``SST`` is the sum of squares of the column-centred indicator.
- ``Q2(h) = 1 - PRESS_h / SST`` (outer cross-validation) where ``PRESS_h`` is
  accumulated over the fixed stratified folds: the model is refitted with ropls
  on each training fold and applied to the held-out fold.
- ``pR2Y`` / ``pQ2`` are empirical permutation p-values
  ``(1 + #{perm >= observed}) / (n_permutations + 1)``.  Permutations use the
  same ropls backend, the same fixed folds and only the final component.
- ``nativeQ2`` (ropls ``summaryDF[["Q2(cum)"]]``) is reported **separately** in
  ``ropls_model_audit`` / ``plsda_validation_audit.txt`` and is never used as
  the outer ``Q2``.
- ``VIP`` is ``ropls::getVipVn`` of the full model (all components).

Component selection (model capacity) vs display axes
----------------------------------------------------
``component_selection`` (public, default ``"fixed"``) controls model *capacity*:

- ``"fixed"``: ``pred_components`` is used exactly as requested; the component
  count is fixed a priori and never selected from the data (unchanged legacy
  behaviour).
- ``"cv"``: the number of predictive components is chosen on the training data
  by the *same* fixed stratified folds used for validation.  The finite candidate
  range ``1..max_components`` is bounded by rank/fold feasibility; each candidate
  is scored with out-of-fold Q2 (the same ropls backend refits ``scaleC`` inside
  every training fold, so scaling is fold-local and the held-out fold never
  contributes to it).  The full candidate curve (per-component R2X, R2Y and Q2
  plus the chosen flag) is written to ``plsda_component_selection.csv``.

The chosen Q2 is an **internal, selection-biased** estimate: it was used to pick
the component count, so it is optimistically biased and is *not* an
independent/external validation.  When permutations are requested with
``"cv"`` they repeat the whole selection on permuted labels and record the
statistic at the permutation-chosen capacity, so ``pR2Y``/``pQ2`` account for
the selection rather than comparing a fixed capacity.

The component count is model capacity; ``plsda_score_plot.png`` only displays up
to two score axes and is independent of the number of fitted components.

Constant data handling
----------------------
Missing / non-finite intensities are rejected within the requested sample scope.
Features constant within this scope are dropped (audited).  Features constant across
the biological (``Role=='sample'``) samples are then dropped from the supervised
scope explicitly (audited) so the full model cannot silently drop them and break
the VIP alignment; the PCA view keeps every globally non-constant feature within
its own sample scope and this difference is disclosed.  Inside a training fold,
X columns that are constant are dropped before fitting and one-hot Y columns
that are constant (possible only for permuted labels) are dropped from the fit
and restored as the training mean; both are counted in the validation audit.

Prediction API
--------------
Every predictive component count ``h`` is fitted independently with
``ropls::opls(predI = h, orthoI = 0, permI = 0, crossvalI = min(7, n_train))``
and predicted with the real ``predict()`` method, which returns the predicted
one-hot response matrix (it is *not* a list with ``$scores``).  No score-based
regression is re-implemented.  A calibration probe refuses to continue if a
``predict()`` implementation returned latent scores instead of responses.

Canonical outputs (written to ``output_dir``)
---------------------------------------------
``pca_scores.csv`` / ``plsda_scores.csv`` carry ``Sample`` + ``Group``
(analysis group) + ``OriginalGroup`` + ``Role`` metadata followed by numeric
``PC*`` / ``comp*`` columns; ``pca_explained_variance.csv``, ``pca_loadings.csv``,
``plsda_explained_variance.csv``, ``vip_scores.csv`` (Feature,VIP),
``vip_selected_features.csv`` (feature_id,mz,rt_med,vip),
``differential_feature_table.csv`` (full), ``statistical_analysis_simca_result.csv``
(full), ``statistical_analysis_simca_differential.csv`` (joint subset),
``heatmap_differential_matrix.csv``, ``heatmap_top_vip_matrix.csv``,
``plsda_metrics.csv`` (component,R2X,R2Y,Q2,pR2Y,pQ2), ``plsda_permutation.csv``
(exactly ``n_permutations`` rows, no observed row), ``plsda_cv_folds.csv``,
``plsda_validation_audit.txt``, ``ropls_model.rds``, ``ropls_plsda.R``,
``ropls_plsda.log``, ``sessionInfo.txt``, ``ropls_runtime_info.txt``,
``method_audit.json`` and at least ``plsda_score_plot.png`` /
``plsda_permutation_plot.png``.  With ``component_selection="cv"`` the
candidate curve ``plsda_component_selection.csv`` is written as well.

``validation_scope="fold_preprocessing"`` (opt-in)
--------------------------------------------------
Besides the unchanged full-sample discovery outputs above, the opt-in fold scope
writes matrix-level nested validation artifacts from
:mod:`src.tools.statistics.validation._fold_validation`: ``plsda_fold_validation_folds.csv``,
``plsda_fold_validation_metrics.csv``, ``plsda_fold_validation_predictions.csv``,
``plsda_fold_validation_inner_predictions.csv``,
``plsda_nested_component_selection.csv``, ``plsda_vip_stability.csv``,
``plsda_vip_stability_jaccard.csv``, ``plsda_fold_permutation.csv`` and
``plsda_fold_validation_audit.{txt,json}``.  Each inner/outer split re-fits the
stateful preprocessing on training samples only through the step6
fit/transform helpers; the full-sample discovery VIP is not replaced by an
average of outer-fold VIPs.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from typing import Any

import numpy as np
import pandas as pd

from src.table_contracts import sample_name
from src.metadata_roles import statistical_metadata
from src.measurement_provenance import select_table_view, load_table_views
from .._matrix import _load_feature_table, _ropls_transform, input_scale
from src.tools.shared.runtime_helpers import _get_rscript, _r_libpaths_prefix

__all__ = ["run_ropls_plsda"]


# ---------------------------------------------------------------------------
# parameter contracts
# ---------------------------------------------------------------------------

# scale_method (public) -> scaleC (ropls)
_SCALE_TO_ROPLS = {
    "autoscale": "standard",
    "pareto": "pareto",
    "center": "center",
    "none": "none",
}
_TRANSFORM_METHODS = {"log2p1", "log10", "none"}
_PCA_SCOPES = {"sample", "sample_qc"}
_COMPONENT_SELECTIONS = {"fixed", "cv"}
_VALIDATION_SCOPES = {"fixed_matrix", "fold_preprocessing"}

_VIP_SELECTED_COLUMNS = ["feature_id", "mz", "rt_med", "vip"]
_METRIC_COLUMNS = ["component", "R2X", "R2Y", "Q2", "pR2Y", "pQ2"]
_EV_COLUMNS = ["component", "explained_variance", "cumulative"]
_PERMUTATION_COLUMNS = ["permutation", "R2Y_last_component", "Q2_last_component"]
_SELECTION_COLUMNS = ["component", "R2X", "R2Y", "Q2", "chosen"]

_HEATMAP_TOP_VIP = 50


def _write_model_views(output_dir, state, input_dir, input_type, transform_method,
                       scale_method, validation_scope):
    from src.measurement_provenance import (
        build_feature_view, write_feature_views, write_measurement_provenance,
    )
    sample_names = state["bio_samples"]
    namespace = state["source_view"].get("feature_namespace")
    supervised_ids = state["feature_info"]["feature_id"].astype(str).tolist()
    matrix = pd.concat([state["feature_info"], pd.DataFrame(
        state["raw"][:, state["bio_mask"]], columns=sample_names)], axis=1)
    entity = dict(state.get("matrix_details", {}).get("feature_entity",
        {"type": "unknown", "source": "unknown", "evidence_ref": ""}))
    if entity.get("by_feature"):
        entity["by_feature"] = {key: value for key, value in entity["by_feature"].items()
                                if key in set(supervised_ids)}
    matrix_path_out = os.path.join(output_dir, "_provenance", "statistical_input_features.csv")
    os.makedirs(os.path.dirname(matrix_path_out), exist_ok=True)
    matrix.to_csv(matrix_path_out, index=False)
    provenance = write_measurement_provenance(
        matrix, sample_names, output_dir, source_path=matrix_path_out, parent_dir=input_dir,
        kind="statistics_input", namespace=namespace,
        operations={"transform_method": transform_method, "scale_method": scale_method,
                    "quantity": state.get("matrix_details", {}).get("quantity", "unknown") if input_type == "quantitative_matrix" else "intensity",
                    "intensity_scale": state.get("matrix_details", {}).get("intensity_scale", "unknown") if input_type == "quantitative_matrix" else "input measurement scale",
                    "validation_scope": validation_scope},
        extra={"feature_entity": entity} if input_type == "quantitative_matrix" else None,
    )
    namespace = provenance["view"]["feature_namespace"]
    feature_views = [provenance["view"]]
    for name, kind in (("vip_selected_features.csv", "vip_selected"),
                       ("statistical_analysis_simca_differential.csv", "joint_selected")):
        table = pd.read_csv(os.path.join(output_dir, name), dtype={"feature_id": str}, keep_default_na=False)
        feature_views.append(build_feature_view(
            view_id=f"{namespace}:{kind}", path=os.path.join(output_dir, name), kind=kind,
            feature_ids=table.feature_id.dropna().tolist(), sample_ids=sample_names,
            namespace=namespace, parent_view_ids=[provenance["view"]["view_id"]],
            quantity="feature selection", intensity_scale="not an intensity matrix",
            extra={"feature_entity": {**entity, "by_feature": {
                key: value for key, value in entity.get("by_feature", {}).items()
                if key in set(table.feature_id.astype(str))}}} if input_type == "quantitative_matrix" else None))
    write_feature_views(output_dir, feature_views)

def _scale_to_ropls(scale_method: str) -> str:
    """Map the public ``scale_method`` onto ropls ``scaleC``."""
    if scale_method not in _SCALE_TO_ROPLS:
        raise ValueError(
            "scale_method must be one of "
            f"{sorted(_SCALE_TO_ROPLS)}; got {scale_method!r}"
        )
    return _SCALE_TO_ROPLS[scale_method]


def _validate_params(
    *,
    pred_components: int,
    n_permutations: int,
    scale_method: str,
    transform_method: str,
    pca_sample_scope: str,
    cv_folds: int,
    ncomp_pca: int,
    vip_strict: bool,
    component_selection: str,
    max_components,
    validation_scope: str = "fixed_matrix",
    inner_folds: int = 2,
    preprocessing_config: dict | None = None,
    preprocessing_input_dir: str | None = None,
    seed: int = 123,
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    use_fc_threshold: bool | None = None,
    subject_permutation_exchangeable: bool = False,
) -> str:
    """Validate public parameters before any data is read. Returns ropls scaleC."""
    scale_code = _scale_to_ropls(scale_method)
    if transform_method not in _TRANSFORM_METHODS:
        raise ValueError(
            f"transform_method must be one of {sorted(_TRANSFORM_METHODS)}; "
            f"got {transform_method!r}"
        )
    if pca_sample_scope not in _PCA_SCOPES:
        raise ValueError(
            f"pca_sample_scope must be one of {sorted(_PCA_SCOPES)}; "
            f"got {pca_sample_scope!r}"
        )
    for name, value, minimum in (
        ("pred_components", pred_components, 1), ("n_permutations", n_permutations, 0),
        ("cv_folds", cv_folds, 2), ("ncomp_pca", ncomp_pca, 1),
        ("inner_folds", inner_folds, 2), ("seed", seed, 0),
        ("max_components", max_components, 1),
    ):
        if name == "max_components" and value is None:
            continue
        if type(value) is not int or not minimum <= value <= 2147483647:
            raise ValueError(f"{name} must be an integer >= {minimum} in R integer range")
    for name, value in (("vip_strict", vip_strict), ("use_fdr", use_fdr),
                        ("use_fc_threshold", use_fc_threshold),
                        ("subject_permutation_exchangeable", subject_permutation_exchangeable)):
        if name == "use_fc_threshold" and value is None:
            continue
        if type(value) is not bool:
            raise ValueError(f"{name} must be a bool")
    for name, value in (("vip_threshold", vip_threshold), ("log2fc_threshold", log2fc_threshold),
                        ("pvalue_threshold", pvalue_threshold), ("padj_threshold", padj_threshold)):
        if type(value) not in (int, float) or not 0 <= value <= float(np.finfo(float).max):
            raise ValueError(f"{name} must be finite and non-negative")
        if name in {"pvalue_threshold", "padj_threshold"} and value > 1:
            raise ValueError(f"{name} must be in [0, 1]")
    if component_selection not in _COMPONENT_SELECTIONS:
        raise ValueError(
            f"component_selection must be one of {sorted(_COMPONENT_SELECTIONS)}; "
            f"got {component_selection!r}"
        )
    if component_selection == "fixed":
        if max_components is not None:
            raise ValueError(
                "max_components is only meaningful with component_selection='cv'; "
                "the fixed backend keeps the explicit pred_components"
            )
    if validation_scope not in _VALIDATION_SCOPES:
        raise ValueError(
            f"validation_scope must be one of {sorted(_VALIDATION_SCOPES)}; "
            f"got {validation_scope!r}"
        )
    if validation_scope == "fixed_matrix":
        if preprocessing_config is not None:
            raise ValueError(
                "preprocessing_config is only meaningful with "
                "validation_scope='fold_preprocessing'"
            )
        if preprocessing_input_dir is not None:
            raise ValueError(
                "preprocessing_input_dir is only meaningful with "
                "validation_scope='fold_preprocessing'"
            )
    return scale_code


# ---------------------------------------------------------------------------
# data preparation (metadata coverage, roles, transform, folds)
# ---------------------------------------------------------------------------

def _stratified_folds(groups, n_folds: int, seed: int) -> np.ndarray:
    """Deterministic stratified fold ids (1..n_folds) for an array of groups."""
    groups = np.asarray(groups, dtype=object)
    n = len(groups)
    folds = np.zeros(n, dtype=int)
    rng = np.random.default_rng(int(seed))
    for level in pd.unique(groups):
        idx = np.flatnonzero(groups == level)
        perm = rng.permutation(idx)
        for position, row in enumerate(perm):
            folds[row] = (position % n_folds) + 1
    if np.any(folds == 0):
        raise ValueError("stratified fold assignment left an unassigned sample")
    return folds


def _subject_folds(groups, subjects, n_folds: int, seed: int) -> np.ndarray:
    """Keep each subject intact while balancing every group across folds."""
    groups = np.asarray(groups, dtype=object)
    subjects = np.asarray(subjects, dtype=object)
    if groups.shape != subjects.shape:
        raise ValueError("groups and subjects must have the same shape")
    subject_ids = list(dict.fromkeys(str(subject) for subject in subjects))
    row_subjects = np.asarray([str(subject) for subject in subjects], dtype=object)
    subject_rows = {subject: np.flatnonzero(row_subjects == subject) for subject in subject_ids}
    labels = sorted(pd.unique(groups).tolist(), key=str)
    label_sets = {
        subject: set(groups[subject_rows[subject]].tolist()) for subject in subject_ids
    }
    counts = {str(level): sum(level in label_sets[subject] for subject in subject_ids)
              for level in labels}
    if not counts or min(counts.values()) < int(n_folds):
        raise ValueError(
            f"每组至少需要 {n_folds} 个独立 subject 才能分层交叉验证；实际 {counts}"
        )
    # A subject's label pattern is its stratum. Try deterministic assignments
    # until each fold contains every label, then select the most balanced one.
    pattern_groups: dict[tuple[str, ...], list[str]] = {}
    for subject in subject_ids:
        pattern = tuple(sorted((str(value) for value in groups[subject_rows[subject]])))
        pattern_groups.setdefault(pattern, []).append(subject)
    rng = np.random.default_rng(int(seed))
    best: dict[str, int] | None = None
    best_score = float("inf")
    for _ in range(256):
        candidate: dict[str, int] = {}
        for members in pattern_groups.values():
            shuffled = list(rng.permutation(members))
            offset = int(rng.integers(0, int(n_folds)))
            for position, subject in enumerate(shuffled):
                candidate[subject] = ((position + offset) % int(n_folds)) + 1
        per_fold = {fold: {label: 0 for label in labels} for fold in range(1, int(n_folds) + 1)}
        for subject, fold in candidate.items():
            for label in label_sets[subject]:
                per_fold[fold][label] += 1
        if any(any(value == 0 for value in per_fold[fold].values())
               for fold in per_fold):
            continue
        score = sum(
            (per_fold[fold][label] - counts[str(label)] / int(n_folds)) ** 2
            for fold in per_fold for label in labels
        )
        if score < best_score:
            best, best_score = candidate, score
    if best is None:
        raise ValueError(
            f"无法把完整 subject 分到 {n_folds} 折并保证每折含全部分析组；"
            f"各组独立 subject 数={counts}"
        )
    return np.asarray([best[str(subject)] for subject in subjects], dtype=int)


def _read_subject_map(metadata_csv: str, subject_column: str, required_samples) -> dict[str, str]:
    """Read an explicitly named subject column and validate required samples."""
    from src.metadata_roles import read_sample_sheet, sample_name_column
    metadata, _ = read_sample_sheet(metadata_csv)
    if subject_column not in metadata.columns:
        raise ValueError(f"metadata 缺少 subject_column={subject_column!r}")
    sample_col = sample_name_column(metadata)
    samples = metadata[sample_col].map(sample_name).astype(str)
    if samples.duplicated().any():
        raise ValueError("metadata 包含重复样本名")
    values = metadata[subject_column]
    subject_by_sample = {}
    for sample, value in zip(samples, values):
        if pd.isna(value) or not str(value).strip():
            continue
        subject_by_sample[str(sample)] = str(value).strip()
    missing = [str(sample) for sample in required_samples if str(sample) not in subject_by_sample]
    if missing:
        raise ValueError(f"metadata subject_column 缺少样本 subject id: {missing[:20]}")
    return subject_by_sample


def _prepare_inputs(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    *,
    transform_method: str,
    scale_method: str,
    pca_sample_scope: str,
    group_mapping,
    pred_components: int,
    cv_folds: int,
    seed: int,
    ncomp_pca: int,
    n_permutations: int = 0,
    component_selection: str = "fixed",
    max_components=None,
    input_type="feature_table",
    matrix_schema=None,
    subject_column: str | None = None,
):
    """Read and validate the real inputs; write the canonical R input views.

    Returns ``(ctx, state)``.  ``ctx`` holds the paths / parameters handed to the
    generated R script; ``state`` holds the in-memory matrices needed for the
    Python post-processing (differential tables, heatmaps).
    """
    df = _load_feature_table(input_dir, input_type, matrix_schema, metadata_csv)
    sample_cols = [str(s) for s in df.attrs["sample_columns"]]
    if not sample_cols:
        raise ValueError("特征表未找到样本列（需含 feature_id,mz,rt_med + 样本列）")
    if len(set(sample_cols)) != len(sample_cols):
        raise ValueError("特征表样本列名去后缀后重复，无法确定样本身份")

    role_frame, role_present = statistical_metadata(metadata_csv)
    role_frame = role_frame.copy()
    role_frame["Sample"] = role_frame["Sample"].map(sample_name)
    if role_frame["Sample"].duplicated().any():
        raise ValueError("metadata 包含重复样本名")
    meta_by_sample = {
        str(s): (str(g), str(r))
        for s, g, r in zip(role_frame["Sample"], role_frame["Group"], role_frame["Role"])
    }

    # Metadata must strictly cover every feature-table sample (no silent drop).
    missing = [s for s in sample_cols if s not in meta_by_sample]
    if missing:
        raise ValueError(
            "metadata 未覆盖特征表样本（缺失即拒绝，不静默丢弃）: "
            f"{missing[:20]}{' ...' if len(missing) > 20 else ''}"
        )
    extra = sorted(
        s for s, (_, role) in meta_by_sample.items()
        if s not in set(sample_cols) and role != "blank"
    )

    if extra:
        raise ValueError(f"metadata contains extra samples: {extra}")
    details = df.attrs.get("matrix_details", {})
    source = details.get("bound_path") or df.attrs["source_path"]
    view = select_table_view(source, load_table_views(source))
    linear_scale = input_scale(view, details, transform_method)
    original_groups = np.array([meta_by_sample[s][0] for s in sample_cols], dtype=object)
    roles = np.array([meta_by_sample[s][1] for s in sample_cols], dtype=object)
    bio_mask = roles == "sample"
    if not bool(bio_mask.any()):
        raise ValueError("metadata 中没有 Role=='sample' 的生物样本")

    # The PCA scope includes every biological sample. Validate identities on
    # the entire source, but only transform columns used by either analysis.
    from src.tool_capabilities import parse_group_mapping
    group_map = parse_group_mapping(group_mapping, np.unique(original_groups))
    included = bio_mask.copy()
    if pca_sample_scope == "sample_qc":
        included |= roles == "qc"
    excluded = [s for s, use in zip(sample_cols, included) if not use]
    sample_cols = [s for s, use in zip(sample_cols, included) if use]
    original_groups = original_groups[included]
    roles = roles[included]
    analysis_groups = np.array([group_map[g] for g in original_groups], dtype=object)
    bio_mask = roles == "sample"
    pca_mask = np.ones(len(sample_cols), dtype=bool)
    bio_samples = [s for s, use in zip(sample_cols, bio_mask) if use]
    pca_samples = sample_cols.copy()
    raw = df[sample_cols].to_numpy(dtype=float)
    if not np.isfinite(raw).all():
        raise ValueError("特征表含缺失或非有限强度；ropls 后端不做静默填补，请先显式处理缺失")
    X = _ropls_transform(raw, transform_method)
    keep = X.max(axis=1) != X.min(axis=1)
    if not keep.any():
        raise ValueError("所有特征均为零方差，ropls PLS-DA 无可用变量")
    n_dropped_zero_variance = int((~keep).sum())
    raw, X = raw[keep], X[keep]
    feature_info = df.loc[keep, [c for c in ("feature_id", "mz", "rt_med") if c in df]].reset_index(drop=True)
    feature_info["feature_id"] = feature_info["feature_id"].astype(str)
    bio_values = X[:, bio_mask]
    sup_keep = bio_values.max(axis=1) != bio_values.min(axis=1)
    if not sup_keep.any():
        raise ValueError("监督范围内所有特征均无方差，ropls PLS-DA 无可用变量")
    n_dropped_supervised_constant = int((~sup_keep).sum())
    Xsup = X[sup_keep]
    feature_info_sup = feature_info.loc[sup_keep].reset_index(drop=True)

    subject_by_sample = (_read_subject_map(metadata_csv, subject_column, bio_samples)
                         if subject_column is not None else None)

    levels_y = sorted(pd.unique(analysis_groups[bio_mask]).tolist())
    if len(levels_y) < 2:
        raise ValueError(
            f"监督 PLS-DA 需要至少 2 个分析组；实际分析组={levels_y}"
        )
    class_counts = {
        level: int(np.count_nonzero(analysis_groups[bio_mask] == level))
        for level in levels_y
    }
    if min(class_counts.values()) < 2:
        raise ValueError(
            "监督 PLS-DA 需要每个分析组 >= 2 个生物样本；实际组样本数="
            f"{class_counts}"
        )
    n_bio = len(bio_samples)
    n_features = int(Xsup.shape[0])
    rank_limit = min(n_bio - 1, n_features)
    if component_selection == "fixed" and int(pred_components) > rank_limit:
        raise ValueError(
            f"pred_components={pred_components} 超过 ropls PLS 秩上限 "
            f"min(n_bio-1, n_features)={rank_limit}；固定成分数不允许暗降"
        )
    if int(cv_folds) > min(class_counts.values()):
        raise ValueError(
            f"cv_folds={cv_folds} 超过最小分析组样本数 "
            f"{min(class_counts.values())}；分层折无法保证每折覆盖每组"
        )
    if len(pca_samples) < 2:
        raise ValueError("PCA 需要至少 2 个样本")
    # matrix_rank uses max(shape) * eps * largest singular value.
    pca_values = X
    if scale_method != "none":
        pca_values = X - X.mean(axis=1, keepdims=True)
        if scale_method in {"autoscale", "pareto"}:
            sd = X.std(axis=1, ddof=1, keepdims=True)
            if not np.isfinite(sd).all() or (sd <= 0).any():
                raise ValueError("invalid PCA feature standard deviation")
            pca_values = pca_values / (np.sqrt(sd) if scale_method == "pareto" else sd)
    if not np.isfinite(pca_values).all():
        raise ValueError("PCA scaling produced non-finite values")
    pca_rank = int(np.linalg.matrix_rank(pca_values))
    if ncomp_pca > pca_rank:
        raise ValueError(f"ncomp_pca={ncomp_pca} 超过 PCA 有效秩上限 (effective rank={pca_rank})")

    bio_subjects = ([subject_by_sample[sample] for sample in bio_samples]
                    if subject_by_sample is not None else None)
    if bio_subjects is None:
        bio_folds = _stratified_folds(analysis_groups[bio_mask], int(cv_folds), int(seed))
    else:
        bio_folds = _subject_folds(analysis_groups[bio_mask], bio_subjects,
                                   int(cv_folds), int(seed))

    # Candidate component range for optional CV selection.  A candidate h must be
    # fittable in every training fold, so the range is additionally bounded by the
    # smallest training-fold rank.  This keeps the candidate curve finite and
    # feasible rather than relying on a silent ropls downgrade.
    fold_sizes = np.bincount(bio_folds, minlength=int(cv_folds) + 1)[1:]
    min_train = int(n_bio - fold_sizes.max())
    # Replicate the in-fold constant-X drop (X is features x samples) so the
    # candidate maximum cannot exceed the effective per-fold feature rank.
    min_fold_features = n_features
    Xsup_bio = Xsup[:, bio_mask]
    for fold_id in range(1, int(cv_folds) + 1):
        train_cols = bio_folds != fold_id
        train_block = Xsup_bio[:, train_cols]
        keep_cols = train_block.max(axis=1) != train_block.min(axis=1)
        min_fold_features = min(min_fold_features, int(keep_cols.sum()))
    cv_rank_limit = int(min(n_bio - 1, n_features, min_train - 1, min_fold_features))
    if component_selection == "cv":
        if cv_rank_limit < 1:
            raise ValueError(
                "component_selection='cv' 需要至少一个可拟合的训练折秩 "
                f"(min_train-1={min_train - 1}, n_features={n_features})"
            )
        resolved_max = cv_rank_limit if max_components is None else int(max_components)
        if resolved_max < 1:
            raise ValueError(f"max_components must be >= 1; got {max_components!r}")
        if resolved_max > cv_rank_limit:
            raise ValueError(
                f"max_components={resolved_max} 超过候选成分可行上限 "
                f"min(n_bio-1, n_features, min_train-1)={cv_rank_limit}"
            )
    else:
        resolved_max = int(pred_components)

    # ---- canonical R input views (no upstream file is modified) ----
    input_dir_out = os.path.join(output_dir, "_ropls_inputs")
    os.makedirs(input_dir_out, exist_ok=True)

    feature_csv = os.path.join(input_dir_out, "ropls_features.csv")
    feature_out = feature_info.copy()
    for column, values in zip(sample_cols, X.T):
        feature_out[column] = values
    feature_out.to_csv(feature_csv, index=False)

    # Explicit supervised feature subset.  The feature CSV above keeps every
    # globally non-constant feature so the PCA view is not narrowed.
    sup_features_path = os.path.join(input_dir_out, "ropls_supervised_features.txt")
    with open(sup_features_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(feature_info_sup["feature_id"].astype(str)) + "\n")

    metadata_path = os.path.join(input_dir_out, "ropls_metadata.csv")
    metadata_out = pd.DataFrame({
        "Sample": sample_cols,
        "Role": roles,
        "OriginalGroup": original_groups,
        "AnalysisGroup": analysis_groups,
    })
    if subject_by_sample is not None:
        metadata_out["Subject"] = [subject_by_sample.get(sample, "") for sample in sample_cols]
    metadata_out.to_csv(metadata_path, index=False)

    folds_path = os.path.join(input_dir_out, "ropls_folds.csv")
    folds_data = {
        "sample": bio_samples,
        "fold": bio_folds,
        "OriginalGroup": original_groups[bio_mask],
        "AnalysisGroup": analysis_groups[bio_mask],
        "Role": roles[bio_mask],
    }
    if bio_subjects is not None:
        folds_data["subject"] = bio_subjects
    pd.DataFrame(folds_data).to_csv(folds_path, index=False)

    pca_file = os.path.join(input_dir_out, "ropls_pca_samples.txt")
    with open(pca_file, "w", encoding="utf-8") as handle:
        handle.write("\n".join(pca_samples) + "\n")

    # Canonical fold table (the exact folds reused by every permutation).
    folds_out_data = {
        "sample": bio_samples,
        "fold": bio_folds,
        "original_group": original_groups[bio_mask],
        "analysis_group": analysis_groups[bio_mask],
        "role": roles[bio_mask],
    }
    if bio_subjects is not None:
        folds_out_data["subject"] = bio_subjects
    folds_out = pd.DataFrame(folds_out_data)
    folds_out.to_csv(os.path.join(output_dir, "plsda_cv_folds.csv"), index=False)

    scale_code = _scale_to_ropls(scale_method)
    ctx = {
        "feature_csv": feature_csv,
        "metadata_csv": metadata_path,
        "folds_csv": folds_path,
        "pca_samples_file": pca_file,
        "sup_features_file": sup_features_path,
        "output_dir": output_dir,
        "pred_components": int(pred_components),
        "ncomp_pca": int(ncomp_pca),
        "scale_code": scale_code,
        "scale_method": scale_method,
        "transform_method": transform_method,
        "pca_sample_scope": pca_sample_scope,
        "seed": int(seed),
        "n_permutations": int(n_permutations),
        "cv_folds": int(cv_folds),
        "levels_y": levels_y,
        "subject_enabled": subject_by_sample is not None,
        "subject_by_sample": subject_by_sample,
        "split_unit": "subject" if subject_by_sample is not None else "sample",
        "component_selection": component_selection,
        "max_components": int(resolved_max),
        "cv_rank_limit": cv_rank_limit,
        # For the fixed path the used capacity is known up front; the cv path
        # fills this in after the R script reports the chosen component.
        "selected_components": int(pred_components) if component_selection == "fixed" else None,
    }
    state = {
        "source_view": view, "linear_scale": linear_scale,
        "raw": raw[sup_keep],
        "X": Xsup,
        "sample_cols": sample_cols,
        "roles": roles,
        "original_groups": original_groups,
        "analysis_groups": analysis_groups,
        "feature_info": feature_info_sup,
        "bio_mask": bio_mask,
        "pca_mask": pca_mask,
        "pca_effective_rank": pca_rank,
        "bio_samples": bio_samples,
        "pca_samples": pca_samples,
        "levels_y": levels_y,
        "class_counts": class_counts,
        "group_map": group_map,
        "role_present": role_present,
        "n_dropped_zero_variance": n_dropped_zero_variance,
        "n_dropped_supervised_constant": n_dropped_supervised_constant,
        "n_total_features": int(X.shape[0]),
        "extra_metadata_samples": extra,
        "matrix_details": df.attrs.get("matrix_details", {}),
        "input_validation": {"excluded_samples": excluded, "n_nonpositive": int(np.count_nonzero(raw <= 0)),
            "n_missing_or_nonfinite": int(np.count_nonzero(~np.isfinite(raw))),
            "missing_policy": "reject; upstream explicit preprocessing required",
            "log10_nonpositive_policy": "reject; no implicit pseudocount"},
    }
    return ctx, state


# ---------------------------------------------------------------------------
# R script generation (JSON-quoted path/parameter interpolation)
# ---------------------------------------------------------------------------

def _r_str(value: Any) -> str:
    """Safely embed a Python string in R as a JSON-quoted, forward-slash path."""
    return json.dumps(str(value).replace(os.sep, "/"))


def _r_num(value: Any) -> str:
    return repr(float(value))


def _r_bool(value: bool) -> str:
    return "TRUE" if value else "FALSE"


# ---------------------------------------------------------------------------
# shared real-ropls fit/predict helpers (embedded verbatim by the fold
# validation backend in src/tools/statistics/validation/_fold_validation.py so both scripts use the
# exact same model/prediction code instead of a second implementation).
# The embedding script must define ``scaleC``, ``levels_y`` and ``K`` first.
# ---------------------------------------------------------------------------

_R_FIT_PREDICT_HELPERS = r'''# ---- helpers ---------------------------------------------------------------
# ropls fits the X/Y scaling itself (scaleC).  X is passed transformed but
# unscaled; nothing is pre-scaled here.  Constant X columns inside a training
# fold are dropped before fitting (audited).  Constant one-hot Y columns (only
# reachable with permuted labels) are dropped from the fit and restored to the
# training mean. All-constant one-hot responses are allowed only when explicitly
# requested by a permutation training fold. Raw missing values are never imputed.
fit_ropls <- function(Xtr, Ytr, h, allow_constant_response = FALSE) {
  if (any(!is.finite(Xtr))) stop("non-finite training X")
  keepX <- apply(Xtr, 2, function(v) max(v) != min(v))
  dropped_x <- colnames(Xtr)[!keepX]
  if (!any(keepX)) stop("all X columns are constant in this training fold")
  Xtr2 <- Xtr[, keepX, drop = FALSE]
  ysd <- apply(Ytr, 2, sd)
  keepY <- is.finite(ysd) & ysd > 0
  dropped_y <- colnames(Ytr)[!keepY]
  Ytr2 <- Ytr[, keepY, drop = FALSE]
  if (ncol(Ytr2) < 1) {
    valid_onehot <- nrow(Ytr) >= 2 && ncol(Ytr) > 0 &&
      all(is.finite(Ytr)) && all(Ytr %in% c(0, 1)) && all(rowSums(Ytr) == 1)
    if (!isTRUE(allow_constant_response) || !valid_onehot ||
        !all(is.finite(ysd) & ysd == 0)) {
      stop("no non-constant one-hot response column in this training fold")
    }
    return(list(model = NULL, constant_response = TRUE,
                prediction_method = "training_response_mean", effective_components = 0L,
                keepX = keepX, keepY = keepY, dropped_x = dropped_x,
                dropped_y = dropped_y, Xtr = Xtr, Ytr = Ytr, Xtr2 = Xtr2, Ytr2 = Ytr2,
                ymean = colMeans(Ytr)))
  }
  # ropls removes columns below its absolute variance floor. Change units
  # uniformly using the training matrix only, including for held-out scoring.
  min_sd <- min(apply(Xtr2, 2, sd))
  if (!is.finite(min_sd) || min_sd <= 0) stop("invalid training X standard deviation")
  sd_floor <- sqrt(.Machine[["double.eps"]])
  input_multiplier <- 1
  if (min_sd < sd_floor) {
    input_multiplier <- 2^ceiling(log2(2 * sd_floor / min_sd))
    Xtr2 <- Xtr2 * input_multiplier
    if (any(!is.finite(Xtr2))) stop("PLS input unit conversion overflow")
  }
  # ropls defaults crossvalI = 7; a small training fold (< 7 rows) must not fail.
  crossvalI <- max(2L, min(7L, nrow(Xtr2)))
  model <- opls(x = Xtr2, y = Ytr2, predI = h, orthoI = 0, permI = 0,
                crossvalI = crossvalI, scaleC = scaleC,
                info.txtC = "none", fig.pdfC = "none")
  if (!identical(rownames(model@loadingMN), colnames(Xtr2))) {
    stop("ropls fitted feature IDs differ from the training matrix")
  }
  attr(model, "moa_input_multiplier") <- input_multiplier
  pre <- suppressWarnings(as.numeric(model@summaryDF[["pre"]])[1])
  if (!is.finite(pre) || pre != h) {
    stop(sprintf("ropls fitted %s predictive components instead of the requested %d (silent downgrade refused)",
                 pre, h))
  }
  list(model = model, constant_response = FALSE, input_multiplier = input_multiplier,
       prediction_method = "ropls", effective_components = as.integer(pre),
       keepX = keepX, keepY = keepY, dropped_x = dropped_x,
       dropped_y = dropped_y, Xtr = Xtr, Ytr = Ytr, Xtr2 = Xtr2, Ytr2 = Ytr2,
       ymean = colMeans(Ytr))
}

# Real ropls prediction API.  ropls::predict(object, newdata) returns a numeric
# *matrix* of predicted responses for the new samples (one column per one-hot
# response); it is NOT a list with $scores.  Constant one-hot columns dropped at
# fit time are restored to the training mean.  The calibration probe below
# refuses to continue if a ropls version instead returned latent scores.
predict_response <- function(fit, Xnew) {
  if (isTRUE(fit$constant_response)) {
    full <- matrix(rep(fit$ymean, each = nrow(Xnew)), nrow = nrow(Xnew), ncol = K)
    colnames(full) <- levels_y
    return(full)
  }
  newdata <- Xnew[, colnames(fit$Xtr2), drop = FALSE] * fit$input_multiplier
  if (any(!is.finite(newdata))) stop("PLS prediction unit conversion overflow")
  pr <- predict(fit$model, newdata = newdata)
  if (is.list(pr)) {
    if (!is.null(pr$predict)) {
      pr <- pr$predict
    } else if (!is.null(pr$y)) {
      pr <- pr$y
    } else {
      stop("ropls::predict returned a list without predicted responses")
    }
  }
  pr <- as.matrix(pr)
  if (nrow(pr) != nrow(Xnew)) stop("ropls::predict returned an unexpected number of rows")
  if (!is.null(colnames(pr)) && all(colnames(fit$Ytr2) %in% colnames(pr))) {
    pr <- pr[, colnames(fit$Ytr2), drop = FALSE]
  } else if (ncol(pr) != ncol(fit$Ytr2)) {
    stop(sprintf("ropls::predict returned %d columns; expected %d predicted one-hot responses",
                 ncol(pr), ncol(fit$Ytr2)))
  }
  full <- matrix(0, nrow = nrow(Xnew), ncol = K)
  colnames(full) <- levels_y
  full[, fit$keepY] <- pr
  if (any(!fit$keepY)) {
    full[, !fit$keepY] <- rep(fit$ymean[!fit$keepY], each = nrow(Xnew))
  }
  full
}
'''


_R_TEMPLATE = r'''# =============================================================================
# ropls multi-class PLS-DA (one-hot numeric multi-response PLS2, orthoI = 0)
# Generated by src/tools/statistics/supervised/_ropls.py. No sklearn model is used; single-class
# permutation training folds have an audited analytic zero-component prediction.
# =============================================================================
@@LIBPATHS@@
options(rgl.useNULL = TRUE)
if (!requireNamespace("ropls", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(ropls))

feature_csv <- @@FEATURE_CSV@@
metadata_csv <- @@METADATA_CSV@@
folds_csv <- @@FOLDS_CSV@@
pca_samples_file <- @@PCA_SAMPLES_FILE@@
sup_features_file <- @@SUP_FEATURES_FILE@@
outdir <- @@OUTDIR@@
subjectEnabled <- @@SUBJECT_ENABLED@@
subjectExchangeable <- @@SUBJECT_EXCHANGEABLE@@

predI <- @@PRED_I@@
ncompPCA <- @@NCOMP_PCA@@
scaleC <- @@SCALE_C@@
seed <- @@SEED@@
nPerm <- @@N_PERM@@
cvFolds <- @@CV_FOLDS@@
selectionMode <- @@SELECTION_MODE@@
maxComp <- @@MAX_COMPONENTS@@
vipThreshold <- @@VIP_THRESHOLD@@
vipStrict <- @@VIP_STRICT@@

dir.create(outdir, showWarnings = FALSE, recursive = TRUE)
set.seed(seed)

feature_df <- read.csv(feature_csv, check.names = FALSE,
                       colClasses = c(feature_id = "character"), na.strings = NULL, stringsAsFactors = FALSE)
meta <- read.csv(metadata_csv, check.names = FALSE, stringsAsFactors = FALSE,
                 colClasses = "character", na.strings = NULL)
folds <- read.csv(folds_csv, check.names = FALSE, stringsAsFactors = FALSE,
                  colClasses = "character", na.strings = NULL)

sample_cols <- setdiff(colnames(feature_df), c("feature_id", "mz", "rt_med"))
if (length(sample_cols) == 0) stop("No sample columns found.")
feature_ids <- as.character(feature_df$feature_id)
X <- as.matrix(feature_df[, sample_cols, drop = FALSE])
rownames(X) <- feature_ids
colnames(X) <- sample_cols
if (any(!is.finite(X))) stop("X contains non-finite values")

meta <- meta[match(sample_cols, meta$Sample), , drop = FALSE]
if (any(is.na(meta$Sample))) stop("metadata does not cover all feature-table samples")
roles <- tolower(trimws(as.character(meta$Role)))
bio_samples <- sample_cols[roles == "sample"]
if (length(bio_samples) < 2) stop("need >= 2 biological samples")
Ygroup <- factor(meta$AnalysisGroup[roles == "sample"])
levels_y <- levels(Ygroup)
K <- length(levels_y)
if (K < 2) stop("need >= 2 analysis groups")

# Supervised feature subset: features constant across the biological samples are
# excluded explicitly (audited) so the full-model ropls fit cannot silently drop
# them and leave the VIP alignment without a value.  PCA below still uses the
# full X within its own sample scope (documented scope difference).
sup_feature_ids <- readLines(sup_features_file, warn = FALSE)
sup_feature_ids <- sup_feature_ids[nzchar(sup_feature_ids)]
if (length(sup_feature_ids) < 1) stop("supervised feature list is empty")
if (anyDuplicated(sup_feature_ids)) stop("supervised feature list contains duplicated ids")
if (length(setdiff(sup_feature_ids, feature_ids)) > 0) {
  stop("supervised feature list contains unknown feature ids")
}
Xsup <- X[sup_feature_ids, bio_samples, drop = FALSE]

Xbio <- t(Xsup)
Yind <- model.matrix(~ Ygroup - 1)
colnames(Yind) <- levels_y
storage.mode(Yind) <- "double"
n <- nrow(Yind)

rank_limit <- min(nrow(Xbio) - 1, ncol(Xbio))
if (selectionMode == "fixed" && predI > rank_limit) {
  stop(sprintf("pred_components=%d exceeds ropls PLS rank limit %d", predI, rank_limit))
}

fold_map <- setNames(as.integer(folds$fold), folds$sample)
if (!all(bio_samples %in% names(fold_map))) stop("fold table does not cover all biological samples")
bio_fold <- fold_map[bio_samples]
if (any(is.na(bio_fold))) stop("missing fold for a biological sample")
if (length(unique(bio_fold)) != cvFolds) stop("fold table does not contain the requested number of folds")
if (subjectEnabled) {
  subject <- as.character(meta$Subject[roles == "sample"])
  if (any(is.na(subject) | !nzchar(trimws(subject)))) stop("missing biological subject id")
  subject_fold <- split(bio_fold, subject)
  if (any(vapply(subject_fold, function(x) length(unique(x)) != 1L, logical(1)))) {
    stop("a subject is split across CV folds")
  }
  subjectPermutationMode <- "none"
  if (nPerm > 0L) {
    if (!subjectExchangeable) stop("subject label permutation is blocked: exchangeability was not declared")
    subject_rows <- split(seq_along(subject), subject)
    labels_by_subject <- lapply(subject_rows, function(idx) as.character(Ygroup)[idx])
    singleton_groups <- vapply(labels_by_subject, function(x) length(unique(x)) == 1L, logical(1))
    if (all(singleton_groups)) {
      replicate_strata <- split(names(subject_rows), lengths(subject_rows))
      has_exchange <- any(vapply(replicate_strata, function(ids) {
        length(unique(vapply(ids, function(id) labels_by_subject[[id]][1], character(1)))) > 1L
      }, logical(1)))
      if (!has_exchange) stop("subject permutation is not applicable: no equal-size subjects from different groups")
      subjectPermutationMode <- "subject_block"
    } else {
      signatures <- vapply(labels_by_subject, function(x) {
        counts <- sort(table(x))
        paste(names(counts), as.integer(counts), sep = "=", collapse = "|")
      }, character(1))
      if (length(unique(signatures)) != 1L || length(unique(labels_by_subject[[1]])) < 2L) {
        stop("subject permutation is not applicable: subjects have different group patterns")
      }
      subjectPermutationMode <- "within_subject"
    }
  }
}

runtime_info <- c(
  "backend=R/ropls",
  "model=ropls::opls(orthoI=0) PLS2 on one-hot numeric Y",
  "sklearn_used=FALSE",
  paste0("R_version=", R.version.string),
  paste0("ropls_version=", as.character(packageVersion("ropls"))),
  paste0("ropls_path=", find.package("ropls")),
  paste0("libPaths=", paste(.libPaths(), collapse = "|"))
)
writeLines(runtime_info, file.path(outdir, "ropls_runtime_info.txt"))

@@FIT_PREDICT_HELPERS@@

# Cumulative R2X (X reconstruction in the ropls xMeanVn/xSdVn scaled space) for a
# single fitted model.  Used for the candidate curve; the chosen model's R2X is
# also reported in plsda_metrics.csv.
r2x_cum_fit <- function(fit, Hmax) {
  Xm <- fit$Xtr2
  m <- fit$model
  feature_mean <- colMeans(Xm)
  feature_sd <- apply(Xm, 2, sd)
  xmean <- tryCatch(as.numeric(m@xMeanVn), error = function(e) numeric(0))
  if (length(xmean) != ncol(Xm)) {
    xmean <- if (scaleC %in% c("standard", "pareto", "center")) feature_mean else rep(0, ncol(Xm))
  }
  xsdv <- tryCatch(as.numeric(m@xSdVn), error = function(e) numeric(0))
  if (length(xsdv) != ncol(Xm)) {
    xsdv <- if (scaleC == "standard") feature_sd else if (scaleC == "pareto") sqrt(feature_sd) else rep(1, ncol(Xm))
  }
  if (any(!is.finite(xsdv) | xsdv == 0)) stop("invalid ropls X scaling")
  xsc <- sweep(Xm, 2, xmean, "-")
  xsc <- sweep(xsc, 2, xsdv, "/")
  sst_x <- sum(xsc^2)
  Tsc <- as.matrix(m@scoreMN)[, seq_len(Hmax), drop = FALSE]
  Ph <- as.matrix(m@loadingMN)[, seq_len(Hmax), drop = FALSE]
  sapply(seq_len(Hmax), function(h) {
    1 - sum((xsc - Tsc[, seq_len(h), drop = FALSE] %*% t(Ph[, seq_len(h), drop = FALSE]))^2) / sst_x
  })
}

# ---- optional training-data component selection ----------------------------
# selectionMode="fixed" (default): H = predI exactly as requested, no data-driven
# selection.  selectionMode="cv": choose H on the training data with the same
# fixed stratified folds used for validation.  X is passed unscaled to ropls,
# which fits its scaleC inside every training-fold model, so candidate scoring is
# fold-local (the held-out fold never contributes to centring/scaling).  The
# candidate range 1..maxComp is finite and within the rank/fold limit.
H <- predI
if (selectionMode == "cv") {
  if (maxComp > rank_limit) {
    stop(sprintf("max_components=%d exceeds ropls PLS rank limit %d", maxComp, rank_limit))
  }
  fit_sel <- fit_ropls(Xbio, Yind, maxComp)
  pred_sel <- array(NA_real_, dim = c(n, K, maxComp))
  sel_fits <- vector("list", maxComp)
  sel_fits[[maxComp]] <- fit_sel
  pred_sel[, , maxComp] <- predict_response(fit_sel, Xbio)
  if (maxComp > 1) {
    for (h in seq_len(maxComp - 1)) {
      fit_sel_h <- fit_ropls(Xbio, Yind, h)
      sel_fits[[h]] <- fit_sel_h
      pred_sel[, , h] <- predict_response(fit_sel_h, Xbio)
    }
  }
  SST_sel <- sum((Yind - matrix(colMeans(Yind), nrow = n, ncol = K, byrow = TRUE))^2)
  r2y_sel <- sapply(seq_len(maxComp), function(h) 1 - sum((Yind - pred_sel[, , h])^2) / SST_sel)
  r2x_sel <- sapply(seq_len(maxComp), function(h) r2x_cum_fit(sel_fits[[h]], h)[h])
  PRESS_sel <- numeric(maxComp)
  for (f in seq_len(cvFolds)) {
    te <- which(bio_fold == f)
    tr <- setdiff(seq_along(bio_samples), te)
    Xtr_sel <- Xbio[tr, , drop = FALSE]
    Ytr_sel <- Yind[tr, , drop = FALSE]
    for (h in seq_len(maxComp)) {
      fitf_sel <- fit_ropls(Xtr_sel, Ytr_sel, h)
      predte_sel <- predict_response(fitf_sel, Xbio[te, , drop = FALSE])
      PRESS_sel[h] <- PRESS_sel[h] + sum((Yind[te, , drop = FALSE] - predte_sel)^2)
    }
  }
  Q2_sel <- 1 - PRESS_sel / SST_sel
  if (any(!is.finite(Q2_sel))) stop("non-finite candidate Q2 during component selection")
  if (any(!is.finite(r2x_sel)) || any(!is.finite(r2y_sel))) {
    stop("non-finite candidate R2X/R2Y during component selection")
  }
  H <- which.max(Q2_sel)
  selection_df <- data.frame(
    component = seq_len(maxComp),
    R2X = as.numeric(r2x_sel),
    R2Y = as.numeric(r2y_sel),
    Q2 = as.numeric(Q2_sel),
    chosen = seq_len(maxComp) == H,
    stringsAsFactors = FALSE)
  write.csv(selection_df, file.path(outdir, "plsda_component_selection.csv"), row.names = FALSE)
}

# ---- full-data model and per-component in-sample predictions ---------------
fit_full <- fit_ropls(Xbio, Yind, H)

# Calibration probe: the real ropls predict() must return predicted responses,
# not latent scores.  In the common case (#responses == #components) equality
# with the model score matrix identifies a score-returning API.
probe <- predict_response(fit_full, Xbio)
scores_ref <- as.matrix(fit_full$model@scoreMN)[, seq_len(H), drop = FALSE]
if (nrow(probe) == nrow(scores_ref) && ncol(probe) == ncol(scores_ref) &&
    isTRUE(all.equal(unname(probe), unname(scores_ref), tolerance = 1e-8))) {
  stop("ropls::predict returned latent scores instead of predicted responses; refusing to silently regress them")
}

pred_full <- array(NA_real_, dim = c(n, K, H))
pred_full[, , H] <- probe
if (H > 1) {
  for (h in seq_len(H - 1)) {
    fit_h <- fit_ropls(Xbio, Yind, h)
    pred_full[, , h] <- predict_response(fit_h, Xbio)
  }
}
SST <- sum((Yind - matrix(colMeans(Yind), nrow = n, ncol = K, byrow = TRUE))^2)
if (!is.finite(SST) || SST <= 0) stop("non-positive SST for the one-hot indicator")
r2y <- sapply(seq_len(H), function(h) 1 - sum((Yind - pred_full[, , h])^2) / SST)
if (any(!is.finite(r2y))) stop("non-finite R2Y during plsda fitting")

# X reconstruction in the same scaled space ropls used (xMeanVn / xSdVn).
r2x_cum <- r2x_cum_fit(fit_full, H)
r2x_cum[!is.finite(r2x_cum)] <- NA_real_
if (any(is.na(r2x_cum))) stop("R2X reconstruction produced non-finite values")
r2x_cum <- pmin(pmax(r2x_cum, 0), 1)

# ---- fixed-fold cross validation (same ropls backend) ----------------------
PRESS <- numeric(H)
fold_audit <- data.frame(fold = integer(), n_train = integer(), n_test = integer(),
                         dropped_x = integer(), dropped_y = integer(), input_multiplier = numeric())
for (f in seq_len(cvFolds)) {
  te <- which(bio_fold == f)
  tr <- setdiff(seq_along(bio_samples), te)
  Xtr <- Xbio[tr, , drop = FALSE]
  Ytr <- Yind[tr, , drop = FALSE]
  dropped_x_f <- 0L
  dropped_y_f <- 0L
  for (h in seq_len(H)) {
    fitf <- fit_ropls(Xtr, Ytr, h)
    predte <- predict_response(fitf, Xbio[te, , drop = FALSE])
    PRESS[h] <- PRESS[h] + sum((Yind[te, , drop = FALSE] - predte)^2)
    if (h == H) {
      dropped_x_f <- length(fitf$dropped_x)
      dropped_y_f <- length(fitf$dropped_y)
    }
  }
  fold_audit <- rbind(fold_audit, data.frame(
    fold = f, n_train = length(tr), n_test = length(te),
    dropped_x = dropped_x_f, dropped_y = dropped_y_f, input_multiplier = fitf$input_multiplier))
}
Q2 <- 1 - PRESS / SST
if (any(!is.finite(Q2))) stop("non-finite Q2 during cross-validation")
native_q2 <- tryCatch(as.numeric(fit_full$model@summaryDF[["Q2(cum)"]])[1], error = function(e) NA_real_)
native_r2x <- tryCatch(as.numeric(fit_full$model@summaryDF[["R2X(cum)"]])[1], error = function(e) NA_real_)
native_r2y <- tryCatch(as.numeric(fit_full$model@summaryDF[["R2Y(cum)"]])[1], error = function(e) NA_real_)
r2x_crosscheck <- if (is.finite(native_r2x)) abs(native_r2x - r2x_cum[H]) else NA_real_

# ---- label permutation (outer, same backend and identical folds) -----------
permR2Y <- numeric(0)
permQ2 <- numeric(0)
pR2Y <- NA_real_
pQ2 <- NA_real_
permutation_fold_audit <- list()
record_permutation_fold <- function(fit, p, f, h, n_train, n_test) {
  permutation_fold_audit[[length(permutation_fold_audit) + 1L]] <<- data.frame(
    permutation = p, fold = f, component = h, n_train = n_train, n_test = n_test,
    prediction_method = fit$prediction_method, effective_components = fit$effective_components,
    training_class_count = sum(colSums(fit$Ytr) > 0), stringsAsFactors = FALSE)
}
if (nPerm > 0) {
  permR2Y <- numeric(nPerm)
  permQ2 <- numeric(nPerm)
  set.seed(seed)
  for (p in seq_len(nPerm)) {
    if (subjectEnabled) {
      subject <- as.character(meta$Subject[roles == "sample"])
      subject_rows <- split(seq_along(subject), subject)
      permuted_rows <- as.character(Ygroup)
      if (subjectPermutationMode == "within_subject") {
        for (idx in subject_rows) permuted_rows[idx] <- sample(permuted_rows[idx], length(idx))
      } else if (subjectPermutationMode == "subject_block") {
        replicate_strata <- split(names(subject_rows), lengths(subject_rows))
        for (ids in replicate_strata) {
          group_values <- vapply(ids, function(id) as.character(Ygroup)[subject_rows[[id]][1]], character(1))
          permuted_values <- sample(group_values, length(group_values))
          for (j in seq_along(ids)) permuted_rows[subject_rows[[ids[j]]]] <- permuted_values[j]
        }
      } else {
        stop("subject permutation mode was not established")
      }
      Yp_group <- factor(permuted_rows, levels = levels_y)
      Yp <- model.matrix(~ Yp_group - 1)
      colnames(Yp) <- levels_y
      storage.mode(Yp) <- "double"
    } else {
      idx <- sample.int(n)
      Yp <- Yind[idx, , drop = FALSE]
    }
    if (selectionMode == "cv") {
      # Selection-aware permutation: repeat the whole component selection on the
      # permuted labels (same fixed folds, fold-local ropls scaling) and record the
      # statistic at the permutation-chosen capacity, so pR2Y/pQ2 are a valid null
      # for the *selected* pipeline instead of a fixed-capacity comparison.
      fitp_sel <- fit_ropls(Xbio, Yp, maxComp)
      predp_sel <- array(NA_real_, dim = c(n, K, maxComp))
      predp_sel[, , maxComp] <- predict_response(fitp_sel, Xbio)
      if (maxComp > 1) {
        for (h in seq_len(maxComp - 1)) {
          fitp_sel_h <- fit_ropls(Xbio, Yp, h)
          predp_sel[, , h] <- predict_response(fitp_sel_h, Xbio)
        }
      }
      SSp <- sum((Yp - matrix(colMeans(Yp), nrow = n, ncol = K, byrow = TRUE))^2)
      r2y_p <- sapply(seq_len(maxComp), function(h) 1 - sum((Yp - predp_sel[, , h])^2) / SSp)
      pressp <- numeric(maxComp)
      for (f in seq_len(cvFolds)) {
        te <- which(bio_fold == f)
        tr <- setdiff(seq_along(bio_samples), te)
        for (h in seq_len(maxComp)) {
          fitfp <- fit_ropls(Xbio[tr, , drop = FALSE], Yp[tr, , drop = FALSE], h,
                            allow_constant_response = TRUE)
          record_permutation_fold(fitfp, p, f, h, length(tr), length(te))
          predtep <- predict_response(fitfp, Xbio[te, , drop = FALSE])
          pressp[h] <- pressp[h] + sum((Yp[te, , drop = FALSE] - predtep)^2)
        }
      }
      q2_p <- 1 - pressp / SSp
      hp <- which.max(q2_p)
      permR2Y[p] <- r2y_p[hp]
      permQ2[p] <- q2_p[hp]
    } else {
      fitp <- fit_ropls(Xbio, Yp, H)
      predp <- predict_response(fitp, Xbio)
      SSp <- sum((Yp - matrix(colMeans(Yp), nrow = n, ncol = K, byrow = TRUE))^2)
      permR2Y[p] <- 1 - sum((Yp - predp)^2) / SSp
      pressp <- 0
      for (f in seq_len(cvFolds)) {
        te <- which(bio_fold == f)
        tr <- setdiff(seq_along(bio_samples), te)
        fitfp <- fit_ropls(Xbio[tr, , drop = FALSE], Yp[tr, , drop = FALSE], H,
                          allow_constant_response = TRUE)
        record_permutation_fold(fitfp, p, f, H, length(tr), length(te))
        predtep <- predict_response(fitfp, Xbio[te, , drop = FALSE])
        pressp <- pressp + sum((Yp[te, , drop = FALSE] - predtep)^2)
      }
      permQ2[p] <- 1 - pressp / SSp
    }
    if (p %% 50 == 0) cat(sprintf("permutation %d/%d\n", p, nPerm))
  }
  if (any(!is.finite(permR2Y)) || any(!is.finite(permQ2))) {
    stop("non-finite permutation statistic")
  }
  pR2Y <- (1 + sum(permR2Y >= r2y[H])) / (nPerm + 1)
  pQ2 <- (1 + sum(permQ2 >= Q2[H])) / (nPerm + 1)
}
permutation_fold_df <- if (length(permutation_fold_audit)) {
  do.call(rbind, permutation_fold_audit)
} else {
  data.frame(permutation = integer(), fold = integer(), component = integer(),
             n_train = integer(), n_test = integer(), prediction_method = character(),
             effective_components = integer(), training_class_count = integer())
}
write.csv(permutation_fold_df, file.path(outdir, "plsda_permutation_fold_audit.csv"), row.names = FALSE)

# ---- canonical metric tables ----------------------------------------------
metrics <- data.frame(
  component = paste0("comp", seq_len(H)),
  R2X = as.numeric(r2x_cum),
  R2Y = as.numeric(r2y),
  Q2 = as.numeric(Q2),
  pR2Y = NA_real_,
  pQ2 = NA_real_,
  stringsAsFactors = FALSE
)
if (nPerm > 0) {
  metrics$pR2Y[H] <- pR2Y
  metrics$pQ2[H] <- pQ2
}
write.csv(metrics, file.path(outdir, "plsda_metrics.csv"), row.names = FALSE)

perm_df <- data.frame(
  permutation = seq_len(max(nPerm, 0)),
  R2Y_last_component = permR2Y,
  Q2_last_component = permQ2
)
write.csv(perm_df, file.path(outdir, "plsda_permutation.csv"), row.names = FALSE)
if (nPerm > 0) {
  write.csv(rbind(
    data.frame(permutation = 0, R2Y_last_component = r2y[H], Q2_last_component = Q2[H]),
    perm_df),
    file.path(outdir, "statistical_analysis_simca_permutation.csv"), row.names = FALSE)
} else {
  write.csv(data.frame(permutation = integer(), R2Y_last_component = numeric(),
                       Q2_last_component = numeric()),
            file.path(outdir, "statistical_analysis_simca_permutation.csv"), row.names = FALSE)
}

scores_mat <- as.matrix(fit_full$model@scoreMN)[, seq_len(H), drop = FALSE]
scores_df <- as.data.frame(scores_mat)
colnames(scores_df) <- paste0("comp", seq_len(H))
scores_df <- data.frame(
  Sample = rownames(scores_mat),
  Group = as.character(Ygroup),
  OriginalGroup = as.character(meta$OriginalGroup[roles == "sample"]),
  Role = as.character(meta$Role[roles == "sample"]),
  scores_df, check.names = FALSE, stringsAsFactors = FALSE)
write.csv(scores_df, file.path(outdir, "plsda_scores.csv"), row.names = FALSE)

explained <- c(r2x_cum[1], diff(r2x_cum))
write.csv(data.frame(component = paste0("comp", seq_len(H)),
                     explained_variance = as.numeric(explained),
                     cumulative = as.numeric(r2x_cum)),
          file.path(outdir, "plsda_explained_variance.csv"), row.names = FALSE)

# ---- VIP (ropls official getVipVn, full model) -----------------------------
vip_raw <- getVipVn(fit_full$model)
if (!is.null(dim(vip_raw))) {
  if (ncol(as.matrix(vip_raw)) == 1) {
    vip_raw <- as.matrix(vip_raw)[, 1]
  } else {
    stop("ropls getVipVn returned multiple VIP columns; multi-response VIP aggregation is undefined here")
  }
}
if (is.null(names(vip_raw))) names(vip_raw) <- rownames(fit_full$model@loadingMN)
vip_ordered <- as.numeric(vip_raw[sup_feature_ids])
if (length(vip_ordered) != length(sup_feature_ids) || any(!is.finite(vip_ordered))) {
  stop("ropls getVipVn did not return a finite VIP for every supervised feature")
}
vip_df <- data.frame(Feature = sup_feature_ids, VIP = vip_ordered, stringsAsFactors = FALSE)
vip_df <- vip_df[order(-vip_df$VIP), , drop = FALSE]
write.csv(vip_df, file.path(outdir, "vip_scores.csv"), row.names = FALSE)

# ---- PCA (base R prcomp, scaling identical to scaleC) ----------------------
pca_samples <- readLines(pca_samples_file)
pca_samples <- pca_samples[nzchar(pca_samples)]
if (length(pca_samples) < 2) stop("PCA needs >= 2 samples")
Xpca <- t(X[, pca_samples, drop = FALSE])
# The canonical Python view already excludes truly constant PCA features.
Xpca_kept <- Xpca
pca_feature_ids <- colnames(Xpca)
if (scaleC %in% c("standard", "pareto")) {
  pca_sd <- apply(Xpca_kept, 2, sd)
  if (any(!is.finite(pca_sd) | pca_sd <= 0)) stop("invalid PCA feature standard deviation")
}
if (scaleC == "standard") {
  pca_res <- prcomp(Xpca_kept, center = TRUE, scale. = TRUE)
} else if (scaleC == "pareto") {
  Xp <- sweep(Xpca_kept, 2, colMeans(Xpca_kept), "-")
  Xp <- sweep(Xp, 2, sqrt(pca_sd), "/")
  pca_res <- prcomp(Xp, center = FALSE, scale. = FALSE)
} else if (scaleC == "center") {
  pca_res <- prcomp(Xpca_kept, center = TRUE, scale. = FALSE)
} else {
  pca_res <- prcomp(Xpca_kept, center = FALSE, scale. = FALSE)
}
# prcomp already computed the singular spectrum, up to a common divisor.
pca_rank <- sum(pca_res$sdev > max(dim(Xpca_kept)) * .Machine$double.eps * max(pca_res$sdev))
if (ncompPCA > pca_rank) stop(sprintf("ncomp_pca=%d exceeds PCA effective rank %d", ncompPCA, pca_rank))
pca_scores_mat <- as.matrix(pca_res$x[, seq_len(ncompPCA), drop = FALSE])
colnames(pca_scores_mat) <- paste0("PC", seq_len(ncompPCA))
pca_meta_idx <- match(pca_samples, meta$Sample)
if (any(is.na(pca_meta_idx))) stop("PCA samples are not all present in metadata")
pca_scores <- data.frame(
  Sample = pca_samples,
  Group = as.character(meta$AnalysisGroup[pca_meta_idx]),
  OriginalGroup = as.character(meta$OriginalGroup[pca_meta_idx]),
  Role = as.character(meta$Role[pca_meta_idx]),
  as.data.frame(pca_scores_mat, check.names = FALSE),
  check.names = FALSE, stringsAsFactors = FALSE)
write.csv(pca_scores, file.path(outdir, "pca_scores.csv"), row.names = FALSE)
pca_var <- pca_res$sdev[seq_len(ncompPCA)]^2
pca_ev <- pca_var / sum(pca_res$sdev^2)
write.csv(data.frame(component = paste0("PC", seq_len(ncompPCA)),
                     explained_variance = as.numeric(pca_ev),
                     cumulative = as.numeric(cumsum(pca_ev))),
          file.path(outdir, "pca_explained_variance.csv"), row.names = FALSE)
pca_load <- as.data.frame(pca_res$rotation[, seq_len(ncompPCA), drop = FALSE])
colnames(pca_load) <- paste0("PC", seq_len(ncompPCA))
pca_load <- cbind(Feature = pca_feature_ids, pca_load)
write.csv(pca_load, file.path(outdir, "pca_loadings.csv"), row.names = FALSE)

# ---- plots (real rendered PNGs) -------------------------------------------
grp_cols <- rainbow(K)
Tsc_all <- as.matrix(fit_full$model@scoreMN)
png(file.path(outdir, "plsda_score_plot.png"), width = 1800, height = 1500, res = 300)
if (ncol(Tsc_all) >= 2) {
  plot(Tsc_all[, 1], Tsc_all[, 2], col = grp_cols[as.integer(Ygroup)], pch = 19,
       xlab = "comp1", ylab = "comp2", main = "ropls multi-class PLS-DA scores")
} else {
  plot(Tsc_all[, 1], rep(0, nrow(Tsc_all)), col = grp_cols[as.integer(Ygroup)],
       pch = 19, xlab = "comp1", ylab = "", main = "ropls multi-class PLS-DA scores")
}
legend("topright", legend = levels_y, col = grp_cols, pch = 19, cex = 0.7)
dev.off()
file.copy(file.path(outdir, "plsda_score_plot.png"),
          file.path(outdir, "statistical_analysis_simca_score_plot.png"), overwrite = TRUE)

png(file.path(outdir, "pca_plot.png"), width = 1800, height = 1500, res = 300)
pca_grp <- factor(meta$AnalysisGroup[match(pca_samples, meta$Sample)])
pca_cols <- rainbow(length(levels(pca_grp)))
plot(pca_scores$PC1, if (ncompPCA >= 2) pca_scores$PC2 else rep(0, nrow(pca_scores)),
     col = pca_cols[as.integer(pca_grp)], pch = 19,
     xlab = "PC1", ylab = if (ncompPCA >= 2) "PC2" else "",
     main = "PCA")
legend("topright", legend = levels(pca_grp), col = pca_cols, pch = 19, cex = 0.7)
dev.off()

if (nPerm > 0) {
  png(file.path(outdir, "plsda_permutation_plot.png"), width = 2400, height = 1500, res = 300)
  par(mfrow = c(1, 2))
  hist(permR2Y, breaks = 20, col = "grey80", main = sprintf("R2Y permutation (p = %.4f)", pR2Y),
       xlab = "permuted R2Y", xlim = range(c(permR2Y, r2y[H])), cex.main = 0.9)
  abline(v = r2y[H], col = "red", lwd = 2)
  legend("topright", legend = "observed", col = "red", lty = 1, bty = "n", cex = 0.8)
  hist(permQ2, breaks = 20, col = "grey80", main = sprintf("Q2 permutation (p = %.4f)", pQ2),
       xlab = "permuted Q2", xlim = range(c(permQ2, Q2[H])), cex.main = 0.9)
  abline(v = Q2[H], col = "red", lwd = 2)
  legend("topright", legend = "observed", col = "red", lty = 1, bty = "n", cex = 0.8)
  dev.off()
  file.copy(file.path(outdir, "plsda_permutation_plot.png"),
            file.path(outdir, "statistical_analysis_simca_permutation_plot.png"),
            overwrite = TRUE)
}

# ---- audit ----------------------------------------------------------------
vip_txt <- if (vipStrict) ">" else ">="
audit <- c(
  "backend=R/ropls (ropls::opls with orthoI=0 => PLS2)",
  "sklearn_used=FALSE",
  "Y_encoding=one-hot numeric indicator matrix model.matrix(~ Ygroup - 1)",
  paste0("levels_y=", paste(levels_y, collapse = "|")),
  paste0("predI=", predI, "; orthoI=0; native_permI=0 (native permutation disabled)"),
  paste0("component_selection=", selectionMode,
         if (selectionMode == "cv") paste0(" (chosen H=", H, " from candidates 1..", maxComp, ")")
         else paste0(" (fixed, no data-driven selection; H=", H, ")")),
  paste0("display_vs_capacity=plsda_score_plot.png displays at most 2 score axes; ",
         "model capacity is the fitted component count and is independent of display axes"),
  paste0("scaleC=", scaleC, " (ropls fits the X scaling inside every model)"),
  paste0("cv_folds=", cvFolds, "; seed=", seed, "; stratified_by=AnalysisGroup; folds=plsda_cv_folds.csv"),
  paste0("split_unit=", if (subjectEnabled) "subject" else "sample",
         "; subject_permutation_exchangeability=", if (subjectEnabled) subjectPermutationMode else "sample-level"),
  "R2X_definition=1 - ||Xscaled - T_h P_h'||^2 / ||Xscaled||^2 (ropls xMeanVn/xSdVn space)",
  paste0("R2X_crosscheck_vs_ropls_summaryDF=", r2x_crosscheck,
         " (native R2X(cum)=", native_r2x, ")"),
  "R2Y_definition=1 - SSE/SST on the one-hot indicator (in-sample ropls PLS prediction)",
  paste0("native_R2Y(cum)_from_ropls_summaryDF=", native_r2y, " (reported separately)"),
  "Q2_definition=1 - PRESS/SST on the one-hot indicator using out-of-fold response predictions",
  paste0("native_Q2(cum)_from_ropls_summaryDF=", native_q2,
         " (listed separately; NOT used as the outer Q2)"),
  paste0("pR2Y/pQ2=(1 + #{perm >= observed}) / (n_permutations + 1); permutation_target=",
         if (selectionMode == "cv")
         paste0("component selection is repeated on every permuted label set and the statistic ",
                "is taken at the permutation-chosen component (accounts for selection)") else
         "the fixed component count only (no data-driven selection to account for)"),
  paste0("predict_api=ropls::predict(model, newdata) returns the predicted one-hot response matrix ",
         "(per-component models refit at component count h); no $scores and no hand-rolled score regression"),
  "VIP_metric=ropls::getVipVn of the full model (all components)",
  "constant_handling=in-fold constant X columns dropped before fitting; in-fold constant Y columns dropped and restored to the training mean",
  "single_class_permutation_fold=training response mean, zero predictive components; all held-out errors retained in PRESS; no test-label access, resampling or dropped permutations",
  paste0("constant_response_permutation_fits=",
         sum(permutation_fold_df$prediction_method == "training_response_mean"),
         "; audit=plsda_permutation_fold_audit.csv; observed/full fits remain real ropls"),
  "raw_missing=rejected within the requested sample scope, never imputed",
  paste0("vip_operator=", vip_txt, "; vip_threshold=", vipThreshold),
  paste0("supervised_features=", length(sup_feature_ids), " of ", length(feature_ids),
         " globally non-constant features (constant-in-bio features excluded and audited)"),
  "pca_scope_note=PCA uses the full globally non-constant feature table within the requested sample scope; a feature constant among supervised bio samples is excluded from PLS-DA/VIP/statistics but may still enter PCA. This intended scope difference is disclosed here.",
  "upstream_correction=any upstream QC/normalization correction is applied to all samples before this backend and is NOT refit inside the CV folds",
  paste0("n_features=", ncol(Xbio), "; n_bio_samples=", length(bio_samples)),
  paste0("permutation_rows=", nPerm, " (no observed row in plsda_permutation.csv)")
)
if (selectionMode == "cv") {
  audit <- c(audit,
    paste0("selection_criterion=max out-of-fold Q2 over candidate components 1..maxComp ",
           "(first maximum wins; ties -> smallest h)"),
    paste0("candidate_curve=plsda_component_selection.csv (component,R2X,R2Y,Q2,chosen); ",
           "chosen H=", H, " of 1..", maxComp),
    paste0("validation_bias=SELECTION-BIASED: the Q2 at the chosen component is the same criterion used ",
           "to choose it, so it is an internal, optimistically biased estimate ",
           "and NOT an independent/external validation"),
    paste0("permutation_cost_note=selection-aware permutations refit the candidate range 1..", maxComp,
           " per permutation, so cost scales with n_permutations*maxComp*cv_folds"),
    paste0("nested_estimate=none formed; permutations repeat the whole selection on permuted labels ",
           "so pR2Y/pQ2 account for the selection")
  )
} else {
  audit <- c(audit,
    "selection_bias=none from data-driven selection: the component count is fixed a priori (predI)",
    "validation_scope=internal fixed-fold cross-validation; not an independent/external estimate"
  )
}
writeLines(audit, file.path(outdir, "plsda_validation_audit.txt"))
fold_lines <- c("per-fold audit (constant X/Y columns dropped inside the training fold)")
if (nrow(fold_audit) > 0) {
  fold_lines <- c(fold_lines, apply(fold_audit, 1, function(r) {
    paste(names(fold_audit), r, sep = "=", collapse = ";")
  }))
} else {
  fold_lines <- c(fold_lines, "no folds fitted")
}
writeLines(fold_lines, file.path(outdir, "plsda_cv_fold_audit.txt"))

writeLines(c(runtime_info, paste0("input_multiplier=", sprintf("%.17g", fit_full$input_multiplier)),
             paste0("pca_effective_rank=", pca_rank)), file.path(outdir, "ropls_runtime_info.txt"))
saveRDS(fit_full$model, file.path(outdir, "ropls_model.rds"))
writeLines(capture.output(sessionInfo()), file.path(outdir, "sessionInfo.txt"))
writeLines(sprintf("observed R2Y(last)=%.6f Q2(last)=%.6f pR2Y=%s pQ2=%s",
                   r2y[H], Q2[H], as.character(pR2Y), as.character(pQ2)),
           file.path(outdir, "ropls_model_summary.txt"))
'''


def _build_ropls_script(ctx: dict[str, Any]) -> str:
    """Render the R script with JSON-quoted, injection-safe paths/parameters."""
    replacements = {
        "@@LIBPATHS@@": _r_libpaths_prefix(),
        "@@FIT_PREDICT_HELPERS@@": _R_FIT_PREDICT_HELPERS,
        "@@FEATURE_CSV@@": _r_str(ctx["feature_csv"]),
        "@@METADATA_CSV@@": _r_str(ctx["metadata_csv"]),
        "@@FOLDS_CSV@@": _r_str(ctx["folds_csv"]),
        "@@PCA_SAMPLES_FILE@@": _r_str(ctx["pca_samples_file"]),
        "@@SUP_FEATURES_FILE@@": _r_str(ctx["sup_features_file"]),
        "@@OUTDIR@@": _r_str(ctx["output_dir"]),
        "@@SUBJECT_ENABLED@@": _r_bool(bool(ctx.get("subject_enabled", False))),
        "@@SUBJECT_EXCHANGEABLE@@": _r_bool(bool(ctx.get("subject_permutation_exchangeable", False))),
        "@@PRED_I@@": str(int(ctx["pred_components"])),
        "@@NCOMP_PCA@@": str(int(ctx["ncomp_pca"])),
        "@@SCALE_C@@": json.dumps(str(ctx["scale_code"])),
        "@@SEED@@": str(int(ctx["seed"])),
        "@@N_PERM@@": str(int(ctx["n_permutations"])),
        "@@CV_FOLDS@@": str(int(ctx["cv_folds"])),
        "@@SELECTION_MODE@@": json.dumps(str(ctx.get("component_selection", "fixed"))),
        "@@MAX_COMPONENTS@@": str(int(ctx.get("max_components", ctx["pred_components"]))),
        "@@VIP_THRESHOLD@@": _r_num(ctx.get("vip_threshold", 1.0)),
        "@@VIP_STRICT@@": _r_bool(bool(ctx.get("vip_strict", False))),
    }
    script = _R_TEMPLATE
    for token, value in replacements.items():
        script = script.replace(token, value)
    if "@@" in script:
        leftover = sorted({token for token in script.split("@@")[1::2]})
        raise RuntimeError(f"unresolved R template tokens: {leftover}")
    return script


# ---------------------------------------------------------------------------
# R execution (explicit failure; no Python fallback)
# ---------------------------------------------------------------------------

def _run_ropls_script(script_path: str, output_dir: str) -> str:
    """Run the generated R script, save the log, and fail explicitly on error.

    Missing Rscript / ropls (exit 20) / any non-zero exit raises ``RuntimeError``.
    There is intentionally no automatic Python fallback here.
    """
    try:
        rscript = _get_rscript()
    except FileNotFoundError as exc:
        raise RuntimeError(
            "ropls 后端不可用：未找到 Rscript。主 Agent 需确认 R 环境或显式选择替代后端，"
            f"本函数不会自动回退 Python/sklearn。原始错误: {exc}"
        ) from exc
    try:
        timeout = float(os.environ.get("MOA_ROPLS_TIMEOUT_SECONDS", "3600"))
    except ValueError as exc:
        raise ValueError("MOA_ROPLS_TIMEOUT_SECONDS must be a positive finite number") from exc
    if not np.isfinite(timeout) or timeout <= 0:
        raise ValueError("MOA_ROPLS_TIMEOUT_SECONDS must be a positive finite number")
    log_path = os.path.join(output_dir, "ropls_plsda.log")
    timed_out = False
    proc = subprocess.Popen(
        [rscript, script_path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        # Terminate the owned process group even if its leader already exited.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
    with open(log_path, "w", encoding="utf-8") as handle:
        handle.write(f"$ {rscript} {script_path}\n")
        if timed_out:
            handle.write(f"# timeout={timeout}s; SIGKILL process_group={proc.pid}; returncode={proc.returncode}\n")
        else:
            handle.write(f"# exit_code={proc.returncode}\n")
        handle.write("## stdout\n")
        handle.write(stdout or "")
        handle.write("\n## stderr\n")
        handle.write(stderr or "")
    if timed_out:
        raise RuntimeError(f"ropls R 脚本超时 ({timeout}s)，已清理进程组；日志: {log_path}")
    if proc.returncode == 20:
        raise RuntimeError(
            "ropls 后端不可用：R 包 ropls 未安装（R 侧 exit 20）。主 Agent 需决定替代后端，"
            f"本函数不会自动回退 Python/sklearn。日志: {log_path}"
        )
    if proc.returncode != 0:
        detail = (stderr or stdout or "").strip()
        raise RuntimeError(
            f"ropls R 脚本执行失败 (exit={proc.returncode})；日志: {log_path}；"
            f"末尾输出: {detail[-1500:]}"
        )
    return log_path


# ---------------------------------------------------------------------------
# post-processing (VIP-driven differential tables, heatmaps, audits)
# ---------------------------------------------------------------------------

def _read_vip(output_dir: str, feature_ids: list[str]) -> np.ndarray:
    """Read ``vip_scores.csv`` (Feature,VIP) and align it to the feature order."""
    path = os.path.join(output_dir, "vip_scores.csv")
    if not os.path.isfile(path):
        raise ValueError("缺少 ropls VIP 输出 vip_scores.csv")
    vip_df = pd.read_csv(path, dtype={"Feature": str}, keep_default_na=False)
    if not {"Feature", "VIP"} <= set(vip_df.columns):
        raise ValueError("vip_scores.csv 缺少 Feature/VIP 列")
    if vip_df["Feature"].duplicated().any():
        raise ValueError("vip_scores.csv 的 Feature 重复")
    mapping = dict(zip(vip_df["Feature"].astype(str), pd.to_numeric(vip_df["VIP"], errors="coerce")))
    if set(mapping) != set(feature_ids):
        raise ValueError("VIP feature IDs differ from the fitted matrix")
    vip = np.array([mapping.get(str(f), np.nan) for f in feature_ids], dtype=float)
    if not np.isfinite(vip).all():
        raise ValueError("VIP 含缺失或非有限值；缺失 VIP 不能视为合法零命中")
    return vip


def _write_full_and_subset(output_dir: str, state: dict[str, Any], vip: np.ndarray,
                           vip_threshold: float, vip_strict: bool,
                           use_fdr: bool, pvalue_threshold: float,
                           padj_threshold: float, log2fc_threshold: float,
                           test_method="legacy", use_fc_threshold=None,
                           effect_size_method="legacy", linear_scale=False,
                           model_values=None, transform_method="none") -> dict[str, Any]:
    """Write the full differential table, VIP-only subset and the joint subset."""
    from src.tools.statistics.differential._stats import _ropls_differential_stats, _significance, effect_scale
    from src.tools.statistics.differential.feature_selection import selection_status

    X = state["X"]
    bio_mask = state["bio_mask"]
    feature_info = state["feature_info"]
    levels_y = state["levels_y"]
    groups = np.asarray(state["analysis_groups"][bio_mask])

    methods = []
    stat, pvalue, padj, log2fc = _ropls_differential_stats(
        X[:, bio_mask], groups, test_method=test_method,
        group_order=levels_y, calculation_methods=methods,
        raw=state.get("raw")[:, bio_mask] if state.get("raw") is not None else None,
        effect_size_method=effect_size_method, linear_scale=linear_scale,
        test_values=model_values if test_method == "legacy" else None)
    fc_enabled = len(levels_y) == 2 if use_fc_threshold is None else use_fc_threshold
    if fc_enabled and len(levels_y) != 2:
        raise ValueError("FC threshold requires exactly two groups")
    significant = _significance(
        pvalue, padj, log2fc, use_fdr, pvalue_threshold, padj_threshold,
        log2fc_threshold, use_fc_threshold=fc_enabled
    )
    full = feature_info.copy()
    ratio = effect_size_method == "log2_mean_ratio"
    definition = ("not_applicable" if len(levels_y) != 2 else
                  "log2_mean_ratio" if ratio else "difference_of_transformed_means")
    scale = effect_scale(definition, transform_method)
    full = full.assign(vip=vip, statistic=stat, pvalue=pvalue, padj=padj,
                       effect_size=log2fc, fc_definition=definition,
                       effect_size_scale=scale, calculation_method=methods,
                       significant=significant, selection_status=selection_status(pvalue, significant))
    if ratio:
        full["log2fc"] = log2fc
    if len(full) == 0:
        raise ValueError("全量差异表为空，不能作为有效统计结果")
    full.to_csv(os.path.join(output_dir, "differential_feature_table.csv"), index=False)
    full.sort_values("vip", ascending=False).reset_index(drop=True).to_csv(
        os.path.join(output_dir, "statistical_analysis_simca_result.csv"), index=False)

    vip_operator = ">" if vip_strict else ">="
    vip_ok = (vip > vip_threshold) if vip_strict else (vip >= vip_threshold)
    vip_only = full.loc[vip_ok, [c for c in _VIP_SELECTED_COLUMNS if c in full]].copy()
    vip_only = vip_only.sort_values("vip", ascending=False).reset_index(drop=True)
    vip_only.to_csv(os.path.join(output_dir, "vip_selected_features.csv"), index=False)

    selected = significant & np.isfinite(vip) & vip_ok
    joint = full.loc[selected].copy()
    joint = joint.sort_values(["padj", "vip"], ascending=[True, False]).reset_index(drop=True)
    joint.to_csv(
        os.path.join(output_dir, "statistical_analysis_simca_differential.csv"), index=False)

    bio_names = [s for s, m in zip(state["sample_cols"], bio_mask) if m]
    feature_ids = feature_info["feature_id"].astype(str).to_numpy()
    diff_matrix = pd.DataFrame(
        X[np.flatnonzero(selected), :][:, bio_mask],
        index=pd.Index(feature_ids[selected], name="feature_id"),
        columns=bio_names,
    )
    diff_matrix.to_csv(os.path.join(output_dir, "heatmap_differential_matrix.csv"))

    order = np.argsort(-vip)
    top = order[: min(_HEATMAP_TOP_VIP, len(order))]
    top_matrix = pd.DataFrame(
        X[top, :][:, bio_mask],
        index=pd.Index(feature_ids[top], name="feature_id"),
        columns=bio_names,
    )
    top_matrix.to_csv(os.path.join(output_dir, "heatmap_top_vip_matrix.csv"))

    result = {
        "n_features": int(len(full)),
        "n_significant": int(np.count_nonzero(significant)),
        "n_vip_only": int(np.count_nonzero(vip_ok)),
        "n_selected": int(np.count_nonzero(selected)),
        "n_groups": len(levels_y),
        "vip_operator": vip_operator,
        "test_method": test_method,
        "use_fc_threshold": fc_enabled,
        "effect_size_method": effect_size_method,
        "fc_definition": definition,
        "effect_size_scale": scale,
        "group_order": list(levels_y),
        "differential_statistics": {
            "calculation_methods": {m: methods.count(m) for m in sorted(set(methods))},
            "requested": {"test_method": test_method, "use_fc_threshold": use_fc_threshold,
                          "effect_size_method": effect_size_method},
            "effective_test_method": ("welch_t" if len(levels_y) == 2 else "one_way_anova") if test_method == "legacy" else test_method,
            "effect_size_method": effect_size_method,
            "fc_definition": definition,
            "effect_label": "log2 mean ratio" if effect_size_method == "log2_mean_ratio" else "difference of transformed means",
            "use_fc_threshold": fc_enabled,
            "test_scale": "legacy R t.test equivalent Welch on scaled transformed matrix" if model_values is not None and test_method == "legacy" else "transformed, unscaled input",
            "group1": levels_y[0] if len(levels_y) == 2 else None,
            "group2": levels_y[1] if len(levels_y) == 2 else None,
            "bh_family_size": int(np.isfinite(pvalue).sum()),
            "use_fdr": bool(use_fdr), "pvalue_threshold": float(pvalue_threshold),
            "padj_threshold": float(padj_threshold), "log2fc_threshold": float(log2fc_threshold),
            "vip_threshold": float(vip_threshold), "vip_operator": vip_operator,
            "full_significance_rule": "pvalue_or_padj < declared threshold AND optional abs(effect) >= FC threshold",
            "joint_selection_rule": "full significant AND declared VIP comparison",
            "simca_result_significance_rule": "joint selection" if model_values is not None else "full significance",
            "untestable_features": {str(feature_info.iloc[i]["feature_id"]):
                "univariate backend returned unavailable; not included in finite-p BH family or selected set"
                for i in np.flatnonzero(~np.isfinite(pvalue))},
        },
    }

    if len(levels_y) == 2:
        native = pd.DataFrame({
            "Feature": full["feature_id"],
            "effect_size": full["effect_size"], "effect_size_scale": scale,
            "pvalue": full["pvalue"],
            "padj": full["padj"],
            "neglog10p": -np.log10(np.clip(full["pvalue"].to_numpy(dtype=float), 1e-300, None)),
            "Significant": full["significant"],
            "VIP": full["vip"],
        })
        if ratio:
            native["log2FC"] = full["log2fc"]
        for source, target in (("mz", "mz"), ("rt_med", "rt")):
            if source in full:
                native[target] = full[source]
        subset = native.loc[selected].copy()
        subset["_absfc"] = np.abs(subset["effect_size"])
        subset = subset.sort_values(["padj", "VIP", "_absfc"], ascending=[True, False, False])
        subset = subset.drop(columns=["_absfc"]).reset_index(drop=True)
        subset.to_csv(os.path.join(output_dir, "differential_metabolites.csv"), index=False)
        subset[subset["effect_size"] > 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_up.csv"), index=False)
        subset[subset["effect_size"] < 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_down.csv"), index=False)
        with open(os.path.join(output_dir, "differential_summary.txt"), "w") as handle:
            handle.write(f"Differential metabolites: {len(subset)}\n")
    return result


def _write_method_audit(output_dir: str, ctx: dict[str, Any], state: dict[str, Any],
                        summary: dict[str, Any], runtime: dict[str, str],
                        fold_summary: dict[str, Any] | None = None) -> None:
    selection = ctx.get("component_selection", "fixed")
    selected = ctx.get("selected_components")
    # Describe the permutations in this audit without changing the model context.
    permutation_eligibility = ctx.get("subject_permutation_eligibility")
    permutation_mode = ctx.get("subject_permutation_mode", "sample")
    if int(ctx["n_permutations"]) == 0:
        permutation_eligibility = {"status": "not_requested", "mode": "none",
                                   "reason": "no permutation requested"}
        permutation_mode = "none"
    elif not ctx.get("subject_enabled"):
        permutation_eligibility = {
            "status": "unknown", "mode": "sample",
            "reason": "sample-level label permutation requested; sample exchangeability has not been verified",
        }
        permutation_mode = "sample"
    audit = {
        "backend": "R/ropls",
        "input_type": ctx.get("input_type", "feature_table"),
        "differential_statistics": summary.get("differential_statistics"),
        "input_validation": state.get("input_validation"),
        "function": "run_ropls_plsda",
        "model": "ropls::opls(orthoI=0) => multi-response PLS2 on one-hot numeric Y",
        "sklearn_used": False,
        "validation_scope": ctx.get("validation_scope", "fixed_matrix"),
        "predictive_components_requested": ctx["pred_components"],
        "predictive_components_used": selected,
        "component_selection": selection,
        "max_components": ctx.get("max_components"),
        "cv_rank_limit": ctx.get("cv_rank_limit"),
        "native_permI": 0,
        "transform_method": ctx["transform_method"],
        "scale_method": ctx["scale_method"],
        "scaleC_passed_to_ropls": ctx["scale_code"],
        "pca_sample_scope": ctx["pca_sample_scope"],
        "pca_effective_rank": state["pca_effective_rank"],
        "ropls_input_multiplier": float(runtime["input_multiplier"]) if "input_multiplier" in runtime else None,
        "supervised_scope": "Role=='sample' only; QC/blank excluded from PLS-DA/VIP/statistics",
        "pca_scope_rule": "Role=='sample' (+ 'qc' only when pca_sample_scope=='sample_qc'); blank always excluded",
        "levels_y": ctx["levels_y"],
        "metadata_policy": "metadata and feature-table sample IDs must match exactly; missing and extra samples are rejected",
        "group_map": {str(k): str(v) for k, v in state["group_map"].items()},
        "original_groups": sorted({str(g) for g in state["original_groups"]}),
        "display_vs_capacity": (
            "plsda_score_plot.png shows at most two score axes; model capacity is the fitted component count "
            "and is independent of the display axes"
        ),
        "folds": {
            "n_folds": ctx["cv_folds"],
            "seed": ctx["seed"],
            "stratified_by": "analysis group at subject level" if ctx.get("subject_enabled") else "analysis group",
            "split_unit": ctx.get("split_unit", "sample"),
            "file": "plsda_cv_folds.csv",
        },
        "permutations": {
            "n": ctx["n_permutations"],
            "backend": "same ropls backend refit (no native permI)",
            "exchangeability_unit": "subject" if ctx.get("subject_enabled") else "sample",
            "subject_permutation_exchangeable": (
                bool(ctx.get("subject_permutation_exchangeable"))
                if ctx.get("subject_enabled") else None
            ),
            "eligibility": permutation_eligibility,
            "exchange_mode": permutation_mode,
            "folds": "identical fixed folds reused for every permutation",
            "components_per_permutation": (
                "component selection repeated on permuted labels; statistic taken at the permutation-chosen capacity"
                if selection == "cv" else "final fixed component only"
            ),
            "p_formula": "(1 + #{perm >= observed}) / (n_permutations + 1)",
            "rows_in_plsda_permutation": "exactly n_permutations (no observed row)",
            "constant_response_policy": "single-class permutation training folds use only the training response mean (zero components); every fold and permutation remains counted",
            "fold_audit": "plsda_permutation_fold_audit.csv",
        },
        "metric_definitions": {
            "R2X": "1 - ||Xscaled - T_h P_h'||^2 / ||Xscaled||^2 (ropls xMeanVn/xSdVn space); ropls summaryDF R2X(cum) cross-checked",
            "R2Y": "1 - SSE/SST on the one-hot indicator (in-sample ropls PLS prediction)",
            "Q2": "outer 1 - PRESS/SST on the one-hot indicator using out-of-fold ropls predictions",
            "native_Q2": "ropls summaryDF[['Q2(cum)']], reported separately and never used as the outer Q2",
            "pR2Y_pQ2": (
                "empirical permutation p-values at the chosen capacity with selection repeated per permutation "
                "(selection-aware)"
                if selection == "cv" else
                "empirical permutation p-values, final component only (NA for earlier components)"
            ),
            "VIP": "ropls::getVipVn of the fitted model at the selected component count",
        },
        "constant_handling": "in-fold constant X columns are dropped before fitting; in-fold constant one-hot Y columns are dropped and restored to the training mean; raw missing within the requested sample scope is rejected, never imputed",
        "supervised_features": {
            "n_total_after_global_filter": state.get("n_total_features"),
            "n_supervised": int(len(state["feature_info"])),
            "n_excluded_constant_in_bio": state.get("n_dropped_supervised_constant", 0),
            "rule": "features constant across Role=='sample' are excluded from PLS-DA/VIP/statistics and audited; the PCA view keeps every globally non-constant feature within its own sample scope",
        },
        "predict_api": "ropls::predict(model, newdata) returns the predicted one-hot response matrix; each component count h is fitted separately with opls(predI=h) and predicted; no $scores and no hand-rolled score regression",
        "selective_outputs": {
            "vip_only_file": "vip_selected_features.csv",
            "joint_subset_file": "statistical_analysis_simca_differential.csv",
            "vip_missing_is_zero_hit": False,
        },
        "component_selection_details": {
            "mode": selection,
            "criterion": (
                "max out-of-fold Q2 over candidate components 1..max_components "
                "(first maximum wins; ties -> smallest h)"
                if selection == "cv" else "none (component count fixed a priori)"
            ),
            "candidates": (
                f"1..{ctx.get('max_components')}" if selection == "cv"
                else f"fixed at {ctx['pred_components']}"
            ),
            "candidate_curve_file": "plsda_component_selection.csv" if selection == "cv" else None,
            "scaling": (
                "ropls scaleC is refit inside every training-fold model (fold-local); "
                "the held-out fold never contributes to centring/scaling"
            ),
            "validation_bias": (
                "SELECTION-BIASED internal estimate: the Q2 at the chosen component is the "
                "criterion that chose it and is optimistically biased; it is NOT an "
                "independent/external validation"
                if selection == "cv"
                else "no data-driven selection bias; still an internal fixed-fold estimate, not independent/external"
            ),
            "nesting": "no outer nested estimate is formed" if selection == "cv" else "not applicable",
            "permutation": (
                "selection repeated on permuted labels so pR2Y/pQ2 account for selection"
                if selection == "cv" else "fixed capacity permutation"
            ),
        },
        "counts": summary,
        "runtime": runtime,
        "limitations": [
            "PCA uses base R prcomp with the same scaleC mapping; it is not a ropls PCA object.",
            "PCA uses the full globally non-constant feature table in its own sample scope, so its feature set can be wider than the supervised PLS-DA/VIP feature set (constant-in-bio features); this intended difference is audited and disclosed.",
            "R2X per component is a reconstruction-based definition and is cross-checked against ropls summaryDF R2X(cum).",
            "nativeQ2/pR2Y/pQ2 from ropls native permI are not used; all validation is the outer same-backend loop.",
            "No S-plot / orthogonal-component diagnostics are produced because the model is multi-class PLS2 (orthoI=0).",
            "Any upstream QC/normalization correction is applied to all samples before this backend and is not refit inside the cross-validation folds.",
            "Extra metadata samples not present in the feature table are rejected.",
        ],
        "extra_metadata_samples": state["extra_metadata_samples"],
        "role_column_present_in_metadata": state["role_present"],
        "global_zero_variance_features_dropped": state["n_dropped_zero_variance"],
    }
    if int(ctx["n_permutations"]) > 0 and not ctx.get("subject_enabled"):
        audit["limitations"].append(
            "Sample-level label permutations assume exchangeable samples; sample exchangeability has not been verified. "
            "Repeated measures, pairing or other dependencies require an appropriate exchange design; "
            "permutation p-values are conditional on this unverified assumption."
        )
    if selection == "cv":
        audit["limitations"].append(
            "component_selection='cv' chooses model capacity on the same internal folds used for "
            "the reported Q2; the chosen-capacity Q2 and its selection-aware permutation p-value "
            "are internal and NOT an independent/external predictive validation."
        )
    if fold_summary is not None:
        audit["fold_preprocessing_validation"] = fold_summary
        audit["limitations"].append(
            "validation_scope='fold_preprocessing': fold-local preprocessing/model estimates are "
            "reported separately (plsda_fold_validation_*) and are NOT the full-sample discovery Q2/VIP; "
            "the discovery VIP stays the single full-sample model VIP."
        )
    with open(os.path.join(output_dir, "method_audit.json"), "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2, default=str)


def _read_runtime_info(output_dir: str) -> dict[str, str]:
    path = os.path.join(output_dir, "ropls_runtime_info.txt")
    runtime: dict[str, str] = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if "=" in line:
                    key, value = line.split("=", 1)
                    runtime[key] = value
    return runtime


def _score_component_columns(columns, prefix: str) -> list[str]:
    """Return the numeric component columns (``PC1..`` / ``comp1..``) only."""
    pattern = re.compile(rf"{re.escape(prefix)}\d+")
    return [str(column) for column in columns if pattern.fullmatch(str(column))]


def _require_score_frame(frame: pd.DataFrame, name: str, samples: list[str],
                         n_components: int, prefix: str) -> None:
    """Validate a canonical score table: metadata columns + numeric components."""
    for column in ("Sample", "Group", "OriginalGroup", "Role"):
        if column not in frame.columns:
            raise ValueError(f"{name} 缺少样本/分组列 {column}")
    if list(frame["Sample"].astype(str)) != [str(s) for s in samples]:
        raise ValueError(f"{name} 的 Sample 与请求范围不一致")
    components = _score_component_columns(frame.columns, prefix)
    if len(components) != n_components:
        raise ValueError(
            f"{name} 数值成分数 {len(components)} != {n_components}"
            "（成分数不允许暗降）"
        )


def _read_component_selection(output_dir: str, ctx: dict[str, Any]) -> int:
    """Resolve the fitted model capacity.

    ``fixed`` returns the explicitly requested ``pred_components``.  ``cv`` reads
    the R-side candidate curve and returns the single chosen component, failing
    loudly if the artifact is missing, malformed or does not flag exactly one
    choice (a silent capacity downgrade must never pass).
    """
    if ctx.get("component_selection", "fixed") != "cv":
        return int(ctx["pred_components"])
    path = os.path.join(output_dir, "plsda_component_selection.csv")
    if not os.path.isfile(path):
        raise ValueError("缺少组件选择产物 plsda_component_selection.csv")
    frame = pd.read_csv(path)
    if list(frame.columns) != _SELECTION_COLUMNS:
        raise ValueError(
            f"plsda_component_selection.csv 列不符合契约: {list(frame.columns)}"
        )
    if len(frame) < 1:
        raise ValueError("plsda_component_selection.csv 为空")
    chosen_raw = frame["chosen"]
    if chosen_raw.dtype == object:
        chosen_mask = chosen_raw.astype(str).str.strip().str.lower().isin(
            {"true", "1", "yes"}
        )
    else:
        chosen_mask = chosen_raw.astype(bool)
    chosen = frame.loc[chosen_mask, "component"]
    if len(chosen) != 1:
        raise ValueError(
            f"plsda_component_selection.csv 必须恰好标记 1 个 chosen 分量；实际 {len(chosen)}"
        )
    chosen_component = int(chosen.iloc[0])
    for metric in ("R2X", "R2Y", "Q2"):
        if not np.isfinite(frame[metric].to_numpy(dtype=float)).all():
            raise ValueError(f"plsda_component_selection.csv 含非有限 {metric}")
    chosen_q2 = float(frame.loc[chosen_mask, "Q2"].iloc[0])
    if chosen_q2 != float(frame["Q2"].max()):
        raise ValueError("组件选择产物 chosen 分量不是最大 Q2，拒绝不一致的选择结果")
    return chosen_component


def _validate_outputs(output_dir: str, state: dict[str, Any], ctx: dict[str, Any]) -> None:
    """Validate the canonical artifacts; a missing/degenerate file is a hard error."""
    n_used = int(ctx.get("selected_components") or ctx["pred_components"])
    required = [
        "pca_scores.csv", "pca_explained_variance.csv", "pca_loadings.csv",
        "plsda_scores.csv", "plsda_explained_variance.csv", "vip_scores.csv",
        "vip_selected_features.csv", "differential_feature_table.csv",
        "statistical_analysis_simca_result.csv",
        "statistical_analysis_simca_differential.csv",
        "heatmap_differential_matrix.csv", "heatmap_top_vip_matrix.csv",
        "plsda_metrics.csv", "plsda_permutation.csv", "plsda_cv_folds.csv",
        "plsda_validation_audit.txt", "ropls_model.rds", "ropls_plsda.log",
        "sessionInfo.txt", "ropls_runtime_info.txt", "method_audit.json",
    ]
    if ctx.get("component_selection", "fixed") == "cv":
        required.append("plsda_component_selection.csv")
    missing = [name for name in required if not os.path.isfile(os.path.join(output_dir, name))]
    if missing:
        raise ValueError(f"ropls 后端缺少必需产物: {missing}")
    for name in ("plsda_score_plot.png", "pca_plot.png"):
        path = os.path.join(output_dir, name)
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise ValueError(f"ropls 后端缺少真实渲染图 {name}")
    if ctx["n_permutations"] > 0:
        path = os.path.join(output_dir, "plsda_permutation_plot.png")
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise ValueError("ropls 后端缺少 plsda_permutation_plot.png")

    pca_scores = pd.read_csv(os.path.join(output_dir, "pca_scores.csv"), dtype={"Sample": str}, keep_default_na=False)
    _require_score_frame(pca_scores, "pca_scores.csv", state["pca_samples"],
                         ctx["ncomp_pca"], "PC")

    pls_scores = pd.read_csv(os.path.join(output_dir, "plsda_scores.csv"), dtype={"Sample": str}, keep_default_na=False)
    _require_score_frame(pls_scores, "plsda_scores.csv", state["bio_samples"],
                         n_used, "comp")

    metrics = pd.read_csv(os.path.join(output_dir, "plsda_metrics.csv"))
    if list(metrics.columns) != _METRIC_COLUMNS:
        raise ValueError(f"plsda_metrics.csv 列不符合契约: {list(metrics.columns)}")
    if len(metrics) != n_used:
        raise ValueError(
            f"plsda_metrics.csv 行数与已用成分数 {n_used} 不一致"
        )

    ev_pls = pd.read_csv(os.path.join(output_dir, "plsda_explained_variance.csv"))
    if list(ev_pls.columns) != _EV_COLUMNS or len(ev_pls) != n_used:
        raise ValueError("plsda_explained_variance.csv 结构不符合契约")

    vip_df = pd.read_csv(os.path.join(output_dir, "vip_scores.csv"), dtype={"Feature": str})
    if len(vip_df) == 0 or not np.isfinite(pd.to_numeric(vip_df["VIP"]).to_numpy()).all():
        raise ValueError("vip_scores.csv 为空或含非有限 VIP")

    perm = pd.read_csv(os.path.join(output_dir, "plsda_permutation.csv"))
    if list(perm.columns) != _PERMUTATION_COLUMNS:
        raise ValueError(f"plsda_permutation.csv 列不符合契约: {list(perm.columns)}")
    if len(perm) != ctx["n_permutations"]:
        raise ValueError(
            f"plsda_permutation.csv 行数 {len(perm)} != n_permutations {ctx['n_permutations']}"
        )
    if ctx["n_permutations"] > 0:
        pvals = metrics.loc[metrics["component"] == f"comp{n_used}", ["pR2Y", "pQ2"]]
        for value in pvals.to_numpy(dtype=float).ravel():
            if not np.isfinite(value) or value < 0 or value > 1:
                raise ValueError(f"置换 p 值必须位于 [0,1]；实际 {value}")


def _write_simca_summary(output_dir: str, state: dict[str, Any], ctx: dict[str, Any],
                         summary: dict[str, Any], runtime: dict[str, str]) -> None:
    """Write the legacy ``statistical_analysis_simca_*`` alias artifacts."""
    metrics = pd.read_csv(os.path.join(output_dir, "plsda_metrics.csv"))
    last = metrics.iloc[-1]
    n_used = int(ctx.get("selected_components") or ctx["pred_components"])
    selection = ctx.get("component_selection", "fixed")
    pd.DataFrame({
        "metric": [
            "backend", "ropls_version", "n_features", "n_bio_samples",
            "predictive_components", "orthogonal_components", "R2X_last", "R2Y_last",
            "Q2_outer_last", "pR2Y_last", "pQ2_last", "n_permutations", "seed",
            "scale_method", "scaleC", "transform_method",
            "component_selection", "requested_components", "max_components",
        ],
        "value": [
            "R/ropls", runtime.get("ropls_version", "unknown"),
            summary["n_features"], len(state["bio_samples"]),
            n_used, 0,
            last["R2X"], last["R2Y"], last["Q2"], last["pR2Y"], last["pQ2"],
            ctx["n_permutations"], ctx["seed"],
            ctx["scale_method"], ctx["scale_code"], ctx["transform_method"],
            selection, ctx["pred_components"], ctx.get("max_components"),
        ],
    }).to_csv(os.path.join(output_dir, "statistical_analysis_simca_model_summary.csv"), index=False)

    lines = [
        "statistical_analysis_simca (real R/ropls backend, NOT commercial SIMCA)",
        f"backend: {runtime.get('backend', 'R/ropls')}",
        f"ropls_version: {runtime.get('ropls_version', 'unknown')}",
        f"model: ropls::opls(orthoI=0) multi-response PLS2 on one-hot numeric Y",
        f"groups: {' | '.join(map(str, ctx['levels_y']))} (analysis groups)",
        f"n_features: {summary['n_features']} (supervised; constant-in-bio features excluded)",
        f"n_bio_samples: {len(state['bio_samples'])}",
        f"n_pca_samples: {len(state['pca_samples'])} (scope={ctx['pca_sample_scope']})",
        f"predictive_components: {n_used} (component_selection={selection}; no silent downgrade)",
        f"R2Y(last): {last['R2Y']}",
        f"Q2_outer(last): {last['Q2']} (1 - PRESS/SST on the one-hot indicator)",
        f"pR2Y(last): {last['pR2Y']}; pQ2(last): {last['pQ2']}",
        "supervised_scope: Role=='sample' only; QC/blank excluded",
        "vip_metric: ropls getVipVn; selection uses the requested threshold/operator",
        "native_q2: see plsda_validation_audit.txt (reported separately, never used as Q2)",
        "sklearn_used: FALSE",
    ]
    if selection == "cv":
        lines.append(
            "selection_scope: internal and SELECTION-BIASED (Q2 chose the component; "
            "not an independent/external estimate; permutation repeats the selection)"
        )
    with open(os.path.join(output_dir, "statistical_analysis_simca_summary.txt"),
              "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------

def run_ropls_plsda(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    pred_components: int = 1,
    n_permutations: int = 100,
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    scale_method: str = "autoscale",
    seed: int = 123,
    transform_method: str = "log2p1",
    pca_sample_scope: str = "sample",
    group_mapping=None,
    vip_strict: bool = False,
    cv_folds: int = 3,
    ncomp_pca: int = 5,
    component_selection: str = "fixed",
    max_components: int | None = None,
    validation_scope: str = "fixed_matrix",
    inner_folds: int = 2,
    preprocessing_config: dict | None = None,
    preprocessing_input_dir: str | None = None,
    input_type: str = "feature_table",
    matrix_schema: dict | None = None,
    test_method: str = "legacy",
    use_fc_threshold: bool | None = None,
    effect_size_method: str = "legacy",
    subject_column: str | None = None,
    subject_permutation_exchangeable: bool = False,
) -> dict[str, Any]:
    """Run a real multi-class PLS-DA with the R ``ropls`` backend.

    The complete workflow (full model, fixed-fold cross-validation and the
    label-permutation test) is fitted by ropls.  See the module docstring for
    the exact metric definitions, output list and limitations.

    ``component_selection="fixed"`` (default) uses ``pred_components`` exactly as
    requested.  ``component_selection="cv"`` selects the component count on the
    training data with the same fixed folds, bounded by ``max_components`` (or the
    rank/fold feasible maximum when ``None``); the resulting Q2 is internal and
    SELECTION-BIASED and is not an independent/external estimate.

    ``validation_scope="fixed_matrix"`` (default) keeps the legacy behaviour:
    every sample (including any upstream imputation/scaling) is treated as one
    fixed matrix.  ``validation_scope="fold_preprocessing"`` additionally runs
    the matrix-level fold/nested validation in
    :mod:`src.tools.statistics.validation._fold_validation`, where each inner/outer split re-fits the
    stateful preprocessing on training samples only.  The full-sample discovery
    model and its statistics remain the legacy outputs.
    """
    os.makedirs(output_dir, exist_ok=True)
    _validate_params(
        pred_components=pred_components,
        n_permutations=n_permutations,
        scale_method=scale_method,
        transform_method=transform_method,
        pca_sample_scope=pca_sample_scope,
        cv_folds=cv_folds,
        ncomp_pca=ncomp_pca,
        vip_strict=vip_strict,
        component_selection=component_selection,
        max_components=max_components,
        validation_scope=validation_scope,
        inner_folds=inner_folds,
        preprocessing_config=preprocessing_config,
        preprocessing_input_dir=preprocessing_input_dir,
        seed=seed, vip_threshold=vip_threshold, pvalue_threshold=pvalue_threshold,
        padj_threshold=padj_threshold, log2fc_threshold=log2fc_threshold,
        use_fdr=use_fdr, use_fc_threshold=use_fc_threshold,
        subject_permutation_exchangeable=subject_permutation_exchangeable,
    )
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
    if subject_column is not None and int(n_permutations) > 0 and not subject_permutation_exchangeable:
        raise ValueError(
            "声明 subject_column 后必须显式 subject_permutation_exchangeable=True 才能运行置换"
        )

    print("\n[ropls] 多类 PLS-DA（真实 R/ropls 后端，one-hot 多响应 PLS2）...")
    ctx, state = _prepare_inputs(
        input_dir, metadata_csv, output_dir,
        transform_method=transform_method,
        scale_method=scale_method,
        pca_sample_scope=pca_sample_scope,
        group_mapping=group_mapping,
        pred_components=pred_components,
        cv_folds=cv_folds,
        seed=seed,
        ncomp_pca=ncomp_pca,
        n_permutations=n_permutations,
        component_selection=component_selection,
        max_components=max_components,
        input_type=input_type, matrix_schema=matrix_schema,
        subject_column=subject_column,
    )
    ctx.update({
        "input_type": input_type,
        "vip_threshold": float(vip_threshold),
        "vip_strict": bool(vip_strict),
        "validation_scope": validation_scope,
        "subject_permutation_exchangeable": bool(subject_permutation_exchangeable),
    })
    subject_permutation_eligibility = {"status": "not_requested", "mode": "none",
                                       "reason": "no permutation requested"}
    if ctx.get("subject_enabled") and int(n_permutations) > 0:
        from src.tools.statistics.validation._fold_validation import _subject_permutation_eligibility
        bio_subjects = [ctx["subject_by_sample"][sample] for sample in state["bio_samples"]]
        subject_map = dict(zip(state["bio_samples"], bio_subjects))
        subject_permutation_eligibility = _subject_permutation_eligibility(
            state["analysis_groups"][state["bio_mask"]], state["bio_samples"],
            subject_map, bool(subject_permutation_exchangeable),
        )
        if subject_permutation_eligibility["status"] != "applicable":
            raise ValueError("subject permutation is "
                             f"{subject_permutation_eligibility['status']}: "
                             f"{subject_permutation_eligibility['reason']}")
    ctx["subject_permutation_eligibility"] = subject_permutation_eligibility
    ctx["subject_permutation_mode"] = subject_permutation_eligibility["mode"]
    from src.tool_capabilities import require_statistical_capability
    require_statistical_capability({"model_type": "plsda", "input_type": input_type,
        "transform_method": transform_method, "scale_method": scale_method,
        "test_method": test_method, "use_fc_threshold": use_fc_threshold,
        "effect_size_method": effect_size_method, "validation_scope": validation_scope},
        group_count=len(state["levels_y"]))
    if effect_size_method == "log2_mean_ratio":
        if not state["linear_scale"]:
            raise ValueError("log2_mean_ratio requires a proven linear source")
        for group in state["levels_y"]:
            mask = state["bio_mask"] & (state["analysis_groups"] == group)
            means = state["raw"][:, mask].mean(axis=1)
            if not np.isfinite(means).all() or (means <= 0).any():
                raise ValueError("log2_mean_ratio requires finite positive group means")

    if validation_scope == "fold_preprocessing":
        # Fixed-matrix permutation evidence is not a second required model in
        # this mode. The declared permutations belong to the fold protocol.
        ctx["n_permutations"] = 0

    script = _build_ropls_script(ctx)
    script_path = os.path.join(output_dir, "ropls_plsda.R")
    with open(script_path, "w", encoding="utf-8") as handle:
        handle.write(script)

    # Provisional audit (kept even if the R run fails and raises).
    _write_method_audit(output_dir, ctx, state, {"status": "running"}, _read_runtime_info(output_dir))

    _run_ropls_script(script_path, output_dir)
    runtime = _read_runtime_info(output_dir)

    # Resolve the actually fitted capacity (fixed: requested; cv: R-reported).
    ctx["selected_components"] = _read_component_selection(output_dir, ctx)
    print(f"[ropls] R 完成（ropls {runtime.get('ropls_version', 'unknown')}）。")

    vip = _read_vip(output_dir, state["feature_info"]["feature_id"].astype(str).tolist())
    summary = _write_full_and_subset(
        output_dir, state, vip,
        vip_threshold=float(vip_threshold),
        vip_strict=bool(vip_strict),
        use_fdr=bool(use_fdr),
        pvalue_threshold=float(pvalue_threshold),
        padj_threshold=float(padj_threshold),
        log2fc_threshold=float(log2fc_threshold),
        test_method=test_method, use_fc_threshold=use_fc_threshold,
        effect_size_method=effect_size_method,
        linear_scale=state["linear_scale"], transform_method=transform_method,
    )
    _write_simca_summary(output_dir, state, ctx, summary, runtime)
    _write_method_audit(output_dir, ctx, state, summary, runtime)
    _validate_outputs(output_dir, state, ctx)

    _write_model_views(output_dir, state, input_dir, input_type, transform_method,
                       scale_method, validation_scope)
    fold_summary = None
    if validation_scope == "fold_preprocessing":
        # Real matrix-level validation: every inner/outer split re-fits the
        # stateful preprocessing on train-only samples.  The full-sample
        # discovery model above is kept as-is and its VIP is never replaced by
        # an average of outer VIPs.
        from src.tools.statistics.validation._fold_validation import run_fold_preprocessing_validation

        fold_summary = run_fold_preprocessing_validation(
            output_dir,
            input_dir=input_dir,
            metadata_csv=metadata_csv,
            preprocessing_input_dir=preprocessing_input_dir,
            transform_method=transform_method,
            scale_method=scale_method,
            group_mapping=group_mapping,
            pred_components=pred_components,
            component_selection=component_selection,
            max_components=max_components,
            cv_folds=cv_folds,
            inner_folds=inner_folds,
            seed=seed,
            n_permutations=n_permutations,
            vip_threshold=vip_threshold,
            vip_strict=vip_strict,
            preprocessing_config=preprocessing_config,
            subject_column=subject_column,
            subject_permutation_exchangeable=subject_permutation_exchangeable,
        )
        _write_method_audit(output_dir, ctx, state, summary, runtime, fold_summary)

    print(
        f"[ropls] 完成：{summary['n_features']} 特征，{summary['n_significant']} 显著，"
        f"{summary['n_vip_only']} VIP-only，{summary['n_selected']} 联合入选。"
    )
    return {
        "status": "ok",
        "backend": "R/ropls",
        "output_dir": output_dir,
        "script": script_path,
        "counts": summary,
        "component_selection": ctx.get("component_selection", "fixed"),
        "components_requested": int(pred_components),
        "components_used": ctx.get("selected_components"),
        "max_components": ctx.get("max_components"),
        "validation_scope": validation_scope,
        "fold_validation": fold_summary,
    }
