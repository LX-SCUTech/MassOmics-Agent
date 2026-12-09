# step8 统计分析：mixOmics（R）+ metaX / sklearn / DL / SIMCA(ropls R) / MetaboAnalyst
"""step8 统计分析模块：6 个工具的官方出处与对齐说明。

各工具官方出处（以 temporary_script/statistical_research/*_official_facts.md 事实清单为准）：

1) mixomics（statistical_analysis_mixomics_impl，R 首选 + Python 近似回退）
   - Rohart F, Gautier B, Singh A, Lê Cao KA. "mixOmics: An R package for 'omics feature
     selection and multiple data integration." PLoS Comput Biol 13(11): e1005752, 2017.
     doi:10.1371/journal.pcbi.1005752
   - 官网 https://mixomics.org ；运行时 R/mixOmics 版本与库路径由脚本写入
     mixomics_runtime_info.txt 并保留在 sessionInfo.txt（不写死版本号）。

2) metax（statistical_analysis_metax_impl，Python 近似实现）
   - Wen B, Mei Z, Zeng C, Liu S. "metaX: a flexible and comprehensive software for
     processing metabolomics data." BMC Bioinformatics 18(1):183, 2017.
     doi:10.1186/s12859-017-1579-y（任务原以为的 DOI btx379 为错，实为 StereoGene 论文；
     官方仓库 wenbostar/metaX README Citation 即 BMC 2017;18:183）。
   - 官方差异分析模块为 peakStat()/metaXpipe()（不存在 diffAnalysis）；PLS-DA 基于 pls 包。

3) ropls（statistical_analysis_simca_impl 的 R 首选路径）
   - Thévenot EA, Roux A, Xu Y, Ezan E, Junot C. "Analysis of the Human Adult Urinary
     Metabolome Variations ..." J Proteome Res 14(8):3322-3335, 2015. doi:10.1021/acs.jproteome.5b00354
   - Trygg J, Wold S. "Orthogonal projections to latent structures (O-PLS)."
     J Chemometrics 16:119-128, 2002. doi:10.1002/cem.695
   - 本机核对 ropls 1.38.0（rlib_B，Bioconductor 3.20）。

4) metaboanalyst（statistical_analysis_metaboanalyst_impl）
   - Chong J, Xia J. "MetaboAnalystR: an R package for flexible and reproducible analysis
     of metabolomics data." Bioinformatics 34(24):4313-4314, 2018. doi:10.1093/bioinformatics/bty528
   - Chong J, et al. "MetaboAnalyst 4.0: towards more transparent and integrative
     metabolomics analysis." Nucleic Acids Res 46(W1):W486-W494, 2018. doi:10.1093/nar/gky310
   - Pang Z, et al. NAR 2021（对应 web 平台 5.0）；本机核对 MetaboAnalystR master 4.3.0 源码。

5) sklearn / scipy（statistical_analysis_sklearn_impl / statistical_analysis_dl_impl）
   - sklearn 1.7.2 / scipy 1.15.3 官方文档（本机安装分发包内置 docstring，与在线文档同源）；
   - Benjamini & Hochberg 1995, JRSS-B 57:289-300, doi:10.1111/j.2517-6161.1995.tb02031.x（BH-FDR）；
   - Welch 1947, Biometrika 34:28-35, doi:10.1093/biomet/34.1-2.28；Mann & Whitney 1947,
     Ann. Math. Statist. 18:50-60, doi:10.1214/aoms/1177730491；
   - Wold et al. 1993（3D QSAR 章节）/ Tenenhaus 1998（VIP 定义，sklearn 官方不提供 VIP 实现）；
   - Breiman 2001, Machine Learning 45(1):5-32, doi:10.1023/A:1010933404324；
     Friedman 2001, Ann. Statist. 29(5):1189-1232, doi:10.1214/aos/1013203451。

对齐口径：R 官方路径优先（mixomics / ropls / MetaboAnalystR），Rscript/依赖不可用时回退 Python 算法
近似实现，并在 summary 与注释中如实标注差异（与 step7 同模式）。
"""
import json
import os
import re
import subprocess
import tempfile
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats as sp_stats
from sklearn.cross_decomposition import PLSRegression
from sklearn.decomposition import PCA
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, confusion_matrix, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.preprocessing import LabelEncoder

from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.tools._shared import _get_rscript, _r_libpaths_prefix, _resolve_r_libs


def statistical_analysis_mixomics_impl(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    scale_method: str = "autoscale",
    top_n_heatmap: int = 50,
    seed: int = 123,
    # differential metabolite thresholds
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    transform_method: str = "log2p1",
    center: bool = True,
    pca_sample_scope: str = "sample",
    group_mapping: dict | str | None = None,
    vip_strict: bool = False,
    n_permutations: int = 0,
    cv_folds: int = 5,
    cv_repeats: int = 10,

):
    """mixOmics 统计分析（R 官方路径优先，依赖不可用时回退 Python 近似）。

    官方出处：Rohart et al. 2017, PLoS Comput Biol 13(11):e1005752（DOI 10.1371/journal.pcbi.1005752）；
    官网 https://mixomics.org ；实际运行时版本写入 mixomics_runtime_info.txt 与 sessionInfo.txt。
    解释方差字段按运行版本兼容：新式 prop_expl_var$X，旧版 6.3.2 的 PCA explained_variance
    向量 / PLS-DA explained_variance$X（见 resolve_expl_var）。

    R 路径（首选）：
    - pca()/plsda()/vip()/predict()/plotIndiv() 均为官方 API；交叉验证为**同后端**
      `plsda(fold内训练) + predict(model, newdata)$predict[,,h]`，不使用 sklearn 代替 R 验证；
    - 数据在外部按 transform_method + scale_method 处理后显式传 scale=FALSE；mixOmics
      的 PLS/PLS-DA **总是**在模型内部中心化（center 无开关），因此 center=False 直接拒绝，
      而不是假装支持（见下方参数校验）；
    - VIP 采用官方累积语义：每列 = 累积到该分量的 VIP，最后一列 = 累积全部 ncomp 分量；
      阈值比较符由 vip_strict 控制（默认 >=，复现分支用严格 >）。
    - 监督模型硬排除 QC/blank：只使用 Role=="sample" 的生物样本，且使用 group_mapping
      得到分析分组；原始 Group 等级在角色视图与分析分组映射中完整保留。
    Rscript 缺失或 mixOmics 缺包 quit(20) 时回退 `_mixomics_python_fallback`；
    其他 R 脚本失败直接抛出，回退 summary 明确标注 Python 近似及其差异。

    输出口径（不宣称与商业 SIMCA 等价）：
    - `vip_scores.csv` / `vip_scores_matrix.csv`：最终累积 VIP 与逐分量累积矩阵；
    - `vip_selected_features.csv`：**VIP-only** 口径（仅 VIP 条件）；
    - `differential_feature_table.csv`：全量统计（不叠加 VIP 条件）；
    - `differential_metabolites.csv`（两组）/`statistical_analysis_mixomics_differential.csv`（多组）：
      **联合筛选**口径（显著 AND VIP 条件），允许合法零命中（仅表头），不静默填 0；
    - `plsda_metrics.csv` / `plsda_cv_results.txt` / `plsda_permutation.csv` /
      `plsda_validation_audit.txt`：R²Y、折外 Q²、逐分量分类误差、置换 p 值与
      seed/折/Y 编码（one-hot 指示矩阵）/训练折内预处理/指标定义的审计信息。

    Parameters
    ----------
    input_dir : str
        Path to the input directory containing the feature table after filtering and imputation.
    output_dir : str
        Directory to save the statistical analysis results.
    transform_method : str
        "log2p1"（默认）或 "none"。
    center : bool
        仅 True 受支持；False 会显式报错并解释 mixOmics 内部强制中心化。
    pca_sample_scope : str
        "sample"（默认，仅生物样本）或 "sample_qc"（生物样本 + QC）。blank 永不进入。
    group_mapping : dict | str | None
        原始等级 -> 分析分组映射（dict 或 JSON 字符串）。未映射等级保持原标签；
        原始等级仍完整保留在分组映射文件中。
    vip_strict : bool
        True 时 VIP 条件使用严格 `>`，False（默认/旧行为）使用 `>=`。
    n_permutations : int
        置换检验次数；默认 0 保持旧成本，复现分支显式传 200。
    cv_folds, cv_repeats : int
        同后端 Mfold 交叉验证的折数与重复次数（默认 5 / 10）。

    Input feature table format:
    feature_id,mz,rt_med,sample1,sample2,...

    metadata.csv format:
    Sample,Group[,<role column such as sampletype>]
    """

    print("\nPerforming statistical analysis using mixOmics...")

    os.makedirs(output_dir, exist_ok=True)

    from src.tools._artifact_resolve import (
        supervised_design_ok,
        write_design_note,
    )

    if scale_method not in {"autoscale", "none"}:
        raise ValueError("scale_method must be 'autoscale' or 'none'")
    if transform_method not in _TRANSFORM_METHODS:
        raise ValueError("transform_method must be 'log2p1' or 'none'")
    if not center:
        raise ValueError(
            "center=False 不被支持：mixOmics 的 plsda()/pca() 在模型内部始终中心化（center 无开关），"
            "因此无法关闭中心化。请传 center=True，并用 scale_method 控制离散度；"
            "Python 回退仅是近似实现，不是 SIMCA 等价后端。"
        )
    if pca_sample_scope not in _PCA_SCOPES:
        raise ValueError("pca_sample_scope must be 'sample' or 'sample_qc'")
    if int(n_permutations) < 0:
        raise ValueError("n_permutations must be >= 0")
    if int(cv_folds) < 2:
        raise ValueError("cv_folds must be >= 2")
    if int(cv_repeats) < 1:
        raise ValueError("cv_repeats must be >= 1")

    table_csv, supervised_metadata_csv = _write_statistical_input_views(
        input_dir, metadata_csv, output_dir
    )
    role_metadata_csv, group_map_csv, role_frame, group_map, role_present = (
        _write_mixomics_role_inputs(input_dir, metadata_csv, output_dir, group_mapping)
    )
    print(f"  [handoff] mixOmics 特征表: {table_csv}")
    print(f"  [handoff] mixOmics 角色元数据: {role_metadata_csv}（角色列={'有' if role_present else '无'}）")
    try:
        from src.tools._artifact_resolve import copy_spectra_into, run_search_roots

        copy_spectra_into(
            output_dir,
            input_dir,
            extra_roots=[str(p) for p in run_search_roots(input_dir)],
        )
    except Exception:
        pass
    supervised_ok, design = supervised_design_ok(table_csv, supervised_metadata_csv)
    write_design_note(output_dir, design)
    if not supervised_ok:
        print(f"  [handoff] 跳过 PLS-DA/VIP/差异代谢物: {design.get('reason')}")
    run_supervised_r = "TRUE" if supervised_ok else "FALSE"

    r_script = f"""
# ============================= packages =============================
# 官方出处：Rohart et al. 2017 PLoS Comput Biol 13(11):e1005752; https://mixomics.org
# 配置/仓库内已存在的 R 库优先；缺包时 quit(status=20) → 外层回退 Python 近似。
{_r_libpaths_prefix()}
options(rgl.useNULL = TRUE)
if (!requireNamespace("mixOmics", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(mixOmics))
library(readr)
library(dplyr)
library(tibble)
library(ggplot2)
library(pheatmap)


# ============================= explained-variance compatibility =============================
# 字段随版本变化：新式对象 PCA/PLS-DA 均为 prop_expl_var$X；旧版 6.3.2 中 PCA 为
# explained_variance（数值向量）、PLS-DA 为 explained_variance$X。首选字段非空即权威：
# 长度/有限性/取值范围不符实际模型分量数时 stop()，不用其他字段掩盖损坏对象。
resolve_expl_var <- function(obj, label, n_comp) {{
    field <- NULL
    values <- NULL
    # “非空”= 存在且长度 > 0；长度 0 / NULL 视为无值，按旧字段回退。
    if (is.list(obj$prop_expl_var) && length(obj$prop_expl_var$X) > 0) {{
        field <- "prop_expl_var$X"
        values <- obj$prop_expl_var$X
    }} else if (!is.null(obj$explained_variance)) {{
        old <- obj$explained_variance
        if (is.list(old) && length(old$X) > 0) {{
            field <- "explained_variance$X"
            values <- old$X
        }} else {{
            field <- "explained_variance"
            values <- old
        }}
    }}
    if (is.null(field)) {{
        stop(paste0(label, " 对象缺少解释方差字段 (prop_expl_var$X / explained_variance)"))
    }}
    vals <- suppressWarnings(as.numeric(values))
    if (length(vals) == 0 || all(is.na(vals))) {{
        stop(paste0(label, " 解释方差字段 ", field, " 为空或全为 NA"))
    }}
    if (length(vals) != n_comp) {{
        stop(paste0(label, " 解释方差字段 ", field, " 长度 ", length(vals),
                    " 与模型分量数 ", n_comp, " 不一致"))
    }}
    if (any(!is.finite(vals))) {{
        stop(paste0(label, " 解释方差字段 ", field, " 含非有限值"))
    }}
    if (any(vals < -1e-8) || any(vals > 1 + 1e-8)) {{
        stop(paste0(label, " 解释方差字段 ", field, " 超出 [0,1]"))
    }}
    list(field = field, values = vals)
}}


# ============================= parameters =============================
input_csv <- "{str(table_csv).replace(os.sep, '/')}"
metadata_roles_csv <- "{role_metadata_csv.replace(os.sep, '/')}"
group_map_csv <- "{group_map_csv.replace(os.sep, '/')}"
outdir <- "{output_dir.replace(os.sep, '/')}"

ncomp_pca <- {ncomp_pca}
ncomp_plsda <- {ncomp_plsda}

scale_method <- "{scale_method}"
transform_method <- "{transform_method}"
pca_sample_scope <- "{pca_sample_scope}"
top_n_heatmap <- {top_n_heatmap}

seed <- {seed}
vip_strict <- {str(bool(vip_strict)).upper()}
n_permutations <- {int(n_permutations)}
cv_folds <- {int(cv_folds)}
cv_repeats <- {int(cv_repeats)}

vip_threshold <- {vip_threshold}
pvalue_threshold <- {pvalue_threshold}
padj_threshold <- {padj_threshold}
log2fc_threshold <- {log2fc_threshold}
use_fdr <- {str(use_fdr).upper()}

dir.create(outdir, showWarnings = FALSE, recursive = TRUE)

# 真实运行时 provenance：R/mixOmics 版本与库路径（不写死版本号）。
writeLines(
    c(
        "backend=R/mixOmics",
        paste0("R_version=", R.version.string),
        paste0("mixOmics_version=", as.character(packageVersion("mixOmics"))),
        paste0("mixOmics_path=", find.package("mixOmics")),
        paste0("libPaths=", paste(.libPaths(), collapse = "|"))
    ),
    file.path(outdir, "mixomics_runtime_info.txt")
)


# ============================= read data =============================
feature_df <- read_csv(
    input_csv,
    col_types = cols(feature_id = col_character()),
    show_col_types = FALSE
)

metadata <- read_csv(
    metadata_roles_csv,
    col_types = cols(Sample = col_character(), Group = col_character(), Role = col_character()),
    show_col_types = FALSE
)

# Python supplied canonical sample names and role annotations without changing source files.
metadata$Sample <- as.character(metadata$Sample)
metadata$Group <- as.character(metadata$Group)
metadata$Role <- tolower(trimws(as.character(metadata$Role)))


# ============================= parameter check =============================
if (!scale_method %in% c("autoscale", "none")) {{
    stop("scale_method must be 'autoscale' or 'none'")
}}
if (!transform_method %in% c("log2p1", "none")) {{
    stop("transform_method must be 'log2p1' or 'none'")
}}
if (!pca_sample_scope %in% c("sample", "sample_qc")) {{
    stop("pca_sample_scope must be 'sample' or 'sample_qc'")
}}

if (!all(c("Sample", "Group", "Role") %in% colnames(metadata))) {{
    stop("role metadata must contain Sample, Group and Role columns")
}}


# ============================= sample columns =============================
sample_cols <- setdiff(
    colnames(feature_df),
    c("feature_id", "mz", "rt_med")
)

if (length(sample_cols) == 0) {{
    stop("No sample columns found.")
}}


# ============================= construct matrix =============================
X <- feature_df %>%
    dplyr::select(
        mz,
        rt_med,
        dplyr::all_of(sample_cols)
    ) %>%
    as.matrix()

colnames(X)[1] <- "mz"
colnames(X)[2] <- "rt"


# ============================= align metadata =============================
metadata <- metadata %>%
    dplyr::filter(Sample %in% sample_cols)

if (nrow(metadata) == 0) {{
    stop("No matched samples between metadata and feature table")
}}

sample_cols <- metadata$Sample


# ============================= analysis group mapping =============================
# 原始 Group 保留在 metadata$Group；分析分组 = group_map(Group)（未映射等级保持原标签）。
gmap <- read_csv(group_map_csv, col_types = cols(Group = col_character(),
                                                  AnalysisGroup = col_character()),
                 show_col_types = FALSE)
metadata <- metadata %>% dplyr::left_join(gmap, by = "Group")
metadata$AnalysisGroup <- ifelse(is.na(metadata$AnalysisGroup), metadata$Group,
                                 metadata$AnalysisGroup)
if (any(is.na(metadata$AnalysisGroup) | !nzchar(metadata$AnalysisGroup))) {{
    stop("analysis group mapping produced empty labels")
}}


# ============================= remove zero variance =============================
keep <- apply(
    X[, 3:ncol(X)],
    1,
    function(v) sd(v, na.rm = TRUE) > 0
)

if (!any(keep)) {{
    stop("All features have zero variance")
}}

X <- X[keep, , drop = FALSE]
feature_df <- feature_df[keep, , drop = FALSE]


# ============================= transform =============================
if (transform_method == "log2p1") {{
    X[, 3:ncol(X)] <- log2(X[, 3:ncol(X)] + 1)
}} else if (transform_method != "none") {{
    stop("transform_method must be 'log2p1' or 'none'")
}}
X_log <- X


# ============================= role scopes (QC/blank 分离) =============================
# 原始 Group 全量保留；分析分组来自可配置 group_map。
# 监督模型只允许 Role=='sample' 生物样本；QC 仅在显式 pca_sample_scope='sample_qc' 时进入 PCA；
# blank 永不进入任何模型。
bio_samples_all <- metadata$Sample[metadata$Role == "sample"]
qc_samples_all <- metadata$Sample[metadata$Role == "qc"]
qc_samples <- intersect(sample_cols, qc_samples_all)
blank_samples_all <- metadata$Sample[metadata$Role == "blank"]
blank_samples <- intersect(sample_cols, blank_samples_all)
if (length(bio_samples_all) == 0) {{
    stop("metadata 中没有 Role=='sample' 的生物样本")
}}
if (pca_sample_scope == "sample") {{
    pca_samples <- bio_samples_all
}} else {{
    pca_samples <- c(bio_samples_all, qc_samples_all)
}}
pca_samples <- intersect(sample_cols, pca_samples)
bio_samples <- intersect(sample_cols, bio_samples_all)
if (length(pca_samples) < 2) stop("PCA 需要至少两个样本")
if (length(bio_samples) < 1) stop("没有生物样本可用")

Y_all <- factor(metadata$Group)
Y_pca <- factor(metadata$Group[match(pca_samples, metadata$Sample)])
# 分析分组；若分析分组 <2 或任一组 n<2，下方 run_supervised 跳过监督模型，PCA 仍保留。
Y <- factor(metadata$AnalysisGroup[match(bio_samples, metadata$Sample)])


# ============================= prepare matrices =============================
feature_matrix <- as.matrix(X[, sample_cols, drop = FALSE])
rownames(feature_matrix) <- feature_df$feature_id

# PCA 视图：在所选样本范围内拟合 autoscale（QC 参与时也只在该视图内计算）。
X_pca <- feature_matrix[, pca_samples, drop = FALSE]
if (scale_method == "autoscale") {{
    X_pca <- t(apply(X_pca, 1, scale))
}}
if (any(!is.finite(X_pca))) stop("PCA 输入含非有限值")
colnames(X_pca) <- pca_samples
rownames(X_pca) <- feature_df$feature_id
X_pca <- t(X_pca)

# 监督视图：仅生物样本；外部 autoscale（全量）+ scale=FALSE（不在模型内二次缩放）。
X_bio <- feature_matrix[, bio_samples, drop = FALSE]
if (scale_method == "autoscale") {{
    X_bio <- t(apply(X_bio, 1, scale))
}}
if (any(!is.finite(X_bio))) stop("PLS-DA 输入含非有限值")
colnames(X_bio) <- bio_samples
rownames(X_bio) <- feature_df$feature_id
X_tmp <- t(X_bio)
X_cv <- t(feature_matrix[, bio_samples, drop = FALSE])


# ============================= PCA =============================
# 官方 pca() 默认 center=TRUE、scale=FALSE；输入已在外部 autoscale（scale_method='autoscale'），
# 显式 scale=FALSE 避免对已标准化矩阵的二次缩放。官方假定输入已按平台惯例归一化
# （Rohart 2017："we assume the data sets have been normalised ..."）。
pca_res <- pca(
    X_pca,
    ncomp = min(
        ncomp_pca,
        ncol(X_pca),
        nrow(X_pca) - 1
    ),
    scale = FALSE
)

write.csv(
    pca_res$variates$X,
    file.path(outdir, "pca_scores.csv")
)

# ============================= PCA 解释方差与载荷 =============================
# 官方字段（pca help Value + 实测）：新式 prop_expl_var$X = 每分量解释方差；
# 旧版 6.3.2 为 explained_variance 数值向量；resolve_expl_var() 兼容并校验。
pca_variates <- as.matrix(pca_res$variates$X)
n_pca_comp <- ncol(pca_variates)
ev_pca <- resolve_expl_var(pca_res, "PCA", n_pca_comp)
pev <- ev_pca$values
pc_names <- paste0("PC", seq_len(n_pca_comp))
cumv <- cumsum(pev)
# PCA 自带有效 cum.var 时作一致性核对（旧版字段名逐字；新式对象可能为 NULL）。
if (!is.null(pca_res$cum.var) && length(as.numeric(pca_res$cum.var)) == n_pca_comp) {{
    cum_ref <- as.numeric(pca_res$cum.var)
    if (all(is.finite(cum_ref)) && max(abs(cum_ref - cumv)) > 1e-6) {{
        stop("PCA cum.var 与解释方差分量累加不一致")
    }}
}}
write.csv(
    data.frame(
        component = pc_names,
        explained_variance = pev,
        cumulative = cumv
    ),
    file.path(outdir, "pca_explained_variance.csv"),
    row.names = FALSE
)
pca_load <- as.data.frame(pca_res$loadings$X)
pca_load <- cbind(Feature = rownames(pca_load), pca_load)
write.csv(pca_load, file.path(outdir, "pca_loadings.csv"), row.names = FALSE)

png(
    file.path(outdir, "pca_plot.png"),
    width = 1800,
    height = 1500,
    res = 300
)

pca_plot_comps <- if (
    ncol(pca_res$variates$X) >= 2
) c(1, 2) else c(1, 1)

plotIndiv(
    pca_res,
    comp = pca_plot_comps,
    group = Y_pca,
    legend = TRUE,
    title = "PCA"
)

dev.off()


# ============================= 实验设计：单重复则不做监督模型 =============================
# PLS-DA/VIP 需要每个分析分组 n>=2。n=1 时 PCA 仍可做（无监督）。
run_supervised <- {run_supervised_r}
if (!isTRUE(run_supervised) || nlevels(Y) < 2 || min(table(Y)) < 2) {{
    writeLines(
        c(
            "supervised_models_skipped",
            "reason=min group size < 2; PCA kept, PLS-DA/VIP/differential skipped"
        ),
        file.path(outdir, "mixomics_skip_supervised.txt")
    )
    writeLines(
        capture.output(sessionInfo()),
        file.path(outdir, "sessionInfo.txt")
    )
    quit(status = 0)
}}


# ============================= PLS-DA =============================
# 官方 plsda() 默认 scale=TRUE（内部对每 block 做零均值+单位方差）；输入已外部 autoscale，
# 显式 scale=FALSE 避免官方未背书的双重标准化（官方假定输入已归一化）。
# 官方 plsda() 不按 nlevels(Y)-1 截断；成分数由调用方的 ncomp 与数据维度约束决定，
# 最优分量数由后续 perf()/tune() 评估（见 mixOmics 官方帮助与事实清单 D2）。
plsda_res <- plsda(
    X_tmp,
    Y,
    ncomp = min(
        ncomp_plsda,
        ncol(X_tmp),
        nrow(X_tmp) - 1
    ),
    scale = FALSE
)

write.csv(
    plsda_res$variates$X,
    file.path(outdir, "plsda_scores.csv")
)

# ============================= PLS-DA 解释方差与载荷 =============================
# 官方字段：新式 prop_expl_var$X；旧版 6.3.2 为 explained_variance$X；
# 官方无 cum.var 字段（仅 pca 有）——cumulative 由已验证分量比例累加。
plsda_variates <- as.matrix(plsda_res$variates$X)
n_pls_comp <- ncol(plsda_variates)
ev_pls <- resolve_expl_var(plsda_res, "PLS-DA", n_pls_comp)
pev_pls <- ev_pls$values
write.csv(
    data.frame(
        component = paste0("comp", seq_len(n_pls_comp)),
        explained_variance = pev_pls,
        cumulative = cumsum(pev_pls)
    ),
    file.path(outdir, "plsda_explained_variance.csv"),
    row.names = FALSE
)
pls_load <- as.data.frame(plsda_res$loadings$X)
pls_load <- cbind(Feature = rownames(pls_load), pls_load)
write.csv(pls_load, file.path(outdir, "plsda_loadings.csv"), row.names = FALSE)
pls_lstar <- as.data.frame(plsda_res$loadings.star[[1]])
colnames(pls_lstar) <- paste0("comp", seq_len(ncol(pls_lstar)))
pls_lstar <- cbind(Feature = rownames(pls_lstar), pls_lstar)
write.csv(pls_lstar, file.path(outdir, "plsda_loadings_star.csv"), row.names = FALSE)

png(
    file.path(outdir, "plsda_plot.png"),
    width = 1800,
    height = 1500,
    res = 300
)

plsda_plot_comps <- if (
    ncol(plsda_res$variates$X) >= 2
) c(1, 2) else c(1, 1)

plotIndiv(
    plsda_res,
    comp = plsda_plot_comps,
    group = Y,
    legend = TRUE,
    title = "PLS-DA"
)

dev.off()


# ============================= Same-backend cross validation =============================
# 同后端验证：每个训练折内用 plsda() 拟合，测试折用
#   predict(model, newdata)$predict[,,h]
# 取折外（OOF）预测；**不使用 sklearn 或任何异后端模型冒充 R/mixOmics 验证**。
# 预处理（autoscale）只在训练折内拟合再应用到测试折；特征集合固定（折内不做特征筛选，
# 该边界写入 plsda_validation_audit.txt）。Y 编码为 one-hot 指示矩阵 model.matrix(~ Y - 1)。
levels_y <- levels(Y)
K <- length(levels_y)
n <- nrow(X_tmp)
n_comp <- min(ncomp_plsda, ncol(X_tmp), n - 1)
if (n_comp < 1) stop("PLS-DA 分量数为 0")

Yind <- model.matrix(~ Y - 1)
colnames(Yind) <- levels_y
sst_ref <- sum((Yind - matrix(colMeans(Yind), nrow = n, ncol = K, byrow = TRUE))^2)

nfolds <- min(cv_folds, min(table(Y)))
if (nfolds < 2) stop("每组至少 2 个样本才能做分层交叉验证")

# 固定折划分（seed 可控），并保存供置换检验复用相同划分。
set.seed(seed)
fold_list <- vector("list", cv_repeats)
fold_rows <- list()
for (r in seq_len(cv_repeats)) {{
    fid <- integer(n)
    for (k in seq_len(K)) {{
        idx <- which(Y == levels_y[k])
        idx <- sample(idx)
        fid[idx] <- rep(seq_len(nfolds), length.out = length(idx))
    }}
    fold_list[[r]] <- fid
    fold_rows[[length(fold_rows) + 1]] <- data.frame(
        repeat_id = r, sample = rownames(X_tmp), fold = fid,
        group = as.character(Y), stringsAsFactors = FALSE)
}}
write.csv(do.call(rbind, fold_rows),
          file.path(outdir, "plsda_cv_folds.csv"), row.names = FALSE)

# 训练折内预处理：只用训练折拟合 center/scale，再应用到训练折与测试折。
prep_fold <- function(Xtr, Xte) {{
    mu <- colMeans(Xtr)
    Xtr_c <- sweep(Xtr, 2, mu, "-")
    Xte_c <- sweep(Xte, 2, mu, "-")
    if (scale_method == "autoscale") {{
        sdv <- apply(Xtr, 2, sd)
        sdv[!is.finite(sdv) | sdv == 0] <- 1
        Xtr_c <- sweep(Xtr_c, 2, sdv, "/")
        Xte_c <- sweep(Xte_c, 2, sdv, "/")
    }}
    list(train = Xtr_c, test = Xte_c)
}}

# A permuted training fold can legitimately omit a class. mixOmics drops that
# dummy column; its prediction is the training mean (zero), not a new observation.
predict_indicators <- function(model, newdata) {{
    raw <- predict(model, newdata = newdata)$predict
    if (length(dim(raw)) != 3) stop("Unexpected mixOmics prediction dimensions")
    predicted_levels <- dimnames(raw)[[2]]
    if (is.null(predicted_levels) || any(!predicted_levels %in% levels_y))
        stop("Cannot align mixOmics predicted indicator classes")
    aligned <- array(0, dim = c(nrow(newdata), K, dim(raw)[3]),
                     dimnames = list(rownames(newdata), levels_y, NULL))
    aligned[, match(predicted_levels, levels_y), ] <- raw
    aligned
}}

run_cv <- function(Ycur, YindCur, folds) {{
    press <- numeric(n_comp)
    class_err <- matrix(0, n_comp, K)
    class_tot <- matrix(0, n_comp, K)
    err_total <- numeric(n_comp)
    tot <- 0
    pred_ind <- array(NA_real_, dim = c(n, K, n_comp))
    pred_class <- matrix(NA_character_, n, n_comp)
    for (r in seq_along(folds)) {{
        fid <- folds[[r]]
        for (f in seq_len(nfolds)) {{
            te <- which(fid == f)
            tr <- setdiff(seq_len(n), te)
            prep <- prep_fold(X_cv[tr, , drop = FALSE], X_cv[te, , drop = FALSE])
            m <- plsda(prep$train, Ycur[tr], ncomp = n_comp, scale = FALSE)
            pr <- predict_indicators(m, prep$test)
            for (h in seq_len(n_comp)) {{
                block <- matrix(pr[, , h], ncol = K, dimnames = list(NULL, levels_y))
                pred_ind[te, , h] <- block
                cls <- colnames(block)[max.col(block, ties.method = "first")]
                pred_class[te, h] <- cls
                wrong <- cls != as.character(Ycur[te])
                err_total[h] <- err_total[h] + sum(wrong)
                for (k in seq_len(K)) {{
                    sel <- as.character(Ycur[te]) == levels_y[k]
                    class_err[h, k] <- class_err[h, k] + sum(wrong[sel])
                    class_tot[h, k] <- class_tot[h, k] + sum(sel)
                }}
                press[h] <- press[h] +
                    sum((YindCur[te, , drop = FALSE] - block)^2)
            }}
            tot <- tot + length(te)
        }}
    }}
    list(press = press, sst = sst_ref * length(folds),
         err = err_total / max(tot, 1),
         ber = rowMeans(class_err / pmax(class_tot, 1)),
         pred_ind = pred_ind, pred_class = pred_class)
}}

cv_res <- run_cv(Y, Yind, fold_list)
fit_full <- predict_indicators(plsda_res, X_tmp)
r2y <- vapply(seq_len(n_comp), function(h) {{
    1 - sum((Yind - fit_full[, , h])^2) / sst_ref
}}, numeric(1))
q2 <- 1 - cv_res$press / cv_res$sst

metrics <- data.frame(
    component = paste0("comp", seq_len(n_comp)),
    R2Y = as.numeric(r2y),
    Q2 = as.numeric(q2),
    cv_overall_error = as.numeric(cv_res$err),
    cv_BER = as.numeric(cv_res$ber),
    pR2Y = NA_real_,
    pQ2 = NA_real_,
    stringsAsFactors = FALSE
)

# ============================= Permutation test (R2Y / Q2) =============================
# 置换标签后重新拟合真实同一后端，并复用**相同折划分与训练折内预处理**计算置换 Q2；
# p 值 = (1 + count(perm >= observed)) / (n_permutations + 1)。
if (n_permutations > 0) {{
    perm_r2y <- matrix(NA_real_, n_permutations, n_comp)
    perm_q2 <- matrix(NA_real_, n_permutations, n_comp)
    for (p in seq_len(n_permutations)) {{
        Yp <- Y[sample.int(n)]   # 保留 factor 等级，仅打乱标签
        Yindp <- model.matrix(~ Yp - 1)
        colnames(Yindp) <- levels_y
        sstp <- sum((Yindp - matrix(colMeans(Yindp), nrow = n, ncol = K, byrow = TRUE))^2)
        mp <- plsda(X_tmp, Yp, ncomp = n_comp, scale = FALSE)
        fitp <- predict_indicators(mp, X_tmp)
        perm_r2y[p, ] <- vapply(seq_len(n_comp), function(h) {{
            1 - sum((Yindp - fitp[, , h])^2) / sstp
        }}, numeric(1))
        pressp <- numeric(n_comp)
        for (r in seq_along(fold_list)) {{
            fid <- fold_list[[r]]
            for (f in seq_len(nfolds)) {{
                te <- which(fid == f)
                tr <- setdiff(seq_len(n), te)
                prep <- prep_fold(X_cv[tr, , drop = FALSE], X_cv[te, , drop = FALSE])
                mp2 <- plsda(prep$train, Yp[tr], ncomp = n_comp, scale = FALSE)
                prp <- predict_indicators(mp2, prep$test)
                for (h in seq_len(n_comp)) {{
                    pressp[h] <- pressp[h] +
                        sum((Yindp[te, , drop = FALSE] - prp[, , h])^2)
                }}
            }}
        }}
        perm_q2[p, ] <- 1 - pressp / (sstp * length(fold_list))
    }}
    write.csv(data.frame(
        permutation = seq_len(n_permutations),
        R2Y_last_component = perm_r2y[, n_comp],
        Q2_last_component = perm_q2[, n_comp]),
        file.path(outdir, "plsda_permutation.csv"), row.names = FALSE)
    metrics$pR2Y[n_comp] <- (1 + sum(perm_r2y[, n_comp] >= r2y[n_comp])) / (n_permutations + 1)
    metrics$pQ2[n_comp] <- (1 + sum(perm_q2[, n_comp] >= q2[n_comp])) / (n_permutations + 1)
}}

write.csv(metrics, file.path(outdir, "plsda_metrics.csv"), row.names = FALSE)

# AUC（同后端折外指示预测；component × auc_label × AUC.mean × AUC.sd）。
# 二分类输出 1 行 "<c1> vs <c2>"（正类 = level2）；多分类逐类 "X vs Other(s)"。
# score = 折外预测的该类指示值，label = one-hot 真值；AUC = Mann-Whitney U/(n1*n0)，
# 低于 0.5 时按方向取反；退化（score 全等）时记 0.5 并在审计中说明。
auc_rows <- list()
for (h in seq_len(n_comp)) {{
    block <- cv_res$pred_ind[, , h]
    ks <- if (K == 2) 2 else seq_len(K)
    for (k in ks) {{
        score <- block[, k]
        label <- Yind[, k]
        if (length(unique(score)) < 2 || length(unique(label)) < 2) {{
            auc_val <- 0.5
        }} else {{
            n1 <- sum(label == 1)
            n0 <- sum(label == 0)
            u <- suppressWarnings(as.numeric(
                wilcox.test(score[label == 1], score[label == 0])$statistic))
            auc_val <- u / (n1 * n0)
            # Keep the observed direction; do not flip AUC to make it look better.
        }}
        auc_rows[[length(auc_rows) + 1]] <- data.frame(
            component = paste0("comp", h),
            auc_label = if (K == 2) paste(levels_y[1], levels_y[2], sep = " vs ")
                        else paste0(levels_y[k], " vs Other(s)"),
            AUC.mean = auc_val,
            AUC.sd = NA_real_,
            stringsAsFactors = FALSE)
    }}
}}
write.csv(do.call(rbind, auc_rows), file.path(outdir, "plsda_auc.csv"), row.names = FALSE)

oof_df <- data.frame(
    sample = rownames(X_tmp),
    group = as.character(Y),
    stringsAsFactors = FALSE
)
for (h in seq_len(n_comp)) {{
    oof_df[[paste0("pred_comp", h)]] <- cv_res$pred_class[, h]
}}
write.csv(oof_df, file.path(outdir, "plsda_oof_predictions.csv"), row.names = FALSE)

writeLines(c(
    "Same-backend Mfold cross validation (R/mixOmics plsda + predict)",
    "backend=R/mixOmics; predict(PLSDA, newdata)$predict[,,h]",
    paste0("folds=", nfolds, "; repeats=", cv_repeats, "; seed=", seed),
    "Y_encoding=one-hot indicator matrix (model.matrix(~ Y - 1))",
    paste0("preprocessing=training-fold internal (", scale_method, ")"),
    "feature_selection=none inside CV (fixed filtered feature set; boundary disclosed)",
    "$overall_error",
    paste0("comp", seq_len(n_comp), " ", sprintf("%.6f", cv_res$err)),
    "$BER",
    paste0("comp", seq_len(n_comp), " ", sprintf("%.6f", cv_res$ber)),
    "$choice.ncomp",
    paste0("           overall=", which.min(cv_res$err), " BER=", which.min(cv_res$ber)),
    paste0("R2Y(last)=", sprintf("%.6f", r2y[n_comp]),
           " Q2(last)=", sprintf("%.6f", q2[n_comp]),
           " pR2Y=", metrics$pR2Y[n_comp], " pQ2=", metrics$pQ2[n_comp])
), file.path(outdir, "plsda_cv_results.txt"))

map_pairs <- unique(metadata[, c("Group", "AnalysisGroup")])
writeLines(c(
    "R2Y_definition=1 - SSE/SST on one-hot indicator (full-data model fitted values)",
    "Q2_definition=1 - PRESS/SST using out-of-fold predict(model, newdata)$predict[,,h]",
    paste0("cv_folds=", nfolds, "; cv_repeats=", cv_repeats, "; seed=", seed),
    paste0("n_permutations=", n_permutations),
    "permutation=label permutation with identical folds and training-fold-internal centering/scaling",
    "upstream_preprocessing=provided matrix; filtering/imputation/QC correction are not refitted inside CV",
    "validation_scope=conditional on supplied feature matrix; not an independent end-to-end predictive validation",
    "absent_training_class=predicted indicator zero (training mean); all class columns aligned by label",
    paste0("transform_method=", transform_method, "; scale_method=", scale_method),
    "center=TRUE (mixOmics forces internal centering; center=False is rejected)",
    paste0("pca_sample_scope=", pca_sample_scope),
    paste0("n_bio_samples=", length(bio_samples),
           "; n_qc_samples=", length(qc_samples),
           "; n_blank_samples=", length(blank_samples)),
    "supervised_scope=Role=='sample' only; QC/blank excluded",
    paste0("n_components=", n_comp),
    paste0("group_map=", paste(paste(map_pairs$Group, map_pairs$AnalysisGroup, sep = "->"),
                               collapse = ";")),
    "simca_equivalence=FALSE (mixOmics PLS-DA is not claimed to equal commercial SIMCA)"
), file.path(outdir, "plsda_validation_audit.txt"))


# ============================= VIP =============================
# 官方 vip()：每列 = 累积到该分量的 VIP（Σ 自分量 1 至 h），最后一列 = 累积全部 ncomp 分量；
# 官方阈值建议仅 "larger than 1"（help vip Details）。
# 原 rowMeans 多列聚合无官方出处，已按官方累积语义替换为取最后一列（列名 comp1..compH）。
vip_scores <- vip(plsda_res)

if (length(dim(vip_scores)) == 2) {{

    ncomp_used <- min(
        ncomp_plsda,
        ncol(vip_scores)
    )

    # 全 VIP 矩阵（每列 = 累积到 component h 的 VIP）另存一份，供审计
    vip_matrix <- as.data.frame(
        vip_scores[, seq_len(ncomp_used), drop = FALSE]
    )
    vip_matrix <- cbind(
        Feature = rownames(vip_matrix),
        vip_matrix
    )
    write.csv(
        vip_matrix,
        file.path(outdir, "vip_scores_matrix.csv"),
        row.names = FALSE
    )

    # 筛选依据 = 累积全部 ncomp 分量的官方 VIP（最后一列）
    vip_mean <- vip_scores[, ncomp_used]

}} else {{

    vip_mean <- vip_scores
}}

# VIP ID/长度/有限性校验（D3）：缺失或非有限 VIP 不能进入筛选或被当成合法零命中。
if (is.null(names(vip_mean)) || any(!nzchar(names(vip_mean)))) {{
    stop("VIP 缺少特征 ID")
}}
if (length(vip_mean) != nrow(feature_df)) {{
    stop("VIP 长度与特征数不一致")
}}
if (any(!is.finite(as.numeric(vip_mean)))) {{
    stop("VIP 含非有限值")
}}

vip_df <- data.frame(
    Feature = names(vip_mean),
    VIP = as.numeric(vip_mean),
    stringsAsFactors = FALSE
) %>%
    arrange(desc(VIP))

write.csv(
    vip_df,
    file.path(outdir, "vip_scores.csv"),
    row.names = FALSE
)

write.csv(
    vip_df %>% filter(VIP > 1),
    file.path(outdir, "vip_gt_1.csv"),
    row.names = FALSE
)

# VIP-only 口径：仅按 VIP 条件（严格符由 vip_strict 控制），与联合筛选分开输出。
if (vip_strict) {{
    vip_selected <- vip_df %>% filter(VIP > vip_threshold)
}} else {{
    vip_selected <- vip_df %>% filter(VIP >= vip_threshold)
}}
write.csv(
    vip_selected,
    file.path(outdir, "vip_selected_features.csv"),
    row.names = FALSE
)


# ============================= Volcano =============================
# 差异筛选三条件组合（VIP≥1 & |log2FC|≥阈值 & p/padj<0.05）为项目/行业约定：
# mixOmics 官方仅建议 VIP>1（论文只定义最优模型性能=最低 ER/BER），无官方出处，沿用行业惯例。
volcano_df <- NULL

if (nlevels(Y) == 2) {{

    idx1 <- which(Y == levels(Y)[1])
    idx2 <- which(Y == levels(Y)[2])

    # 差异统计只使用生物样本（QC/blank 已排除），与 Y 顺序一一对应。
    effect_matrix <- t(as.matrix(X_log[, bio_samples, drop = FALSE]))
    colnames(effect_matrix) <- feature_df$feature_id
    mean1 <- colMeans(
        effect_matrix[idx1, , drop = FALSE],
        na.rm = TRUE
    )

    mean2 <- colMeans(
        effect_matrix[idx2, , drop = FALSE],
        na.rm = TRUE
    )

    log2FC <- mean2 - mean1

    pvalues <- apply(
        X_tmp,
        2,
        function(v) {{
            tryCatch(
                t.test(
                    v[idx1],
                    v[idx2]
                )$p.value,
                error = function(e) NA_real_
            )
        }}
    )

    volcano_df <- data.frame(
        Feature = colnames(X_tmp),
        log2FC = log2FC,
        pvalue = pvalues,
        padj = p.adjust(
            pvalues,
            method = "fdr"
        ),
        neglog10p = -log10(pvalues),
        stringsAsFactors = FALSE
    )

    if (use_fdr) {{
        volcano_df$Significant <- with(
            volcano_df,
            !is.na(padj) &
            padj < padj_threshold &
            abs(log2FC) >= log2fc_threshold
        )
    }} else {{
        volcano_df$Significant <- with(
            volcano_df,
            !is.na(pvalue) &
            pvalue < pvalue_threshold &
            abs(log2FC) >= log2fc_threshold
        )
    }}

    write.csv(
        volcano_df,
        file.path(outdir, "volcano_results.csv"),
        row.names = FALSE
    )

    p <- ggplot(
        volcano_df,
        aes(
            x = log2FC,
            y = neglog10p,
            color = Significant
        )
    ) +
        geom_point(size = 1.5) +
        geom_vline(
            xintercept = c(
                -log2fc_threshold,
                log2fc_threshold
            ),
            linetype = 2
        ) +
        geom_hline(
            yintercept = -log10(pvalue_threshold),
            linetype = 2
        ) +
        theme_bw() +
        ggtitle("Volcano Plot")

    ggsave(
        file.path(outdir, "volcano_plot.png"),
        p,
        width = 6,
        height = 5,
        dpi = 300
    )


    # ============================= Differential Metabolites =============================
    diff_df <- volcano_df %>%
        left_join(
            vip_df,
            by = c("Feature" = "Feature")
        )

    feature_info <- data.frame(
        Feature = feature_df$feature_id,
        mz = feature_df$mz,
        rt = feature_df$rt_med,
        stringsAsFactors = FALSE
    )

    diff_df <- diff_df %>%
        left_join(
            feature_info,
            by = "Feature"
        )

    # VIP 条件比较符由 vip_strict 控制（默认 >=，复现分支严格 >）；与显著条件联合筛选。
    if (vip_strict) {{
        diff_df$vip_ok <- diff_df$VIP > vip_threshold
    }} else {{
        diff_df$vip_ok <- diff_df$VIP >= vip_threshold
    }}

    if (use_fdr) {{

        diff_metabolites <- diff_df %>%
            filter(
                vip_ok,
                abs(log2FC) >= log2fc_threshold,
                padj < padj_threshold
            )

    }} else {{

        diff_metabolites <- diff_df %>%
            filter(
                vip_ok,
                abs(log2FC) >= log2fc_threshold,
                pvalue < pvalue_threshold
            )
    }}

    diff_metabolites <- diff_metabolites %>%
        arrange(
            padj,
            desc(VIP),
            desc(abs(log2FC))
        )

    write.csv(
        diff_metabolites,
        file.path(
            outdir,
            "differential_metabolites.csv"
        ),
        row.names = FALSE
    )

    diff_up <- diff_metabolites %>%
        filter(log2FC > 0)

    diff_down <- diff_metabolites %>%
        filter(log2FC < 0)

    write.csv(
        diff_up,
        file.path(
            outdir,
            "differential_metabolites_up.csv"
        ),
        row.names = FALSE
    )

    write.csv(
        diff_down,
        file.path(
            outdir,
            "differential_metabolites_down.csv"
        ),
        row.names = FALSE
    )

    writeLines(
        paste0(
            "Differential metabolites: ",
            nrow(diff_metabolites)
        ),
        file.path(
            outdir,
            "differential_summary.txt"
        )
    )
}}


# ============================= Heatmap =============================
n_top <- min(
    top_n_heatmap,
    nrow(vip_df)
)

if (n_top > 0) {{

    top_features <- vip_df$Feature[
        seq_len(n_top)
    ]

    heatmap_matrix <- X_tmp[
        ,
        top_features,
        drop = FALSE
    ]

    heatmap_matrix <- t(heatmap_matrix)

    annotation_col <- data.frame(
        Group = Y
    )

    rownames(annotation_col) <- rownames(X_tmp)

    png(
        file.path(
            outdir,
            "heatmap_top_vip.png"
        ),
        width = 2400,
        height = 1800,
        res = 300
    )

    pheatmap(
        heatmap_matrix,
        annotation_col = annotation_col,
        scale = "none",
        show_rownames = TRUE,
        show_colnames = FALSE,
        fontsize_row = 8
    )

    dev.off()
    write.csv(
        heatmap_matrix,
        file.path(outdir, "heatmap_top_vip_matrix.csv")
    )
}}


# ============================= Session Info =============================
writeLines(
    capture.output(sessionInfo()),
    file.path(outdir, "sessionInfo.txt")
)
"""

    with open(os.path.join(output_dir, "mixomics_analysis.R"), "w", encoding="utf-8") as script_file:
        script_file.write(r_script)
    if _run_r_script(r_script):
        n_groups = None
        if supervised_ok:
            n_groups = _write_mixomics_differential_table(
                input_dir, metadata_csv, output_dir, vip_threshold,
                pvalue_threshold, padj_threshold, log2fc_threshold, use_fdr,
                transform_method=transform_method,
                group_mapping=group_mapping,
                vip_strict=vip_strict,
            )
        _validate_mixomics_outputs(
            output_dir, supervised_ok, n_groups, vip_threshold,
            pca_sample_scope=pca_sample_scope, vip_strict=vip_strict,
        )
        print("[mixomics] R 官方路径完成（真实运行时版本见 mixomics_runtime_info.txt / sessionInfo.txt）。")
        return None

    print("[mixomics] Rscript/mixOmics 依赖不可用，回退 Python 近似实现（输出同文件名、同结构）。")
    _mixomics_python_fallback(
        input_dir, metadata_csv, output_dir,
        ncomp_pca, ncomp_plsda, scale_method, top_n_heatmap,
        vip_threshold, pvalue_threshold, padj_threshold,
        log2fc_threshold, use_fdr, seed,
        transform_method=transform_method,
        group_mapping=group_mapping,
        vip_strict=vip_strict,
        pca_sample_scope=pca_sample_scope,
        n_permutations=n_permutations,
        cv_folds=cv_folds,
        cv_repeats=cv_repeats,
    )
    n_groups = None
    if supervised_ok:
        n_groups = _write_mixomics_differential_table(
            input_dir, metadata_csv, output_dir, vip_threshold,
            pvalue_threshold, padj_threshold, log2fc_threshold, use_fdr,
            transform_method=transform_method,
            group_mapping=group_mapping,
            vip_strict=vip_strict,
        )
    _validate_mixomics_outputs(
        output_dir, supervised_ok, n_groups, vip_threshold,
        pca_sample_scope=pca_sample_scope, vip_strict=vip_strict,
    )
    return None


