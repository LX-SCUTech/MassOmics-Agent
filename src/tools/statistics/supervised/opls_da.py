"""03 supervised：OPLS-DA 身份适配器（真实 R/ropls 正交投影，两个类别）。

方法身份
--------
``ropls::opls(predI = 1, orthoI >= 1)`` 监督拟合：一个预测分量加正交分量，
只支持**两个分析组**（两类）。由
:func:`src.tools.statistics.supervised.opls_da.run_ropls_oplsda` 实现，单变量检验复用共享差异统计。

明确限制：OPLS 没有折内 validation 支持
--------------------------------------
既有 OPLS-DA 路径只支持 ``validation_scope="fixed_matrix"`` 与
``component_selection="fixed"``，不接受 ``preprocessing_config`` /
``preprocessing_input_dir`` / ``max_components`` / ``group_mapping``（后者报
“requires model_type='plsda'”）。因此本 adapter:

- 拒绝 ``validation_scope != "fixed_matrix"``，并给出改用 PLS-DA 的明确错误；
- 不把任何固定矩阵 R2Y/Q2/置换结果称为“折内验证”，也不为 OPLS 虚构一个
  fold 循环；
- 没有 Python 回退：``allow_python_fallback`` 固定为 ``False``，回退模型身份
  （``Python/OPLS approximation``）不会被本 adapter 接受为成功。

后端未验证声明
--------------
真实运行需要 Rscript 与 ropls。成功条件与 :mod:`.pls_da` 相同：输出目录必须
有 ``ropls_plsda.log``（``exit_code=0``）与 ``ropls_runtime_info.txt``。
"""
from __future__ import annotations

import os
import json
from pathlib import Path

import numpy as np
import pandas as pd
from src.metadata_roles import statistical_metadata
from src.table_contracts import check_sample_scope, sample_name
from src.measurement_provenance import select_table_view, load_table_views
from .._matrix import _load_feature_table, _resolve_metadata_csv, _ropls_transform, input_scale
from ._ropls import (_validate_params, _r_libpaths_prefix, _run_ropls_script, _read_vip,
                     _write_full_and_subset, _write_model_views, _read_runtime_info)
from typing import Any

from ._adapter import forward, reject, write_adapter_audit

METHOD = "oplsda"
METHOD_IDENTITY = "OPLS-DA (ropls::opls predI=1, orthoI>=1; two classes)"
BACKEND_IDENTITY = "R/ropls"
EXISTING_IMPLEMENTATION = "src.tools.statistics.supervised.opls_da.run_ropls_oplsda"
FORWARDED_PARAMETERS = (
    "input_dir", "output_dir", "metadata_csv", "pred_components", "ortho_components",
    "n_permutations", "vip_threshold", "pvalue_threshold", "padj_threshold",
    "log2fc_threshold", "use_fdr", "scale_method", "seed", "pca_sample_scope",
    "transform_method", "vip_strict", "cv_folds", "ncomp_pca", "input_type",
    "matrix_schema", "test_method", "use_fc_threshold", "effect_size_method", "comparison_groups",
)
SUPPORTED_VALIDATION_SCOPES = ("fixed_matrix",)
LIMITATIONS = (
    "OPLS-DA has no fold-internal validation support; only fixed-matrix fits are available.",
    "OPLS-DA fits exactly two analysis groups; multi-class designs must use PLS-DA.",
    "nativeQ2/R2Y come from ropls summaryDF and are not an independent estimate.",
    "R/ropls is required; there is no Python fallback through this entry point.",
)


def parameter_conditions():
    """Expose the constraints of this fixed method to the decision model."""
    return {"model_identity": METHOD, "adapter_limitations": list(LIMITATIONS),
            "resource_fields": "input_dir/output_dir/metadata_csv are outer arguments only",
            "model_scope": 'two_groups', "requirements": ['Two biological groups, one predictive component, fixed matrix.', 'use_fc_threshold must be explicitly true or false.']}