# =====================================================================
# 共享辅助函数（metaX / sklearn / DL 三个 Python 实现共用）
# =====================================================================

_FEATURE_ID = "feature_id"
_MZ = "mz"
_RT = "rt_med"
_META_COLS = (_FEATURE_ID, _MZ, _RT)

# D1 受控产物：全量统计表与按设计生成的筛选子集（两组=既有原生表；多组=明确新名）。
_MIXOMICS_FULL_TABLE = "differential_feature_table.csv"
_MIXOMICS_MULTIGROUP_SUBSET = "statistical_analysis_mixomics_differential.csv"
# 参数化联合筛选（significant AND VIP>=vip_threshold）的真实表达矩阵：
# 宽矩阵，行=选中的 feature_id（索引名 feature_id），列=生物样本，值=log2(x+1)。
_MIXOMICS_HEATMAP_DIFFERENTIAL_MATRIX = "heatmap_differential_matrix.csv"
_MIXOMICS_HEATMAP_TRANSFORM = "log2(x+1)"
_MIXOMICS_FULL_COLUMNS = [
    _FEATURE_ID, _MZ, _RT, "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
]
_MIXOMICS_EV_COLUMNS = ["component", "explained_variance", "cumulative"]


def _strip_ext(name):
    """仅去掉已知质谱文件后缀，保留样本名中的点号。"""
    return sample_name(name)


def _load_feature_table(input_dir, input_type="feature_table", matrix_schema=None, metadata_csv=None):
    """读取特征表 CSV（feature_id,mz,rt_med,<samples>）。

    兼容 XCMS feature_table.csv、CAMERA feature_table_filtered.csv、
    kNN feature_table_filtered_imputed.csv；不要读 feature_values_into.csv。
    """
    if input_type == "quantitative_matrix":
        from src.quantitative_matrix import resolve_quantitative_matrix
        df, sample_cols, details = resolve_quantitative_matrix(
            input_dir, matrix_schema=matrix_schema, metadata_path=metadata_csv)
        df.attrs["sample_columns"] = sample_cols
        df.attrs["matrix_details"] = details
        return df
    if input_type != "feature_table":
        raise ValueError("input_type must be feature_table or quantitative_matrix")
    from src.tools._artifact_resolve import resolve_feature_table_csv

    path = input_dir if os.path.isfile(input_dir) else resolve_feature_table_csv(input_dir)
    raw = read_table(path)
    if raw.shape[1] < 4:
        raise ValueError("特征表列数过少: 至少需要 feature_id, mz, rt_med 和 1 个样本列")
    df, sample_cols = normalize_feature_table(raw)
    df.attrs["sample_columns"] = sample_cols
    return df


def _load_metadata(metadata_csv):
    """读取 metadata_csv（Sample,Group），列名大小写不敏感。"""
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
    meta = read_table(metadata_csv)
    col_map = {str(c).strip().lower(): str(c) for c in meta.columns}
    for req in ("sample", "group"):
        if req not in col_map:
            raise ValueError(f"metadata 必须含 {req} 列，实际列: {list(meta.columns)}")
    meta = meta.rename(columns={col_map["sample"]: "Sample", col_map["group"]: "Group"})
    role_col = next((col_map[c] for c in ("sampletype", "sample_type", "role", "type") if c in col_map), None)
    if role_col is not None:
        controls = meta[role_col].astype(str).str.strip().str.lower().isin(
            {"qc", "quality control", "pool", "blank", "solvent"}
        )
        meta = meta.loc[~controls].copy()
    meta = meta[["Sample", "Group"]].dropna()
    meta = meta.loc[~meta.Group.astype(str).str.strip().str.casefold().isin({"bk", "qc"})].copy()
    return meta


# =====================================================================
# mixOmics 设计控制：样本角色（QC/blank 与生物样本分离）、分析分组映射、
# 变换/缩放/中心化开关、严格比较符。QC 只允许进入显式指定的 PCA 视图，
# 监督模型硬排除 QC/blank；原始等级与分析分组同时保留。
# =====================================================================

_TRANSFORM_METHODS = {"log2p1": "log2(x+1)", "none": "none"}
_PCA_SCOPES = {"sample", "sample_qc"}
_ROLE_ALIASES = ("sampletype", "sample_type", "role", "type", "class")


def _normalize_role(value) -> str:
    """把自由文本样本类型规范为 sample / qc / blank（未知值原样返回）。"""
    from src.tool_capabilities import normalize_statistical_role
    return normalize_statistical_role(value)


def _load_metadata_roles(metadata_csv):
    """读取 metadata 并**保留** QC/blank 行，返回 (Sample/Group/Role frame, 是否有角色列)。

    与 `_load_metadata` 不同：本函数不做角色过滤，监督/无监督各自按角色取子集。
    缺少角色列时所有行记为 "sample"（保持旧行为）。
    """
    if not os.path.isfile(metadata_csv):
        raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
    meta = read_table(metadata_csv)
    col_map = {str(c).strip().lower(): str(c) for c in meta.columns}
    for req in ("sample", "group"):
        if req not in col_map:
            raise ValueError(f"metadata 必须含 {req} 列，实际列: {list(meta.columns)}")
    role_col = next((col_map[c] for c in _ROLE_ALIASES if c in col_map), None)
    out = pd.DataFrame({
        "Sample": meta[col_map["sample"]].map(sample_name),
        "Group": meta[col_map["group"]].astype(str),
    })
    from src.tool_capabilities import statistical_role
    raw_roles = meta[role_col] if role_col is not None else ["sample"] * len(out)
    out["Role"] = [statistical_role(value, group) for value, group in zip(raw_roles, out["Group"])]
    out = out.dropna(subset=["Sample", "Group"])
    if out["Sample"].duplicated().any():
        raise ValueError("metadata 包含重复样本名")
    return out, role_col is not None


def _parse_group_mapping(group_mapping, groups) -> dict:
    """解析分析分组映射（原始等级 -> 分析分组），未映射等级保持原标签。

    接受 dict / JSON 字符串 / None。映射不得引用数据中不存在的组，也不得映射为空标签。
    """
    from src.tool_capabilities import parse_group_mapping
    return parse_group_mapping(group_mapping, np.unique(np.asarray(groups, dtype=object)))


def _apply_transform(X, transform_method):
    """按 transform_method 变换特征×样本矩阵；当前支持 log2(x+1) 与不变换。"""
    if transform_method not in _TRANSFORM_METHODS:
        raise ValueError("transform_method must be 'log2p1' or 'none'")
    X = np.asarray(X, dtype=float)
    if transform_method == "log2p1":
        return np.log2(X + 1.0)
    return X


def _write_mixomics_role_inputs(input_dir, metadata_csv, output_dir, group_mapping):
    """写角色感知输入视图（含 QC/blank）与分析分组映射，不改动上游文件。

    返回 (role_metadata_csv, group_map_csv, role_frame, group_map, role_present)。
    """
    df = _load_feature_table(input_dir)
    sample_cols = [sample_name(c) for c in df.attrs["sample_columns"]]
    role_frame, role_present = _load_metadata_roles(metadata_csv)
    role_frame = role_frame[role_frame["Sample"].isin(sample_cols)].copy()
    if role_frame.empty:
        raise ValueError("metadata 与特征表样本无法匹配")
    canonical_dir = os.path.join(output_dir, "_canonical_inputs")
    os.makedirs(canonical_dir, exist_ok=True)
    roles_path = os.path.join(canonical_dir, "statistical_input_metadata_roles.csv")
    role_frame[["Sample", "Group", "Role"]].to_csv(roles_path, index=False)
    mapping = _parse_group_mapping(group_mapping, role_frame["Group"].astype(str))
    map_path = os.path.join(canonical_dir, "statistical_input_group_map.csv")
    pd.DataFrame({
        "Group": list(mapping.keys()),
        "AnalysisGroup": list(mapping.values()),
    }).to_csv(map_path, index=False)
    return roles_path, map_path, role_frame, mapping, role_present


def _prepare_mixomics_data(input_dir, metadata_csv, output_dir, transform_method,
                           group_mapping, pca_sample_scope):
    """mixOmics 专用数据准备：角色感知、分组映射、变换。

    返回 dict：X（特征×样本，已变换/去零方差）、sample_names、original_groups、
    analysis_groups、roles、feature_info、group_map、pca_mask（PCA 允许的样本）、
    roles_path、group_map_csv。
    """
    if pca_sample_scope not in _PCA_SCOPES:
        raise ValueError("pca_sample_scope must be 'sample' or 'sample_qc'")
    df = _load_feature_table(input_dir)
    raw_sample_cols = list(df.attrs["sample_columns"])
    roles_path, group_map_csv, role_frame, group_map, _ = _write_mixomics_role_inputs(
        input_dir, metadata_csv, output_dir, group_mapping
    )
    role_by_sample = {
        str(s): (str(r), str(g))
        for s, r, g in zip(role_frame["Sample"], role_frame["Role"], role_frame["Group"])
    }
    kept, roles, original = [], [], []
    for column in raw_sample_cols:
        key = sample_name(column)
        if key in role_by_sample:
            kept.append(column)
            role, group = role_by_sample[key]
            roles.append(role)
            original.append(group)
    if not kept:
        raise ValueError("metadata 与特征表样本无法匹配")

    X_raw = df[kept].to_numpy(dtype=float)
    if not np.isfinite(X_raw).all():
        raise ValueError("mixOmics 输入含缺失或非有限值；需明确处理，不能静默填零")
    feature_info = pd.DataFrame({
        _FEATURE_ID: df[_FEATURE_ID].astype(str),
        _MZ: df[_MZ] if _MZ in df.columns else np.nan,
        _RT: df[_RT] if _RT in df.columns else np.nan,
    })
    keep = np.nanvar(X_raw, axis=1) > 0
    if not keep.any():
        raise ValueError("所有特征均为零方差")
    X_raw = X_raw[keep]
    feature_info = feature_info[keep].reset_index(drop=True)

    X = _apply_transform(X_raw, transform_method)
    original = np.asarray(original, dtype=object)
    roles = np.asarray(roles, dtype=object)
    analysis = np.asarray([group_map.get(str(g), str(g)) for g in original], dtype=object)
    pca_mask = roles == "sample"
    if pca_sample_scope == "sample_qc":
        pca_mask = np.isin(roles, ["sample", "qc"])
    return {
        "X": X,
        "sample_names": [str(c) for c in kept],
        "original_groups": original,
        "analysis_groups": analysis,
        "roles": roles,
        "feature_info": feature_info,
        "group_map": group_map,
        "pca_mask": pca_mask,
        "roles_path": roles_path,
        "group_map_csv": group_map_csv,
    }


def _write_statistical_input_views(input_dir, metadata_csv, output_dir, input_type="feature_table", matrix_schema=None,
                                   biological_only=False, comparison_groups=None):
    """Write canonical R inputs without modifying the producer or user metadata."""
    df = _load_feature_table(input_dir, input_type, matrix_schema, metadata_csv)
    sample_cols = df.attrs["sample_columns"]
    if biological_only:
        metadata, _ = _load_metadata_roles(metadata_csv)
        metadata = metadata.loc[metadata.Role == "sample", ["Sample", "Group"]].copy()
    else:
        metadata = _load_metadata(metadata_csv)
    if comparison_groups is not None:
        from src.tool_capabilities import select_comparison_groups
        select_comparison_groups(metadata.Group.tolist(), comparison_groups)
        metadata = metadata.loc[metadata.Group.isin(comparison_groups)].copy()
        sample_cols = [c for c in sample_cols if sample_name(c) in set(metadata.Sample)]
    metadata["Sample"] = metadata["Sample"].map(sample_name)
    if metadata["Sample"].duplicated().any():
        raise ValueError("metadata 包含重复样本名")
    canonical_dir = os.path.join(output_dir, "_canonical_inputs")
    os.makedirs(canonical_dir, exist_ok=True)
    table_path = os.path.join(canonical_dir, "statistical_input_features.csv")
    metadata_path = os.path.join(canonical_dir, "statistical_input_metadata.csv")
    df[[c for c in ("feature_id", "mz", "rt_med") if c in df] + sample_cols].to_csv(table_path, index=False)
    metadata.to_csv(metadata_path, index=False)
    return table_path, metadata_path