def run_opls_da(input_dir: str, output_dir: str, metadata_csv: str | None = None,
                *, use_fc_threshold: bool, contrast_id: str = "", validation_scope: str = "fixed_matrix",
                component_selection: str = "fixed",
                preprocessing_config: dict | None = None,
                preprocessing_input_dir: str | None = None,
                allow_python_fallback: bool = False,
                **parameters: Any) -> dict[str, Any]:
    """以 OPLS-DA 身份调用既有 ropls 实现；不提供折内验证或 Python 回退。"""
    os.makedirs(output_dir, exist_ok=True)

    audit: dict[str, Any] = {
        "method": METHOD, "method_identity": METHOD_IDENTITY,
        "backend_identity": BACKEND_IDENTITY,
        "existing_implementation": EXISTING_IMPLEMENTATION,
        "commercial_software": False, "sklearn_used": False,
        "adapter_computes_statistics": False,
        "allow_python_fallback": False,
        "validation_scope": validation_scope,
        "component_selection": component_selection,
        "comparison_groups": parameters.get("comparison_groups"),
        "input_dir": str(input_dir), "output_dir": str(output_dir),
        "contrast_id": contrast_id,
        "limitations": list(LIMITATIONS),
    }
    unknown = sorted(set(parameters) - set(FORWARDED_PARAMETERS))
    if unknown:
        reject(output_dir, audit, f"unknown OPLS-DA parameters: {unknown}")
    if validation_scope not in SUPPORTED_VALIDATION_SCOPES:
        reject(output_dir, audit,
               "OPLS-DA does not implement fold-internal validation "
               f"(validation_scope={validation_scope!r}); use run_pls_da for "
               "validation_scope='fold_preprocessing'")
    if component_selection != "fixed":
        reject(output_dir, audit,
               f"OPLS-DA uses a fixed single predictive component; component_selection={component_selection!r} "
               "requires PLS-DA")
    if preprocessing_config is not None or preprocessing_input_dir is not None:
        reject(output_dir, audit,
               "fold-local preprocessing requires PLS-DA fold validation; OPLS-DA refuses it")
    if allow_python_fallback:
        reject(output_dir, audit,
               "OPLS-DA adapter never accepts the Python approximation as this method identity")
    if not isinstance(use_fc_threshold, bool):
        reject(output_dir, audit,
               "OPLS-DA adapter requires an explicit boolean use_fc_threshold so the FC rule is declared")
    parameters["use_fc_threshold"] = use_fc_threshold
    try:
        metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)
    except (FileNotFoundError, ValueError) as exc:
        reject(output_dir, audit, str(exc))
    audit["metadata_csv"] = metadata_path
    audit["parameter_names"] = sorted(parameters)
    write_adapter_audit(output_dir, {**audit, "status": "planned"})


    def call():
        return run_ropls_oplsda(
            input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_path,
            model_type="oplsda", validation_scope="fixed_matrix",
            component_selection="fixed", allow_python_fallback=False, **parameters)

    return forward(output_dir, audit, call)


__all__ = ["BACKEND_IDENTITY", "FORWARDED_PARAMETERS", "LIMITATIONS", "METHOD",
           "METHOD_IDENTITY", "SUPPORTED_VALIDATION_SCOPES", "run_opls_da"]


def _scale(values, method):
    if method == "none":
        return values
    centered = values - values.mean(axis=1, keepdims=True)
    if method == "center":
        return centered
    sd = values.std(axis=1, ddof=1, keepdims=True)
    if not np.isfinite(sd).all() or (sd <= 0).any():
        raise ValueError("invalid feature standard deviation")
    return centered / (np.sqrt(sd) if method == "pareto" else sd)