def _resolve_group_col(meta: pd.DataFrame) -> str | None:
    """Return the normalized group column when present."""
    for column in meta.columns:
        if str(column).strip().lower() == "group":
            return column
    return None


def _prepare_data(input_dir, metadata_csv):
    """读取并对齐特征表与元数据，返回 (X, group_series, feature_info)。

    X           : np.ndarray，行=特征（已去零方差），列=样本，值=log2(x+1)
    group_series: pd.Series，与 X 的列一一对应的组标签
    feature_info: pd.DataFrame（feature_id, mz, rt_med）
    """
    df = _load_feature_table(input_dir)
    sample_cols = df.attrs["sample_columns"]
    renamed = [_strip_ext(c) for c in sample_cols]
    if len(set(renamed)) != len(renamed) or any(
        c in df.columns and c not in sample_cols for c in renamed
    ):
        raise ValueError("样本名去除后缀后重复或与属性列冲突")
    df = df.rename(columns=dict(zip(sample_cols, renamed)))
    sample_cols = renamed

    meta = _load_metadata(metadata_csv)
    meta["Sample"] = meta["Sample"].map(_strip_ext)

    if not sample_cols:
        raise ValueError("特征表未找到样本列（需含 feature_id,mz,rt_med + 样本列）")

    group_map = dict(zip(meta["Sample"], meta["Group"]))
    sample_cols = [s for s in sample_cols if s in group_map]
    if not sample_cols:
        raise ValueError("metadata 与特征表样本无法匹配")

    X = df[sample_cols].to_numpy(dtype=float)

    feature_info = pd.DataFrame({
        _FEATURE_ID: df[_FEATURE_ID].astype(str),
        _MZ: df[_MZ] if _MZ in df.columns else np.nan,
        _RT: df[_RT] if _RT in df.columns else np.nan,
    })

    # 去除零方差特征
    var = np.nanvar(X, axis=1)
    keep = var > 0
    if not keep.any():
        raise ValueError("所有特征均为零方差")
    X = X[keep]
    feature_info = feature_info[keep].reset_index(drop=True)

    # log2(x+1)
    X = np.log2(X + 1.0)

    group_series = pd.Series([group_map[s] for s in sample_cols], index=sample_cols)
    return X, group_series, feature_info


def _bh_fdr(pvals):
    """Benjamini-Hochberg FDR 校正（与 R 的 p.adjust(method='fdr') 一致）。"""
    pvals = np.asarray(pvals, dtype=float)
    padj = np.full_like(pvals, np.nan)
    ok = ~np.isnan(pvals)
    if ok.any():
        idx = np.where(ok)[0]
        p = pvals[idx]
        m = len(p)
        order = np.argsort(p)
        q = p[order] * m / np.arange(1, m + 1)
        q = np.minimum.accumulate(q[::-1])[::-1]  # 单调化
        q = np.minimum(q, 1.0)
        padj[idx[order]] = q
    return padj


def _differential_stats(X, groups, test_method="t"):
    """逐特征差异统计。两组: t 检验 / Mann-Whitney + log2FC；多组: one-way ANOVA。

    返回 (stat, pvalue, padj, log2fc)，log2fc = 组2均值 - 组1均值（组按字母序）。
    """
    levels = np.unique(groups)
    level_idx = {g: i for i, g in enumerate(levels)}
    y = np.array([level_idx[g] for g in groups])
    n_groups = len(levels)
    Xt = X.T  # 样本 x 特征
    n_feat = Xt.shape[1]
    stat = np.full(n_feat, np.nan)
    pvalue = np.full(n_feat, np.nan)
    log2fc = np.full(n_feat, np.nan)
    for j in range(n_feat):
        v = Xt[:, j]
        if n_groups == 2:
            v0 = v[y == 0]
            v1 = v[y == 1]
            if test_method == "t":
                stat[j], pvalue[j] = sp_stats.ttest_ind(v0, v1, equal_var=False)
            elif test_method == "mannwhitney":
                stat[j], pvalue[j] = sp_stats.mannwhitneyu(v0, v1, alternative="two-sided")
            else:
                raise ValueError("test_method 仅支持 't' 或 'mannwhitney'")
            log2fc[j] = v1.mean() - v0.mean()
        else:
            stat[j], pvalue[j] = sp_stats.f_oneway(*[v[y == k] for k in range(n_groups)])
    padj = _bh_fdr(pvalue)
    return stat, pvalue, padj, log2fc


def _ropls_differential_stats(X, groups, *, test_method="legacy", raw=None,
                              effect_size_method="legacy", linear_scale=False):
    """Explicit univariate tests on transformed, unscaled biological samples.

    Legacy retains the existing PLS path. OPLS legacy p-values are supplied by
    its original R script, rather than approximating R t.test in Python.
    """
    levels = np.unique(groups)
    if test_method == "legacy":
        result = list(_differential_stats(X, groups, "t"))
    else:
        if test_method not in {"welch_t", "mannwhitney_u", "one_way_anova"}:
            raise ValueError("unsupported test_method")
        if (test_method == "one_way_anova") != (len(levels) >= 3):
            raise ValueError("one_way_anova requires >=3 groups; two-sample tests require exactly two")
        stat = np.full(X.shape[0], np.nan)
        pvalue = stat.copy()
        for i, values in enumerate(X):
            blocks = [values[np.asarray(groups) == g] for g in levels]
            blocks = [v[np.isfinite(v)] for v in blocks]
            if min(map(len, blocks)) < 2:
                continue
            if test_method == "welch_t":
                stat[i], pvalue[i] = sp_stats.ttest_ind(*blocks, equal_var=False)
            elif test_method == "mannwhitney_u":
                stat[i], pvalue[i] = sp_stats.mannwhitneyu(
                    *blocks, alternative="two-sided", method="asymptotic", use_continuity=True)
            else:
                stat[i], pvalue[i] = sp_stats.f_oneway(*blocks)
        effect = (np.mean(X[:, np.asarray(groups) == levels[1]], axis=1)
                  - np.mean(X[:, np.asarray(groups) == levels[0]], axis=1)
                  if len(levels) == 2 else np.full(X.shape[0], np.nan))
        result = [stat, pvalue, _bh_fdr(pvalue), effect]
    if effect_size_method == "log2_mean_ratio":
        if len(levels) != 2 or raw is None or not linear_scale:
            raise ValueError("log2_mean_ratio requires two groups and a proven linear ratio-scale source")
        means = [np.mean(raw[:, np.asarray(groups) == level], axis=1) for level in levels]
        if not all(np.isfinite(v).all() and (v > 0).all() for v in means):
            raise ValueError("log2_mean_ratio requires finite positive group means; no implicit pseudocount")
        result[3] = np.log2(means[1] / means[0])
    elif effect_size_method != "legacy":
        raise ValueError("unsupported effect_size_method")
    return tuple(result)


def _ropls_linear_scale(input_dir, input_type, details=None):
    """Coordinates are not scale evidence; consume the producer's view facts."""
    from src.measurement_provenance import load_feature_views
    views = load_feature_views(input_dir)
    scales = {str(v.get("intensity_scale", "")).lower() for v in views
              if v.get("intensity_scale")}
    if details and details.get("intensity_scale") not in (None, "unknown"):
        scales.add(str(details["intensity_scale"]).lower())
    if scales:
        return all(any(token in value for token in ("linear", "raw intensity", "peak area"))
                   and "log" not in value for value in scales)
    # Existing coordinate peak tables are the established raw intensity input
    # contract. External quantitative matrices must explicitly supply evidence.
    return input_type == "feature_table"


def _ropls_transform(X, method):
    if method == "log10":
        if not np.isfinite(X).all() or (np.asarray(X) <= 0).any():
            raise ValueError("log10 requires finite strictly positive input; no implicit pseudocount")
        return np.log10(X)
    result = _apply_transform(X, method)
    if not np.isfinite(result).all():
        raise ValueError("transform produced non-finite values")
    return result


def _fit_pca(X, ncomp=5, seed=123):
    """PCA（sklearn），返回 (pca, scores)；scores 行=样本。"""
    Xt = X.T
    n_comp = max(1, min(int(ncomp), Xt.shape[0], Xt.shape[1]))
    pca = PCA(n_components=n_comp, random_state=seed)
    scores = pca.fit_transform(Xt)
    return pca, scores


def _one_hot(groups, levels) -> np.ndarray:
    """类别指示矩阵（one-hot）。二分类退化为单列 0/1（与两列 one-hot 仿射等价）。

    类别重命名/排列只会重排指示矩阵列；预测类别经 argmax/最近质心还原后本质结果不变。
    """
    groups = np.asarray(groups)
    mat = np.zeros((len(groups), len(levels)), dtype=float)
    for i, level in enumerate(levels):
        mat[:, i] = (groups == level).astype(float)
    if len(levels) == 2:
        return mat[:, 1:2]
    return mat


def _fit_plsda(X, groups, ncomp=2, seed=123):
    """PLS-DA（sklearn PLSRegression），返回 (pls, levels, Y_indicator)。

    二分类：单目标 0/1 编码；多分类：**one-hot 指示矩阵**（PLS2），避免序数编码
    引入人为类别顺序。类别重命名/排列不改变本质判别结果。
    """
    levels = np.unique(groups) if len(np.unique(groups)) == 2 else pd.unique(np.asarray(groups))
    y = _one_hot(np.asarray(groups), levels)
    Xt = X.T
    n_comp = max(1, min(int(ncomp), Xt.shape[0] - 1, Xt.shape[1]))
    pls = PLSRegression(n_components=n_comp, tol=1e-12, max_iter=1000)
    pls.fit(Xt, y)
    return pls, levels, y


def _vip_scores(pls):
    """按 Wold 公式计算 PLS VIP 分数（逐特征）。"""
    t = pls.x_scores_          # (n_samples, n_comp)
    q = pls.y_loadings_        # (n_targets, n_comp)
    w = pls.x_weights_         # (n_features, n_comp)
    p = w.shape[0]
    ss = np.sum(t ** 2, axis=0) * np.sum(q ** 2, axis=0)  # (n_comp,)
    ss_total = ss.sum()
    if ss_total <= 0:
        return np.zeros(p)
    w_norm = np.linalg.norm(w, axis=0)
    vip = np.sqrt(p * np.sum(ss[None, :] * (w / w_norm[None, :]) ** 2, axis=1) / ss_total)
    return vip


def _scatter_plot(scores, groups, outpath, xlabel, ylabel, title):
    """按组着色散点图，写 PNG。"""
    fig, ax = plt.subplots(figsize=(6, 5))
    for g in np.unique(groups):
        idx = np.asarray(groups == g)
        ax.scatter(scores[idx, 0], scores[idx, 1], label=str(g), s=30)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.legend()
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _plot_pca(pca, scores, groups, outpath):
    """PCA 得分图。"""
    n = scores.shape[1]
    ratio = pca.explained_variance_ratio_
    xl = f"PC1 ({ratio[0] * 100:.1f}%)"
    yl = f"PC2 ({ratio[1] * 100:.1f}%)" if n >= 2 else "PC2"
    comps = scores if n >= 2 else np.column_stack([scores[:, 0], np.zeros_like(scores[:, 0])])
    _scatter_plot(comps, groups, outpath, xl, yl, "PCA")


def _plot_plsda(pls, groups, outpath):
    """PLS-DA 得分图。"""
    scores = pls.x_scores_
    n = scores.shape[1]
    comps = scores[:, :2] if n >= 2 else np.column_stack([scores[:, 0], np.zeros_like(scores[:, 0])])
    _scatter_plot(comps, groups, outpath, "Comp 1", "Comp 2", "PLS-DA")


def _plot_volcano(df, outpath, pvalue_threshold, log2fc_threshold, title="Volcano Plot"):
    """火山图：横轴 log2fc，纵轴 -log10(pvalue)，显著点标红。"""
    sig = np.nan_to_num(df["significant"].to_numpy(dtype=float)) > 0
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(df["log2fc"], -np.log10(df["pvalue"]),
               c=np.where(sig, "#d62728", "#7f7f7f"), s=15, alpha=0.6)
    ax.axvline(-log2fc_threshold, linestyle="--", color="gray", linewidth=0.8)
    ax.axvline(log2fc_threshold, linestyle="--", color="gray", linewidth=0.8)
    ax.axhline(-np.log10(pvalue_threshold), linestyle="--", color="gray", linewidth=0.8)
    ax.set_xlabel("log2FC")
    ax.set_ylabel("-log10(pvalue)")
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _significance(pvalue, padj, log2fc, use_fdr, pvalue_threshold, padj_threshold, log2fc_threshold):
    """计算显著标记；use_fdr=True 用 padj，否则用 pvalue；两组时叠加 |log2fc| 阈值。"""
    p = padj if use_fdr else pvalue
    th = padj_threshold if use_fdr else pvalue_threshold
    sig = ~np.isnan(p) & (p < th)
    if not np.isnan(log2fc).all():
        sig &= np.abs(log2fc) >= log2fc_threshold
    return sig


def _build_diff_table(feature_info, stat, pvalue, padj, log2fc, vip, significant):
    """组装差异特征表 DataFrame。"""
    return pd.DataFrame({
        _FEATURE_ID: feature_info[_FEATURE_ID],
        _MZ: feature_info[_MZ],
        _RT: feature_info[_RT],
        "vip": vip,
        "statistic": stat,
        "pvalue": pvalue,
        "padj": padj,
        "log2fc": log2fc,
        "significant": significant,
    })


def _read_mixomics_vip(output_dir, feature_ids):
    """读取 vip_scores.csv 并将 VIP 对齐到全量统计表；缺失/非有限 VIP 直接报错（D1）。

    D1 明确：缺失 VIP、缺失必要列不能被解释成合法零命中。只有监督统计有效完成时才会
    调用本函数，因此每个特征都必须有有限 VIP 值。

    身份列按字符串读取（"001" ≠ "1"），且 Feature/请求 ID 都必须唯一：不能靠 dict
    覆盖或集合比较静默通过 ID 契约。
    """
    vip_path = os.path.join(output_dir, "vip_scores.csv")
    if not os.path.isfile(vip_path):
        raise ValueError("缺少 mixOmics VIP 输出 vip_scores.csv；缺失 VIP 不能视为合法零命中")
    # dtype={"Feature": str} 保留带前导零的数字串特征 ID；否则 pd.read_csv 推断成整数会丢零。
    vip_df = pd.read_csv(vip_path, dtype={"Feature": str})
    if not {"Feature", "VIP"} <= set(vip_df.columns):
        raise ValueError("vip_scores.csv 缺少 Feature/VIP 列；缺失 VIP 不能视为合法零命中")
    if vip_df["Feature"].duplicated().any():
        raise ValueError("vip_scores.csv Feature 重复；特征 ID 必须唯一才能对齐 VIP")
    vip_map = dict(
        zip(vip_df["Feature"].astype(str), pd.to_numeric(vip_df["VIP"], errors="coerce"))
    )
    requested = [str(f) for f in feature_ids]
    if len(set(requested)) != len(requested):
        raise ValueError("待对齐特征 ID 重复；特征 ID 必须唯一才能对齐 VIP")
    vip = np.array([vip_map.get(f, np.nan) for f in requested], dtype=float)
    if not np.isfinite(vip).all():
        raise ValueError("VIP 含缺失或非有限值；缺失 VIP 不能视为合法零命中")
    return vip


def _mixomics_input_namespace(input_dir):
    """解析上游 producer 的真实 feature namespace；冲突时拒绝猜测（不隐式退回 legacy）。

    - 上游 feature view 声明多个 namespace → 输入本身跨 namespace，报错；
    - 都缺失（旧输入）→ 返回 None，交给 `write_measurement_provenance` 生成诚实 namespace。

    与 ropls 参考实现同口径：只按可核验的 feature view 继承身份，不从数值或行序推断。
    """
    from src.measurement_provenance import load_feature_views

    namespaces = {
        str(view.get("feature_namespace"))
        for view in load_feature_views(input_dir)
        if view.get("feature_namespace")
    }
    if len(namespaces) > 1:
        raise ValueError(
            "Statistical input feature namespaces are ambiguous: "
            + ", ".join(sorted(namespaces))
        )
    return next(iter(namespaces)) if namespaces else None


def _read_mixomics_selection_ids(path):
    """读取 mixOmics 选择表的真实 feature 身份列（两组 `Feature` / 多组 `feature_id` 归一）。"""
    if not os.path.isfile(path):
        raise ValueError(
            f"缺少 mixOmics 选择输出 {os.path.basename(path)}，无法登记 feature view"
        )
    frame = pd.read_csv(path, dtype=str)
    identity = _FEATURE_ID if _FEATURE_ID in frame.columns else (
        "Feature" if "Feature" in frame.columns else None
    )
    if identity is None:
        raise ValueError(
            f"{os.path.basename(path)} 缺少 feature_id/Feature 身份列，无法登记 feature view"
        )
    ids = [str(value).strip() for value in frame[identity].dropna().tolist()]
    ids = [value for value in ids if value]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{os.path.basename(path)} feature 身份重复，无法登记唯一 view")
    return ids


def _write_mixomics_measurement_views(input_dir, output_dir, view, transform_method, joint_subset_name):
    """把 mixOmics **实际产出**的统计结果桥接进测量 provenance 契约（D1/D2）。

    只登记真实存在、真实产出的范围：

    - `statistics_input`：原始测量尺度的矩阵，feature 身份 = 实际进入统计的特征
      （已去零方差），sample 范围 = 实际监督统计用的 `Role=='sample'` 生物样本；
      `transform_method` 只作为声明的 metadata 记录，**不**再对矩阵二次变换。
    - `vip_selected` / `joint_selected`：分别指向真实的 `vip_selected_features.csv` 与
      两组/多组联合筛选子集，feature 身份按原生列（`Feature` / `feature_id`）归一。

    测量状态从上游 `input_dir` 继承（无来源则如实 unknown，绝不臆造 detected）；
    namespace 从上游真实 producer 继承，冲突时 `_mixomics_input_namespace` 直接报错，
    不隐式退回 legacy。三个 view 共享同一 namespace 与父 view 身份。
    """
    from src.measurement_provenance import (
        build_feature_view,
        write_feature_views,
        write_measurement_provenance,
    )

    feature_ids = [str(value) for value in view["feature_info"][_FEATURE_ID]]
    if not feature_ids or len(set(feature_ids)) != len(feature_ids):
        raise ValueError("统计特征 ID 为空或重复，无法登记测量 view")
    bio_samples = [
        str(name)
        for name, role in zip(view["sample_names"], view["roles"])
        if str(role) == "sample"
    ]
    if not bio_samples:
        raise ValueError("没有 Role=='sample' 的生物样本，无法登记测量 view")

    df = _load_feature_table(input_dir)
    declared_samples = [str(c) for c in df.attrs["sample_columns"]]
    missing = [sample for sample in bio_samples if sample not in declared_samples]
    if missing:
        raise ValueError(f"特征表缺少生物样本列，无法登记测量 view: {missing[:5]}")
    meta_columns = [_FEATURE_ID] + [name for name in (_MZ, _RT) if name in df.columns]
    row_mask = df[_FEATURE_ID].astype(str).isin(set(feature_ids)).to_numpy()
    matrix = df.loc[row_mask, [*meta_columns, *bio_samples]].copy()
    if [str(value) for value in matrix[_FEATURE_ID]] != feature_ids:
        raise ValueError("统计特征 ID 与原始测量矩阵身份不一致，拒绝登记测量 view")

    namespace = _mixomics_input_namespace(input_dir)
    prov_dir = os.path.join(output_dir, "_provenance")
    os.makedirs(prov_dir, exist_ok=True)
    matrix_path = os.path.join(prov_dir, "statistical_input_features.csv")
    matrix.to_csv(matrix_path, index=False)
    provenance = write_measurement_provenance(
        matrix,
        bio_samples,
        output_dir,
        source_path=matrix_path,
        parent_dir=input_dir,
        kind="statistics_input",
        namespace=namespace,
        operations={
            "transform_method": transform_method,
            "sample_scope": "biological (Role=='sample')",
            "quantity": "intensity",
            "intensity_scale": "raw input measurement scale",
            "note": "matrix is raw input scale; declared transform is metadata, not re-applied",
        },
    )
    namespace = provenance["view"]["feature_namespace"]
    parent_view_id = provenance["view"]["view_id"]
    selections = [
        ("vip_selected", os.path.join(output_dir, "vip_selected_features.csv")),
        ("joint_selected", os.path.join(output_dir, joint_subset_name)),
    ]
    feature_views = [provenance["view"]]
    statistics_ids = set(feature_ids)
    for kind, selection_path in selections:
        selection_ids = _read_mixomics_selection_ids(selection_path)
        unknown = [value for value in selection_ids if value not in statistics_ids]
        if unknown:
            raise ValueError(
                f"{kind} view 含未进入统计的特征身份，拒绝登记: {unknown[:5]}"
            )
        feature_views.append(build_feature_view(
            view_id=f"{namespace}:{kind}",
            path=os.path.abspath(selection_path),
            kind=kind,
            feature_ids=selection_ids,
            sample_ids=bio_samples,
            namespace=namespace,
            parent_view_ids=[parent_view_id],
            quantity="feature selection",
            intensity_scale="not an intensity matrix",
        ))
    write_feature_views(output_dir, feature_views)
    return provenance