def run_ropls_oplsda(
    input_dir: str, output_dir: str, metadata_csv: str | None = None, *,
    pred_components: int = 1, ortho_components: int | None = None,
    n_permutations: int = 100, vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05, padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58, use_fdr: bool = True,
    scale_method: str = "autoscale", seed: int = 123,
    pca_sample_scope: str = "sample", transform_method: str = "log2p1",
    vip_strict: bool = False, cv_folds: int = 3, ncomp_pca: int = 5,
    input_type: str = "feature_table", matrix_schema: dict | None = None,
    test_method: str = "legacy", use_fc_threshold: bool,
    effect_size_method: str = "legacy", comparison_groups: list[str] | None = None,
    group_mapping: dict | str | None = None, model_type: str = "oplsda",
    validation_scope: str = "fixed_matrix", component_selection: str = "fixed",
    allow_python_fallback: bool = False,
) -> dict[str, Any]:
    """Run binary OPLS-DA through the real R/ropls backend."""
    if model_type != "oplsda" or validation_scope != "fixed_matrix" or component_selection != "fixed":
        raise ValueError("OPLS-DA supports model_type='oplsda', fixed_matrix validation and fixed components only")
    if group_mapping is not None or allow_python_fallback:
        raise ValueError("OPLS-DA does not support group_mapping or Python fallback")
    ortho = 1 if ortho_components is None else ortho_components
    for name, value, minimum in (("pred_components", pred_components, 1),
                                 ("ortho_components", ortho, 1), ("seed", seed, 0),
                                 ("ncomp_pca", ncomp_pca, 1), ("cv_folds", cv_folds, 2),
                                 ("n_permutations", n_permutations, 0)):
        if type(value) is not int or not minimum <= value <= 2147483647:
            raise ValueError(f"{name} must be an integer >= {minimum} in R integer range")
    if pred_components != 1:
        raise ValueError("OPLS-DA has exactly one predictive component")
    if type(use_fdr) is not bool or type(use_fc_threshold) is not bool:
        raise ValueError("use_fdr and use_fc_threshold must be boolean")
    for name, value in (("pvalue_threshold", pvalue_threshold), ("padj_threshold", padj_threshold),
                        ("vip_threshold", vip_threshold), ("log2fc_threshold", log2fc_threshold)):
        if type(value) not in (int, float) or not np.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be finite and non-negative")
    if max(pvalue_threshold, padj_threshold) > 1:
        raise ValueError("probability thresholds must be in [0, 1]")
    _validate_params(pred_components=pred_components, n_permutations=n_permutations,
                     scale_method=scale_method, transform_method=transform_method,
                     pca_sample_scope=pca_sample_scope, cv_folds=cv_folds, ncomp_pca=ncomp_pca,
                     vip_strict=vip_strict, component_selection="fixed", max_components=None)
    metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)
    frame = _load_feature_table(input_dir, input_type, matrix_schema, metadata_path)
    details = frame.attrs.get("matrix_details", {})
    source = details.get("bound_path") or frame.attrs["source_path"]
    view = select_table_view(source, load_table_views(source))
    linear = input_scale(view, details, transform_method)
    samples = list(frame.attrs["sample_columns"])
    roles, _ = statistical_metadata(metadata_path)
    roles = roles.assign(Sample=roles["Sample"].map(sample_name)).set_index("Sample")
    if roles.index.has_duplicates:
        raise ValueError("metadata sample identities are duplicated")
    check_sample_scope(
        samples,
        roles.index.tolist(),
        roles=roles["Role"].to_dict(),
        allow_missing_blanks=True,
    )
    roles = roles.loc[samples]
    groups = roles.Group.to_numpy()
    bio = roles.Role.to_numpy() == "sample"
    available = sorted(set(groups[bio]))
    levels = available if comparison_groups is None else comparison_groups
    if (not isinstance(levels, (list, tuple)) or len(levels) != 2 or
            any(not isinstance(g, str) or not g.strip() for g in levels) or
            len(set(levels)) != 2 or not set(levels) <= set(available)):
        raise ValueError("OPLS-DA requires exactly two distinct biological groups")
    bio &= np.isin(groups, levels)
    if min(np.sum(groups[bio] == g) for g in levels) < 2 or cv_folds > bio.sum():
        raise ValueError("OPLS requires >=2 samples per group and cv_folds <= sample count")
    pca_mask = bio.copy()
    if pca_sample_scope == "sample_qc":
        pca_mask |= roles.Role.to_numpy() == "qc"
    raw = frame[samples].to_numpy(dtype=float)
    if not np.isfinite(raw[:, pca_mask]).all():
        raise ValueError("OPLS-DA input contains missing or non-finite intensities")
    X = np.zeros_like(raw)
    X[:, pca_mask] = _ropls_transform(raw[:, pca_mask], transform_method)
    keep = np.ptp(X[:, bio], axis=1) > 0
    if keep.sum() < ortho + 1 or bio.sum() <= ortho + 1:
        raise ValueError("insufficient non-constant features or samples for requested OPLS components")
    model = _scale(X[keep][:, bio], scale_method)
    info = frame.loc[keep, [c for c in ("feature_id", "mz", "rt_med") if c in frame]].reset_index(drop=True)
    ids = info.feature_id.astype(str).tolist()
    names = roles.index[bio].tolist()
    state = dict(raw=raw[keep], X=X[keep], bio_mask=bio, feature_info=info, levels_y=levels,
                 analysis_groups=groups, sample_cols=samples, bio_samples=names,
                 matrix_details=details, source_view=view)
    if test_method not in {"legacy", "welch_t", "mannwhitney_u"}:
        raise ValueError("OPLS-DA requires a two-group test_method")
    if effect_size_method not in {"legacy", "log2_mean_ratio"}:
        raise ValueError("unsupported effect_size_method")
    if effect_size_method == "log2_mean_ratio" and not linear:
        raise ValueError("log2_mean_ratio requires a proven linear scale")
    pca_keep = np.ptp(X[:, pca_mask], axis=1) > 0
    pca_values = X[pca_keep][:, pca_mask]
    rank = int(np.linalg.matrix_rank(_scale(pca_values, scale_method)))
    if ncomp_pca > rank:
        raise ValueError(f"ncomp_pca={ncomp_pca} exceeds PCA effective rank={rank}")
    root = Path(output_dir)
    canonical = root / "_canonical_inputs"
    canonical.mkdir(parents=True, exist_ok=True)
    pca_input = str(canonical / "opls_pca_input.csv")
    pca_frame = pd.DataFrame(pca_values, columns=roles.index[pca_mask])
    pca_frame.insert(0, "feature_id", frame.feature_id[pca_keep].astype(str).tolist())
    pca_frame.to_csv(pca_input, index=False)
    pca_groups = "c(" + ",".join(json.dumps(str(g)) for g in groups[pca_mask]) + ")"
    pca_scale = {"autoscale": "apply(M,2,sd)", "pareto": "sqrt(apply(M,2,sd))",
                 "center": "FALSE", "none": "FALSE"}[scale_method]
    pca_center = "FALSE" if scale_method == "none" else "TRUE"
    pd.DataFrame(model.T, columns=ids, index=pd.Index(names, name="sample")).to_csv(
        root / "ropls_model_input.csv")
    roles.loc[names, ["Group"]].to_csv(canonical / "statistical_input_metadata.csv")
    dropped = frame.feature_id[~keep].astype(str).tolist()
    pd.DataFrame({"feature_id": dropped, "reason": "constant_in_model_input"}).to_csv(
        root / "ropls_constant_features.csv", index=False)
    script = f'''
{_r_libpaths_prefix()}
if (!requireNamespace("ropls", quietly=TRUE)) quit(status=20)
suppressPackageStartupMessages(library(ropls))
outdir <- {json.dumps(str(output_dir))}
predI <- 1
orthoI <- {ortho}
permI <- {n_permutations}
vip_threshold <- {vip_threshold}
seed <- {seed}
set.seed(seed)
d <- read.csv(file.path(outdir, "ropls_model_input.csv"), check.names=FALSE,
              colClasses=c("character",rep("numeric",{len(ids)})), na.strings=NULL)
X_samples <- as.matrix(d[,-1,drop=FALSE])
rownames(X_samples) <- d[[1]]
# ropls 1.38 drops columns below double.eps variance even with scaleC="none".
# Change units for the whole matrix together to preserve relative weights.
min_sd <- min(apply(X_samples, 2, sd))
if (!is.finite(min_sd) || min_sd <= 0) stop("invalid OPLS model input standard deviation")
sd_floor <- sqrt(.Machine$double.eps)
input_multiplier <- 1
if (min_sd < sd_floor) {{
    input_multiplier <- 2^ceiling(log2(2 * sd_floor / min_sd))
    X_samples <- X_samples * input_multiplier
    if (!all(is.finite(X_samples))) stop("OPLS input unit conversion overflow")
}}
Xsc <- t(X_samples)
metadata <- read.csv(file.path(outdir, "_canonical_inputs", "statistical_input_metadata.csv"),
                     colClasses="character", check.names=FALSE, na.strings=NULL)
stopifnot(identical(metadata$Sample, rownames(X_samples)))
Y <- factor(metadata$Group, levels=c({",".join(json.dumps(g) for g in levels)}))
stopifnot(!anyNA(Y), nlevels(Y)==2)
write.csv(data.frame(group=levels(Y)),file.path(outdir,"ropls_group_levels.csv"),row.names=FALSE)
model <- tryCatch(
    opls(x = X_samples, y = Y,
         predI = predI, orthoI = orthoI, permI = permI,
         crossvalI = {cv_folds},
         scaleC = "none", info.txtC = "none",
         fig.pdfC = "none"),
    error = function(e) {{
        cat("opls error:", conditionMessage(e), "\\n")
        quit(status = 21)
    }}
)

feat_ids <- colnames(X_samples)
if (!identical(names(model@vipVn), feat_ids) ||
    !identical(rownames(model@loadingMN), feat_ids) ||
    !identical(rownames(model@scoreMN), rownames(X_samples)) ||
    !identical(rownames(model@orthoScoreMN), rownames(X_samples)) ||
    !identical(rownames(model@orthoLoadingMN), feat_ids) ||
    ncol(model@scoreMN) != 1 || ncol(model@orthoScoreMN) != orthoI)
    stop("OPLS model identities or component counts differ from request")
t_pred <- model@scoreMN[, 1]
loading <- model@loadingMN[, 1]
names(loading) <- rownames(model@loadingMN)
pcorr_vec <- as.numeric(cor(t(Xsc), t_pred))
names(pcorr_vec) <- rownames(Xsc)
vip_vec <- as.numeric(model@vipVn[feat_ids])
names(vip_vec) <- feat_ids


if (any(!is.finite(c(vip_vec, loading, pcorr_vec)))) stop("non-finite model diagnostics")
write.csv(data.frame(Feature=feat_ids, VIP=vip_vec, loading_p1=loading, pcorr=pcorr_vec),
          file.path(outdir, "vip_scores.csv"), row.names=FALSE)
Scores <- model@scoreMN
n_ortho_s <- if (!is.null(model@orthoScoreMN) &&
    nrow(model@orthoScoreMN) == nrow(Scores) &&
    !all(is.na(model@orthoScoreMN))) ncol(model@orthoScoreMN) else 0
if (n_ortho_s > 0) {{
    Scores <- cbind(Scores, model@orthoScoreMN)
}}
Scores <- as.matrix(Scores)
n <- nrow(Scores)
pcomp <- ncol(Scores)
if (any(!is.finite(Scores)) || any(apply(Scores,2,sd) <= 0))
    stop("OPLS scores have invalid standard deviations")
T2 <- rowSums(sweep(Scores, 2, apply(Scores, 2, sd), "/")^2)
names(T2) <- rownames(Scores)
if (pcomp > 0 && n > pcomp + 1) {{
    ucl_t2 <- pcomp * (n - 1) / (n - pcomp) * qf(0.95, pcomp, n - pcomp)
}} else {{
    ucl_t2 <- NA_real_
}}

# ---- 诊断图 ----
# S-plot：自定义诊断（Wiklund 2008；官方 plot.opls 图集无此类，见 Hotelling T² 注释）。
png(file.path(outdir, "statistical_analysis_simca_splot.png"), width = 1800, height = 1500, res = 300)
plot(loading[feat_ids], pcorr_vec[feat_ids],
     xlab = "p[1] (scaled loading)", ylab = "p(corr)[1]",
     main = "OPLS-DA S-plot", pch = 20, col = "steelblue")
abline(h = 0, v = 0, lty = 2, col = "grey60")
dev.off()

png(file.path(outdir, "statistical_analysis_simca_hotelling_t2.png"), width = 1800, height = 1500, res = 300)
barplot(T2, names.arg = names(T2), las = 2, cex.names = 0.5,
        col = ifelse(!is.na(ucl_t2) & T2 > ucl_t2, "#d62728", "#7f7f7f"),
        ylab = "Hotelling T2", main = "OPLS-DA Hotelling T2 diagnostic")
if (!is.na(ucl_t2)) {{
    abline(h = ucl_t2, lty = 2, col = "red")
}}
dev.off()

vip_ord <- sort(vip_vec, decreasing = TRUE)
png(file.path(outdir, "statistical_analysis_simca_vip_plot.png"), width = 1800, height = 1500, res = 300)
barplot(vip_ord, names.arg = names(vip_ord), las = 2, cex.names = 0.4,
        col = ifelse(vip_ord {">" if vip_strict else ">="} vip_threshold, "#d62728", "#7f7f7f"),
        ylab = "VIP", main = "OPLS-DA VIP scores (sorted)")
abline(h = vip_threshold, lty = 2, col = "red")
dev.off()

# ---- 模型摘要 ----
# summaryDF 列名逐字为 "R2X(cum)"/"R2Y(cum)"/"Q2(cum)"/"RMSEE"/"pre"/"ort"/"pR2Y"/"pQ2"
# （ropls 1.38.0 实测 1 行 × 8 列，事实清单 §3.1）；原 sdf$R2X 依赖 R $ 的 partial matching，
# 改精确列名 sdf[["R2X(cum)"]]。pR2Y/pQ2 即置换检验 p 值（官方判断模型显著性的核心输出，
# 官方默认 permI=20 时最小可达 p=0.05）。VIP 度量：vipVn=VIP4,p（Galindo-Prieto 2014）。
sdf <- model@summaryDF
summary_metric <- function(key) {{
    value <- sdf[[key]]
    if (is.null(value) || length(value) == 0) NA_real_ else as.numeric(value[1])
}}
model_summary <- data.frame(
    metric = c("n_features_retained", "n_samples", "predictive_components",
               "orthogonal_components", "R2X(cum)", "R2Y(cum)", "Q2(cum)",
               "pR2Y", "pQ2", "n_permutations", "seed"),
    value = c(nrow(Xsc), n, ncol(model@scoreMN),
              n_ortho_s,
              as.numeric(sdf[["R2X(cum)"]]), as.numeric(sdf[["R2Y(cum)"]]),
              as.numeric(sdf[["Q2(cum)"]]),
              summary_metric("pR2Y"), summary_metric("pQ2"),
              permI, seed),
    stringsAsFactors = FALSE
)
write.csv(model_summary, file.path(outdir, "statistical_analysis_simca_model_summary.csv"), row.names = FALSE)
attr(model, "moa_input_multiplier") <- input_multiplier
saveRDS(model, file.path(outdir, "ropls_model.rds"))
writeLines(capture.output(sessionInfo()), file.path(outdir, "sessionInfo.txt"))
writeLines(c(paste0("ropls_version=", packageVersion("ropls")),
             paste0("input_multiplier=", sprintf("%.17g", input_multiplier)),
             paste0("native_crossvalI=", formals(ropls::opls)$crossvalI),
             paste0("effective_crossvalI=", {cv_folds})),
           file.path(outdir, "ropls_runtime_info.txt"))
opls_scores <- data.frame(sample=rownames(model@scoreMN), t1=model@scoreMN[,1])
if (n_ortho_s > 0) {{
    ortho_ids <- rownames(model@orthoScoreMN)
    if (is.null(ortho_ids) || anyDuplicated(ortho_ids) ||
        !setequal(opls_scores$sample, ortho_ids))
        stop("OPLS predictive/orthogonal sample IDs do not match")
    opls_scores$to1 <- model@orthoScoreMN[match(opls_scores$sample, ortho_ids), 1]
}}
write.csv(opls_scores, file.path(outdir, "oplsda_scores.csv"), row.names=FALSE)
write.csv(data.frame(feature_id=rownames(model@loadingMN), p1=model@loadingMN[,1]),
          file.path(outdir, "oplsda_loadings.csv"), row.names=FALSE)

# ============================= 官方输出面补齐 =============================
# （官方依据：ropls plot.opls / .plotF 源码 + slot 定义，见 step8_official_output_inventory.md 第 3 节）

# ---- 置换检验输出：全量置换分布（官方 @suppLs$permMN）与官方 permutation 图语义 ----
# permMN 列名逐字：R2X(cum), R2Y(cum), Q2(cum), RMSEE, pre, ort, sim；第 1 行 = 真实模型
# （sim=1.0），其余 = 置换模型（permI 次）。官方 permutation 图：横轴 sim、纵轴 R2Y(cum)
# 与 Q2(cum)，真实模型值作水平参考线，标题 pR2Y/pQ2（.plotF permutation 分支）。
perm_mn <- model@suppLs[["permMN"]]
if (!is.null(perm_mn)) {{
    perm_df <- as.data.frame(perm_mn)
    perm_df$perm_i <- seq_len(nrow(perm_df))
    write.csv(perm_df[, c("perm_i", "R2X(cum)", "R2Y(cum)", "Q2(cum)",
                          "RMSEE", "pre", "ort", "sim"), drop = FALSE],
              file.path(outdir, "statistical_analysis_simca_permutation.csv"),
              row.names = FALSE)
    png(file.path(outdir, "statistical_analysis_simca_permutation_plot.png"),
        width = 1800, height = 1500, res = 300)
    plot(c(min(perm_mn[, "sim"]), 1), c(min(perm_mn[, c("R2Y(cum)", "Q2(cum)")]), 1),
         main = paste0("pR2Y = ", sdf[["pR2Y"]], ", pQ2 = ", sdf[["pQ2"]]),
         type = "n", xlab = "Similarity(y, y[perm])", ylab = "")
    points(perm_mn[, "sim"], perm_mn[, "Q2(cum)"], col = "black", pch = 18)
    abline(h = perm_mn[1, "Q2(cum)"], col = "black")
    points(perm_mn[, "sim"], perm_mn[, "R2Y(cum)"], col = "grey", pch = 18)
    abline(h = perm_mn[1, "R2Y(cum)"], col = "grey")
    legend("bottomright", c("R2Y", "Q2Y"), col = c("grey", "black"), pch = 18)
    dev.off()
}}

# ---- x-score 图（官方 plot.opls "x-score"：OPLS 横轴预测得分 t1、纵轴正交得分 to1，
# 样本名标签、按组着色、Hotelling 椭圆——hotFisN 公式逐字来自 .plotF）----
n_pred_s <- ncol(model@scoreMN)
if (n_ortho_s > 0) {{
    tcmn <- cbind(model@scoreMN[, 1], model@orthoScoreMN[, 1])
    colnames(tcmn) <- c("t1", "to1")
    png(file.path(outdir, "statistical_analysis_simca_score_plot.png"),
        width = 1800, height = 1500, res = 300)
    plot(tcmn, type = "n", main = paste0("Scores (", model@typeC, ")"),
         xlab = "t1", ylab = "to1")
    abline(h = 0, v = 0, col = "grey")
    grp_col_vc <- c("black", "red")
    for (gl_i in seq_along(levels(Y))) {{
        gl <- levels(Y)[gl_i]
        idx <- which(Y == gl)
        points(tcmn[idx, , drop = FALSE], col = grp_col_vc[gl_i], pch = 18)
        text(tcmn[idx, , drop = FALSE], labels = rownames(tcmn)[idx],
             col = grp_col_vc[gl_i], pos = 3, cex = 0.5)
    }}
    nn <- nrow(tcmn)
    hotFisN <- (nn - 1) * 2 * (nn^2 - 1) / (nn * nn * (nn - 2)) * qf(0.95, 2, nn - 2)
    rad <- seq(0, 2 * pi, length.out = 100)
    lines(sqrt(var(tcmn[, 1]) * hotFisN) * cos(rad),
          sqrt(var(tcmn[, 2]) * hotFisN) * sin(rad))
    legend("topright", legend = levels(Y), col = grp_col_vc, pch = 18)
    dev.off()
}} else if (n_pred_s >= 2) {{
    tcmn <- model@scoreMN[, 1:2, drop = FALSE]
    png(file.path(outdir, "statistical_analysis_simca_score_plot.png"),
        width = 1800, height = 1500, res = 300)
    plot(tcmn, type = "n", main = paste0("Scores (", model@typeC, ")"),
         xlab = "t1", ylab = "t2")
    abline(h = 0, v = 0, col = "grey")
    points(tcmn, pch = 18)
    dev.off()
}} else {{
    writeLines("x-score 图跳过：单分量模型且无正交分量（官方此时仅 overview/permutation 可用）",
               file.path(outdir, "statistical_analysis_simca_score_plot.note.txt"))
}}

# ---- 离群诊断（官方 outlier 图；.plotF 源码逐字）----
# Score distance (SD) = 经验协方差的 Mahalanobis 距离；Orthogonal distance (OD) =
# X − T P' 重建残差范数；阈值 SD=sqrt(qchisq(0.975,2))、OD=(mean(od^(2/3))+
# sd(od^(2/3))*qnorm(0.975))^(3/2)；离群 = SD>thr1 | OD>thr2。
tcmn2 <- cbind(model@scoreMN, if (n_ortho_s > 0) model@orthoScoreMN else NULL)
pcmn2 <- cbind(model@loadingMN, if (n_ortho_s > 0) model@orthoLoadingMN[, seq_len(n_ortho_s), drop = FALSE] else NULL)
xmodel_mn <- model@suppLs[["xModelMN"]]
if (is.null(xmodel_mn)) xmodel_mn <- X_samples
distances <- function(scores, loadings, x) {{
    if (any(!is.finite(x)) || !identical(dim(x), c(nrow(scores), nrow(loadings))))
        stop("invalid model matrix")
    covariance <- cov(scores)
    if (rcond(covariance) <= ncol(scores) * .Machine$double.eps)
        stop("singular score covariance")
    sd_dist <- sqrt(rowSums((scores %*% solve(covariance)) * scores))
    od <- sqrt(rowSums((x - tcrossprod(scores, loadings))^2))
    cutoff <- (mean(od^(2/3)) + sd(od^(2/3)) * qnorm(0.975))^(3/2)
    if (any(!is.finite(c(sd_dist, od, cutoff))) || cutoff <= 0 ||
        max(od) <= max(dim(x)) * .Machine$double.eps * norm(x, "F"))
        stop("degenerate or non-finite outlier distances")
    list(sd=sd_dist, od=od, cutoff=cutoff)
}}
diagnostic <- tryCatch(distances(tcmn2, pcmn2, xmodel_mn), error=function(e) e)
if (!inherits(diagnostic, "error")) {{
    sds_vn <- diagnostic$sd
    ods_vn <- diagnostic$od
    thr_sd <- sqrt(qchisq(0.975, 2))
    thr_od <- diagnostic$cutoff
    is_out <- sds_vn > thr_sd | ods_vn > thr_od
    odf <- data.frame(sample = rownames(tcmn2), score_distance = sds_vn,
                      orthogonal_distance = ods_vn, sd_threshold = thr_sd,
                      od_threshold = thr_od, is_outlier = is_out,
                      stringsAsFactors = FALSE)
    write.csv(odf, file.path(outdir, "statistical_analysis_simca_outlier_distances.csv"),
              row.names = FALSE)
    png(file.path(outdir, "statistical_analysis_simca_outlier_plot.png"),
        width = 1800, height = 1500, res = 300)
    plot(sds_vn, ods_vn, type = "n", main = "Observation diagnostics",
         xlab = "Score distance (SD)", ylab = "Orthogonal distance (OD)",
         xlim = c(0, max(sds_vn, na.rm = TRUE) * 1.1),
         ylim = c(0, max(ods_vn, na.rm = TRUE) * 1.1))
    abline(v = thr_sd, lty = "dashed")
    abline(h = thr_od, lty = "dashed")
    if (any(is_out)) {{
        points(sds_vn[!is_out], ods_vn[!is_out], pch = 18)
        text(sds_vn[is_out], ods_vn[is_out], labels = rownames(tcmn2)[is_out],
             pos = 3, cex = 0.6, col = "red")
    }} else {{
        points(sds_vn, ods_vn, pch = 18)
    }}
    dev.off()
}} else {{
    writeLines(paste("outlier diagnostic unavailable:", conditionMessage(diagnostic)),
               file.path(outdir, "statistical_analysis_simca_outlier_distances.note.txt"))
}}

# ---- 正交得分/载荷（官方 orthoScoreMN / orthoLoadingMN slot）----
if (n_ortho_s > 0) {{
    osrc <- as.data.frame(model@orthoScoreMN)
    colnames(osrc) <- paste0("to", seq_len(ncol(osrc)))
    osrc <- cbind(sample = rownames(osrc), osrc)
    write.csv(osrc, file.path(outdir, "statistical_analysis_simca_ortho_scores.csv"),
              row.names = FALSE)
    olod <- as.data.frame(model@orthoLoadingMN)
    colnames(olod) <- paste0("to", seq_len(ncol(olod)))
    olod <- cbind(Feature = rownames(olod), olod)
    write.csv(olod, file.path(outdir, "statistical_analysis_simca_ortho_loadings.csv"),
              row.names = FALSE)
}} else {{
    writeLines("模型无正交分量（orthoI=0），无 ortho 输出",
               file.path(outdir, "statistical_analysis_simca_ortho_scores.note.txt"))
}}


d <- read.csv({json.dumps(pca_input)}, check.names=FALSE, na.strings=NULL,
              colClasses=c("character",rep("numeric",length({pca_groups}))))
M <- t(as.matrix(d[,-1,drop=FALSE])); colnames(M) <- d$feature_id
p <- prcomp(M, center={pca_center}, scale.={pca_scale}, rank.={ncomp_pca})
o <- {json.dumps(str(output_dir))}
s <- as.data.frame(p$x[,seq_len({ncomp_pca}),drop=FALSE]); s <- cbind(Sample=rownames(s),s)
s$Group <- {pca_groups}; s$OriginalGroup <- s$Group
s$Role <- {"c(" + ",".join(json.dumps(str(r)) for r in roles.Role.to_numpy()[pca_mask]) + ")"}
write.csv(s,file.path(o,"pca_scores.csv"),row.names=FALSE)
v <- p$sdev^2/sum(p$sdev^2)
write.csv(data.frame(component=paste0("PC",seq_len({ncomp_pca})),
    explained_variance=v[seq_len({ncomp_pca})],cumulative=cumsum(v)[seq_len({ncomp_pca})]),
    file.path(o,"pca_explained_variance.csv"),row.names=FALSE)
l <- as.data.frame(p$rotation[,seq_len({ncomp_pca}),drop=FALSE])
write.csv(cbind(feature_id=rownames(l),l),file.path(o,"pca_loadings.csv"),row.names=FALSE)
png(file.path(o,"pca_plot.png"),width=1800,height=1500,res=300)
y <- if (ncol(p$x)>1) p$x[,2] else rep(0,nrow(p$x))
plot(p$x[,1],y,col=as.integer(factor({pca_groups})),pch=19,xlab="PC1",ylab="PC2",main="PCA")
legend("topright",legend=levels(factor({pca_groups})),col=seq_along(levels(factor({pca_groups}))),pch=19)
dev.off()
'''

    script_path = root / "ropls_oplsda.R"
    script_path.write_text(script, encoding="utf-8")
    _run_ropls_script(str(script_path), output_dir)
    vip = _read_vip(output_dir, ids)
    summary = _write_full_and_subset(
        output_dir, state, vip, vip_threshold, vip_strict, use_fdr, pvalue_threshold,
        padj_threshold, log2fc_threshold, test_method, use_fc_threshold, effect_size_method,
        linear, model_values=model, transform_method=transform_method)
    result_path = root / "statistical_analysis_simca_result.csv"
    result = pd.read_csv(result_path, dtype={"feature_id": str}, keep_default_na=False)
    diagnostics = pd.read_csv(root / "vip_scores.csv", dtype={"Feature": str},
                              keep_default_na=False).set_index("Feature")
    for field in ("loading_p1", "pcorr"):
        result[field] = result.feature_id.map(diagnostics[field])
    result["significant"] &= result.vip > vip_threshold if vip_strict else result.vip >= vip_threshold
    result.loc[~result.significant & result.selection_status.eq("significant"), "selection_status"] = "not_significant"
    result.to_csv(result_path, index=False)
    (root / "statistical_analysis_simca_summary.txt").write_text(
        f"OPLS-DA (R/ropls)\nfeatures_retained={len(ids)}\nsignificant={summary['n_selected']}\n"
        f"n_samples={len(names)}\ngroups={'|'.join(levels)}\nvip_metric=VIP4,p\n",
        encoding="utf-8")
    runtime = _read_runtime_info(output_dir)
    note = root / "statistical_analysis_simca_outlier_distances.note.txt"
    audit = dict(backend="R/ropls", model="ropls::opls(predI=1,orthoI>=1)", input_type=input_type,
                 transform_method=transform_method, scale_method=scale_method,
                 pca_sample_scope=pca_sample_scope, pca_effective_rank=rank,
                 pca_backend="R stats::prcomp", scaleC_passed_to_ropls="none",
                 ropls_input_multiplier=float(runtime["input_multiplier"]),
                 model_group_order=levels, comparison_groups=comparison_groups,
                 model_samples=names, dropped_constant_features=dropped,
                 n_dropped_zero_variance=len(dropped), cv_folds_requested=cv_folds,
                 native_crossvalI=int(runtime["native_crossvalI"]),
                 effective_crossvalI=int(runtime["effective_crossvalI"]),
                 cv_folds_requested_but_not_applied=False, ortho_components_requested=ortho_components,
                 ortho_components_resolved=ortho, orthogonal_components_used=ortho,
                 n_permutations=n_permutations, seed=seed,
                 outlier_diagnostic=note.read_text().strip() if note.exists() else "available",
                 differential_statistics=summary["differential_statistics"], counts=summary)
    (root / "method_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    _write_model_views(output_dir, state, input_dir, input_type, transform_method,
                       scale_method, validation_scope)
    return {"status": "ok", "backend": "R/ropls", "commercial_software": False,
            "output_dir": str(output_dir)}