def _write_mixomics_differential_table(
    input_dir,
    metadata_csv,
    output_dir,
    vip_threshold,
    pvalue_threshold,
    padj_threshold,
    log2fc_threshold,
    use_fdr,
    transform_method="log2p1",
    group_mapping=None,
    vip_strict=False,
):
    """写全量统计表与按设计生成的筛选子集，返回组数（D1/D3）。

    - 全量 `differential_feature_table.csv`：字段与 `significant` 语义保持不变（p/FDR 阈值，
      两组时叠加既有 FC 阈值），只做必要列/非空校验。
    - **VIP-only** `vip_selected_features.csv`：仅按 VIP 条件（比较符由 vip_strict 控制）。
    - 两组：`significant AND finite(vip) AND VIP(=/>) vip_threshold` → 既有
      `differential_metabolites.csv`（保留原生列约定）+ up/down + differential_summary。
    - 多组：同一联合规则（ANOVA 显著性，不伪造两组 FC）→
      `statistical_analysis_mixomics_differential.csv`，列与全量表相同；允许合法零命中（仅表头）。
    - 两组/多组均另写 `heatmap_differential_matrix.csv`：行=联合筛选命中的 feature_id，
      列=生物样本，值=log2(x+1)（来源与全量统计同一 X）；零命中只写表头，不塞假行。
      summary 记录 heatmap_matrix_* 元数据，供 C 侧确认「真零命中」而不是缺表/坏表。
    - 监督统计硬排除 QC/blank（Role!="sample"），分组使用 group_mapping 的分析分组；
      原始等级保留在 `_canonical_inputs/statistical_input_group_map.csv`。
    - 缺失 VIP、无效 p 值、缺失必要列均明确报错，不解释为合法零命中；多组 log2fc 为 NA 是允许例外。
    - 真实产出落盘后，通过 `_write_mixomics_measurement_views` 在 `_provenance/` 登记
      `statistics_input` / `vip_selected` / `joint_selected` feature view（继承上游 namespace
      与测量状态）；既有 `_canonical_inputs/` 契约不变。
    """
    view = _prepare_mixomics_data(
        input_dir, metadata_csv, output_dir, transform_method, group_mapping, "sample"
    )
    bio_mask = view["roles"] == "sample"
    if not bio_mask.any():
        raise ValueError("没有 Role=='sample' 的生物样本，无法做监督统计")
    X = view["X"][:, bio_mask]
    feature_info = view["feature_info"]
    sample_index = [view["sample_names"][i] for i in np.flatnonzero(bio_mask)]
    groups = pd.Series(view["analysis_groups"][bio_mask], index=sample_index)
    n_groups = int(len(np.unique(groups)))

    if n_groups < 2:
        return n_groups

    stat, pvalue, padj, log2fc = _differential_stats(X, groups.to_numpy())
    feature_ids = feature_info[_FEATURE_ID].astype(str).to_numpy()
    vip = _read_mixomics_vip(output_dir, feature_ids)

    p_col = "padj" if use_fdr else "pvalue"
    p_used = padj if use_fdr else pvalue
    if not np.isfinite(p_used).all():
        raise ValueError(f"全量统计 {p_col} 含缺失或非有限值；无效 p 值不能视为合法零命中")
    if n_groups > 2 and not np.isnan(log2fc).all():
        raise ValueError("多组差异统计 log2fc 必须全为 NA（不伪造两组方向）")

    significant = _significance(
        pvalue, padj, log2fc, use_fdr,
        pvalue_threshold, padj_threshold, log2fc_threshold,
    )
    result = _build_diff_table(
        feature_info, stat, pvalue, padj, log2fc, vip, significant,
    )
    if list(result.columns) != _MIXOMICS_FULL_COLUMNS:
        raise ValueError("全量统计表列不符合契约")
    if len(result) == 0:
        raise ValueError("全量统计表为空；空主表不能视为有效统计结果")
    result.to_csv(os.path.join(output_dir, _MIXOMICS_FULL_TABLE), index=False)

    vip_only_mask = np.isfinite(vip) & (
        (vip > vip_threshold) if vip_strict else (vip >= vip_threshold)
    )
    vip_only = result.loc[vip_only_mask, [_FEATURE_ID, _MZ, _RT, "vip"]].copy()
    vip_only = vip_only.sort_values("vip", ascending=False).reset_index(drop=True)
    vip_only.to_csv(os.path.join(output_dir, "vip_selected_features.csv"), index=False)
    vip_operator = ">" if vip_strict else ">="

    selected_mask = significant & np.isfinite(vip) & (
        (vip > vip_threshold) if vip_strict else (vip >= vip_threshold)
    )
    n_significant = int(np.count_nonzero(significant))
    n_vip_only = int(np.count_nonzero(vip_only_mask))
    n_selected = int(np.count_nonzero(selected_mask))

    if n_groups == 2:
        subset_name = "differential_metabolites.csv"
        native = pd.DataFrame({
            "Feature": result[_FEATURE_ID],
            "log2FC": result["log2fc"],
            "pvalue": result["pvalue"],
            "padj": result["padj"],
            "neglog10p": -np.log10(result["pvalue"].to_numpy(dtype=float)),
            "Significant": result["significant"],
            "VIP": result["vip"],
            "mz": result[_MZ],
            "rt": result[_RT],
        })
        subset = native[selected_mask].copy()
        subset["_absfc"] = np.abs(subset["log2FC"])
        subset = subset.sort_values(["padj", "VIP", "_absfc"], ascending=[True, False, False])
        subset = subset.drop(columns=["_absfc"]).reset_index(drop=True)
        subset.to_csv(os.path.join(output_dir, subset_name), index=False)
        subset[subset["log2FC"] > 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_up.csv"), index=False)
        subset[subset["log2FC"] < 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_down.csv"), index=False)
        with open(os.path.join(output_dir, "differential_summary.txt"), "w") as handle:
            handle.write(f"Differential metabolites: {len(subset)}\n")
    else:
        subset_name = _MIXOMICS_MULTIGROUP_SUBSET
        subset = result[selected_mask].copy()
        subset["_vip_sort"] = subset["vip"]
        subset = subset.sort_values(["padj", "_vip_sort"], ascending=[True, False])
        subset = subset.drop(columns=["_vip_sort"]).reset_index(drop=True)
        subset.to_csv(os.path.join(output_dir, subset_name), index=False)

    # 参数化联合筛选的真实表达矩阵（供差异热图语义渲染读取）。
    # 行恰好是 selected_mask 命中的 feature_id，列是参与统计的生物样本，
    # 值复用 _prepare_mixomics_data 已算好的变换后矩阵；零命中只写表头，不塞假行。
    differential_matrix = pd.DataFrame(
        X[selected_mask, :],
        index=pd.Index(feature_ids[selected_mask], name=_FEATURE_ID),
        columns=[str(sample) for sample in groups.index],
    )
    differential_matrix.to_csv(
        os.path.join(output_dir, _MIXOMICS_HEATMAP_DIFFERENTIAL_MATRIX)
    )

    # 真实产出已全部可用后才桥接测量 provenance：statistics_input + 两个选择 view。
    _write_mixomics_measurement_views(
        input_dir, output_dir, view, transform_method, subset_name
    )

    mapping = view["group_map"]
    summary = [
        "mixOmics differential selection summary",
        f"n_features: {len(result)}",
        f"n_samples: {X.shape[1]}",
        f"groups: {' | '.join(map(str, np.unique(groups)))}",
        f"original_groups: {' | '.join(sorted(set(map(str, view['original_groups']))))}",
        f"group_mapping: {';'.join(f'{k}->{v}' for k, v in mapping.items())}",
        f"transform_method: {transform_method}",
        f"n_groups: {n_groups}",
        f"use_fdr: {use_fdr}",
        f"pvalue_threshold: {pvalue_threshold}",
        f"padj_threshold: {padj_threshold}",
        f"log2fc_threshold: {log2fc_threshold}",
        f"vip_threshold: {vip_threshold}",
        f"vip_operator: {vip_operator}",
        f"selection_rule: significant AND finite(vip) AND vip {vip_operator} {vip_threshold}",
        f"vip_only_rule: finite(vip) AND vip {vip_operator} {vip_threshold}",
        f"significant features: {n_significant}",
        f"vip_only features: {n_vip_only}",
        f"selected features: {n_selected}",
        f"vip_only_file: vip_selected_features.csv",
        f"subset_file: {subset_name}",
        f"heatmap_matrix_file: {_MIXOMICS_HEATMAP_DIFFERENTIAL_MATRIX}",
        f"heatmap_matrix_features: {n_selected}",
        f"heatmap_matrix_samples: {differential_matrix.shape[1]}",
        f"heatmap_matrix_transform: {_MIXOMICS_HEATMAP_TRANSFORM}",
        "supervised_scope: Role=='sample' only; QC/blank excluded from supervised statistics",
        "vip_gt_1.csv: literal VIP>1 diagnostic file (fixed threshold 1.0); "
        "parameterized selection is subset_file above",
    ]
    runtime_path = os.path.join(output_dir, "mixomics_runtime_info.txt")
    if os.path.isfile(runtime_path):
        with open(runtime_path, encoding="utf-8") as handle:
            summary.extend(handle.read().strip().splitlines())
    with open(os.path.join(output_dir, "statistical_analysis_mixomics_summary.txt"), "w") as handle:
        handle.write("\n".join(summary) + "\n")
    return n_groups


def _expected_canonical_samples(output_dir, pca_sample_scope="sample"):
    """规范输入视图中特征表与角色 metadata 的实际交集样本（R/Python 共同输入）。

    pca_sample_scope="sample" 只返回 Role=="sample" 的生物样本；
    "sample_qc" 额外包含 Role=="qc"（blank 永不包含）。没有角色视图时退回旧交集。
    """
    canonical = os.path.join(output_dir, "_canonical_inputs")
    table_path = os.path.join(canonical, "statistical_input_features.csv")
    meta_path = os.path.join(canonical, "statistical_input_metadata.csv")
    if not os.path.isfile(table_path) or not os.path.isfile(meta_path):
        raise ValueError("缺少规范化统计输入视图，无法校验统计输出的样本 ID")
    columns = pd.read_csv(table_path, nrows=0).columns
    sample_cols = [str(c) for c in columns if c not in {_FEATURE_ID, _MZ, _RT}]
    # 样本身份可能是带前导零的数字串；按字符串读取，避免 pandas 推断成整数后丢零。
    meta_frame = pd.read_csv(meta_path, dtype={"Sample": str})
    if "Sample" not in meta_frame.columns:
        raise ValueError("规范化统计输入视图缺少 Sample 列，无法校验样本 ID")
    meta_samples = {str(s) for s in meta_frame["Sample"]}
    roles_path = os.path.join(canonical, "statistical_input_metadata_roles.csv")
    if os.path.isfile(roles_path):
        roles = pd.read_csv(roles_path, dtype={"Sample": str})
        if {"Sample", "Role"} <= set(roles.columns):
            wanted = {"sample"} if pca_sample_scope == "sample" else {"sample", "qc"}
            # 角色视图为权威来源：它保留 QC/blank，因此 scope='sample_qc' 才能包含 QC。
            meta_samples = {
                str(s) for s, r in zip(roles["Sample"], roles["Role"].astype(str).str.lower())
                if r in wanted
            }
    return [s for s in sample_cols if s in meta_samples]


def _validate_score_output(path, expected_samples):
    """校验 score 输出的行数/样本 ID/分量列。"""
    if not os.path.isfile(path):
        raise ValueError(f"缺少必需统计输出 {os.path.basename(path)}")
    # dtype=str 保留行索引中的样本身份（数字串前导零不能丢）。
    scores = pd.read_csv(path, index_col=0, dtype=str)
    ids = [str(i) for i in scores.index]
    if len(ids) != len(expected_samples) or len(set(ids)) != len(ids):
        raise ValueError(f"{os.path.basename(path)} 行数/样本 ID 与输入不一致")
    if set(ids) != set(expected_samples):
        raise ValueError(f"{os.path.basename(path)} 样本 ID 与输入不匹配")
    if scores.shape[1] < 1:
        raise ValueError(f"{os.path.basename(path)} 没有分量列")
    return scores


def _validate_explained_variance(path, n_components):
    """校验解释方差 CSV：分量数与实际模型一致、有限、比例在 [0,1]、累计等于分量和。"""
    if not os.path.isfile(path):
        raise ValueError(f"缺少必需统计输出 {os.path.basename(path)}")
    ev = pd.read_csv(path)
    if list(ev.columns) != _MIXOMICS_EV_COLUMNS:
        raise ValueError(f"{os.path.basename(path)} 列不符合契约")
    values = pd.to_numeric(ev["explained_variance"], errors="coerce").to_numpy(dtype=float)
    if len(values) != n_components:
        raise ValueError(
            f"{os.path.basename(path)} 分量数 {len(values)} 与实际模型 {n_components} 不一致"
        )
    if not np.isfinite(values).all():
        raise ValueError(f"{os.path.basename(path)} 含缺失或非有限解释方差")
    if (values < -1e-8).any() or (values > 1 + 1e-8).any():
        raise ValueError(f"{os.path.basename(path)} 解释方差超出 [0,1]")
    cumulative = pd.to_numeric(ev["cumulative"], errors="coerce").to_numpy(dtype=float)
    if cumulative.shape != values.shape or not np.allclose(
        cumulative, np.cumsum(values), rtol=1e-6, atol=1e-9
    ):
        raise ValueError(f"{os.path.basename(path)} cumulative 与分量比例累加不一致")


def _validate_mixomics_outputs(output_dir, supervised_ok, n_groups, vip_threshold,
                               pca_sample_scope="sample", vip_strict=False):
    """成功返回前校验必要产物；设计不足（仅 PCA）时按实际执行范围校验（D3）。"""
    expected_samples = _expected_canonical_samples(output_dir, pca_sample_scope)
    bio_samples = _expected_canonical_samples(output_dir, "sample")

    pca_scores = _validate_score_output(
        os.path.join(output_dir, "pca_scores.csv"), expected_samples
    )
    _validate_explained_variance(
        os.path.join(output_dir, "pca_explained_variance.csv"), pca_scores.shape[1]
    )
    if not os.path.isfile(os.path.join(output_dir, "pca_loadings.csv")):
        raise ValueError("缺少必需统计输出 pca_loadings.csv")
    if not os.path.isfile(os.path.join(output_dir, "mixomics_runtime_info.txt")):
        raise ValueError("缺少必需统计输出 mixomics_runtime_info.txt（运行时 provenance）")

    skip_path = os.path.join(output_dir, "mixomics_skip_supervised.txt")
    if not supervised_ok:
        if not os.path.isfile(skip_path):
            raise ValueError("设计不足（仅 PCA）时缺少 mixomics_skip_supervised.txt 跳过标记")
        return

    if os.path.isfile(skip_path):
        raise ValueError("监督统计已执行，但存在 mixomics_skip_supervised.txt 跳过标记")

    pls_scores = _validate_score_output(
        os.path.join(output_dir, "plsda_scores.csv"), bio_samples
    )
    _validate_explained_variance(
        os.path.join(output_dir, "plsda_explained_variance.csv"), pls_scores.shape[1]
    )
    for name in (
        "plsda_loadings.csv",
        "plsda_loadings_star.csv",
        "vip_scores.csv",
        "vip_selected_features.csv",
        "plsda_metrics.csv",
        "plsda_cv_results.txt",
        "plsda_validation_audit.txt",
        "plsda_cv_folds.csv",
        "plsda_oof_predictions.csv",
        _MIXOMICS_FULL_TABLE,
        "statistical_analysis_mixomics_summary.txt",
    ):
        if not os.path.isfile(os.path.join(output_dir, name)):
            raise ValueError(f"缺少必需统计输出 {name}")

    # 身份列一律按字符串读取：数字串 feature_id 的前导零不能丢（否则无法对齐 VIP/子集）。
    full = pd.read_csv(
        os.path.join(output_dir, _MIXOMICS_FULL_TABLE), dtype={_FEATURE_ID: str}
    )
    if list(full.columns) != _MIXOMICS_FULL_COLUMNS or len(full) == 0:
        raise ValueError("全量统计表列/行数不符合契约")
    full_ids = full[_FEATURE_ID].astype(str)
    if full_ids.duplicated().any():
        raise ValueError("全量统计表 feature_id 重复；特征 ID 必须唯一，不能按集合静默通过")
    _read_mixomics_vip(output_dir, full_ids.to_numpy())

    full_vip = full["vip"].to_numpy(dtype=float)
    selected = (
        full["significant"].astype(bool)
        & np.isfinite(full_vip)
        & ((full_vip > vip_threshold) if vip_strict else (full_vip >= vip_threshold))
    ).to_numpy()
    vip_only_expected = (
        np.isfinite(full_vip)
        & ((full_vip > vip_threshold) if vip_strict else (full_vip >= vip_threshold))
    )
    vip_only = pd.read_csv(
        os.path.join(output_dir, "vip_selected_features.csv"), dtype={_FEATURE_ID: str}
    )
    if _FEATURE_ID not in vip_only.columns:
        raise ValueError("vip_selected_features.csv 缺少 feature_id 列")
    vip_only_ids = vip_only[_FEATURE_ID].astype(str).tolist()
    expected_vip_only_ids = full_ids.to_numpy()[vip_only_expected].tolist()
    if len(set(vip_only_ids)) != len(vip_only_ids):
        raise ValueError("VIP-only 子集 feature_id 重复")
    if len(vip_only_ids) != len(expected_vip_only_ids) or set(vip_only_ids) != set(expected_vip_only_ids):
        raise ValueError("VIP-only 子集与全量统计 VIP 结果不一致")
    expected_ids = full_ids.to_numpy()[selected].tolist()
    if n_groups == 2:
        subset_path = os.path.join(output_dir, "differential_metabolites.csv")
        if not os.path.isfile(subset_path):
            raise ValueError("两组监督统计缺少 differential_metabolites.csv")
        subset = pd.read_csv(subset_path, dtype={"Feature": str})
        if "Feature" not in subset.columns:
            raise ValueError("两组筛选子集缺少 Feature 列；无法校验筛选结果")
        subset_ids = subset["Feature"].astype(str).tolist()
    else:
        subset_path = os.path.join(output_dir, _MIXOMICS_MULTIGROUP_SUBSET)
        if not os.path.isfile(subset_path):
            raise ValueError(f"多组监督统计缺少 {_MIXOMICS_MULTIGROUP_SUBSET}")
        subset = pd.read_csv(subset_path, dtype={_FEATURE_ID: str})
        if list(subset.columns) != _MIXOMICS_FULL_COLUMNS:
            raise ValueError(f"{_MIXOMICS_MULTIGROUP_SUBSET} 列与全量统计表不一致")
        subset_ids = subset[_FEATURE_ID].astype(str).tolist()
    if len(set(subset_ids)) != len(subset_ids):
        raise ValueError("筛选子集 feature_id 重复；与全量统计筛选结果必须一一对应")
    if len(subset_ids) != len(expected_ids) or set(subset_ids) != set(expected_ids):
        raise ValueError("筛选子集与全量统计联合筛选结果不一致")


# =====================================================================
# mixOmics Python 近似回退（R 官方依赖不可用时；输出同文件名、同结构）
# =====================================================================

def _mixomics_vip_matrix(pls, feature_info, output_dir):
    """累积 VIP 全矩阵（Wold 公式，列 h = 累积到 component h），写 vip_scores_matrix.csv。

    与 R 路径 vip_scores_matrix.csv 对应：R 侧为 mixOmics vip() 的 R² 加权累积矩阵，
    此处为 Wold SS 加权（`_vip_scores` 的同权重），两度量同族但权重不同（见事实清单 D3）。
    """
    t = pls.x_scores_          # (n_samples, n_comp)
    q = pls.y_loadings_        # (n_targets, n_comp)
    w = pls.x_weights_         # (n_features, n_comp)
    p = w.shape[0]
    ncomp = w.shape[1]
    ss = np.sum(t ** 2, axis=0) * np.sum(q ** 2, axis=0)  # (n_comp,)
    cum_ss = np.cumsum(ss)
    w_norm = np.linalg.norm(w, axis=0)
    w_norm[w_norm == 0] = 1.0
    w2 = (w / w_norm[None, :]) ** 2
    mat = np.zeros((p, ncomp))
    for h in range(ncomp):
        if cum_ss[h] > 0:
            mat[:, h] = np.sqrt(p * np.sum(w2[:, : h + 1] * ss[: h + 1], axis=1) / cum_ss[h])
    df = pd.DataFrame(mat, columns=[f"comp{h + 1}" for h in range(ncomp)])
    df.insert(0, "Feature", feature_info[_FEATURE_ID])
    df.to_csv(os.path.join(output_dir, "vip_scores_matrix.csv"), index=False)


def _mixomics_cv_approx(X, groups, pls, output_dir, seed, n_folds=None, n_repeats=None):
    """Mfold 交叉验证近似（Python 回退；无 mixOmics perf() 官方对象，写 plsda_cv_results.txt）。

    分层 K 折 × nrepeat 重复，PLSRegression 投影后最近类质心判别，统计逐分量的
    总体错误率与 BER（逐类错误率平均）——sklearn 近似指标，非官方 error.rate 结构
    （官方 perf() 的 error.rate 为 list(overall, BER)，help 文本 "matrix" 为陈旧笔误）。
    多分类拟合使用 one-hot 指示矩阵。R2Y/Q2 在回退路径无同后端 predict 对象，记 NA 并披露。
    另写 plsda_cv_folds.csv / plsda_oof_predictions.csv / plsda_metrics.csv，返回 metrics dict。
    """
    le = LabelEncoder()
    y = le.fit_transform(groups)  # 序数标签，仅用于最近质心分组/还原
    Y_fit = _one_hot(np.asarray(groups), le.classes_)  # 拟合用 one-hot（二分类单列）
    n_comp = pls.x_scores_.shape[1]
    classes = np.unique(y)
    n_classes = len(classes)
    min_group = int(min(np.bincount(y)))
    requested_folds = int(n_folds) if n_folds else 5
    n_folds = min(requested_folds, max(2, min_group))
    nrepeat = int(n_repeats) if n_repeats else 10
    n_samples = len(y)
    sample_labels = list(groups.index) if hasattr(groups, "index") else list(range(n_samples))
    Xt = X.T
    overall = np.zeros(n_comp)
    total_by_component = np.zeros(n_comp)
    class_err = np.zeros((n_comp, n_classes))
    class_tot_by_component = np.zeros((n_comp, n_classes))
    fold_rows: list[dict] = []
    oof_pred = np.full((n_samples, n_comp), "", dtype=object)
    # AUC（官方 perf(auc=TRUE)：AUC.mean/AUC.sd 跨 nrepeat；二分类 1 行 "<c1> vs <c2>"，
    # 多分类每类 "X vs Other(s)"。回退用 sklearn roc_auc_score（二分类直接，多分类 OvR 逐类），
    # 打分 = 该分量空间到各中心距离差（与最近质心判别同源）。
    auc_scores: dict[tuple[int, int], list[tuple[np.ndarray, np.ndarray]]] = {}
    for rep in range(nrepeat):
        skf = StratifiedKFold(n_splits=n_folds, shuffle=True, random_state=seed + rep)
        for fold_i, (tr, te) in enumerate(skf.split(Xt, y)):
            for sample_i in te:
                fold_rows.append({
                    "repeat": rep, "sample": sample_labels[sample_i],
                    "fold": fold_i, "group": str(le.classes_[y[sample_i]]),
                })
            pls_f = PLSRegression(n_components=n_comp)
            pls_f.fit(Xt[tr], Y_fit[tr])
            tr_s = pls_f.transform(Xt[tr])  # (n_tr, n_comp)
            te_s = pls_f.transform(Xt[te])  # (n_te, n_comp)
            for h in range(1, n_comp + 1):
                preds = []
                dist_mat = np.zeros((len(te), n_classes))
                for i, xv in enumerate(te_s[:, :h]):
                    dists = [
                        np.linalg.norm(xv - tr_s[y[tr] == c, :h].mean(axis=0))
                        for c in classes
                    ]
                    dist_mat[i, :] = dists
                    preds.append(int(classes[int(np.argmin(dists))]))
                preds = np.array(preds)
                for i, sample_i in enumerate(te):
                    oof_pred[sample_i, h - 1] = str(le.classes_[preds[i]])
                overall[h - 1] += np.sum(preds != y[te])
                total_by_component[h - 1] += len(te)
                for ci, c in enumerate(classes):
                    idx = y[te] == c
                    class_err[h - 1, ci] += np.sum(preds[idx] != c)
                    class_tot_by_component[h - 1, ci] += int(idx.sum())
                # AUC：二分类用两中心距离差为打分（高 → 第二类）；多分类逐类 OvR
                if n_classes == 2:
                    score = dist_mat[:, 0] - dist_mat[:, 1]  # 高 = 靠近第二类 → 正类
                    auc_scores.setdefault((h - 1, 0), []).append(
                        ((y[te] == classes[1]).astype(int), score))
                else:
                    for ci, c in enumerate(classes):
                        score = -dist_mat[:, ci]
                        auc_scores.setdefault((h - 1, ci), []).append(
                            ((y[te] == c).astype(int), score))
    overall = overall / np.maximum(total_by_component, 1.0)
    ber = class_err / np.maximum(class_tot_by_component, 1.0)
    ber = ber.mean(axis=1)
    # choice.ncomp（官方 perf 返回）：nrepeat≤2 或 ncomp==1 时官方即取最小错误率分量；
    # 本回退恒用该退化规则并注明（官方 nrepeat>2 & ncomp>1 时用跨重复单侧 t 检验）。
    choice_overall = int(np.argmin(overall)) + 1
    choice_ber = int(np.argmin(ber)) + 1
    lines = [
        "[Python 近似回退] Mfold CV 近似（sklearn 分层 K 折 + 最近类质心判别；",
        "无 mixOmics perf() 原始对象，非官方 error.rate 结构）",
        f"folds = {n_folds}, nrepeat = {nrepeat}",
        "$overall (approx)",
        "           approx",
    ]
    for h in range(n_comp):
        lines.append(f"comp{h + 1}  {overall[h]:.4f}")
    lines.append("$BER (approx)")
    lines.append("           approx")
    for h in range(n_comp):
        lines.append(f"comp{h + 1}  {ber[h]:.4f}")
    lines.append("$choice.ncomp (approx)")
    lines.append("           max.dist centroids.dist mahalanobis.dist")
    lines.append(f"overall      {choice_overall}            {choice_overall}               {choice_overall}")
    lines.append(f"BER          {choice_ber}            {choice_ber}               {choice_ber}")
    lines.append("note: choice.ncomp 官方规则为 nrepeat>2 & ncomp>1 时跨重复单侧 t 检验；")
    lines.append("      此处按官方退化规则取最小错误率分量（回退 CV 亦为近似）。")
    with open(os.path.join(output_dir, "plsda_cv_results.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")

    # plsda_auc.csv（官方 perf(auc=TRUE) 结构：component × auc_label × AUC.mean × AUC.sd）
    auc_rows = []
    for (h, ci), pairs in sorted(auc_scores.items()):
        means = []
        for yt, sc in pairs:
            if len(np.unique(yt)) < 2 or np.all(sc == sc[0]):
                means.append(float("nan"))
                continue
            try:
                means.append(float(roc_auc_score(yt, sc)))
            except ValueError:
                means.append(float("nan"))
        means = np.asarray(means, dtype=float)
        ok = ~np.isnan(means)
        if ok.any():
            auc_mean = float(means[ok].mean())
            auc_sd = float(means[ok].std(ddof=1)) if ok.sum() > 1 else 0.0
        else:
            auc_mean = float("nan")
            auc_sd = float("nan")
        label = (f"{le.classes_[classes[0]]} vs {le.classes_[classes[1]]}" if n_classes == 2
                 else f"{le.classes_[ci]} vs Other(s)")
        auc_rows.append({
            "component": f"comp{h + 1}",
            "auc_label": label,
            "AUC.mean": auc_mean,
            "AUC.sd": auc_sd,
        })
    if auc_rows:
        pd.DataFrame(auc_rows).to_csv(os.path.join(output_dir, "plsda_auc.csv"), index=False)

    # 折划分 / OOF 预测 / sklearn 近似指标（R2Y/Q2 在回退路径无同后端 predict，记 NA）。
    if fold_rows:
        pd.DataFrame(fold_rows).to_csv(
            os.path.join(output_dir, "plsda_cv_folds.csv"), index=False)
    oof_df = pd.DataFrame({
        "sample": sample_labels,
        "group": [str(le.classes_[label]) for label in y],
    })
    for h in range(n_comp):
        oof_df[f"pred_comp{h + 1}"] = oof_pred[:, h]
    oof_df.to_csv(os.path.join(output_dir, "plsda_oof_predictions.csv"), index=False)
    metrics = pd.DataFrame({
        "component": [f"comp{h + 1}" for h in range(n_comp)],
        "R2Y": [np.nan] * n_comp,
        "Q2": [np.nan] * n_comp,
        "cv_overall_error": overall,
        "cv_BER": ber,
        "pR2Y": [np.nan] * n_comp,
        "pQ2": [np.nan] * n_comp,
    })
    metrics.to_csv(os.path.join(output_dir, "plsda_metrics.csv"), index=False)
    return {
        "overall": overall,
        "ber": ber,
        "r2y": np.full(n_comp, np.nan),
        "q2": np.full(n_comp, np.nan),
        "n_folds": n_folds,
        "n_repeats": nrepeat,
    }


def _write_mixomics_fallback_runtime_info(output_dir):
    """记录 Python 回退的真实运行时 provenance（不伪装成 R 成功）。"""
    import sys

    import sklearn

    with open(os.path.join(output_dir, "mixomics_runtime_info.txt"), "w", encoding="utf-8") as handle:
        handle.write("backend=python-fallback (mixOmics R dependency unavailable)\n")
        handle.write(f"python_version={sys.version.split()[0]}\n")
        handle.write(f"sklearn_version={sklearn.__version__}\n")


def _mixomics_python_fallback(
    input_dir,
    metadata_csv,
    output_dir,
    ncomp_pca,
    ncomp_plsda,
    scale_method,
    top_n_heatmap,
    vip_threshold,
    pvalue_threshold,
    padj_threshold,
    log2fc_threshold,
    use_fdr,
    seed,
    transform_method="log2p1",
    group_mapping=None,
    vip_strict=False,
    pca_sample_scope="sample",
    n_permutations=0,
    cv_folds=5,
    cv_repeats=10,
):
    """mixOmics R 依赖不可用时的 Python 近似回退（输出文件名/结构与 R 路径一致）。

    与 R 路径一致的设计控制：角色分离（监督只用 Role=='sample'；QC 仅在
    pca_sample_scope='sample_qc' 时进入 PCA，blank 永不进入）、group_mapping 分析分组、
    transform_method 变换、vip_strict 比较符。多分类 PLS-DA 使用 one-hot 指示矩阵。

    官方依据与差异标注（**Python 近似回退**，详见 mixomics 事实清单 D1-D7；
    禁止把它当作论文等价后端或 SIMCA 等价）：
    - VIP 为 Wold 公式（SS 加权、累积到全部分量，即官方累积语义的最后一列）；
      R 路径 mixOmics vip() 为 Tenenhaus 型 R² 加权累积 VIP——同族度量但权重不同，数值非逐位一致；
    - Mfold 交叉验证无官方 perf() 原始对象，用 sklearn 近似指标并标注（见 plsda_cv_results.txt）；
      R2Y/Q2 在回退路径记 NA（无同后端 predict），置换检验仅在 R 路径真实执行；
    - heatmap 用 matplotlib imshow 近似 pheatmap（无 R 侧分组注释条等细节）；
    - sessionInfo.txt 无真实 R 会话信息，写入回退说明。
    """
    os.makedirs(output_dir, exist_ok=True)
    _write_mixomics_fallback_runtime_info(output_dir)
    view = _prepare_mixomics_data(
        input_dir, metadata_csv, output_dir, transform_method, group_mapping,
        pca_sample_scope,
    )
    X_log_all = view["X"]                       # 特征 x 全部样本（已按 transform_method 变换）
    roles = view["roles"]
    feature_info = view["feature_info"]
    all_samples = list(view["sample_names"])
    original_groups = view["original_groups"]
    analysis_groups = view["analysis_groups"]
    bio_mask = roles == "sample"
    pca_mask = view["pca_mask"]
    if not bio_mask.any():
        raise ValueError("没有 Role=='sample' 的生物样本，无法执行 mixOmics 回退")
    bio_samples = [all_samples[i] for i in np.flatnonzero(bio_mask)]
    pca_samples = [all_samples[i] for i in np.flatnonzero(pca_mask)]

    X_log = X_log_all[:, bio_mask]               # 监督视图（生物样本，未缩放）
    groups = pd.Series(analysis_groups[bio_mask], index=bio_samples)
    levels = np.unique(groups)
    n_feat = X_log.shape[0]
    X = _autoscale(X_log) if scale_method == "autoscale" else X_log

    # PCA 视图（可能含 QC；autoscale 只在该视图内拟合，与 R 路径一致）
    X_log_pca = X_log_all[:, pca_mask]
    X_pca = _autoscale(X_log_pca) if scale_method == "autoscale" else X_log_pca
    pca_groups = pd.Series(original_groups[pca_mask], index=pca_samples)
    pca, pca_scores = _fit_pca(X_pca, ncomp_pca, seed)
    pd.DataFrame(
        pca_scores,
        index=pca_samples,
        columns=[f"PC{i + 1}" for i in range(pca_scores.shape[1])],
    ).to_csv(os.path.join(output_dir, "pca_scores.csv"))
    _plot_pca(pca, pca_scores, pca_groups, os.path.join(output_dir, "pca_plot.png"))

    # PCA 解释方差/载荷（对应官方 pca 对象 prop_expl_var$X / cum.var / loadings$X）：
    # sklearn explained_variance_ratio_ 与官方 sdev²/sum(sdev²) 同族（均为特征值占比）；
    # components_ = 特征向量（ncomp×特征），转置为特征×ncomp 与官方 loadings$X 对齐；
    # 符号约定两库可能相反（数值差异标注，见 inventory 1.1）。
    ev_pca = pca.explained_variance_ratio_
    pd.DataFrame({
        "component": [f"PC{i + 1}" for i in range(len(ev_pca))],
        "explained_variance": ev_pca,
        "cumulative": np.cumsum(ev_pca),
    }).to_csv(os.path.join(output_dir, "pca_explained_variance.csv"), index=False)
    pca_loading = pd.DataFrame(
        pca.components_.T,
        columns=[f"PC{i + 1}" for i in range(pca.components_.shape[0])],
    )
    pca_loading.insert(0, "Feature", feature_info[_FEATURE_ID])
    pca_loading.to_csv(os.path.join(output_dir, "pca_loadings.csv"), index=False)

    counts = pd.Series(groups).value_counts()
    if len(counts) < 2 or int(counts.min()) < 2:
        note = (
            f"supervised_models_skipped; group_counts={counts.to_dict()}; "
            "PCA kept, PLS-DA/VIP/differential skipped"
        )
        print(f"[mixomics][Python 回退] {note}")
        with open(os.path.join(output_dir, "mixomics_skip_supervised.txt"), "w") as handle:
            handle.write(note + "\n")
        with open(os.path.join(output_dir, "sessionInfo.txt"), "w") as handle:
            handle.write("Python 近似回退：组内 n<2，未跑监督模型。\n")
        return

    # PLS-DA 得分与图
    pls, _, _ = _fit_plsda(X, groups, ncomp_plsda, seed)
    pls_scores = pls.x_scores_
    pd.DataFrame(
        pls_scores,
        index=bio_samples,
        columns=[f"Comp{i + 1}" for i in range(pls_scores.shape[1])],
    ).to_csv(os.path.join(output_dir, "plsda_scores.csv"))
    _plot_plsda(pls, groups, os.path.join(output_dir, "plsda_plot.png"))

    # PLS-DA 解释方差：复算官方 explained_variance() 公式
    # （mixOmics explained_variance 源码实测：expl_var[h] = (t_hᵀX)(t_hᵀX)ᵀ / (t_hᵀt_h) / ‖X‖_F²，
    # 见 explained_variance_src.txt；官方对象 prop_expl_var$X，无 cum.var → cumulative 自算）。
    Xt_model = X.T  # 样本×特征（模型输入，与官方一致）
    norm2_x = float(np.sum(Xt_model ** 2))
    ev_pls = []
    for h in range(pls_scores.shape[1]):
        t_h = pls_scores[:, h]
        denom = float(t_h @ t_h) * norm2_x
        if norm2_x > 0 and denom > 0:
            a = t_h @ Xt_model
            ev_pls.append(float(a @ a) / denom)
        else:
            ev_pls.append(float("nan"))
    ev_pls = np.asarray(ev_pls)
    pd.DataFrame({
        "component": [f"comp{i + 1}" for i in range(len(ev_pls))],
        "explained_variance": ev_pls,
        "cumulative": np.cumsum(ev_pls),
    }).to_csv(os.path.join(output_dir, "plsda_explained_variance.csv"), index=False)

    # 载荷：官方 loadings$X = P（sklearn x_loadings_）；loadings.star = W* = W(PᵀW)⁻¹
    # （官方定义 T = X W*；sklearn 未直接暴露 W*，按标准公式计算并标注两库分解差异）。
    pls_loading = pd.DataFrame(
        pls.x_loadings_,
        columns=[f"comp{i + 1}" for i in range(pls.x_loadings_.shape[1])],
    )
    pls_loading.insert(0, "Feature", feature_info[_FEATURE_ID])
    pls_loading.to_csv(os.path.join(output_dir, "plsda_loadings.csv"), index=False)
    try:
        wstar = pls.x_weights_ @ np.linalg.inv(pls.x_loadings_.T @ pls.x_weights_)
    except np.linalg.LinAlgError:
        wstar = pls.x_weights_
    lstar = pd.DataFrame(
        wstar,
        columns=[f"comp{i + 1}" for i in range(wstar.shape[1])],
    )
    lstar.insert(0, "Feature", feature_info[_FEATURE_ID])
    lstar.to_csv(os.path.join(output_dir, "plsda_loadings_star.csv"), index=False)

    # VIP：累积到全部分量的 Wold VIP（≈官方最后一列的权重变体）；筛选依据与 R 路径一致
    vip = _vip_scores(pls)
    order = np.argsort(-vip)
    vip_df = pd.DataFrame({
        "Feature": feature_info[_FEATURE_ID],
        "VIP": vip,
    }).iloc[order].reset_index(drop=True)
    vip_df.to_csv(os.path.join(output_dir, "vip_scores.csv"), index=False)
    # vip_gt_1.csv 为字面意义的 VIP>1 诊断文件（固定阈值，与 vip_threshold 参数无关）；
    # 按参数的正式筛选见 _write_mixomics_differential_table 生成的子集。
    vip_df[vip_df["VIP"] > 1.0].to_csv(
        os.path.join(output_dir, "vip_gt_1.csv"), index=False
    )
    _mixomics_vip_matrix(pls, feature_info, output_dir)

    # VIP-only 口径（与联合筛选分开；比较符由 vip_strict 控制）
    vip_only = vip_df[
        (vip_df["VIP"] > vip_threshold) if vip_strict else (vip_df["VIP"] >= vip_threshold)
    ]
    vip_only.to_csv(os.path.join(output_dir, "vip_selected_features.csv"), index=False)

    # Mfold CV 近似（sklearn；R2Y/Q2 记 NA，见 plsda_metrics.csv 与审计文件）
    _mixomics_cv_approx(
        X, groups, pls, output_dir, seed, n_folds=cv_folds, n_repeats=cv_repeats
    )

    # 两组差异统计（与 R 路径同口径：基于 log2 变换后的 X_log；Welch t + BH-FDR）
    if len(levels) == 2:
        idx0 = np.asarray(groups == levels[0])
        idx1 = np.asarray(groups == levels[1])
        Xt = X_log.T
        log2fc = Xt[idx1].mean(axis=0) - Xt[idx0].mean(axis=0)
        pvalues = np.array([
            sp_stats.ttest_ind(Xt[idx0, j], Xt[idx1, j], equal_var=False).pvalue
            for j in range(n_feat)
        ]).astype(float)
        padj = _bh_fdr(pvalues)
        if use_fdr:
            sig_mask = (~np.isnan(padj)) & (padj < padj_threshold) & (np.abs(log2fc) >= log2fc_threshold)
        else:
            sig_mask = (~np.isnan(pvalues)) & (pvalues < pvalue_threshold) & (np.abs(log2fc) >= log2fc_threshold)
        volcano_df = pd.DataFrame({
            "Feature": feature_info[_FEATURE_ID],
            "log2FC": log2fc,
            "pvalue": pvalues,
            "padj": padj,
            "neglog10p": -np.log10(pvalues),
            "Significant": sig_mask,
        })
        volcano_df.to_csv(os.path.join(output_dir, "volcano_results.csv"), index=False)
        # 火山图（CSV 列名与 R 路径一致 log2FC/Significant；绘图助手用 log2fc/significant）
        _plot_volcano(
            volcano_df.rename(columns={"log2FC": "log2fc", "Significant": "significant"}),
            os.path.join(output_dir, "volcano_plot.png"),
            pvalue_threshold, log2fc_threshold,
        )

        # 差异代谢物三条件组合（与 R 路径一致；官方出处标注见 R 脚本注释）
        diff_df = volcano_df.merge(vip_df, on="Feature", how="left")
        diff_df = diff_df.merge(
            feature_info.rename(columns={_FEATURE_ID: "Feature", _MZ: "mz", _RT: "rt"}),
            on="Feature", how="left",
        )
        vip_ok = (diff_df["VIP"] > vip_threshold) if vip_strict else (diff_df["VIP"] >= vip_threshold)
        mask = vip_ok & (np.abs(diff_df["log2FC"]) >= log2fc_threshold)
        if use_fdr:
            mask &= diff_df["padj"] < padj_threshold
        else:
            mask &= diff_df["pvalue"] < pvalue_threshold
        diff_df = diff_df[mask].assign(_absfc=np.abs(diff_df["log2FC"]))
        diff_df = diff_df.sort_values(["padj", "VIP", "_absfc"], ascending=[True, False, False])
        diff_df = diff_df.drop(columns=["_absfc"]).reset_index(drop=True)
        diff_df.to_csv(os.path.join(output_dir, "differential_metabolites.csv"), index=False)
        diff_df[diff_df["log2FC"] > 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_up.csv"), index=False)
        diff_df[diff_df["log2FC"] < 0].to_csv(
            os.path.join(output_dir, "differential_metabolites_down.csv"), index=False)
        with open(os.path.join(output_dir, "differential_summary.txt"), "w") as f:
            f.write(f"Differential metabolites: {len(diff_df)}\n")
    else:
        print("[mixomics][Python 回退] 多组（>2）：R 路径火山图/差异代谢物仅支持两组，跳过对应输出。")

    # 热点图（top VIP 特征；matplotlib 近似 pheatmap）
    if top_n_heatmap > 0 and len(vip_df) > 0:
        top_n = min(int(top_n_heatmap), len(vip_df))
        top_ids = list(vip_df["Feature"].iloc[:top_n])
        id_pos = {fid: i for i, fid in enumerate(feature_info[_FEATURE_ID])}
        Xtop = X[[id_pos[fid] for fid in top_ids], :]
        fig, ax = plt.subplots(figsize=(10, max(6, 0.35 * len(top_ids))))
        im = ax.imshow(Xtop, aspect="auto", cmap="RdBu_r")
        fig.colorbar(im, ax=ax)
        ax.set_yticks(range(len(top_ids)))
        ax.set_yticklabels(top_ids, fontsize=6)
        ax.set_xticks(range(len(bio_samples)))
        ax.set_xticklabels(bio_samples, rotation=90, fontsize=4)
        ax.set_title("Top VIP features heatmap (Python fallback approx)")
        fig.tight_layout()
        fig.savefig(os.path.join(output_dir, "heatmap_top_vip.png"), dpi=200)
        plt.close(fig)
        pd.DataFrame(Xtop, index=top_ids, columns=bio_samples).to_csv(
            os.path.join(output_dir, "heatmap_top_vip_matrix.csv")
        )

    # 验证审计：seed/折/Y 编码/预处理边界/角色范围/不宣称 SIMCA 等价。
    mapping = view["group_map"]
    with open(os.path.join(output_dir, "plsda_validation_audit.txt"), "w") as f:
        f.write("\n".join([
            "backend=python-fallback (sklearn approximation; not SIMCA-equivalent, not mixOmics R)",
            "R2Y/Q2/permutation=NA in fallback (no same-backend mixOmics predict object)",
            "Y_encoding=one-hot indicator matrix (multi-class) / single 0-1 target (binary)",
            f"transform_method={transform_method}; scale_method={scale_method}",
            f"pca_sample_scope={pca_sample_scope}",
            f"seed={seed}; cv_folds={cv_folds}; cv_repeats={cv_repeats}; n_permutations={n_permutations}",
            "preprocessing=training-fold internal (autoscale fitted on each training fold)",
            "feature_selection=none inside CV (fixed filtered feature set; boundary disclosed)",
            f"n_bio_samples={int(bio_mask.sum())}; "
            f"n_qc_samples={int((roles == 'qc').sum())}; "
            f"n_blank_samples={int((roles == 'blank').sum())}",
            "supervised_scope=Role=='sample' only; QC/blank excluded",
            f"group_map={';'.join(f'{k}->{v}' for k, v in mapping.items())}",
            "simca_equivalence=FALSE",
        ]) + "\n")

    with open(os.path.join(output_dir, "sessionInfo.txt"), "w") as f:
        f.write("Python 近似回退（R/mixOmics 依赖不可用）：无 R sessionInfo。\n")


# =====================================================================
# metaX 官方输出面补齐（peakStat 字段集的 Python 近似：quant.txt / 4 散点图 / ROC / 显著性 Venn /
# log2ratio 直方图；官方依据见 step8_official_output_inventory.md 第 2 节）
# =====================================================================

# 官方硬编码显著阈值：|log2FC| ≥ log2(1.5) 且 p ≤ 0.05（R/metaX.R:1515/1532/1563/1582）
_LOG2_FC_15 = float(np.log2(1.5))


def _metax_valid_ratio(ratio):
    """官方 isValid(ratio)（R/tool.R:860-863）：x>0 & 非 NA & 有限。"""
    ratio = np.asarray(ratio, dtype=float)
    return (ratio > 0) & ~np.isnan(ratio) & np.isfinite(ratio)


def _metax_feature_auc(y_bin, score):
    """单特征 AUC（sklearn roc_auc_score；官方 pROC::roc(y,x) 默认 direction="<"，即
    AUC = P(score_case > score_control)，正类 = 字母序第二组——本实现按此约定）。
    单类/全等分 → nan。"""
    if len(np.unique(y_bin)) < 2 or np.all(score == score[0]):
        return float("nan")
    try:
        return float(roc_auc_score(y_bin, score))
    except ValueError:
        return float("nan")


def _metax_auc_by_ranks(scores0: np.ndarray, scores1: np.ndarray) -> np.ndarray:
    """AUC 的 Mann-Whitney U 形式（平均秩处理平局；与 sklearn roc_auc_score 数值一致）：
    AUC = (Σ rank(正类) − n1(n1+1)/2) / (n0·n1)，即 P(s1 > s0) + 0.5·P(s1 == s0)。
    scores0 = 负类（control）、scores1 = 正类（case）。支持按行向量化（供 bootstrap）。"""
    scores0 = np.asarray(scores0, dtype=float)
    scores1 = np.asarray(scores1, dtype=float)
    n0 = scores0.shape[-1]
    n1 = scores1.shape[-1]
    if n0 == 0 or n1 == 0:
        return np.full(scores0.shape[:-1], np.nan)
    comb = np.concatenate([scores0, scores1], axis=-1)
    ranks = sp_stats.rankdata(comb, axis=-1)
    u = np.sum(ranks[..., n0:], axis=-1) - n1 * (n1 + 1) / 2.0
    return u / (n0 * n1)


def _metax_auc_bootstrap_ci(y_bin, score, seed, n=1000):
    """逐特征 AUC 的 bootstrap 95% CI（类内分层放回重抽样，percentile 2.5/97.5）。
    官方 pROC::ci.auc(method="bootstrap", boot.n=500)（R/ROC.R:71）也做分层重抽样；
    本实现 1000 次、seed 固定，bootstrap 实现细节与 pROC 有差异（标注，见 inventory 2.1）。
    内层 AUC 用秩和（Mann-Whitney U）向量化计算，与 roc_auc_score 数值一致。"""
    y_bin = np.asarray(y_bin)
    score = np.asarray(score, dtype=float)
    s0 = score[y_bin == 0]
    s1 = score[y_bin == 1]
    n0, n1 = len(s0), len(s1)
    if n0 == 0 or n1 == 0:
        return float("nan"), float("nan")
    rng = np.random.RandomState(seed)
    i0 = rng.randint(0, n0, size=(n, n0))
    i1 = rng.randint(0, n1, size=(n, n1))
    aucs = _metax_auc_by_ranks(s0[i0], s1[i1])
    ok = ~np.isnan(aucs)
    if ok.sum() < 2:
        return float("nan"), float("nan")
    vals = aucs[ok]
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def _metax_plot_log2fc_pvalue(x, y, sig, outpath, title):
    """官方 4 张散点图样式：显著红 / 非显著 #9999CC、alpha=0.7、无阈值参考线
    （官方 legend.position="none"；默认 ggplot 灰网格保留为浅网格）。"""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    sig = np.asarray(sig, dtype=bool)
    fig, ax = plt.subplots(figsize=(6, 6))
    ax.scatter(x[~sig], y[~sig], s=18, alpha=0.7, c="#9999CC")
    if sig.any():
        ax.scatter(x[sig], y[sig], s=18, alpha=0.7, c="red")
    ax.set_xlabel("Log2(Fold change)")
    ax.set_ylabel("-Log10(P-value)")
    ax.set_title(title)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _metax_plot_log2ratio_hist(x, outpath):
    """官方 -log2ratio-hist- 的 Python 近似（R/metaX.R:1544-1556）：直方图(0.1 箱宽) + 密度 +
    正态曲线 + x=0 竖线。"""
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    fig, ax = plt.subplots(figsize=(6, 5))
    if len(np.unique(x)) > 1:
        binw = 0.1
        bins = np.arange(np.floor(x.min() / binw) * binw, np.ceil(x.max() / binw) * binw + binw, binw)
        ax.hist(x, bins=bins, density=True, color="#56B4E9", edgecolor="white")
    xs = np.linspace(float(np.nanmin(x)), float(np.nanmax(x)), 200)
    try:
        kde = sp_stats.gaussian_kde(x)
        ax.plot(xs, kde(xs), color="#E69F00")
    except Exception:  # noqa: BLE001
        pass
    if len(x) > 1:
        ax.plot(xs, sp_stats.norm.pdf(xs, np.mean(x), np.std(x)), color="blue")
    ax.axvline(0, color="#D55E00", lw=1.2)
    ax.set_xlabel("Log2(Fold change)")
    ax.set_ylabel("Density")
    ax.set_title("log2(ratio) distribution (Python approximation of official -log2ratio-hist-)")
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _metax_plot_roc_summary(roc, outpath):
    """ROC 概览图：逐特征 AUC 分布直方图。官方 peakStat 的 myCalcAUROC 只算数值不画图
    （plot=FALSE，R/ROC.R:70-74），无逐特征 ROC 曲线对比图——此图为带标注的近似概览。"""
    roc = np.asarray(roc, dtype=float)
    ok = roc[~np.isnan(roc)]
    fig, ax = plt.subplots(figsize=(6, 5))
    if len(ok):
        ax.hist(ok, bins=30, color="#4682b4", edgecolor="white")
        ax.axvline(float(np.mean(ok)), color="red", ls="--", label=f"mean AUC = {np.mean(ok):.3f}")
    ax.axvline(0.5, color="grey", ls=":", label="AUC = 0.5 (random)")
    ax.set_xlabel("Per-feature AUC")
    ax.set_ylabel("Count")
    ax.set_title("Univariate ROC AUC distribution (official computes AUC values only)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _draw_venn(labels, counts, outpath):
    """matplotlib 手绘 Venn 示意图（两/三圆；仅示意——区域计数的标注位置为近似，
    与官方 VennDiagram 包的精确布局不同，见 inventory 2.4）。counts: 区域名（tuple of labels）→ 数量。"""
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.set_aspect("equal")
    ax.axis("off")
    colors = {"t.test": "#6495ED", "wilcox.test": "#00CD00", "VIP": "#FFFF00"}  # cornflowerblue/green/yellow
    if len(labels) == 3:
        centers = {"A": (0.0, 0.60), "B": (-0.98, -0.52), "C": (0.98, -0.52)}
        pos = {
            ("A",): (0.0, 1.42), ("B",): (-1.85, -1.25), ("C",): (1.85, -1.25),
            ("A", "B"): (-0.55, 0.22), ("A", "C"): (0.55, 0.22), ("B", "C"): (0.0, -1.42),
            ("A", "B", "C"): (0.0, -0.18),
        }
    else:
        centers = {"A": (-0.55, 0.0), "B": (0.55, 0.0)}
        pos = {("A",): (-1.45, 0.25), ("B",): (1.45, 0.25), ("A", "B"): (0.0, 0.25)}
    r = 1.05 if len(labels) == 3 else 1.0
    for i, lab in enumerate(labels):
        key = list(centers)[i]
        cx, cy = centers[key]
        circle = plt.Circle((cx, cy), r, facecolor=colors[lab], alpha=0.5,
                            edgecolor="black", linewidth=1.0)
        ax.add_patch(circle)
        ax.text(cx, cy + r + 0.12, lab, ha="center", fontsize=11, fontweight="bold")
    for region, cnt in counts.items():
        if region == tuple():
            continue
        combo = tuple(sorted("ABC"[: len(labels)][labels.index(x)] for x in region))
        px, py = pos.get(combo, (0.0, 0.0))
        ax.text(px, py, str(cnt), ha="center", va="center", fontsize=12)
    ax.text(0, -1.9, "Schematic only (official VennDiagram layout differs)", ha="center", fontsize=8, color="grey")
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _parse_metax_ratio_pairs(ratio_pairs: str | None, levels: np.ndarray) -> list[tuple[str, str]]:
    """Parse official metaX ``case:control;...`` comparison pairs."""
    available = {str(level) for level in levels}
    if ratio_pairs is None or not str(ratio_pairs).strip():
        ordered = [str(level) for level in levels]
        if len(ordered) != 2:
            return [(case, ordered[0]) for case in ordered[1:]]
        return [(ordered[1], ordered[0])]
    pairs: list[tuple[str, str]] = []
    for raw_pair in str(ratio_pairs).split(";"):
        pair = raw_pair.strip()
        parts = [part.strip() for part in pair.split(":")]
        if len(parts) != 2 or not all(parts):
            raise ValueError(f"ratio_pairs 必须是 case:control;... 格式，收到: {pair!r}")
        case, control = parts
        missing = [group for group in (case, control) if group not in available]
        if missing:
            raise ValueError(f"ratio_pairs 包含 metadata 中不存在的组: {', '.join(missing)}")
        if case == control:
            raise ValueError(f"ratio_pairs 不能比较同一组: {pair!r}")
        pairs.append((case, control))
    if not pairs:
        raise ValueError("ratio_pairs 未提供有效比较对")
    return pairs


def _metax_quant_and_plts(X, groups, feature_info, vip, output_dir, seed,
                          comparison_pair: tuple[str, str] | None = None):
    """官方 peakStat 输出面补齐（仅两组时调用）。

    X: log2(x+1) 特征×样本；raw = 2^X − 1 反推原始强度用于官方 ratio（均值比）。
    方向约定：case = 字母序第二组、control = 第一组（官方需显式 ratioPairs，如 "S:C"；
    本实现按字母序且 quant 表 sample 列写 "<case>:<control>" 并注释差异）。
    """
    levels = np.unique(groups)
    if len(levels) != 2:
        raise ValueError("_metax_quant_and_plts 仅支持两组")
    if comparison_pair is None:
        case_g, ctrl_g = str(levels[1]), str(levels[0])
    else:
        case_g, ctrl_g = map(str, comparison_pair)
        if {case_g, ctrl_g} != {str(level) for level in levels}:
            raise ValueError(f"comparison_pair 与数据组不匹配: {comparison_pair!r}")
    garr = groups.to_numpy()
    case_idx = np.asarray(garr == case_g)
    ctrl_idx = np.asarray(garr == ctrl_g)
    y_bin = (garr == case_g).astype(int)
    Xt = X.T  # 样本×特征（log2(x+1)）
    raw = 2.0 ** Xt - 1.0
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_case = np.nanmean(raw[case_idx], axis=0)
        mean_ctrl = np.nanmean(raw[ctrl_idx], axis=0)
        ratio = mean_case / mean_ctrl  # 官方 ratio = mean(case)/mean(control)（R/tool.R:15）
        log2ratio = np.log2(ratio)     # 官方 log2(ratio)（均值比口径）
    n_feat = Xt.shape[1]
    t_stat = np.full(n_feat, np.nan)
    t_p = np.full(n_feat, np.nan)
    w_p = np.full(n_feat, np.nan)
    for j in range(n_feat):
        # Official peakStat tests operate on normalized, untransformed values;
        # the Python path reconstructs those values from the shared log2(x+1) matrix.
        v0, v1 = raw[ctrl_idx, j], raw[case_idx, j]
        if len(v0) >= 2 and len(v1) >= 2:
            st, tp = sp_stats.ttest_ind(v0, v1, equal_var=False)
            t_stat[j], t_p[j] = st, tp
            w_p[j] = sp_stats.mannwhitneyu(v0, v1, alternative="two-sided").pvalue
    t_bh = _bh_fdr(t_p)
    w_bh = _bh_fdr(w_p)
    roc = np.full(n_feat, np.nan)
    roc_lo = np.full(n_feat, np.nan)
    roc_hi = np.full(n_feat, np.nan)
    for j in range(n_feat):
        sc = raw[:, j]
        roc[j] = _metax_feature_auc(y_bin, sc)
        if not np.isnan(roc[j]):
            roc_lo[j], roc_hi[j] = _metax_auc_bootstrap_ci(y_bin, sc, seed)

    # ---- quant 表（官方字段名逐字：ID, ratio, t/wilcox 两套 p 原始+BH, roc/lowROC/upROC,
    # VIP, sample；R/metaX.R:1483-1615 + R/ROC.R:73-74）----
    quant = pd.DataFrame({
        "ID": feature_info[_FEATURE_ID],
        "ratio": ratio,
        "t.test_p.value": t_p,
        "wilcox.test_p.value": w_p,
        "t.test_p.value_BHcorrect": t_bh,
        "wilcox.test_p.value_BHcorrect": w_bh,
        "roc": roc,
        "lowROC": roc_lo,
        "upROC": roc_hi,
        "VIP": vip,
        "sample": f"{case_g}:{ctrl_g}",
    })
    quant.to_csv(os.path.join(output_dir, "statistical_analysis_metax_quant_table.csv"), index=False)

    # ---- 4 张散点图（官方 ttest / ttest-FDR / wilcox / wilcox-FDR；横轴为 log2(ratio)）----
    valid = _metax_valid_ratio(ratio)
    for name, pvals in (("ttest", t_p), ("ttest_fdr", t_bh), ("wilcox", w_p), ("wilcox_fdr", w_bh)):
        with np.errstate(divide="ignore"):
            neglog10p = -np.log10(pvals)
        neglog10p = np.where(np.isinf(neglog10p), np.nan, neglog10p)
        sig = valid & (np.abs(log2ratio) >= _LOG2_FC_15) & (pvals <= 0.05)
        m = valid & ~np.isnan(neglog10p)
        _metax_plot_log2fc_pvalue(
            log2ratio[m], neglog10p[m], sig[m],
            os.path.join(output_dir, f"statistical_analysis_metax_log2fc_pvalue_{name}.png"),
            f"metaX Python approximation {name} (official peakStat scatter; x = log2(ratio))",
        )

    # ---- log2ratio 直方图（官方 -log2ratio-hist- 的 Python 近似；口径 = log2(ratio) 均值比）----
    _metax_plot_log2ratio_hist(
        log2ratio[valid], os.path.join(output_dir, "statistical_analysis_metax_log2fc_hist.png"))

    # ---- ROC（逐特征 auroc + bootstrap 95%CI；官方 doROC=TRUE 时并入 quant.txt）----
    pd.DataFrame({
        _FEATURE_ID: feature_info[_FEATURE_ID],
        "auroc": roc,
        "ci_low": roc_lo,
        "ci_high": roc_hi,
    }).to_csv(os.path.join(output_dir, "statistical_analysis_metax_roc.csv"), index=False)
    _metax_plot_roc_summary(roc, os.path.join(output_dir, "statistical_analysis_metax_roc_plot.png"))

    # ---- 显著性 Venn（官方集合定义 R/metaX.R:1641-1647）----
    fid = feature_info[_FEATURE_ID].to_numpy()
    sigA = set(fid[valid & (np.abs(log2ratio) >= _LOG2_FC_15) & (t_bh <= 0.05)])
    sigB = set(fid[valid & (np.abs(log2ratio) >= _LOG2_FC_15) & (w_bh <= 0.05)])
    sigC = set(fid[vip >= 1.0])
    labels3 = ["t.test", "wilcox.test", "VIP"]
    sets3 = {"t.test": sigA, "wilcox.test": sigB, "VIP": sigC}
    rows = []
    counts: dict[tuple, int] = {}
    for f in fid:
        flags = {lab: f in s for lab, s in sets3.items()}
        in_sets = [lab for lab in labels3 if flags[lab]]
        rows.append({
            "feature_id": f,
            "t_test_bh_sig": flags["t.test"],
            "wilcox_bh_sig": flags["wilcox.test"],
            "vip_sig": flags["VIP"],
            "intersection": "+".join(in_sets) if in_sets else "",
        })
        key = tuple(in_sets)
        counts[key] = counts.get(key, 0) + 1
    pd.DataFrame(rows).to_csv(
        os.path.join(output_dir, "statistical_analysis_metax_significance_sets.csv"), index=False)
    _draw_venn(labels3, counts, os.path.join(output_dir, "statistical_analysis_metax_significance_venn.png"))


# =====================================================================
# 1. statistical_analysis_metax
# =====================================================================

def statistical_analysis_metax_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    test_method: str = "t",
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    seed: int = 123,
    ratio_pairs: str | None = None,
):
    """metaX Python approximation of the official ``peakStat`` workflow.

    官方出处：Wen B, Mei Z, Zeng C, Liu S. "metaX: a flexible and comprehensive software
    for processing metabolomics data." BMC Bioinformatics 18(1):183, 2017.
    DOI 10.1186/s12859-017-1579-y（任务原以为的 DOI btx379 为错——该 DOI 实为
    StereoGene 论文；官方仓库 wenbostar/metaX README Citation 即 BMC 2017;18:183）。

    官方流程模块名为 peakStat()（单变量统计+ROC+PLS-DA+VIP+PCA+Venn）与集成流程
    metaXpipe()（**不存在 diffAnalysis**）；官方 PLS-DA 基于 pls 包（plsr, oscorespls），
    非 mixOmics 封装（DESCRIPTION 残留 mixOmics 但源码零调用）。本实现为 Python 近似
    （不安装 metaX R 包），流程：数据清洗（去零方差/log2(x+1)）-> PCA -> PLS-DA(Wold VIP)
    -> 单变量差异统计（Welch t / Mann-Whitney + BH-FDR）-> 火山图 -> 差异特征表。

    与官方的差异及本次对齐修订（详见 metax 事实清单 §9）：
    - log2FC：现为 log2 空间组均值差 mean(log2(x+1)_g2)-mean(log2(x+1)_g1)（组按字母序）；
      官方为 log2(mean(case)/mean(control))，且方向需显式 ratioPairs（如 "S:C"）指定——
      公式与方向均不同；
    - 数据变换：log2(x+1) vs 官方 glog 广义对数变换（默认 t=1）；
    - 多组：按官方 ratioPairs 逐对比较（如 "A:B;C:B;D:B"），每对输出写入 comparisons/；
    - 缺失模块：官方含置换检验（R2/Q2 p 值，nperm=200）、ROC（pROC AUC）、显著性 Venn、
      离群剔除/归一化/QC-CV 过滤——本实现均无；
    - 阈值：默认 log2fc_threshold=0.58 / p/padj≤0.05 / vip≥1 与官方硬编码
      |log2FC|≥log2(1.5)≈0.585 & p≤0.05 & VIP≥1 接近（0.58 与 0.585 有 0.005 取整差）。
    """
    print("\nPerforming statistical analysis using metaX Python approximation...")
    os.makedirs(output_dir, exist_ok=True)

    X, groups, feature_info = _prepare_data(input_dir, metadata_csv)
    levels = np.unique(groups)

    # 官方 peakStat 对 ratioPairs 的每个 case:control 独立建模并纵向拼接结果。
    pairs = _parse_metax_ratio_pairs(ratio_pairs, levels)
    if len(levels) > 2:
        comparisons_dir = os.path.join(output_dir, "comparisons")
        os.makedirs(comparisons_dir, exist_ok=True)
        pair_quant = []
        pair_diff = []
        for case_g, ctrl_g in pairs:
            pair_name = f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', case_g)}_{re.sub(r'[^A-Za-z0-9_.-]+', '_', ctrl_g)}"
            pair_dir = os.path.join(comparisons_dir, pair_name)
            os.makedirs(pair_dir, exist_ok=True)
            mask = np.asarray(groups.isin([case_g, ctrl_g]))
            pair_groups = groups.iloc[np.flatnonzero(mask)]
            pair_X = X[:, mask]
            pair_pca, pair_scores = _fit_pca(pair_X, ncomp_pca, seed)
            _plot_pca(pair_pca, pair_scores, pair_groups,
                      os.path.join(pair_dir, "statistical_analysis_metax_pca_plot.png"))
            pd.DataFrame(pair_scores, columns=[f"PC{i + 1}" for i in range(pair_scores.shape[1])],
                         index=pair_groups.index).to_csv(
                os.path.join(pair_dir, "statistical_analysis_metax_pca_scores.csv"))
            pair_pls, _, _ = _fit_plsda(pair_X, pair_groups, ncomp_plsda, seed)
            _plot_plsda(pair_pls, pair_groups,
                        os.path.join(pair_dir, "statistical_analysis_metax_plsda_plot.png"))
            pair_vip = _vip_scores(pair_pls)
            pair_stat, pair_p, pair_padj, pair_lfc = _differential_stats(pair_X, pair_groups, test_method)
            pair_sig = _significance(pair_p, pair_padj, pair_lfc, use_fdr,
                                     pvalue_threshold, padj_threshold, log2fc_threshold)
            pair_result = _build_diff_table(feature_info, pair_stat, pair_p, pair_padj, pair_lfc,
                                            pair_vip, pair_sig)
            pair_result = pair_result.sort_values(["padj", "pvalue"], na_position="last")
            pair_result.to_csv(os.path.join(pair_dir, "statistical_analysis_metax_result.csv"), index=False)
            pair_result[pair_result["significant"] & (pair_result["vip"] >= vip_threshold)].to_csv(
                os.path.join(pair_dir, "statistical_analysis_metax_differential.csv"), index=False)
            _metax_quant_and_plts(pair_X, pair_groups, feature_info, pair_vip, pair_dir, seed,
                                  comparison_pair=(case_g, ctrl_g))
            pair_quant.append(pd.read_csv(os.path.join(pair_dir, "statistical_analysis_metax_quant_table.csv")))
            pair_diff.append(pair_result)
        pd.concat(pair_quant, ignore_index=True).to_csv(
            os.path.join(output_dir, "statistical_analysis_metax_quant_table.csv"), index=False)
        pd.concat(pair_diff, ignore_index=True).to_csv(
            os.path.join(output_dir, "statistical_analysis_metax_result.csv"), index=False)
        pd.concat([d[d["significant"] & (d["vip"] >= vip_threshold)] for d in pair_diff],
                  ignore_index=True).to_csv(
            os.path.join(output_dir, "statistical_analysis_metax_differential.csv"), index=False)
        with open(os.path.join(output_dir, "statistical_analysis_metax_multigroup_note.txt"), "w") as f:
            f.write("metaX 官方 ratioPairs 逐对比较；每对独立运行并写入 comparisons/<case>_<control>/。\n")
            f.write("comparison pairs: " + ";".join(f"{case}:{control}" for case, control in pairs) + "\n")
            f.write("根目录 quant_table.csv 为各 pair quant 表的纵向合并；pair-specific 图表保留在对应目录。\n")
        with open(os.path.join(output_dir, "statistical_analysis_metax_summary.txt"), "w") as f:
            f.write("metaX Python approximation (official ratioPairs pairwise mode)\n")
            f.write(f"n_features: {X.shape[0]}\nn_samples: {X.shape[1]}\n")
            f.write(f"groups: {' | '.join(map(str, levels))}\n")
            f.write("comparison_pairs: " + ";".join(f"{case}:{control}" for case, control in pairs) + "\n")
            f.write(
                "backend: Python fallback; ratioPairs direction follows official semantics; "
                "PCA/PLS-DA differ from the R pls backend.\n"
            )
        return None

    # PCA
    pca, pca_scores = _fit_pca(X, ncomp_pca, seed)
    _plot_pca(pca, pca_scores, groups,
              os.path.join(output_dir, "statistical_analysis_metax_pca_plot.png"))
    pd.DataFrame(
        pca_scores,
        columns=[f"PC{i + 1}" for i in range(pca_scores.shape[1])],
        index=groups.index,
    ).to_csv(os.path.join(output_dir, "statistical_analysis_metax_pca_scores.csv"))

    # PLS-DA + VIP
    pls, levels, y = _fit_plsda(X, groups, ncomp_plsda, seed)
    _plot_plsda(pls, groups,
                os.path.join(output_dir, "statistical_analysis_metax_plsda_plot.png"))
    vip = _vip_scores(pls)

    # 差异统计
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, test_method)
    significant = _significance(pvalue, padj, log2fc, use_fdr,
                                pvalue_threshold, padj_threshold, log2fc_threshold)

    diff_df = _build_diff_table(feature_info, stat, pvalue, padj, log2fc, vip, significant)
    diff_df = diff_df.sort_values(["padj", "pvalue"], na_position="last")
    diff_df.to_csv(os.path.join(output_dir, "statistical_analysis_metax_result.csv"), index=False)

    # 显著 + VIP 达标子集
    diff_hit = diff_df[diff_df["significant"] & (diff_df["vip"] >= vip_threshold)]
    diff_hit.to_csv(os.path.join(output_dir, "statistical_analysis_metax_differential.csv"), index=False)

    # 火山图（两组时）
    if len(levels) == 2:
        _plot_volcano(diff_df,
                      os.path.join(output_dir, "statistical_analysis_metax_volcano_plot.png"),
                      pvalue_threshold, log2fc_threshold)

        # 官方输出面补齐（peakStat 字段的 Python 近似；两组文件名保持兼容）：
        # quant 表（官方字段名）、4 张散点图、ROC、显著性 Venn、
        # log2ratio 直方图（详见 _metax_quant_and_plts 与 inventory 第 2 节）。
        try:
            _metax_quant_and_plts(X, groups, feature_info, vip, output_dir, seed, comparison_pair=pairs[0])
        except Exception as e:  # noqa: BLE001
            print(f"[metax] 官方输出面补齐失败（不影响核心结果）: {e}")
    else:
        raise AssertionError("unreachable multi-group branch")

    summary = [
        "metaX Python approximation (official peakStat output fields)",
        f"n_features: {X.shape[0]}",
        f"n_samples: {X.shape[1]}",
        f"groups: {' | '.join(map(str, levels))}",
        f"test_method: {test_method}",
        f"use_fdr: {use_fdr}",
        f"significant features: {int(significant.sum())}",
        f"significant & vip>={vip_threshold}: {len(diff_hit)}",
        f"seed: {seed}",
        "official outputs: "
        + ("2-group full set (quant_table/4 scatter/ROC/Venn/log2ratio-hist)"
           if len(levels) == 2
           else "pairwise outputs written under comparisons/"),
    ]
    with open(os.path.join(output_dir, "statistical_analysis_metax_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")

    return None


# =====================================================================
# 2. statistical_analysis_sklearn
# =====================================================================

def statistical_analysis_sklearn_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    test_method: str = "t",
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    seed: int = 123,
):
    """sklearn 统计：PCA + PLS-DA 判别 + 逐特征 t 检验 / Mann-Whitney + BH-FDR + log2FC。

    官方依据（sklearn 1.7.2 / scipy 1.15.3 官方 docstring+源码，见 sklearn_stats 事实清单）：
    - `_fit_pca`：sklearn PCA 行为为 "centered but not scaled"（SVD 前按特征去均值、不缩放），
      直接喂 log2(x+1) 数据不违反官方要求；n_components 预截断即官方
      "between 0 and min(n_samples, n_features)" 约束的规避；
    - `_fit_plsda`：PLSRegression 单目标 1-D y 官方支持（"y : (n_samples,) or (n_samples, n_targets)"）；
      默认 scale=True（内部中心化+缩放）；sklearn 官方未对 "PLSRegression 做 PLS-DA 分类" 背书；
    - `_vip_scores`：sklearn 官方**不提供 VIP**（源码树检索 0 命中），为 Wold 公式手工实现
      （出处：Wold 1993 3D QSAR 章节 / Tenenhaus 1998 / SAS PROC PLS）；
    - `_bh_fdr`：BH-FDR 实现与 R p.adjust(method="fdr") 数值一致（已实测，max|diff|=0）；
    - Welch/Mann-Whitney 用法与 scipy 官方一致（ttest_ind(equal_var=False)=Welch；
      mannwhitneyu 双侧）；
    - log2FC：`mean(log2(v)_g2) - mean(log2(v)_g1)` = log2 空间均值差（几何均值比惯例）；
      文献常见写法为 log2(算术均值比)——两者不等价；"0.58 ≈ 1.5 倍变化"的解释仅在
      算术均值比惯例下成立（定义性差异，非对错问题）。

    行为与输出契约不变（仅注释层面官方对齐）。
    """
    print("\nPerforming statistical analysis using scikit-learn...")
    os.makedirs(output_dir, exist_ok=True)

    X, groups, feature_info = _prepare_data(input_dir, metadata_csv)
    levels = np.unique(groups)

    # PCA + PLS-DA
    pca, pca_scores = _fit_pca(X, ncomp_pca, seed)
    pls, levels, y = _fit_plsda(X, groups, ncomp_plsda, seed)
    vip = _vip_scores(pls)

    # 差异统计
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, test_method)
    significant = _significance(pvalue, padj, log2fc, use_fdr,
                                pvalue_threshold, padj_threshold, log2fc_threshold)

    diff_df = _build_diff_table(feature_info, stat, pvalue, padj, log2fc, vip, significant)
    diff_df = diff_df.sort_values(["padj", "pvalue"], na_position="last")
    diff_df.to_csv(os.path.join(output_dir, "statistical_analysis_sklearn_result.csv"), index=False)

    diff_hit = diff_df[diff_df["significant"] & (diff_df["vip"] >= vip_threshold)]
    diff_hit.to_csv(os.path.join(output_dir, "statistical_analysis_sklearn_differential.csv"), index=False)

    # 组合图：PCA | PLS-DA
    n_pc = pca_scores.shape[1]
    pc1 = pca_scores[:, 0]
    pc2 = pca_scores[:, 1] if n_pc >= 2 else np.zeros_like(pc1)
    sc = pls.x_scores_
    c1 = sc[:, 0]
    c2 = sc[:, 1] if sc.shape[1] >= 2 else np.zeros_like(c1)
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for g in levels:
        idx = np.asarray(groups == g)
        axes[0].scatter(pc1[idx], pc2[idx], label=str(g), s=30)
        axes[1].scatter(c1[idx], c2[idx], label=str(g), s=30)
    axes[0].set_xlabel(f"PC1 ({pca.explained_variance_ratio_[0] * 100:.1f}%)")
    axes[0].set_ylabel(
        f"PC2 ({pca.explained_variance_ratio_[1] * 100:.1f}%)"
        if n_pc >= 2 else "PC2 (not fitted)"
    )
    axes[0].set_title("PCA")
    axes[0].legend()
    axes[1].set_xlabel("Comp 1")
    axes[1].set_ylabel("Comp 2")
    axes[1].set_title("PLS-DA")
    axes[1].legend()
    fig.tight_layout()
    fig.savefig(os.path.join(output_dir, "statistical_analysis_sklearn_pca_plsda.png"), dpi=300)
    plt.close(fig)

    # 火山图（两组时）
    if len(levels) == 2:
        _plot_volcano(diff_df,
                      os.path.join(output_dir, "statistical_analysis_sklearn_volcano_plot.png"),
                      pvalue_threshold, log2fc_threshold)

    summary = [
        "scikit-learn statistical analysis",
        f"n_features: {X.shape[0]}",
        f"n_samples: {X.shape[1]}",
        f"groups: {' | '.join(map(str, levels))}",
        f"test_method: {test_method}",
        f"use_fdr: {use_fdr}",
        f"significant features: {int(significant.sum())}",
        f"significant & vip>={vip_threshold}: {len(diff_hit)}",
        f"seed: {seed}",
    ]
    with open(os.path.join(output_dir, "statistical_analysis_sklearn_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")

    return None


# =====================================================================
# 3. statistical_analysis_dl
# =====================================================================

def statistical_analysis_dl_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    model_type: str = "rf",
    n_estimators: int = 500,
    max_depth: int | None = None,
    cv_folds: int = 5,
    cv_repeats: int = 3,
    importance_threshold: float | None = None,
    top_n_features: int = 50,
    seed: int = 123,
):
    """机器学习判别：随机森林 / 梯度提升区分样本组 + 特征重要度筛选 + 交叉验证准确率 + 混淆矩阵。

    不使用 xgboost/shap（未安装），仅依赖 sklearn。

    官方依据（sklearn 1.7.2 官方 docstring，见 sklearn_stats 事实清单）：
    - feature_importances_ 官方定义："(normalized) total reduction of the criterion brought
      by that feature ... also known as the Gini importance"，并附官方警告：对高基数特征
      （many unique values）可能误导，建议改用 permutation_importance——本项目用于筛选
      （importances >= mean）即该定义；
    - 默认值覆盖（注释说明，行为保留）：RF/GBC 官方 n_estimators 默认 100，本项目默认
      500 为覆盖值；GBC 官方默认 max_depth=3，本项目默认 None（完全生长树）为覆盖值；
    - StratifiedKFold 官方约束：n_splits 至少 2、且不得超过任一类样本数（本项目
      n_folds = max(2, min(cv_folds, min_group_size)) 即该约束的规避）；
      shuffle=True + random_state 用法官方支持（可复现）。

    参数说明：top_n_features 仅记录于 summary（接口兼容占位），未用于结果截断，
    输出契约不变。
    """
    print("\nPerforming statistical analysis using ML classifiers (sklearn)...")
    os.makedirs(output_dir, exist_ok=True)

    X, groups, feature_info = _prepare_data(input_dir, metadata_csv)
    levels = np.unique(groups)
    if len(levels) < 2:
        raise ValueError("DL 判别需要至少两个样本组")

    le = LabelEncoder()
    y = le.fit_transform(groups)
    Xt = X.T  # 样本 x 特征

    min_group_size = min(np.bincount(y))
    if min_group_size < 2:
        raise ValueError("每个样本组至少需要 2 个样本才能做分层交叉验证")
    n_folds = max(2, min(int(cv_folds), min_group_size))

    def _make_model(rs):
        if model_type == "rf":
            return RandomForestClassifier(
                n_estimators=n_estimators, max_depth=max_depth, n_jobs=-1, random_state=rs)
        elif model_type == "gbdt":
            return GradientBoostingClassifier(
                n_estimators=n_estimators, max_depth=max_depth, random_state=rs)
        else:
            raise ValueError("model_type 仅支持 'rf' 或 'gbdt'")

    # 交叉验证（分层 K 折，重抽样），收集 out-of-fold 预测
    oof_true, oof_pred, oof_rep, oof_sample = [], [], [], []
    for rep in range(int(cv_repeats)):
        skf = StratifiedKFold(n_splits=n_folds, shuffle=True, random_state=seed + rep)
        for tr, te in skf.split(Xt, y):
            model = _make_model(seed + rep)
            model.fit(Xt[tr], y[tr])
            oof_true.extend(y[te])
            oof_pred.extend(model.predict(Xt[te]))
            oof_rep.extend([rep] * len(te))
            oof_sample.extend(list(groups.index[te]))
    cv_acc = accuracy_score(oof_true, oof_pred)

    # 全量训练，取特征重要度
    model = _make_model(seed)
    model.fit(Xt, y)
    importances = model.feature_importances_

    # 特征重要度排序表（核心结果）
    th = (importance_threshold if importance_threshold is not None
          else float(np.mean(importances)))
    imp_df = pd.DataFrame({
        _FEATURE_ID: feature_info[_FEATURE_ID],
        _MZ: feature_info[_MZ],
        _RT: feature_info[_RT],
        "importance": importances,
        "significant": importances >= th,
    })
    imp_df = imp_df.sort_values("importance", ascending=False).reset_index(drop=True)
    imp_df.insert(0, "rank", np.arange(1, len(imp_df) + 1))
    imp_df.to_csv(os.path.join(output_dir, "statistical_analysis_dl_result.csv"), index=False)

    # 交叉验证预测结果（每折一行）
    pred_df = pd.DataFrame({
        "repeat": oof_rep,
        "sample": oof_sample,
        "true_group": [str(levels[i]) for i in oof_true],
        "predicted_group": [str(levels[i]) for i in oof_pred],
    })
    pred_df.to_csv(os.path.join(output_dir, "statistical_analysis_dl_predictions.csv"), index=False)

    # 混淆矩阵图
    cm = confusion_matrix(oof_true, oof_pred)
    fig, ax = plt.subplots(figsize=(6, 5))
    im = ax.imshow(cm, interpolation="nearest", cmap="Blues")
    fig.colorbar(im, ax=ax)
    ticks = np.arange(len(levels))
    ax.set_xticks(ticks)
    ax.set_xticklabels([str(label) for label in levels], rotation=45)
    ax.set_yticks(ticks)
    ax.set_yticklabels([str(label) for label in levels])
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color="black")
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title("Confusion Matrix (CV)")
    fig.tight_layout()
    fig.savefig(os.path.join(output_dir, "statistical_analysis_dl_confusion_matrix.png"), dpi=300)
    plt.close(fig)

    # 摘要（accuracy 写入）
    summary = [
        "DL-classifier statistical analysis (sklearn)",
        f"model_type: {model_type}",
        f"n_estimators: {n_estimators}",
        f"max_depth: {max_depth}",
        f"cv_folds: {n_folds}, cv_repeats: {int(cv_repeats)}",
        f"n_samples: {Xt.shape[0]}, n_features: {Xt.shape[1]}",
        f"groups: {' | '.join(map(str, levels))}",
        f"cv_accuracy: {cv_acc:.4f}",
        f"top_n_features: {int(top_n_features)}",
        f"importance_threshold: {th:.6f}",
        f"seed: {seed}",
    ]
    with open(os.path.join(output_dir, "statistical_analysis_dl_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")

    return None


# =====================================================================
# 4. statistical_analysis_simca（SIMCA 对齐输出）
#    R/ropls OPLS-DA 首选 + Python OPLS-DA 近似回退
# =====================================================================

_R_MISSING_EXIT = 20

# D23 核心结果文件名：<工具名>_result.csv
_SIMCA_RESULT = "statistical_analysis_simca_result.csv"
_METABO_RESULT = "statistical_analysis_metaboanalyst_result.csv"


def _resolve_metadata_csv(input_dir: str, metadata_csv: str | None) -> str:
    """解析 metadata_csv：显式传入（校验存在）或从 input_dir 自动发现 metadata 文件。"""
    if metadata_csv:
        if not os.path.isfile(metadata_csv):
            raise FileNotFoundError(f"metadata_csv 不存在: {metadata_csv}")
        return metadata_csv
    for name in ("metadata.csv", "sample_metadata.csv", "group_metadata.csv", "samples.csv"):
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            return p
    raise FileNotFoundError(
        "metadata_csv 未提供，且 input_dir 下未找到 metadata.csv 等元数据文件"
    )


def _run_r_proc(r_script: str) -> subprocess.CompletedProcess | None:
    """执行 R 脚本子进程（含 .libPaths 隔离前缀，脚本内自带），返回 CompletedProcess。

    Rscript 不可用返回 None。超时行为由上层 subprocess 约定控制（MCP 承诺的超时不变）。
    """
    try:
        rscript = _get_rscript()
    except FileNotFoundError as e:
        print(f"[R] Rscript 不可用，切换到 Python 近似回退: {e}")
        return None
    with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False) as f:
        f.write(r_script)
        r_file = f.name
    try:
        proc = subprocess.run([rscript, r_file], capture_output=True, text=True)
    finally:
        os.unlink(r_file)
    return proc


def _run_r_script(r_script: str) -> bool:
    """执行 R 脚本子进程。

    返回 True 表示成功；返回 False 仅表示 R 不可用或必需 R 包缺失
    （约定 R 侧 quit(status=20) 表示缺包）。其他脚本失败直接抛出，保留退出码和 stderr。
    """
    proc = _run_r_proc(r_script)
    if proc is None:
        return False
    if proc.returncode == 0:
        return True
    if proc.returncode == _R_MISSING_EXIT:
        print("[R] 缺少必需 R 包，切换到 Python 近似回退。")
        return False
    detail = (proc.stderr or proc.stdout or "").strip()
    raise RuntimeError(f"R 脚本执行失败 (code={proc.returncode}): {detail[-1500:]}")


def _run_r_script_code(r_script: str) -> int:
    """执行 R 脚本并返回原始退出码；Rscript 不可用返回 -1。

    供需要在退出码层级分流的调用方使用（如 SIMCA 多组显式分流：R 侧 quit(status=22)）。
    """
    proc = _run_r_proc(r_script)
    if proc is not None and proc.returncode:
        detail = "\n".join(part for part in (proc.stdout, proc.stderr) if part)
        print(f"[R] exit={proc.returncode}: {detail.strip()[-6000:]}")
    return -1 if proc is None else int(proc.returncode)


def _autoscale(X: np.ndarray) -> np.ndarray:
    """按行（特征）autoscale：center + scale（与 R 的 scale() 一致，ddof=1）。"""
    mu = np.nanmean(X, axis=1, keepdims=True)
    sd = np.nanstd(X, axis=1, ddof=1)
    sd[sd == 0] = 1.0
    return (X - mu) / sd[:, None]


def _opls_da_python(
    X: np.ndarray,
    y: np.ndarray,
    ortho_components: int = 1,
    seed: int = 123,
) -> dict:
    """Python OPLS-DA（Trygg & Wold 2002），ropls 依赖不可用时的近似回退。

    X: 特征 x 样本（已 log2(x+1) 变换，函数内做逐特征 autoscale）。
    y: 二分类数值编码（0/1）。

    返回 dict: X(scaled), Xlog, t_pred, ortho_scores, ortho_loadings, p_pred(loading), pcorr,
    vip, t2, ucl, n_components。
    """
    Xlog = X
    Xsc = _autoscale(Xlog)
    Xt = Xsc.T  # 样本 x 特征
    yc = y - y.mean()
    n, p = Xt.shape
    X_work = Xt.copy()
    ortho_scores: list[np.ndarray] = []
    ortho_weights: list[np.ndarray] = []
    ortho_loadings: list[np.ndarray] = []

    # 逐正交分量分解（正交分量 = 与 y 正交的结构性变异）
    for _ in range(int(ortho_components)):
        w = X_work.T @ yc
        nw = np.linalg.norm(w)
        if nw == 0:
            break
        w = w / nw
        t = X_work @ w
        p_ = X_work.T @ t / (t @ t)
        w_o = p_ - (w @ p_) / (w @ w) * w
        nwo = np.linalg.norm(w_o)
        if nwo < 1e-12:
            break
        w_o = w_o / nwo
        t_o = X_work @ w_o
        p_o = X_work.T @ t_o / (t_o @ t_o)
        X_work = X_work - np.outer(t_o, p_o)
        ortho_scores.append(t_o)
        ortho_weights.append(w_o)
        ortho_loadings.append(p_o)

    # 残差空间上的最终预测分量
    w_pred = X_work.T @ yc
    nw = np.linalg.norm(w_pred)
    if nw == 0:
        raise ValueError("组间预测方向为零（无法构建 OPLS 模型）")
    w_pred = w_pred / nw
    t_pred = X_work @ w_pred

    # 原空间预测 loading p[1] 与 p(corr)[1]
    p_pred = Xt.T @ t_pred / (t_pred @ t_pred)
    tc = t_pred - t_pred.mean()
    denom = np.sqrt((Xt**2).sum(axis=0) * (tc**2).sum())
    pcorr = (Xt.T @ tc) / np.where(denom == 0, 1.0, denom)

    # VIP（经典 Wold 公式，跨预测 + 正交分量；正交分量对 y 几乎无贡献 → SS≈0）。
    # 注意：与 R/ropls 首选路径的 VIP4,p（Galindo-Prieto 2014）**度量不同**（ropls 事实清单 §5.4），
    # 同一数据两路径输出系统性不一致；经典 VIP 官方明示不适用于 OPLS。
    comps = [t_pred] + ortho_scores
    weights = [w_pred] + ortho_weights
    ss = np.array([(t @ yc) ** 2 / (t @ t) for t in comps])
    ss_total = ss.sum()
    if ss_total <= 0:
        vip = np.zeros(p)
    else:
        W = np.vstack(weights)
        Wn = np.linalg.norm(W, axis=1, keepdims=True)
        Wn[Wn == 0] = 1.0
        vip = np.sqrt(p * np.sum(ss[:, None] * (W / Wn) ** 2, axis=0) / ss_total)

    # Hotelling T2 诊断
    S = np.vstack([t_pred] + ortho_scores).T  # 样本 x 分量
    sds = S.std(axis=0, ddof=1)
    sds[sds == 0] = 1.0
    t2 = np.sum((S / sds) ** 2, axis=1)
    nc, ns = S.shape[1], n
    if nc > 0 and ns > nc + 1:
        ucl = nc * (ns - 1) / (ns - nc) * sp_stats.f.ppf(0.95, nc, ns - nc)
    else:
        ucl = float("nan")

    return {
        "X": Xsc,
        "Xlog": Xlog,
        "t_pred": t_pred,
        "ortho_scores": ortho_scores,
        "ortho_loadings": ortho_loadings,
        "p_pred": p_pred,
        "pcorr": pcorr,
        "vip": vip,
        "t2": t2,
        "ucl": ucl,
        "n_components": S.shape[1],
    }


def _plot_s_plot(loading: np.ndarray, pcorr: np.ndarray, outpath: str, title: str) -> None:
    """S-plot：横轴 scaled loading p[1]，纵轴 p(corr)[1]。

    自定义诊断（Wiklund 2008 S-plot）：官方 ?plot.opls typeVc 图集无此类
    （官方离群诊断为 score/orthogonal distances, Hubert 2005）——非官方图，见 ropls 事实清单 §5.3。
    """
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(loading, pcorr, s=18, c="#4682b4", alpha=0.7)
    ax.axhline(0, color="grey", lw=0.8, ls="--")
    ax.axvline(0, color="grey", lw=0.8, ls="--")
    ax.set_xlabel("p[1] (scaled loading)")
    ax.set_ylabel("p(corr)[1]")
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _plot_hotelling_t2(t2: np.ndarray, ucl: float, sample_names: list[str], outpath: str) -> None:
    """Hotelling T² 诊断图（柱状 + UCL 阈值线）。

    自定义诊断（经典多变量统计 T²，UCL 用 F 分布 95% 控制限）：官方 plot.opls 图集无此类
    （官方离群诊断为 score/orthogonal distances, Hubert 2005）——非官方图，见 ropls 事实清单 §5.3。
    """
    fig, ax = plt.subplots(figsize=(7, 5))
    colors = ["#d62728" if (not np.isnan(ucl) and v > ucl) else "#7f7f7f" for v in t2]
    ax.bar(np.arange(len(t2)), t2, color=colors)
    ax.set_xticks(np.arange(len(t2)))
    ax.set_xticklabels(sample_names, rotation=90, fontsize=6)
    if not np.isnan(ucl):
        ax.axhline(ucl, color="red", lw=1.2, ls="--", label=f"UCL={ucl:.2f}")
        ax.legend()
    ax.set_xlabel("Sample")
    ax.set_ylabel("Hotelling T2")
    ax.set_title("OPLS-DA Hotelling T2 diagnostic")
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _plot_vip(vip: np.ndarray, feature_ids: list[str], vip_threshold: float, outpath: str) -> None:
    """VIP 排序条形图。"""
    order = np.argsort(-vip)
    v = vip[order]
    ids = [feature_ids[i] for i in order]
    colors = ["#d62728" if x > vip_threshold else "#7f7f7f" for x in v]
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.bar(np.arange(len(v)), v, color=colors)
    ax.axhline(vip_threshold, color="red", lw=1.0, ls="--")
    ax.set_xticks(np.arange(len(v)))
    ax.set_xticklabels(ids, rotation=90, fontsize=6)
    ax.set_xlabel("Feature")
    ax.set_ylabel("VIP")
    ax.set_title("OPLS-DA VIP scores (sorted)")
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _build_ropls_script(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    pred_components: int,
    ortho_components: int | None,
    n_permutations: int,
    vip_threshold: float,
    pvalue_threshold: float,
    padj_threshold: float,
    log2fc_threshold: float,
    use_fdr: bool,
    seed: int,
    transform_method: str = "log2p1",
    scale_method: str = "autoscale",
    input_type: str = "feature_table",
    matrix_schema: dict | None = None,
    comparison_groups: list[str] | None = None,
    cv_folds: int | None = None,
) -> str:
    """构造 R/ropls OPLS-DA 脚本（R 侧退出码约定：20=缺 ropls；21=其他错误；22=多组不支持）。

    官方出处：ropls 1.38.0 官方 help/vignette（本机 rlib_B）；Thévenot et al. 2015
    J Proteome Res 14(8):3322-3335；Trygg & Wold 2002 J Chemometrics 16:119-128（OPLS）。

    参数语义（官方默认，见 ropls 事实清单）：
    - orthoI 缺省取 1（本项目固定）：官方默认 orthoI=0 是 PLS 而非 OPLS；orthoI=NA 由
      CV 自动选择正交分量数（最多 9）。本项目固定 1 的原因：样本量小时 CV 自动选择得
      空模型（scoreMN 0x0）导致下标越界——项目实测经验（ropls 事实清单 §7 未确认项，
      非官方默认），故不做自动选择；
    - permI 默认 100 合法保留：官方默认 20（单响应模型），vignette 建议稳定性检验可
      增至 1000（permI 可调）；
    - scaleC="none" + 外部 autoscale（log2(x+1) 再逐特征 scale）：数学等价官方默认
      scaleC="standard"（对已标准化输入），但官方 'none' 不做任何处理、xMeanVn/xSdVn
      置 0（原始尺度元数据丢失，ropls 事实清单 §3.2/§4.1 标注）。
    """
    ortho_r = "1" if ortho_components is None else str(int(ortho_components))
    if cv_folds is not None and (isinstance(cv_folds, bool) or not isinstance(cv_folds, int) or cv_folds < 2):
        raise ValueError("OPLS cv_folds must be an integer >= 2")
    crossval_r = "" if cv_folds is None else f"crossvalI = {cv_folds},"
    input_csv, metadata = _write_statistical_input_views(
        input_dir, metadata_csv, output_dir, input_type, matrix_schema, biological_only=True,
        comparison_groups=comparison_groups)
    transform_r = {"log2p1": "log2(Xmat + 1)", "none": "Xmat", "log10": "log10(Xmat)"}.get(transform_method)
    scale_r = {"autoscale": "scale(v)", "pareto": "(v - mean(v)) / sqrt(sd(v))",
               "center": "v - mean(v)", "none": "v"}.get(scale_method)
    if transform_r is None or scale_r is None:
        raise ValueError("unsupported ropls preprocessing")
    input_csv = input_csv.replace(os.sep, "/")
    metadata = metadata.replace(os.sep, "/")
    outdir = output_dir.replace(os.sep, "/")
    use_fdr_r = "TRUE" if use_fdr else "FALSE"
    return f'''
{_r_libpaths_prefix()}
if (!requireNamespace("ropls", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(ropls))
library(readr)
library(dplyr)

input_csv <- "{input_csv}"
metadata_csv <- "{metadata}"
outdir <- "{outdir}"

predI <- {pred_components}
orthoI <- {ortho_r}
permI <- {n_permutations}
vip_threshold <- {vip_threshold}
pvalue_threshold <- {pvalue_threshold}
padj_threshold <- {padj_threshold}
log2fc_threshold <- {log2fc_threshold}
use_fdr <- {use_fdr_r}
seed <- {seed}

dir.create(outdir, showWarnings = FALSE, recursive = TRUE)

feature_df <- read_csv(input_csv, col_types = cols(feature_id = col_character()), show_col_types = FALSE)
metadata <- read_csv(metadata_csv, col_types = cols(Sample = col_character()), show_col_types = FALSE)
metadata$Sample <- as.character(metadata$Sample)

if (!all(c("Sample", "Group") %in% colnames(metadata))) {{
    stop("metadata must contain Sample and Group columns")
}}

sample_cols <- setdiff(colnames(feature_df), c("feature_id", "mz", "rt_med"))
if (length(sample_cols) == 0) {{
    stop("No sample columns found in feature table")
}}

metadata <- metadata %>% dplyr::filter(Sample %in% sample_cols)
if (nrow(metadata) == 0) {{
    stop("No matched samples between metadata and feature table")
}}
sample_cols <- metadata$Sample

Xmat <- as.matrix(feature_df[, sample_cols, drop = FALSE])
keep <- apply(Xmat, 1, function(v) max(v) > min(v))
constant_raw <- feature_df$feature_id[!keep]
if (!any(keep)) {{
    stop("All features have zero variance")
}}
Xmat <- Xmat[keep, , drop = FALSE]
feature_df <- feature_df[keep, , drop = FALSE]

Xlog <- {transform_r}
if (any(!is.finite(Xlog))) stop("non-finite transformed input")
# Test the transformed values directly: sd() can return a rounding residue
# for identical values, and a transform can collapse distinct raw doubles.
varying <- apply(Xlog, 1, function(v) max(v) > min(v))
constant_ids <- c(constant_raw, feature_df$feature_id[!varying])
write.csv(data.frame(feature_id=constant_ids,
                     reason=rep("constant_in_model_input", length(constant_ids))),
          file.path(outdir, "ropls_constant_features.csv"), row.names=FALSE)
if (!any(varying)) stop("All transformed features have zero variance")
Xlog <- Xlog[varying, , drop = FALSE]
Xmat <- Xmat[varying, , drop = FALSE]
feature_df <- feature_df[varying, , drop = FALSE]
Xsc <- t(apply(Xlog, 1, function(v) {scale_r}))
if (any(!is.finite(Xsc))) stop("non-finite scaled model input")
rownames(Xsc) <- feature_df$feature_id
colnames(Xsc) <- sample_cols
X_samples <- t(Xsc)                    # 样本 x 特征，供 opls
write.csv(cbind(sample=rownames(X_samples), as.data.frame(X_samples, check.names=FALSE)),
          file.path(outdir, "ropls_model_input.csv"), row.names=FALSE)

Y <- factor(metadata$Group)
write.csv(data.frame(group=levels(Y)), file.path(outdir,"ropls_group_levels.csv"), row.names=FALSE)
set.seed(seed)

# OPLS-DA 官方仅支持二分类（ropls 1.38.0 多组实测报错原文：
# "ERROR: OPLS-DA only available for binary classification (use PLS-DA for multiple classes)"，
# see ropls 事实清单 §4.3）；多组显式 quit(status=22) → 外层改走 Python PLS-DA 等价分支。
if (nlevels(Y) != 2) quit(status = 22)

# opls() 官方参数语义（ropls 1.38.0，见事实清单）：
# - predI：OPLS 时官方自动固定为 1（显式 1 合法）；
# - orthoI：官方默认 0 是 PLS 而非 OPLS；本项目固定 1（原因见 _build_ropls_script docstring）；
# - permI：默认 100 合法保留（官方默认 20，vignette 建议可增至 1000）；
# - scaleC="none"：官方不做处理；输入已外部 autoscale → 数学等价官方 "standard"。
model <- tryCatch(
    opls(x = X_samples, y = Y,
         predI = predI, orthoI = orthoI, permI = permI,
         {crossval_r}
         scaleC = "none", info.txtC = "none",
         fig.pdfC = "none"),
    error = function(e) {{
        cat("opls error:", conditionMessage(e), "\\n")
        quit(status = 21)
    }}
)

# ---- 关键量提取 ----
# OPLS 的 VIP 度量：ropls 官方 vipVn 为 VIP4,p（Galindo-Prieto et al. 2014, J Chemometrics
# 28:623-632，"Variable Importance for Prediction"）；官方文档明示经典 VIP 不适用于 OPLS
# ——注意与 Python 回退路径（经典 Wold VIP）度量不同（ropls 事实清单 §5.4）。
feat_ids <- names(model@vipVn)
if (is.null(feat_ids)) {{
    feat_ids <- rownames(model@loadingMN)
}}
feat_ids <- feat_ids[!is.na(feat_ids)]

t_pred <- model@scoreMN[, 1]
loading <- model@loadingMN[, 1]
names(loading) <- rownames(model@loadingMN)
pcorr_vec <- as.numeric(cor(t(Xsc), t_pred))
names(pcorr_vec) <- rownames(Xsc)
vip_vec <- as.numeric(model@vipVn[feat_ids])
names(vip_vec) <- feat_ids

# ---- 两组差异统计（log2fc 基于 log2 变换后的 Xlog）----
if (nlevels(Y) == 2) {{
    idx1 <- which(Y == levels(Y)[1])
    idx2 <- which(Y == levels(Y)[2])
    mean1 <- rowMeans(Xlog[, idx1, drop = FALSE], na.rm = TRUE)
    mean2 <- rowMeans(Xlog[, idx2, drop = FALSE], na.rm = TRUE)
    log2fc <- mean2 - mean1
    pvals <- apply(Xsc, 1, function(v) {{
        tryCatch(t.test(v[idx1], v[idx2])$p.value, error = function(e) NA_real_)
    }})
    padj <- p.adjust(pvals, method = "fdr")
}} else {{
    log2fc <- rep(NA_real_, nrow(Xsc))
    pvals <- rep(NA_real_, nrow(Xsc))
    padj <- rep(NA_real_, nrow(Xsc))
}}
names(log2fc) <- rownames(Xsc)
names(pvals) <- rownames(Xsc)
names(padj) <- rownames(Xsc)

# ---- Hotelling T2 诊断（自定义诊断，非官方图集）----
# 官方 ?plot.opls 的 typeVc 枚举（correlation/outlier/overview/permutation/predict-*/summary/
# x-loading/x-score/x-variance/xy-score/xy-weight）中无 "s-plot" 与 "hotelling"；
# 官方离群诊断为 score/orthogonal distances（Hubert 2005 稳健距离）。S-plot（Wiklund 2008）
# 与 Hotelling T²（经典多变量统计）在限定官方来源（D1/D2/H*/V1）中无定义，为脚本自定义诊断。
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
T2 <- rowSums(sweep(Scores, 2, apply(Scores, 2, sd), "/")^2)
names(T2) <- rownames(Scores)
if (pcomp > 0 && n > pcomp + 1) {{
    ucl_t2 <- pcomp * (n - 1) / (n - pcomp) * qf(0.95, pcomp, n - pcomp)
}} else {{
    ucl_t2 <- NA_real_
}}

# ---- 结果表（D23: statistical_analysis_simca_result.csv）----
res_df <- data.frame(
    feature_id = feat_ids,
    vip = as.numeric(vip_vec[feat_ids]),
    loading_p1 = as.numeric(loading[feat_ids]),
    pcorr = as.numeric(pcorr_vec[feat_ids]),
    stringsAsFactors = FALSE
)
if ("mz" %in% colnames(feature_df)) {{
    mz_map <- setNames(as.numeric(feature_df$mz), feature_df$feature_id)
    res_df$mz <- mz_map[res_df$feature_id]
}}
if ("rt_med" %in% colnames(feature_df)) {{
    rt_map <- setNames(as.numeric(feature_df$rt_med), feature_df$feature_id)
    res_df$rt_med <- rt_map[res_df$feature_id]
}}
res_df$log2fc <- as.numeric(log2fc[res_df$feature_id])
res_df$pvalue <- as.numeric(pvals[res_df$feature_id])
res_df$padj <- as.numeric(padj[res_df$feature_id])
res_df$significant <- res_df$vip >= vip_threshold
if (nlevels(Y) == 2) {{
    if (use_fdr) {{
        res_df$significant <- res_df$significant & !is.na(res_df$padj) &
            res_df$padj < padj_threshold & abs(res_df$log2fc) >= log2fc_threshold
    }} else {{
        res_df$significant <- res_df$significant & !is.na(res_df$pvalue) &
            res_df$pvalue < pvalue_threshold & abs(res_df$log2fc) >= log2fc_threshold
    }}
}}
res_df <- res_df[order(-res_df$vip), ]
write.csv(res_df, file.path(outdir, "{_SIMCA_RESULT}"), row.names = FALSE)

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
        col = ifelse(vip_ord > vip_threshold, "#d62728", "#7f7f7f"),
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
saveRDS(model, file.path(outdir, "ropls_model.rds"))
writeLines(capture.output(sessionInfo()), file.path(outdir, "sessionInfo.txt"))
writeLines(c(paste0("ropls_version=", packageVersion("ropls")),
             paste0("native_crossvalI=", formals(ropls::opls)$crossvalI),
             paste0("effective_crossvalI=", {cv_folds if cv_folds is not None else 'formals(ropls::opls)$crossvalI'})),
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
if (ncol(tcmn2) >= 2 && nrow(xmodel_mn) == nrow(tcmn2)) {{
    mah_inv <- tryCatch(solve(cov(tcmn2)), error = function(e) NULL)
    if (!is.null(mah_inv)) {{
        sds_vn <- apply(tcmn2, 1, function(x) sqrt(drop(t(as.matrix(x)) %*% mah_inv %*% as.matrix(x))))
    }} else {{
        sds_vn <- rep(NA_real_, nrow(tcmn2))
    }}
    resid_mn <- xmodel_mn - tcrossprod(tcmn2, pcmn2)
    ods_vn <- apply(resid_mn, 1, function(x) sqrt(drop(crossprod(x[complete.cases(x)]))))
    thr_sd <- sqrt(qchisq(0.975, 2))
    thr_od <- (mean(ods_vn^(2/3), na.rm = TRUE) + sd(ods_vn^(2/3), na.rm = TRUE) * qnorm(0.975))^(3/2)
    is_out <- (!is.na(sds_vn) & sds_vn > thr_sd) | (!is.na(ods_vn) & ods_vn > thr_od)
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
    writeLines("离群诊断跳过：得分矩阵不足二维或与模型矩阵维度不匹配",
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

writeLines(c("statistical_analysis_simca (R/ropls; not commercial SIMCA)",
             sprintf("features_retained=%d", nrow(res_df)),
             sprintf("significant=%d", sum(res_df$significant)),
             sprintf("n_samples=%d", n),
             sprintf("groups=%s", paste(levels(Y), collapse = "|")),
             "vip_metric=VIP4,p (ropls official, Galindo-Prieto 2014; differs from Python fallback classical Wold VIP)",
             "note: S-plot / Hotelling T2 are custom diagnostics (absent from official plot.opls types)",
             "official outputs: permutation.csv+permutation_plot (suppLs$permMN), score_plot (official x-score),",
             "  outlier_distances.csv+outlier_plot (official SD/OD, .plotF), ortho_scores/ortho_loadings (slots)"),
           file.path(outdir, "statistical_analysis_simca_summary.txt"))
'''


# =====================================================================
# SIMCA 官方输出面补齐（Python 回退侧等价；官方依据见 inventory 第 3 节）
# =====================================================================

def _simca_score_plot(x: np.ndarray, y: np.ndarray | None, groups: pd.Series,
                      outpath: str, xlabel: str = "t1", ylabel: str = "to1",
                      title: str = "Scores (OPLS-DA)") -> None:
    """x-score 图（官方 plot.opls "x-score"）：OPLS 横轴预测得分 t1、纵轴正交得分 to1；
    近似官方样式（组色 + Hotelling 椭圆）。"""
    x = np.asarray(x, dtype=float)
    if y is None:
        y = np.zeros_like(x)
        ylabel = f"{ylabel} (none: single predictive component)"
    else:
        y = np.asarray(y, dtype=float)
    fig, ax = plt.subplots(figsize=(6, 5))
    colors = ["black", "red"] + [f"C{i}" for i in range(2, len(np.unique(groups)) + 2)]
    for i, g in enumerate(np.unique(groups)):
        idx = np.asarray(groups == g)
        ax.scatter(x[idx], y[idx], s=30, color=colors[i % len(colors)], label=str(g))
    n = len(x)
    if n > 3 and np.std(y) > 0:
        hot_fis = (n - 1) * 2 * (n ** 2 - 1) / (n * n * (n - 2)) * sp_stats.f.ppf(0.95, 2, n - 2)
        theta = np.linspace(0, 2 * np.pi, 100)
        ax.plot(np.sqrt(np.var(x) * hot_fis) * np.cos(theta),
                np.sqrt(np.var(y) * hot_fis) * np.sin(theta), color="grey", lw=1.2)
    ax.axhline(0, color="grey", lw=0.8)
    ax.axvline(0, color="grey", lw=0.8)
    ax.set_xlabel("t1")
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.legend()
    fig.tight_layout()
    fig.savefig(outpath, dpi=300)
    plt.close(fig)


def _simca_permutation_csv_note(output_dir: str) -> None:
    """Python 回退无置换分布（ropls permI 在 R 路径提供）：写同结构空表 + 说明文件。"""
    pd.DataFrame(columns=["perm_i", "R2X(cum)", "R2Y(cum)", "Q2(cum)",
                          "RMSEE", "pre", "ort", "sim"]).to_csv(
        os.path.join(output_dir, "statistical_analysis_simca_permutation.csv"), index=False)
    with open(os.path.join(output_dir, "statistical_analysis_simca_permutation.note.txt"), "w") as f:
        f.write(
            "Python OPLS-DA 回退无置换检验：官方 ropls permI 提供全量置换分布"
            "（@suppLs$permMN，列 R2X(cum)/R2Y(cum)/Q2(cum)/RMSEE/pre/ort/sim）与图；"
            "回退路径未实现置换（模型 R2Y/Q2/pR2Y/pQ2 均为 na，见 model_summary.csv）。\n"
        )


def _simca_outlier_outputs(tcmn: np.ndarray, pcmn: np.ndarray, xmodel: np.ndarray,
                           sample_names: list[str], output_dir: str) -> None:
    """官方离群诊断（.plotF outlier 分支逐字）：SD = 经验协方差 Mahalanobis（tCompMN）；
    OD = ‖X − T·P'‖ 重建残差；阈值 SD=sqrt(qchisq(0.975,2))、OD=(mean(od^(2/3))+
    sd(od^(2/3))·qnorm(0.975))^(3/2)；离群 = SD>thr1 | OD>thr2 → CSV + 图。"""
    tcmn = np.asarray(tcmn, dtype=float)
    pcmn = np.asarray(pcmn, dtype=float)
    xmodel = np.asarray(xmodel, dtype=float)
    n = tcmn.shape[0]
    if tcmn.shape[1] < 2 or xmodel.shape[0] != n:
        with open(os.path.join(output_dir, "statistical_analysis_simca_outlier_distances.note.txt"), "w") as f:
            f.write("离群诊断跳过：得分矩阵不足二维或与模型矩阵维度不匹配。\n")
        return
    try:
        mah_inv = np.linalg.inv(np.cov(tcmn.T))
        sds = np.array([np.sqrt(np.asarray(x).T @ mah_inv @ np.asarray(x)) for x in tcmn])
    except np.linalg.LinAlgError:
        sds = np.full(n, np.nan)
    resid = xmodel - tcmn @ pcmn.T
    ods = np.sqrt(np.nansum(resid ** 2, axis=1))
    thr_sd = float(np.sqrt(sp_stats.chi2.ppf(0.975, 2)))
    od23 = ods[~np.isnan(ods)]
    thr_od = float((np.mean(od23 ** (2 / 3)) + np.std(od23 ** (2 / 3)) * sp_stats.norm.ppf(0.975)) ** (3 / 2)) \
        if len(od23) else float("nan")
    is_out = ((~np.isnan(sds)) & (sds > thr_sd)) | ((~np.isnan(ods)) & (ods > thr_od))
    pd.DataFrame({
        "sample": sample_names[: n],
        "score_distance": sds,
        "orthogonal_distance": ods,
        "sd_threshold": thr_sd,
        "od_threshold": thr_od,
        "is_outlier": is_out,
    }).to_csv(os.path.join(output_dir, "statistical_analysis_simca_outlier_distances.csv"), index=False)
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(sds[~is_out], ods[~is_out], s=30, c="#7f7f7f", marker="s")
    if is_out.any():
        ax.scatter(sds[is_out], ods[is_out], s=30, c="#d62728", marker="s")
        for i in np.where(is_out)[0]:
            ax.annotate(str(sample_names[i]), (sds[i], ods[i]), fontsize=6, color="red")
    ax.axvline(thr_sd, ls="--", color="grey")
    ax.axhline(thr_od, ls="--", color="grey")
    ax.set_xlabel("Score distance (SD)")
    ax.set_ylabel("Orthogonal distance (OD)")
    ax.set_title("Observation diagnostics (official SD/OD)")
    fig.tight_layout()
    fig.savefig(os.path.join(output_dir, "statistical_analysis_simca_outlier_plot.png"), dpi=300)
    plt.close(fig)


def _simca_ortho_outputs(ortho_scores: list[np.ndarray], ortho_loadings: list[np.ndarray],
                         sample_names: list[str], feature_ids: list[str], output_dir: str) -> None:
    """正交得分/载荷（官方 orthoScoreMN / orthoLoadingMN 等价）。"""
    k = min(len(ortho_scores), len(ortho_loadings))
    if k == 0:
        with open(os.path.join(output_dir, "statistical_analysis_simca_ortho_scores.note.txt"), "w") as f:
            f.write("模型无正交分量（orthoI=0），无 ortho 输出。\n")
        return
    sc_mat = np.column_stack([np.asarray(o) for o in ortho_scores[:k]])
    pd.DataFrame(sc_mat, index=sample_names[: sc_mat.shape[0]],
                 columns=[f"to{i + 1}" for i in range(k)]).to_csv(
        os.path.join(output_dir, "statistical_analysis_simca_ortho_scores.csv"))
    lod_mat = np.column_stack([np.asarray(o) for o in ortho_loadings[:k]])
    lod = pd.DataFrame(lod_mat, columns=[f"to{i + 1}" for i in range(k)])
    lod.insert(0, "Feature", feature_ids)
    lod.to_csv(os.path.join(output_dir, "statistical_analysis_simca_ortho_loadings.csv"), index=False)


def _simca_python_fallback(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    ortho_components: int,
    vip_threshold: float,
    pvalue_threshold: float,
    padj_threshold: float,
    log2fc_threshold: float,
    use_fdr: bool,
    seed: int,
) -> None:
    """SIMCA Python OPLS-DA 近似实现，写同结构输出。

    与 R/ropls 首选路径的差异（ropls 事实清单 §5.4/§5.5）：
    - VIP 度量不同：Python 回退为**经典 Wold VIP**（跨预测+正交分量累计 SS 加权）；
      R 路径为 ropls 官方 VIP4,p（Galindo-Prieto 2014，仅预测分量）——同一数据两路径输出
      系统性不一致，summary 与 model_summary 中标注；
    - 无置换检验：model_summary 中 R2Y/Q2/pR2Y/pQ2 记 "na"（官方 permI 提供 R2Y/Q2 显著性）；
    - S-plot / Hotelling T² 为自定义诊断（官方 plot.opls 无此两类，官方离群诊断为
      score/orthogonal distances, Hubert 2005）；
    - 多组（>2 类）走 PLS-DA 近似（官方多类 PLS-DA 亦声明 "indicative only"）。
    """
    X, groups, feature_info = _prepare_data(input_dir, metadata_csv)
    levels = np.unique(groups)
    le = LabelEncoder()
    y = le.fit_transform(groups)

    if len(levels) == 2:
        res = _opls_da_python(X, y.astype(float), ortho_components, seed)
        vip = res["vip"]
        pcorr = res["pcorr"]
        loading = res["p_pred"]
        scores = np.vstack([res["t_pred"]] + res["ortho_scores"]).T
        t2 = res["t2"]
        ucl = res["ucl"]
        n_components = res["n_components"]
        x_model = res["X"].T            # 样本×特征（autoscaled）= 官方 xModelMN 等价
        t_pred_1 = res["t_pred"]
        ortho_s = res["ortho_scores"]
        ortho_l = res["ortho_loadings"]
        pcmn = (np.column_stack([res["p_pred"]] + ortho_l) if ortho_l
                else np.asarray(res["p_pred"])[:, None])
    else:
        # 多组：PLS-DA 预测分量近似（OPLS 等价的判别向量），S-plot/T² 基于其得分
        n_comp = max(2, min(2, len(levels) - 1))
        pls, levels, ynum = _fit_plsda(X, groups, ncomp=n_comp, seed=seed)
        scores = pls.x_scores_
        vip = _vip_scores(pls)
        Xsc = _autoscale(X).T
        t1 = scores[:, 0]
        tc = t1 - t1.mean()
        denom = np.sqrt((Xsc**2).sum(axis=0) * (tc**2).sum())
        pcorr = (Xsc.T @ tc) / np.where(denom == 0, 1.0, denom)
        loading = pls.x_weights_[:, 0]
        sds = scores.std(axis=0, ddof=1)
        sds[sds == 0] = 1.0
        t2 = np.sum((scores / sds) ** 2, axis=1)
        nc, ns = scores.shape[1], scores.shape[0]
        ucl = nc * (ns - 1) / (ns - nc) * sp_stats.f.ppf(0.95, nc, ns - nc) if ns > nc + 1 else float("nan")
        n_components = scores.shape[1]
        x_model = Xsc
        t_pred_1 = scores[:, 0]
        ortho_s = []
        ortho_l = []
        pcmn = pls.x_loadings_

    # 差异统计（两组 t 检验 / 多组 ANOVA）+ BH-FDR
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, "t")
    sig_diff = _significance(pvalue, padj, log2fc, use_fdr,
                             pvalue_threshold, padj_threshold, log2fc_threshold)
    significant = np.asarray(vip) >= vip_threshold
    if len(levels) == 2:
        significant = significant & sig_diff

    result = pd.DataFrame({
        _FEATURE_ID: feature_info[_FEATURE_ID],
        "vip": vip,
        "loading_p1": loading,
        "pcorr": pcorr,
        _MZ: feature_info[_MZ],
        _RT: feature_info[_RT],
        "log2fc": log2fc,
        "pvalue": pvalue,
        "padj": padj,
        "significant": significant,
    })
    result = result.sort_values("vip", ascending=False).reset_index(drop=True)
    result.to_csv(os.path.join(output_dir, _SIMCA_RESULT), index=False)

    # 诊断图（S-plot / Hotelling T² / VIP）
    _plot_s_plot(loading, pcorr,
                 os.path.join(output_dir, "statistical_analysis_simca_splot.png"),
                 "OPLS-DA S-plot")
    _plot_hotelling_t2(t2, float(ucl), list(groups.index),
                       os.path.join(output_dir, "statistical_analysis_simca_hotelling_t2.png"))
    _plot_vip(vip, list(feature_info[_FEATURE_ID]), vip_threshold,
              os.path.join(output_dir, "statistical_analysis_simca_vip_plot.png"))

    # 官方输出面补齐（x-score 图 / permutation / outlier SD-OD / ortho；回退侧近似，
    # 官方依据见 inventory 第 3 节）
    sample_names = list(groups.index)
    feature_ids = list(feature_info[_FEATURE_ID])
    _simca_score_plot(t_pred_1, ortho_s[0] if ortho_s else None, groups,
                      os.path.join(output_dir, "statistical_analysis_simca_score_plot.png"))
    _simca_permutation_csv_note(output_dir)
    _simca_outlier_outputs(scores, pcmn, x_model, sample_names, output_dir)
    _simca_ortho_outputs(ortho_s, ortho_l, sample_names, feature_ids, output_dir)

    pd.DataFrame({
        "metric": ["n_features", "n_samples", "n_components", "R2Y", "Q2", "seed", "mode"],
        "value": [X.shape[0], X.shape[1], n_components, "na", "na", seed, "python-opls"],
    }).to_csv(os.path.join(output_dir, "statistical_analysis_simca_model_summary.csv"), index=False)

    summary = [
        "statistical_analysis_simca (Python OPLS-DA approximation)",
        "impl: python-opls (Python OPLS-DA fallback, ropls 不可用)",
        "vip_metric=classical Wold VIP (differs from R/ropls VIP4,p, Galindo-Prieto 2014)",
        "note: 无置换检验（R 路径 permI 提供 R2Y/Q2 显著性 pR2Y/pQ2）；S-plot/T2 为自定义诊断",
        f"n_features: {X.shape[0]}",
        f"n_samples: {X.shape[1]}",
        f"groups: {' | '.join(map(str, levels))}",
        f"significant & vip>={vip_threshold}: {int(significant.sum())}",
        f"n_components: {n_components}",
        f"seed: {seed}",
        "official outputs: score_plot (x-score approx), permutation.csv (note: no distribution in fallback),",
        "  outlier_distances.csv+outlier_plot (official SD/OD), ortho_scores.csv (if ortho components)",
    ]
    with open(os.path.join(output_dir, "statistical_analysis_simca_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")


def _complete_ropls_opls_outputs(frame, metadata_csv, output_dir, transform_method,
                                 scale_method, pca_sample_scope, ncomp_pca,
                                 vip_threshold, vip_strict, use_fdr, pvalue_threshold,
                                 padj_threshold, log2fc_threshold, test_method,
                                 use_fc_threshold, effect_size_method, input_dir,
                                 input_type, ortho, n_permutations, seed,
                                 ortho_requested=None, cv_folds_requested=3):
    """Expose real OPLS slots and explicit statistics through the shared artifacts."""
    from src.tools.ropls_plsda import _write_full_and_subset, _read_runtime_info
    samples = frame.attrs["sample_columns"]
    roles, _ = _load_metadata_roles(metadata_csv)
    roles = roles.assign(Sample=roles.Sample.map(sample_name)).set_index("Sample")
    if roles.index.duplicated().any() or any(s not in roles.index for s in samples):
        raise ValueError("metadata must uniquely cover every statistical sample")
    roles = roles.loc[samples]
    bio = roles.Role.to_numpy() == "sample"
    pca_mask = bio if pca_sample_scope == "sample" else roles.Role.isin(["sample", "qc"]).to_numpy()
    raw = frame[samples].to_numpy(dtype=float)
    X = _ropls_transform(raw, transform_method)
    result_path = os.path.join(output_dir, _SIMCA_RESULT)
    legacy = read_table(result_path).set_index("feature_id")
    ids = legacy.index.astype(str).tolist()
    index = pd.Index(frame.feature_id.astype(str)).get_indexer(ids)
    if (index < 0).any() or not np.isfinite(legacy.vip).all():
        raise ValueError("real ropls VIP output cannot be aligned to the source features")
    summary_frame = pd.read_csv(os.path.join(output_dir, "statistical_analysis_simca_model_summary.csv")).set_index("metric")
    if float(summary_frame.loc["orthogonal_components", "value"]) < 1:
        raise ValueError("requested OPLS model produced no orthogonal component; cannot label it OPLS-DA")
    feature_info = frame.iloc[index][[c for c in ("feature_id", "mz", "rt_med") if c in frame]].reset_index(drop=True)
    groups = roles.Group.to_numpy()
    state = dict(X=X[index], raw=raw[index], bio_mask=bio, feature_info=feature_info,
                 levels_y=sorted(pd.unique(groups[bio]).tolist()), analysis_groups=groups,
                 sample_cols=samples)
    summary = _write_full_and_subset(
        output_dir, state, legacy.vip.to_numpy(dtype=float), vip_threshold, vip_strict,
        use_fdr, pvalue_threshold, padj_threshold, log2fc_threshold,
        test_method=test_method, use_fc_threshold=use_fc_threshold,
        effect_size_method=effect_size_method,
        linear_scale=_ropls_linear_scale(input_dir, input_type, frame.attrs.get("matrix_details")),
        legacy_statistics=legacy.reset_index())
    fitted_groups = pd.read_csv(os.path.join(output_dir, "ropls_group_levels.csv"), dtype=str).group.tolist()
    if test_method == "legacy" and effect_size_method == "legacy":
        summary["differential_statistics"].update(group1=fitted_groups[0], group2=fitted_groups[1])
    # Preserve additional genuine OPLS diagnostics in the legacy result alias.
    merged = read_table(result_path)
    for name in ("loading_p1", "pcorr"):
        if name in legacy:
            merged[name] = merged.feature_id.map(legacy[name])
    merged["significant"] &= (merged.vip > vip_threshold if vip_strict else merged.vip >= vip_threshold)
    merged.to_csv(result_path, index=False)
    pd.DataFrame({"Feature": ids, "VIP": legacy.vip.to_numpy()}).to_csv(
        os.path.join(output_dir, "vip_scores.csv"), index=False)

    pca_values = X[:, pca_mask]
    keep = np.var(pca_values, axis=1, ddof=1) > np.finfo(float).eps
    pca_values = pca_values[keep]
    rank = min(pca_values.shape[0], pca_values.shape[1] - 1)
    if ncomp_pca > rank:
        raise ValueError(f"ncomp_pca={ncomp_pca} exceeds PCA rank={rank}")
    pca_names = [s for s, flag in zip(samples, pca_mask) if flag]
    pca_input = os.path.join(output_dir, "_canonical_inputs", "opls_pca_input.csv")
    pca_frame = pd.DataFrame(pca_values, columns=pca_names)
    pca_frame.insert(0, "feature_id", frame.feature_id[keep].astype(str).tolist())
    pca_frame.to_csv(pca_input, index=False)
    pca_groups = "c(" + ",".join(json.dumps(str(g)) for g in groups[pca_mask]) + ")"
    pca_scale = {"autoscale": "apply(M,2,sd)", "pareto": "sqrt(apply(M,2,sd))",
                 "center": "FALSE", "none": "FALSE"}[scale_method]
    pca_center = "FALSE" if scale_method == "none" else "TRUE"
    pca_script = f'''
d <- read.csv({json.dumps(pca_input)}, check.names=FALSE, colClasses=c(feature_id="character"))
M <- t(as.matrix(d[,-1,drop=FALSE])); colnames(M) <- d$feature_id
p <- prcomp(M, center={pca_center}, scale.={pca_scale}, rank.={ncomp_pca})
o <- {json.dumps(output_dir)}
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
    with open(os.path.join(output_dir, "ropls_pca.R"), "w", encoding="utf-8") as handle:
        handle.write(pca_script)
    if _run_r_script_code(pca_script) != 0:
        raise RuntimeError("R PCA output generation failed")
    audit = {"backend": "R/ropls", "model": "ropls::opls(predI=1,orthoI>=1)",
             "input_type": input_type, "transform_method": transform_method,
             "scale_method": scale_method, "pca_sample_scope": pca_sample_scope,
             "scaleC_passed_to_ropls": "none (explicit preprocessing before fitting)",
             "pca_backend": "R stats::prcomp",
             "supervised_scope": "Role=='sample'; QC/blank excluded",
             "model_group_order": fitted_groups,
             "comparison_groups": frame.attrs.get("comparison_groups"),
             "native_crossvalI": int(_read_runtime_info(output_dir)["native_crossvalI"]),
             "cv_folds_requested_but_not_applied": False,
             "effective_crossvalI": int(_read_runtime_info(output_dir)["effective_crossvalI"]),
             "cv_folds_requested": cv_folds_requested,
             "ortho_components_requested": ortho_requested,
             "ortho_components_resolved": ortho,
             "orthogonal_components_used": float(summary_frame.loc["orthogonal_components", "value"]),
             "n_permutations": n_permutations, "seed": seed,
             "input_validation": {"n_nonpositive": int(np.count_nonzero(raw <= 0)),
                 "n_missing_or_nonfinite": int(np.count_nonzero(~np.isfinite(raw))),
                 "missing_policy": "reject; upstream explicit preprocessing required",
                 "log10_nonpositive_policy": "reject; no implicit pseudocount"},
             "differential_statistics": summary["differential_statistics"], "counts": summary}
    with open(os.path.join(output_dir, "method_audit.json"), "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2)
    from src.measurement_provenance import (write_measurement_provenance, build_feature_view,
                                            write_feature_views)
    provenance_path = os.path.join(output_dir, "_provenance", "statistical_input_features.csv")
    os.makedirs(os.path.dirname(provenance_path), exist_ok=True)
    frame.to_csv(provenance_path, index=False)
    provenance = write_measurement_provenance(
        frame, samples, output_dir, source_path=provenance_path, parent_dir=input_dir,
        kind="statistics_input", operations={"transform_method": transform_method,
        "scale_method": scale_method, "input_type": input_type,
        "quantity": frame.attrs.get("matrix_details", {}).get("quantity", "unknown") if input_type == "quantitative_matrix" else "intensity",
        "intensity_scale": frame.attrs.get("matrix_details", {}).get("intensity_scale", "unknown") if input_type == "quantitative_matrix" else "input measurement scale"},
        extra={"feature_entity": frame.attrs.get("matrix_details", {}).get("feature_entity",
            {"type": "unknown", "source": "unknown", "evidence_ref": ""})}
            if input_type == "quantitative_matrix" else None)
    namespace = provenance["view"]["feature_namespace"]
    views = [provenance["view"]]
    for name, kind in (("vip_selected_features.csv", "vip_selected"),
                       ("statistical_analysis_simca_differential.csv", "joint_selected")):
        table = read_table(os.path.join(output_dir, name))
        views.append(build_feature_view(view_id=f"{namespace}:{kind}",
            path=os.path.join(output_dir, name), kind=kind, feature_ids=table.feature_id.tolist(),
            sample_ids=samples, namespace=namespace,
            parent_view_ids=[provenance["view"]["view_id"]], quantity="feature selection",
            intensity_scale="not an intensity matrix",
            extra={"feature_entity": {**provenance["view"].get("feature_entity", {}), "by_feature": {
                key: value for key, value in provenance["view"].get("feature_entity", {}).get("by_feature", {}).items()
                if key in set(table.feature_id.astype(str))}}} if input_type == "quantitative_matrix" else None))
    write_feature_views(output_dir, views)


def statistical_analysis_simca_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    pred_components: int = 1,
    ortho_components: int | None = None,
    n_permutations: int = 100,
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    scale_method: str = "autoscale",
    seed: int = 123,
    model_type: str = "auto",
    group_mapping: dict | str | None = None,
    pca_sample_scope: str = "sample",
    transform_method: str = "log2p1",
    vip_strict: bool = False,
    cv_folds: int = 3,
    ncomp_pca: int = 5,
    allow_python_fallback: bool = False,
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
    comparison_groups: list[str] | None = None,
) -> None:
    """Open-source ropls adapter, not commercial SIMCA.

    model_type=auto selects PLS-DA for multiple analysis groups or ortho_components=0;
    otherwise preserves the two-class OPLS-DA workflow. Explicit plsda uses true
    ropls multi-response PLS with one-hot Y, requested components, auditable CV
    and permutations. It never silently substitutes a two-component Python model.
    A missing ropls dependency is an actionable failure; the existing binary
    approximation is available only through allow_python_fallback=True.

    component_selection="fixed" (default) keeps the explicit pred_components;
    component_selection="cv" lets the real ropls backend pick model capacity on
    the training folds (bounded by max_components or the rank/fold maximum). The
    resulting Q2 is internal and selection-biased, not an independent estimate.

    validation_scope="fixed_matrix" (default) keeps the legacy fixed-matrix
    behaviour. validation_scope="fold_preprocessing" additionally runs the
    matrix-level nested validation in src/tools/plsda_validation.py, where each
    inner/outer split re-fits the stateful preprocessing on training samples
    only; the full-sample discovery model is unchanged.
    """
    os.makedirs(output_dir, exist_ok=True)
    metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)
    if model_type not in {"auto", "plsda", "oplsda"}:
        raise ValueError("model_type must be auto, plsda or oplsda")
    if validation_scope not in {"fixed_matrix", "fold_preprocessing"}:
        raise ValueError("validation_scope must be fixed_matrix or fold_preprocessing")
    if validation_scope != "fold_preprocessing" and (
            preprocessing_config is not None or preprocessing_input_dir is not None):
        raise ValueError(
            "preprocessing_config/preprocessing_input_dir require validation_scope='fold_preprocessing'")
    roles, _ = _load_metadata_roles(metadata_path)
    from src.tool_capabilities import analysis_group_count, select_comparison_groups
    biological = select_comparison_groups(roles.loc[roles["Role"] == "sample", "Group"], comparison_groups)
    groups = analysis_group_count(biological,
        group_mapping, observed_groups=roles["Group"])
    if groups < 2:
        raise ValueError("SIMCA/ropls supervised analysis requires at least two biological analysis groups")
    from src.tool_capabilities import resolve_statistical_model
    selected_model = resolve_statistical_model(
        {"model_type": model_type, "ortho_components": ortho_components}, group_count=groups)
    if selected_model == "oplsda" and groups != 2:
        raise ValueError("ropls OPLS-DA supports two classes; select model_type='plsda' for multiple classes")
    from src.tool_capabilities import require_statistical_capability
    require_statistical_capability({
        "model_type": selected_model, "pred_components": pred_components,
        "ortho_components": ortho_components, "component_selection": component_selection,
        "max_components": max_components, "validation_scope": validation_scope,
        "group_mapping": group_mapping, "pca_sample_scope": pca_sample_scope,
        "transform_method": transform_method, "scale_method": scale_method,
        "input_type": input_type, "test_method": test_method,
        "use_fc_threshold": use_fc_threshold, "effect_size_method": effect_size_method,
        "comparison_groups": comparison_groups,
    }, group_count=groups)
    fc_enabled = groups == 2 if use_fc_threshold is None else use_fc_threshold
    if fc_enabled and effect_size_method == "legacy" and (
            input_type == "quantitative_matrix" or transform_method != "log2p1"):
        raise ValueError("new matrix/transform combinations require explicit log2_mean_ratio for FC, or use_fc_threshold=False")
    if selected_model == "plsda":
        if ortho_components not in (None, 0):
            raise ValueError("PLS-DA requires ortho_components=0; choose oplsda explicitly for orthogonal components")
        from src.tools.ropls_plsda import run_ropls_plsda

        return run_ropls_plsda(
            input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_path,
            pred_components=pred_components, n_permutations=n_permutations,
            vip_threshold=vip_threshold, pvalue_threshold=pvalue_threshold,
            padj_threshold=padj_threshold, log2fc_threshold=log2fc_threshold,
            use_fdr=use_fdr, scale_method=scale_method, seed=seed,
            transform_method=transform_method, pca_sample_scope=pca_sample_scope,
            group_mapping=group_mapping, vip_strict=vip_strict,
            cv_folds=cv_folds, ncomp_pca=ncomp_pca,
            component_selection=component_selection, max_components=max_components,
            validation_scope=validation_scope, inner_folds=inner_folds,
            preprocessing_config=preprocessing_config,
            preprocessing_input_dir=preprocessing_input_dir,
            input_type=input_type, matrix_schema=matrix_schema,
            test_method=test_method, use_fc_threshold=use_fc_threshold,
            effect_size_method=effect_size_method,
        )
    if groups != 2:
        raise ValueError("ropls OPLS-DA supports two classes; select model_type='plsda' for multiple classes")
    if group_mapping is not None or component_selection != "fixed" or max_components is not None or validation_scope != "fixed_matrix":
        raise ValueError("These design controls require model_type='plsda'; legacy binary OPLS-DA does not implement them")
    if pred_components != 1:
        raise ValueError("OPLS-DA has one predictive component; use plsda for multiple predictive components")
    print("\nPerforming statistical analysis using R/ropls OPLS-DA (not commercial SIMCA)...")
    frame = _load_feature_table(input_dir, input_type, matrix_schema, metadata_path)
    if comparison_groups is not None:
        selected = set(roles.loc[(roles.Role == "sample") & roles.Group.isin(comparison_groups), "Sample"])
        if pca_sample_scope == "sample_qc":
            selected.update(roles.loc[roles.Role == "qc", "Sample"])
        sample_cols = [s for s in frame.attrs["sample_columns"] if sample_name(s) in selected]
        if not set(comparison_groups).issubset(set(roles.loc[roles.Sample.isin(sample_cols), "Group"])):
            raise ValueError("comparison_groups must each have samples present in the input matrix")
        attrs = dict(frame.attrs)
        frame = frame[[c for c in ("feature_id", "mz", "rt_med") if c in frame] + sample_cols].copy()
        frame.attrs.update(attrs, sample_columns=sample_cols)
        frame.attrs["comparison_groups"] = list(comparison_groups)
    sample_columns = frame.attrs["sample_columns"]
    role_frame = roles.assign(Sample=roles.Sample.map(sample_name)).set_index("Sample")
    if role_frame.index.duplicated().any() or any(s not in role_frame.index for s in sample_columns):
        raise ValueError("metadata must uniquely cover every statistical sample")
    role_frame = role_frame.loc[sample_columns]
    biological_mask = role_frame.Role.to_numpy() == "sample"
    raw_values = frame[sample_columns].to_numpy(dtype=float)
    transformed_values = _ropls_transform(raw_values, transform_method)
    if test_method != "legacy" or effect_size_method != "legacy":
        _ropls_differential_stats(transformed_values[:, biological_mask],
            role_frame.Group.to_numpy()[biological_mask], test_method=test_method,
            raw=raw_values[:, biological_mask], effect_size_method=effect_size_method,
            linear_scale=_ropls_linear_scale(input_dir, input_type, frame.attrs.get("matrix_details")))
    ortho = 1 if ortho_components is None else max(0, int(ortho_components))
    r_script = _build_ropls_script(
        input_dir, metadata_path, output_dir,
        pred_components, ortho, n_permutations,
        vip_threshold, pvalue_threshold, padj_threshold,
        log2fc_threshold, use_fdr, seed,
        transform_method=transform_method, scale_method=scale_method,
        input_type=input_type, matrix_schema=matrix_schema,
        comparison_groups=comparison_groups,
        cv_folds=cv_folds,
    )
    script_path = os.path.join(output_dir, "ropls_oplsda.R")
    with open(script_path, "w", encoding="utf-8") as handle:
        handle.write(r_script)
    code = _run_r_script_code(r_script)
    with open(os.path.join(output_dir, "ropls_plsda.log"), "w", encoding="utf-8") as handle:
        handle.write(f"model_type=oplsda\nexit_code={code}\n")
    if code == 0:
        _complete_ropls_opls_outputs(
            frame, metadata_path, output_dir, transform_method, scale_method,
            pca_sample_scope, ncomp_pca, vip_threshold, vip_strict,
            use_fdr, pvalue_threshold, padj_threshold, log2fc_threshold,
            test_method, use_fc_threshold, effect_size_method,
            input_dir, input_type, ortho, n_permutations, seed,
            ortho_requested=ortho_components, cv_folds_requested=cv_folds)
        return {"status": "ok", "backend": "R/ropls", "commercial_software": False}
    if code in (-1, 20) and allow_python_fallback:
        if comparison_groups is not None:
            raise ValueError("pairwise OPLS-DA requires the real R/ropls backend; no Python fallback")
        if input_type != "feature_table" or transform_method != "log2p1" or scale_method != "autoscale" \
                or test_method != "legacy" or effect_size_method != "legacy" or use_fc_threshold is not None \
                or pca_sample_scope != "sample" or vip_strict:
            raise ValueError("binary Python approximation does not implement the requested new controls")
        print("[simca] Explicitly allowed binary Python approximation; no SIMCA equivalence claim.")
    elif code in (-1, 20):
        raise RuntimeError("R/ropls dependency unavailable; choose an explicit alternative backend or enable binary fallback")
    else:
        raise RuntimeError(f"[simca] R script failed (code={code}); no silent backend substitution")
    _simca_python_fallback(
        input_dir, metadata_path, output_dir, ortho,
        vip_threshold, pvalue_threshold, padj_threshold,
        log2fc_threshold, use_fdr, seed,
    )
    return {"status": "ok", "backend": "Python/OPLS approximation", "commercial_software": False}


# =====================================================================
# 5. statistical_analysis_metaboanalyst（MetaboAnalystR + Python 近似回退）
# =====================================================================

_KEGG_COL_ALIASES = ("kegg_id", "kegg", "keggid", "kegg_compound_id", "kegg compound id")


def _resolve_kegg_col(df: pd.DataFrame) -> str | None:
    """在特征表中定位 kegg_id 列（本地、确定性注释来源）。"""
    for c in df.columns:
        if str(c).strip().lower() in _KEGG_COL_ALIASES:
            return str(c)
    return None


def _metaboanalyst_enrichment_sketch(
    result_df: pd.DataFrame,
    feature_df: pd.DataFrame,
    output_dir: str,
    compound_pathway_tsv: str,
) -> None:
    """富集通路示意：显著特征经 kegg_id → compound_pathway.tsv 的 Fisher ORA 示意。

    受限说明：无 kegg_id 注释或通路映射文件时，写占位示意并显式标注受限状态。
    """
    out = os.path.join(output_dir, "statistical_analysis_metaboanalyst_enrichment_sketch.csv")
    kegg_col = _resolve_kegg_col(feature_df)
    if kegg_col is None or not os.path.isfile(compound_pathway_tsv):
        pd.DataFrame({"note": [
            "富集通路示意受限：需要特征表的 kegg_id 列与 compound_pathway.tsv；"
            "当前为 MetaboAnalyst 受限 Python 近似，未执行通路富集"
        ]}).to_csv(out, index=False)
        return

    cpd2path: dict[str, set] = defaultdict(set)
    with open(compound_pathway_tsv, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            # compound_pathway.tsv 形如 "cpd:C00022\tpath:map00010"，去掉前缀
            cpd = parts[0].split(":")[-1]
            path = parts[1].split(":")[-1]
            cpd2path[cpd].add(path)

    sig_ids = set(result_df.loc[result_df["significant"], _FEATURE_ID])
    bg_ids = set(result_df[_FEATURE_ID])

    feat2path: dict[str, set] = {}
    for _, row in feature_df.iterrows():
        fid = str(row[_FEATURE_ID])
        v = row.get(kegg_col)
        if v is None or pd.isna(v):
            continue
        cids = {t.strip() for t in str(v).split(";") if t.strip().startswith("C")}
        if not cids:
            continue
        paths: set = set()
        for cid in cids:
            paths |= cpd2path.get(cid, set())
        if paths:
            feat2path[fid] = paths

    path2feat: dict[str, set] = defaultdict(set)
    for fid, paths in feat2path.items():
        for p in paths:
            path2feat[p].add(fid)

    sig_pool = sig_ids & set(feat2path)
    bg_pool = bg_ids & set(feat2path)
    rows: list[dict] = []
    for p, feats in path2feat.items():
        a = len(feats & sig_pool)
        if a == 0:
            continue
        b = len(feats) - a
        c_sig = len(sig_pool) - a
        d_nosig = max(0, len(bg_pool) - len(feats) - c_sig)
        odds, pval = sp_stats.fisher_exact([[a, b], [c_sig, d_nosig]], alternative="greater")
        rows.append({
            "pathway": p, "hits": a, "pathway_size": len(feats),
            "overlap": ";".join(sorted(feats & sig_pool)),
            "odds_ratio": odds, "pvalue": pval,
        })
    if not rows:
        pd.DataFrame({"note": ["无可映射显著特征，富集通路示意为空"]}).to_csv(out, index=False)
        return
    sk = pd.DataFrame(rows)
    sk["padj"] = _bh_fdr(sk["pvalue"].to_numpy())
    sk = sk.sort_values("pvalue").reset_index(drop=True)
    sk.to_csv(out, index=False)


def _run_metaboanalystr(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    test_method: str,
    pvalue_threshold: float,
    padj_threshold: float,
    log2fc_threshold: float,
    use_fdr: bool,
    seed: int,
) -> bool:
    """探测并调用 MetaboAnalystR（Bioconductor）单变量统计流程。

    仅在 Rscript 或 MetaboAnalystR 依赖不可用时返回 ``False``；其他流程错误由
    ``_run_r_script`` 保持可见并抛出。

    官方流程（MetaboAnalystR master 4.3.0 源码 + 官方 testthat，见 metaboanalystr 事实清单 §7）：
    InitDataObjects("conc","stat",FALSE) → Read.TextData(...,"rowu","disc")
    → SanityCheckData → PreparePrenormData → Normalization → FC.Anal → Ttests.Anal；
    结果位于 mSet$analSet$fc / mSet$analSet$tt（**mSet$tt 不存在**——原实现恒 NULL 的 bug 根因）。

    官方对齐点：
    - data.type 选 "conc"：官方 stat 模块所有示例用 "conc"（"pktable" 未弃用但为历史兼容，§8）；
    - 4.3.0 的 `default.dpi=default.dpi` 会递归引用，显式传 72 才能在非交互 Rscript 中初始化；
    - row 格式要求 class 列位于第 2 列（sample, class, <features>），数据为**原始强度**
      （非 log2+1；官方 Normalization 自行完成 MedianNorm + LogNorm 变换 + AutoNorm 缩放）；
    - **不调用 ReplaceMin**：master 4.3.0 已移除该函数（v3.3.0 曾存在，1/5 最小正值替换），
      调用必然报错（§3.2）；
    - Normalization 按官方签名传合法取值 rowNorm="MedianNorm"、transNorm="LogNorm"、
      scaleNorm="AutoNorm"、ref=NULL、ratio=FALSE、ratioNum=20（原调用 "RowNorm"/"MedianNorm"
      错位——非法取值会被官方静默跳过，§4）；
    - FC.Anal 的 fc.thresh 由 ``2 ** log2fc_threshold`` 得到（原 5 参位置调用完全错位，§5）；
    - Ttests.Anal 显式使用 master 7 参签名；``test_method`` 映射到 limma moderated t-test
      或 Wilcoxon，``use_fdr`` 决定 pvalType 与显著阈值来源（原第 6 参传 FALSE 的调用错位，§6）。

    结果拼装：从官方 tt（t.score/p.value/fdr.p，命名向量=特征名）与 fc（fc.log）构建
    _METABO_RESULT 契约列 feature_id/mz/rt_med/statistic/log2fc/pvalue/padj/significant。
    其中 log2fc 取 -fc.log：官方 fc.log 方向为 level[1]/level[2]（cmp.type=0），取负后与
    Python 近似路径（组按字母序 g2-g1）符号一致；significant 按公开参数组合原始 p/FDR
    与 ``abs(log2fc)`` 阈值判定。

    退出码约定：20=缺 MetaboAnalystR；21=流程错误/结果缺失；0=成功。
    """
    if test_method not in {"t", "mannwhitney"}:
        raise ValueError("test_method 仅支持 't' 或 'mannwhitney'")

    df = _load_feature_table(input_dir)
    sample_cols = df.attrs["sample_columns"]
    renamed = [_strip_ext(c) for c in sample_cols]
    if len(set(renamed)) != len(renamed) or any(
        c in df.columns and c not in sample_cols for c in renamed
    ):
        raise ValueError("样本名去除后缀后重复或与属性列冲突")
    df = df.rename(columns=dict(zip(sample_cols, renamed)))
    sample_cols = renamed
    meta = _load_metadata(metadata_csv)
    meta["Sample"] = meta["Sample"].map(_strip_ext)
    if not sample_cols:
        raise ValueError("特征表未找到样本列（需含 feature_id,mz,rt_med + 样本列）")
    group_map = dict(zip(meta["Sample"], meta["Group"]))
    sample_cols = [s for s in sample_cols if s in group_map]
    if not sample_cols:
        raise ValueError("metadata 与特征表样本无法匹配")

    # 官方 row 格式：行=样本、列=特征（特征列名=feature_id），第 1 列 sample、第 2 列 class；
    # 值为原始浓度/峰面积（非 log2+1），常量特征由官方 SanityCheckData 剔除（方差=0）。
    sample_names = [str(s) for s in sample_cols]
    raw = df[sample_cols].to_numpy(dtype=float)
    data = pd.DataFrame(
        raw.T,
        index=sample_names,
        columns=[str(f) for f in df[_FEATURE_ID].astype(str)],
    )
    data.insert(0, "sample", sample_names)
    data.insert(1, "class", [str(group_map[s]) for s in sample_cols])
    datafile = os.path.join(output_dir, "statistical_analysis_metaboanalyst_input.csv")
    data.to_csv(datafile, index=False)
    out_result = os.path.join(output_dir, _METABO_RESULT)

    input_csv, _ = _write_statistical_input_views(input_dir, metadata_csv, output_dir)
    input_csv = input_csv.replace(os.sep, "/")
    datafile = datafile.replace(os.sep, "/")
    out_result = out_result.replace(os.sep, "/")

    nonpar = "TRUE" if test_method == "mannwhitney" else "FALSE"
    tt_method = "wilcox" if test_method == "mannwhitney" else "limma"
    pval_type = "fdr" if use_fdr else "raw"
    significance_threshold = padj_threshold if use_fdr else pvalue_threshold
    fc_threshold = 2.0 ** log2fc_threshold
    r_script = f'''
{_r_libpaths_prefix()}
if (!requireNamespace("MetaboAnalystR", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(MetaboAnalystR))

input_csv <- "{input_csv}"
datafile <- "{datafile}"
out_result <- "{out_result}"

# 官方 stat 模块流程（testthat 逐字）：conc + rowu/disc + sanity -> prenorm -> normalization
mSet <- InitDataObjects("conc", "stat", FALSE, default.dpi = 72)
mSet <- tryCatch(Read.TextData(mSet, datafile, "rowu", "disc"),
                 error = function(e) {{ cat("Read.TextData error:", conditionMessage(e), "\\n"); NULL }})
if (is.null(mSet)) quit(status = 21)
mSet <- SanityCheckData(mSet)
mSet <- PreparePrenormData(mSet)
mSet <- Normalization(mSet, rowNorm = "MedianNorm", transNorm = "LogNorm",
                      scaleNorm = "AutoNorm", ref = NULL, ratio = FALSE, ratioNum = 20)
mSet <- FC.Anal(mSet, fc.thresh = {fc_threshold}, cmp.type = 0, paired = FALSE)
mSet <- Ttests.Anal(mSet, nonpar = {nonpar}, threshp = {significance_threshold}, paired = FALSE,
                    equal.var = TRUE, pvalType = "{pval_type}", all_results = FALSE,
                    tt.method = "{tt_method}")
tt <- mSet$analSet$tt
fc <- mSet$analSet$fc
if (is.null(tt) || is.null(fc)) quit(status = 21)

# ---- 组装契约列（feature_id/mz/rt_med/statistic/log2fc/pvalue/padj/significant）----
feat_nms <- names(tt$t.score)
if (is.null(feat_nms)) feat_nms <- names(tt$p.value)
if (is.null(feat_nms) || length(feat_nms) == 0) quit(status = 21)
res_df <- data.frame(feature_id = feat_nms,
                     statistic = as.numeric(tt$t.score),
                     pvalue = as.numeric(tt$p.value),
                     padj = as.numeric(tt$fdr.p),
                     stringsAsFactors = FALSE)
# fc$fc.log 官方方向 = level[1]/level[2]；取负与 Python 近似路径（g2-g1）符号一致
res_df$log2fc <- -as.numeric(fc$fc.log[feat_nms])
selected_p <- if ("{pval_type}" == "fdr") res_df$padj else res_df$pvalue
res_df$significant <- !is.na(selected_p) & selected_p <= {significance_threshold} &
                      !is.na(res_df$log2fc) & abs(res_df$log2fc) >= {log2fc_threshold}

feature_df <- read.csv(input_csv, check.names = FALSE, colClasses = c(feature_id = "character"))
mz_map <- setNames(as.numeric(feature_df$mz), feature_df$feature_id)
rt_map <- setNames(as.numeric(feature_df$rt_med), feature_df$feature_id)
res_df$mz <- mz_map[res_df$feature_id]
res_df$rt_med <- rt_map[res_df$feature_id]
res_df <- res_df[, c("feature_id", "mz", "rt_med", "statistic", "log2fc",
                     "pvalue", "padj", "significant")]
write.csv(res_df, out_result, row.names = FALSE)
'''
    ok = _run_r_script(r_script)
    if not ok:
        return False
    if not os.path.isfile(out_result):
        return False
    summary = [
        "statistical_analysis_metaboanalyst (MetaboAnalystR)",
        f"n_features: {raw.shape[0]}",
        f"n_samples: {len(sample_cols)}",
        f"test_method: {test_method}",
        f"use_fdr: {use_fdr}",
        f"pvalue_threshold: {pvalue_threshold}",
        f"padj_threshold: {padj_threshold}",
        f"log2fc_threshold: {log2fc_threshold}",
        f"seed: {seed}",
    ]
    with open(os.path.join(output_dir, "statistical_analysis_metaboanalyst_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")
    return True


def _metaboanalyst_getvip(pls) -> np.ndarray:
    """Python 回退的逐特征 PLS-DA VIP surrogate。

    以 Wold 累计公式构造特征×分量矩阵后按特征求均值。该逐特征结果不是
    MetaboAnalystR 4.3.0 官方输出，也不等同于 v1.0.1 `Get.VIP` 源码的
    `apply(vips, 2, mean)` 字面行为。
    """
    t = pls.x_scores_           # (n_samples, n_comp)
    q = pls.y_loadings_         # (n_targets, n_comp)
    w = pls.x_weights_          # (n_features, n_comp)
    p = w.shape[0]
    b = q.ravel()[: w.shape[1]]                     # 官方 b <- c(Yloadings)[1:comp]
    ss = (b ** 2) * np.sum(t ** 2, axis=0)          # 官方 SS <- b^2 * colSums(T^2)
    wn2 = np.sum(w ** 2, axis=0)                    # 官方 Wnorm2（sklearn 权重单位范数 → 恒 1）
    wn2[wn2 == 0] = 1.0
    ssw = (w ** 2) * (ss / wn2)[None, :]            # 官方 SSW <- sweep(W^2, 2, SS/Wnorm2, "*")
    cum_ss = np.cumsum(ss)
    with np.errstate(divide="ignore", invalid="ignore"):
        vips = np.sqrt(p * np.cumsum(ssw, axis=1) / cum_ss[None, :])
    return np.nanmean(vips, axis=1)                 # 按特征聚合的 Python surrogate


def _metaboanalyst_heatmap(result: pd.DataFrame, feature_info: pd.DataFrame,
                           X: np.ndarray, groups: pd.Series, output_dir: str,
                           top_n: int = 20) -> None:
    """top 显著特征热图（官方 PlotHeatMap 近似：基于 t 检验结果的特征子集热图，行=特征、
    列=样本，可缩放/聚类/样本注释——本实现为 z-score 行 + 组注释条的 matplotlib 近似；
    官方参数 dataOpt/scaleOpt/smplDist/clstDist/palette/maxFeature 见 man/PlotHeatMap.Rd）。"""
    df = result.sort_values(["significant", "padj"], ascending=[False, True]).head(top_n)
    ids = df[_FEATURE_ID].astype(str).to_numpy()
    if len(ids) == 0:
        return
    id_pos = {str(fid): i for i, fid in enumerate(feature_info[_FEATURE_ID])}
    rows = X[[id_pos[fid] for fid in ids], :]       # 特征×样本（log2(x+1)）
    z = (rows - rows.mean(axis=1, keepdims=True)) / np.where(
        rows.std(axis=1, ddof=1, keepdims=True) == 0, 1.0,
        rows.std(axis=1, ddof=1, keepdims=True))
    sample_names = list(groups.index)
    fig, ax = plt.subplots(figsize=(10, max(5, 0.4 * len(ids) + 3)))
    im = ax.imshow(z, aspect="auto", cmap="RdBu_r")
    fig.colorbar(im, ax=ax, label="z-score")
    ax.set_yticks(range(len(ids)))
    ax.set_yticklabels(ids, fontsize=6)
    ax.set_xticks(range(len(sample_names)))
    ax.set_xticklabels(sample_names, rotation=90, fontsize=5)
    ax.set_title(f"Top {len(ids)} significant features heatmap (dot-approx of official PlotHeatMap)")
    # 组注释条
    gcolors = {g: f"C{i}" for i, g in enumerate(np.unique(groups))}
    for i, s in enumerate(sample_names):
        ax.plot(i, -0.8, marker="s", markersize=8, color=gcolors[str(groups[s])])
    ax.set_xlim(-0.5, len(sample_names) - 0.5)
    ax.set_ylim(len(ids) + 1.5, -2.5)
    fig.tight_layout()
    fig.savefig(os.path.join(output_dir, "statistical_analysis_metaboanalyst_heatmap.png"), dpi=200)
    plt.close(fig)


def _metaboanalyst_enrichment_note(output_dir: str) -> None:
    """通路富集不可行的原因说明（官方富集需 KEGG 注释 + 库映射；当前输入无 kegg_id）。"""
    with open(os.path.join(output_dir, "statistical_analysis_metaboanalyst_enrichment_note.txt"), "w") as f:
        f.write(
            "通路富集无法真实执行的说明（MetaboAnalyst 官方富集模块需：\n"
            "  1) 特征表中每个化合物的 KEGG 注释列（如 kegg_id，官方经 mummichog/MSEA 或\n"
            "     PathBank/KEGG 库做化合物-通路映射）；\n"
            "  2) 官方在线库或本地化合物-通路映射文件（compound_pathway.tsv）。\n"
            "当前测试数据特征表无 kegg_id 注释列、无可用映射 → 无法执行真实富集；\n"
            "本实现输出 enrichment_sketch.csv（受限示意：若未来输入含 kegg_id 与映射文件，\n"
            "则执行 Fisher 超几何 ORA 单-通路富集）并维持此说明文件。\n"
        )


def statistical_analysis_metaboanalyst_impl(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    test_method: str = "t",
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    enrichment_pvalue: float = 0.1,
    compound_pathway_tsv: str | None = None,
    seed: int = 123,
) -> None:
    """MetaboAnalystR 官方路径与 Python 近似回退（命名 statistical_analysis_metaboanalyst）。

    官方出处：Chong & Xia 2018, Bioinformatics 34(24):4313-4314（MetaboAnalystR，
    DOI 10.1093/bioinformatics/bty528）；Chong et al. 2018, Nucleic Acids Res 46(W1):
    W486-W494（MetaboAnalyst 4.0，DOI 10.1093/nar/gky310）；Pang et al. 2021, NAR
    （web 5.0，DOI 10.1093/nar/gkab382）。本机核对 MetaboAnalystR master 4.3.0 源码。

    运行环境：`_run_metaboanalystr` 会将 `MOA_R_LIBS`、`MOA_RLIB_B` 或
    `R_LIBS_USER` 配置的外部库加入 `.libPaths()`；合成数据应在运行环境中单独提供。
    本工具优先探测 MetaboAnalystR：可用则调用官方单变量统计流程
    （`_run_metaboanalystr`，InitDataObjects→Read.TextData→SanityCheckData→
    PreparePrenormData→Normalization→FC.Anal→Ttests.Anal，结果取 mSet$analSet$tt/fc）；
    不可得则回退到 Python 近似版本（t.test/ANOVA + BH-FDR + 火山图 + PCA/PLS-DA
    + 富集通路示意），并在 summary 中显式标注 backend 与限制。
    """
    print("\nPerforming statistical analysis using MetaboAnalystR/Python pipeline...")
    os.makedirs(output_dir, exist_ok=True)
    metadata_path = _resolve_metadata_csv(input_dir, metadata_csv)

    if _run_metaboanalystr(
        input_dir, metadata_path, output_dir, test_method, pvalue_threshold,
        padj_threshold, log2fc_threshold, use_fdr, seed,
    ):
        print("[metaboanalyst] 已通过 MetaboAnalystR 完成分析。")
        return None

    # ---- Python 近似回退 ----
    print("[metaboanalyst] MetaboAnalystR 依赖不可用，使用 Python 近似回退（受限）。")
    if compound_pathway_tsv is None:
        compound_pathway_tsv = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
            "database_file", "compound_pathway.tsv",
        )

    X, groups, feature_info = _prepare_data(input_dir, metadata_path)
    levels = np.unique(groups)

    # 单变量差异分析（t.test / ANOVA）+ BH-FDR
    stat, pvalue, padj, log2fc = _differential_stats(X, groups, test_method)
    significant = _significance(pvalue, padj, log2fc, use_fdr,
                                pvalue_threshold, padj_threshold, log2fc_threshold)

    result = pd.DataFrame({
        _FEATURE_ID: feature_info[_FEATURE_ID],
        _MZ: feature_info[_MZ],
        _RT: feature_info[_RT],
        "statistic": stat,
        "log2fc": log2fc,
        "pvalue": pvalue,
        "padj": padj,
        "significant": significant,
    })
    result = result.sort_values(["padj", "pvalue"], na_position="last").reset_index(drop=True)
    result.to_csv(os.path.join(output_dir, _METABO_RESULT), index=False)

    # 火山图（两组时）
    if len(levels) == 2:
        _plot_volcano(result,
                      os.path.join(output_dir, "statistical_analysis_metaboanalyst_volcano_plot.png"),
                      pvalue_threshold, log2fc_threshold)

    # PCA + PLS-DA 得分图（对齐 MetaboAnalyst 的 PCA/PLS-DA 模块）
    pca, pca_scores = _fit_pca(X, 5, seed)
    _plot_pca(pca, pca_scores, groups,
              os.path.join(output_dir, "statistical_analysis_metaboanalyst_pca_plot.png"))
    try:
        pls, levels, ynum = _fit_plsda(X, groups, 2, seed)
        _plot_plsda(pls, groups,
                    os.path.join(output_dir, "statistical_analysis_metaboanalyst_plsda_plot.png"))
        # Python surrogate VIP：feature_id/mz/rt/VIP 降序（仅近似回退路径）
        vip = _metaboanalyst_getvip(pls)
        vip_ord = np.argsort(-vip)
        pd.DataFrame({
            _FEATURE_ID: feature_info[_FEATURE_ID],
            _MZ: feature_info[_MZ],
            _RT: feature_info[_RT],
            "VIP": vip,
        }).iloc[vip_ord].reset_index(drop=True).to_csv(
            os.path.join(output_dir, "statistical_analysis_metaboanalyst_vip.csv"), index=False)
        # 热图（官方 PlotHeatMap 近似：top 20 显著特征）
        _metaboanalyst_heatmap(result, feature_info, X, groups, output_dir, top_n=20)
    except Exception as e:  # noqa: BLE001
        print(f"[metaboanalyst] PLS-DA 绘图/VIP/热图跳过: {e}")

    # 富集通路示意（受限说明见函数 docstring）+ 不可行的原因说明文件
    feature_df = _load_feature_table(input_dir)
    feature_df.columns = [_strip_ext(c) for c in feature_df.columns]
    _metaboanalyst_enrichment_sketch(result, feature_df, output_dir, compound_pathway_tsv)
    _metaboanalyst_enrichment_note(output_dir)

    summary = [
        "statistical_analysis_metaboanalyst (restricted Python approximation)",
        "note: 当前 Rscript/MetaboAnalystR 必需依赖不可用，使用 Python 受限近似回退",
        "citations: Chong & Xia 2018 Bioinformatics 34:4313; Chong et al. 2018 NAR 46:W486",
        f"n_features: {X.shape[0]}",
        f"n_samples: {X.shape[1]}",
        f"groups: {' | '.join(map(str, levels))}",
        f"test_method: {test_method}",
        f"use_fdr: {use_fdr}",
        f"significant features: {int(significant.sum())}",
        f"enrichment_pvalue: {enrichment_pvalue}",
        f"seed: {seed}",
        "fallback-only outputs: vip.csv (Python surrogate), heatmap.png (PlotHeatMap approx),",
        "  enrichment_note.txt (why real enrichment unavailable)",
    ]
    with open(os.path.join(output_dir, "statistical_analysis_metaboanalyst_summary.txt"), "w") as f:
        f.write("\n".join(summary) + "\n")

    return None
