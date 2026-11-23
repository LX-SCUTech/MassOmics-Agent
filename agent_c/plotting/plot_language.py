"""Localize generic figure text for the C renderers (zh/en).

The renderers read ``plot_config["language"]``.  Without that key they keep their
historical English text, so direct/legacy callers and old plot configs are
unchanged.  Only generic words (titles, axis meanings, legend labels, notes) are
translated: group names, sample/feature/compound IDs and standard statistical
notation (PC1, R2X, Q2, VIP, log2FC, p, BH ...) are passed through verbatim.

Plan titles are not free-text machine translation.  A title already written in
the target language is kept; a recognised generic title phrase is mapped to the
canonical title of its plot type; any other custom title is kept unchanged so
identifiers inside it are not lost.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("en", "zh")

_ZH_ALIASES = {"zh", "zh-cn", "zh-hans", "chinese", "cn"}
_EN_ALIASES = {"en", "en-us", "en-gb", "english"}


def normalize_language(value: Any, *, default: str = DEFAULT_LANGUAGE) -> str:
    """Return ``zh`` or ``en``; unknown/empty values fall back to ``default``."""
    text = str(value or "").strip().lower().replace("_", "-")
    if not text:
        return default
    if text in _ZH_ALIASES:
        return "zh"
    if text in _EN_ALIASES:
        return "en"
    return default


def language_of(plot_config: Mapping[str, Any] | None) -> str:
    """Read the effective figure language from a plot config."""
    config = plot_config if isinstance(plot_config, Mapping) else {}
    return normalize_language(config.get("language"))


def has_cjk(text: Any) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", str(text or "")))


def _phrase(text: Any) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[_\-–—:：()（）]+", " ", str(text or "").strip())).strip().casefold()


# --------------------------------------------------------------------------- generic text keys
# key: (english, chinese).  Values are format templates; caller supplies numbers/IDs.
_TEXTS: dict[str, tuple[str, str]] = {
    "group": ("Group", "分组"),
    "cluster": ("Cluster", "聚类"),
    "sample": ("Sample", "样本"),
    "feature": ("Feature", "特征"),
    "metric": ("Metric", "指标"),
    "node": ("Node", "节点"),
    "nodes": ("Nodes", "节点数"),
    "pathway": ("Pathway", "通路"),
    "count": ("Count", "数量"),
    "distribution": ("Distribution", "分布"),
    "not_significant": ("Not significant", "不显著"),
    "upregulated": ("Upregulated", "上调"),
    "downregulated": ("Downregulated", "下调"),
    "joint_vip_selected": ("Joint VIP selected", "联合 VIP 筛选命中"),
    "joint_vip_selection": ("Joint VIP selection", "联合 VIP 筛选"),
    "univariate_only": ("Univariate only", "仅单变量显著"),
    "univariate_significance": ("Univariate significance", "单变量显著性"),
    "descriptive_score_region": ("Descriptive score region", "描述性得分区域"),
    "mean": ("Mean", "均值"),
    "median": ("Median", "中位数"),
    "threshold": ("Threshold", "阈值"),
    "direct": ("Direct", "直接"),
    "propagated": ("Propagated", "传播"),
    "unknown": ("Unknown", "未知"),
    "direct_evidence": ("Direct evidence", "直接证据"),
    "inferred_heuristic": ("Inferred/heuristic", "推断或启发式"),
    "source_unlabeled": ("Source unlabeled", "来源未标注"),
    "unknown_class": ("Unknown class", "未知类别"),
    # axis meanings
    "effect_size": ("Effect size", "效应量"),
    "log10_fdr": ("-log10(FDR)", "-log₁₀（FDR）"),
    "log10_pvalue": ("-log10(p-value)", "-log₁₀（p 值）"),
    "number_of_nodes": ("Number of Nodes", "节点数"),
    "number_of_edges": ("Number of Edges", "边数"),
    "molecular_family": ("Molecular Family", "分子家族"),
    "degree": ("Degree", "节点度数"),
    "cosine_similarity": ("Cosine Similarity", "余弦相似度"),
    "frequency": ("Frequency", "频数"),
    "mean_intensity": ("Mean Intensity", "平均强度"),
    "relative_probability": ("Rel. probability", "相对概率"),
    "spectrum": ("Spectrum", "谱图"),
    "chemical_class": ("Chemical Class", "化学类别"),
    "chemical_classes": ("Chemical classes", "化学类别"),
    "feature_importance": ("Feature Importance", "特征重要性"),
    "total_load": ("Total Load", "总载荷"),
    "n_spectra": ("N spectra", "谱图数"),
    "classified_feature_count": ("Classified feature count", "已分类特征数"),
    "classified_features": ("Classified features", "已分类特征数"),
    "unique_features": ("Unique features", "唯一特征数"),
    "all_network_features": ("All network features", "全部网络特征"),
    "linkage_distance": ("Linkage distance", "连接距离"),
    "input_measurement_scale": ("Input measurement scale", "输入测量尺度"),
    "input_abundance_scale": ("Input abundance (provided scale)", "输入丰度（所提供尺度）"),
    "reported_model_metric": ("Reported model metric", "报告模型指标"),
    "fella_p_score_log10": ("FELLA p-score (-log10)", "FELLA p-score（-log₁₀）"),
    "pcatest_p": ("PCAtest raw p-value (lower is stronger)", "PCAtest 原始 p 值（越低结构证据越强）"),
    "response_similarity": ("Response similarity (sim)", "响应相似度（sim）"),
    "cumulative_model_metric": ("Cumulative model metric", "累积模型指标"),
    "test": ("Test", "检验"),
    "axis": ("Axis", "轴"),
    "intensity": ("Intensity", "强度"),
    # notes / status
    "thresholds_note": ("Thresholds: {parts}", "阈值：{parts}"),
    "reported_values_only": (
        "Reported values only; metrics absent from the producer table are not imputed.",
        "仅显示生产者实际报告的指标；表中缺失的指标不补造。",
    ),
    "pcatest_subtitle": (
        "Permutation test of correlation structure; not a test of group differences.",
        "对相关结构的置换检验；不是组间差异检验。",
    ),
    "fella_not_bh": (
        "FELLA p-score is not a BH-FDR; no activation/inhibition direction is reported.",
        "FELLA p-score 不是 BH-FDR；不报告激活或抑制方向。",
    ),
    "fella_edge_semantics": (
        "Edges are KEGG knowledge propagation relations; not MS/MS spectral similarity.",
        "边表示 KEGG 知识传播关系；不是 MS/MS 谱相似边。",
    ),
    "fella_empty": (
        "The official result subnetwork is empty; no substitute network is constructed.",
        "官方结果子网络为空；不构造替代网络。",
    ),
    "fella_input_compound": ("Input compound", "输入化合物"),
    "fella_propagated_node": ("Propagated result node", "传播结果节点"),
    "fella_node_type": ("Node type", "节点类型"),
    "fella_input_marker": ("Input marker", "输入标记"),
    "fella_label_note": (
        "Labeled {labelled}/{total} nodes; dashed lines are label leaders, not KEGG edges.",
        "标注 {labelled}/{total} 个节点；虚线仅为标签引导线，不是 KEGG 边。",
    ),
    "node_compound": ("Compound", "化合物"),
    "node_reaction": ("Reaction", "反应"),
    "node_enzyme": ("Enzyme", "酶"),
    "node_module": ("Module", "模块"),
    "node_pathway": ("Pathway", "通路"),
    "annotation_source": ("Annotation Source", "注释来源"),
    "selected_features_count": ("Selected features: {count}", "入选特征数：{count}"),
    "not_tested": ("not tested", "未检验"),
    "original_model": ("Original", "原始模型"),
    "permuted_model": ("Permuted", "置换模型"),
    "pcatest_subtitle_short": (
        "Permutation test of correlation structure; not a test of group differences.",
        "相关结构的置换检验；不是组间差异检验。",
    ),
    "pcatest_zero_note": (
        "Raw p-values shown; zero exceedances remain 0 at the recorded permutation resolution.",
        "显示原始 p 值；零超越在记录的置换分辨率下保持为 0。",
    ),
    "pcatest_counts": (
        "Tested: {tested}; untested: {untested}; zero exceedances: {zero}.",
        "已检验：{tested}；未检验：{untested}；零超越：{zero}。",
    ),
    "pcatest_none": (
        "Axes not tested; not evidence of no structure.",
        "各轴均未检验；不能作为无结构的证据。",
    ),
    "pcatest_zero_detail": (
        "{count} axis/axes have p=0; see n_exceed/n_distribution in the tooltip.",
        "{count} 个轴 p=0；见提示中的 n_exceed/n_distribution。",
    ),
    "pcatest_untested_detail": (
        "{count} axis/axes are untested or have no finite p.",
        "{count} 个轴未检验或无有限 p 值。",
    ),
    "pcatest_no_result": (
        "No axis reached a testable permutation result; the panel is not evidence of no structure.",
        "没有任何轴得到可检验的置换结果；该图不能作为无结构的证据。",
    ),
    "no_classified_features": ("No classified features", "没有已分类特征"),
    "no_selected_features": ("No selected features", "没有入选特征"),
    "coverage": ("Coverage", "覆盖"),
    "coverage_classified": ("Coverage: classified {classified}/{total}", "覆盖：已分类 {classified}/{total}"),
    "classified_ratio": ("{classified} / {total}\nclassified", "{classified} / {total}\n已分类"),
    "unknown_coverage": ("Unknown: {count}\n({share})", "未知：{count}\n（{share}）"),
    "category_evidence": (
        "Category evidence\nDirect: {direct}\nHeuristic: {inferred}\nUnspecified: {unlabeled}",
        "类别证据\n直接：{direct}\n启发式：{inferred}\n未标注：{unlabeled}",
    ),
    "chemical_categories": ("Chemical categories", "化学类别"),
    "full_network": (
        "Full network ({nodes} nodes, {edges} edges)",
        "完整网络（{nodes} 个节点，{edges} 条边）",
    ),
    "selected_subgraph": (
        "Selected subgraph ({nodes} nodes, {edges} edges)",
        "重点子图（{nodes} 个节点，{edges} 条边）",
    ),
    "unclassified_feature": ("Unclassified feature", "未分类特征"),
    "input_abundance_footnote": (
        "{method}; BH correction across {family} features. Existing statistics; no VIP filtering.\n"
        "Box: median / IQR; whiskers: 1.5 x IQR. Each dot is one sample; all values shown.",
        "{method}；对 {family} 个特征作 BH 校正。沿用既有统计；未做 VIP 过滤。\n"
        "箱体：中位数／四分位距；须：1.5 × IQR。每个点为一个样本；所有数值均显示。",
    ),
    "others_classes": ("Other ({count} classes)", "其他（{count} 个类别）"),
    "classified_count": ("Classified {classified}/{total}", "已分类 {classified}/{total}"),
    "unknown_of_all": ("Unknown {count} ({share} of all)", "未知 {count}（占全部 {share}）"),
    "evidence_short": (
        "direct {direct}, inferred {inferred}, n/a {unlabeled}",
        "直接 {direct}，推断 {inferred}，未标注 {unlabeled}",
    ),
    "unknown_exceeds_named": (
        "Unknown {count} exceeds the named-class bars by >2x; shown as text only.",
        "未知 {count} 超过任一命名类别柱条的 2 倍；仅以文字标注。",
    ),
    "heatmap_top_n_title": (
        "{title} (Top {shown} of {total} features)",
        "{title}（前 {shown} 项，共 {total} 个特征）",
    ),
    "row_zscore": ("Row Z-score", "行 Z 分数"),
    "display_value_provided": ("Display value (as provided)", "显示值（按原始提供）"),
    # Localized defaults.  Custom titles are handled by ``title_for``; these
    # strings only apply when the caller supplied no title at all.
    "chemical_class_default_title": ("Chemical class distribution", "化学类别分布"),
    "hca_default_title": ("Hierarchical cluster analysis (samples)", "样本层次聚类分析"),
    "annotated_heatmap_default_title": ("Annotated feature heatmap", "注释特征热图"),
    "annotated_network_default_title": (
        "Annotated chemical structure network",
        "注释化学结构网络",
    ),
    "feature_abundance_default_title": ("Selected metabolite abundance", "入选代谢物丰度"),
    "no_chemical_class_rows": (
        "No selected features for chemical class summary.",
        "没有可用于化学类别汇总的入选特征。",
    ),
    "no_heatmap_rows": ("No selected features for the annotated heatmap.", "注释热图没有入选特征。"),
    "no_hca_samples": (
        "No samples selected for hierarchical clustering.",
        "层次聚类没有选中的样本。",
    ),
    "single_hca_sample": (
        "Only one sample selected; a dendrogram requires at least two samples.",
        "仅选中一个样本；树状图至少需要两个样本。",
    ),
    "no_network_nodes": ("No nodes selected for the network.", "网络图没有选中的节点。"),
}

_AXIS_TRANSLATIONS: dict[str, str] = {
    "effect size": "effect_size",
    "number of nodes": "number_of_nodes",
    "number of edges": "number_of_edges",
    "molecular family": "molecular_family",
    "degree": "degree",
    "cosine similarity": "cosine_similarity",
    "frequency": "frequency",
    "mean intensity": "mean_intensity",
    "rel. probability": "relative_probability",
    "relative probability": "relative_probability",
    "spectrum": "spectrum",
    "chemical class": "chemical_class",
    "chemical classes": "chemical_classes",
    "nodes": "nodes",
    "feature importance": "feature_importance",
    "total load": "total_load",
    "n spectra": "n_spectra",
    "classified feature count": "classified_feature_count",
    "classified features": "classified_features",
    "unique features": "unique_features",
    "all network features": "all_network_features",
    "linkage distance": "linkage_distance",
    "input measurement scale": "input_measurement_scale",
    "input abundance (provided scale)": "input_abundance_scale",
    "reported model metric": "reported_model_metric",
    "fella p-score (-log10)": "fella_p_score_log10",
    "pcatest raw p-value (lower is stronger)": "pcatest_p",
    "response similarity (sim)": "response_similarity",
    "cumulative model metric": "cumulative_model_metric",
    "test": "test",
    "axis": "axis",
    "count": "count",
    "pathway": "pathway",
    "sample": "sample",
    "feature": "feature",
    "vip": "vip",
    "annotation source": "annotation_source",
}

_LEGEND_TRANSLATIONS: dict[str, str] = {
    "group": "group",
    "cluster": "cluster",
    "sample": "sample",
    "feature": "feature",
    "metric": "metric",
    "node": "node",
    "joint vip selection": "joint_vip_selection",
    "univariate significance": "univariate_significance",
    "chemical class": "chemical_class",
    "intensity": "intensity",
    "mean": "mean",
    "median": "median",
    "threshold": "threshold",
    "-log10(FDR)": "log10_fdr",
    "count": "count",
    "total load": "total_load",
    "n spectra": "n_spectra",
}

_VALUE_TRANSLATIONS: dict[str, str] = {
    "not significant": "not_significant",
    "upregulated": "upregulated",
    "downregulated": "downregulated",
    "joint selected": "joint_vip_selected",
    "joint vip selected": "joint_vip_selected",
    "univariate only": "univariate_only",
    "direct": "direct",
    "propagated": "propagated",
    "unknown": "unknown",
    "direct evidence": "direct_evidence",
    "inferred/heuristic": "inferred_heuristic",
    "source unlabeled": "source_unlabeled",
    "unknown class": "unknown_class",
    "original": "original_model",
    "permuted": "permuted_model",
}

# --------------------------------------------------------------------------- plot titles
_TITLES: dict[str, tuple[str, str]] = {
    "feature_abundance": ("Sample-level feature abundance", "样本级特征丰度"),
    "hca_dendrogram": ("Sample hierarchical clustering", "样本层次聚类"),
    "annotated_heatmap": ("Annotated feature heatmap", "注释后的入选特征丰度"),
    "annotated_network": ("Annotated molecular network", "注释后的分子网络"),
    "chemical_class_bar": ("Candidate chemical classes", "候选化学类别"),
    "rf_importance": ("Feature importance", "特征重要性"),
    "pca": ("PCA score plot", "主成分分析（PCA）得分图"),
    "plsda": ("PLS-DA score plot", "偏最小二乘判别分析（PLS-DA）得分图"),
    "oplsda": ("OPLS-DA score plot", "正交偏最小二乘判别分析（OPLS-DA）得分图"),
    "oplsda_permutation": ("OPLS-DA permutation test", "OPLS-DA 置换检验"),
    "oplsda_model_metrics": ("OPLS-DA model metrics", "OPLS-DA 模型指标"),
    "plsda_model_metrics": ("PLS-DA model metrics", "PLS-DA 模型指标"),
    "pcatest_global": ("PCAtest global structure test", "PCAtest 整体结构检验"),
    "pcatest_axes": ("PCAtest axis structure test", "PCAtest 逐轴结构检验"),
    "fella_pathway_ranking": ("FELLA pathway ranking", "FELLA 通路排序"),
    "fella_subnetwork": ("FELLA result subnetwork", "FELLA 结果子网络"),
    "volcano": ("Volcano plot", "火山图"),
    "vip_bar": ("VIP scores", "VIP 得分"),
    "heatmap_vip": ("Top VIP heatmap", "Top VIP 热图"),
    "family_size": ("Molecular family size distribution", "分子家族大小分布"),
    "degree_hist": ("Node degree distribution", "节点度数分布"),
    "cosine_hist": ("Cosine similarity distribution", "余弦相似度分布"),
    "network_topology": ("Molecular network topology", "分子网络拓扑"),
    "precursor_mass_diff": ("Precursor mass difference", "前体质量差分布"),
    "pearson_hist": ("Pearson correlation distribution", "Pearson 相关分布"),
    "mass2motif_overview": ("Mass2Motif overview", "Mass2Motif 总览"),
    "mass2motif_fragments": ("Mass2Motif top fragments", "Mass2Motif 主要碎片"),
    "motif_spectrum_heatmap": ("Spectrum–Mass2Motif association", "谱图–Mass2Motif 关联"),
    "chemical_class_distribution": ("Chemical class distribution", "化学类别分布"),
    "family_chemical_consensus": ("Family chemical consensus", "分子家族化学类别共识"),
    "annotation_propagation": ("Annotation propagation summary", "注释传播汇总"),
    "kegg_bubble": ("KEGG compound pathway enrichment", "KEGG 化合物通路富集"),
    "kegg_dotplot": ("KEGG compound enrichment dot plot", "KEGG 化合物富集点图"),
    "kegg_barplot": ("KEGG compound enrichment bar plot", "KEGG 化合物富集柱图"),
    "fbmn_group_intensity": ("FBMN group intensity comparison", "FBMN 分组强度比较"),
    "mass2motif_network": ("Mass2Motif–spectrum network", "Mass2Motif–谱图网络"),
    "plsda_permutation": ("PLS-DA permutation test", "PLS-DA 置换检验"),
    "constituent_bar": ("Constituent contents by grade", "不同等级的成分含量"),
    "relative_abundance_heatmap": ("Relative abundance heatmap", "相对丰度热图"),
    "hca_heatmap": ("Hierarchical clustering heatmap", "层次聚类热图"),
    "correlation_heatmap": ("Pearson correlation heatmap", "Pearson 相关性热图"),
    "bioactivity_bar": ("Bioactivity assays", "生物活性测定"),
    "sensory_scores": ("Sensory evaluation scores", "感官评价得分"),
}

# Exact generic title phrases (normalised) -> canonical plot type.
_TITLE_ALIASES: dict[str, str] = {
    "pca": "pca",
    "pca plot": "pca",
    "pca score plot": "pca",
    "pca scores": "pca",
    "pca score": "pca",
    "principal component analysis": "pca",
    "主成分分析": "pca",
    "主成分分析得分图": "pca",
    "pca得分图": "pca",
    "pca 得分图": "pca",
    "plsda": "plsda",
    "pls da": "plsda",
    "pls-da": "plsda",
    "plsda plot": "plsda",
    "pls da plot": "plsda",
    "pls-da plot": "plsda",
    "plsda score plot": "plsda",
    "pls da score plot": "plsda",
    "pls-da score plot": "plsda",
    "pls-da scores": "plsda",
    "plsda scores": "plsda",
    "pls-da 得分图": "plsda",
    "plsda 得分图": "plsda",
    "oplsda": "oplsda",
    "opls da": "oplsda",
    "opls-da": "oplsda",
    "oplsda score plot": "oplsda",
    "opls-da score plot": "oplsda",
    "opls-da scores": "oplsda",
    "opls-da 得分图": "oplsda",
    "volcano": "volcano",
    "volcano plot": "volcano",
    "volcano plots": "volcano",
    "火山图": "volcano",
    "火山散点图": "volcano",
    "sample level feature abundance": "feature_abundance",
    "sample-level feature abundance": "feature_abundance",
    "sample abundance": "feature_abundance",
    "feature abundance": "feature_abundance",
    "sample level abundance": "feature_abundance",
    "sample-level abundance": "feature_abundance",
    "abundance boxplot": "feature_abundance",
    "abundance box plot": "feature_abundance",
    "样本级特征丰度": "feature_abundance",
    "样本级丰度": "feature_abundance",
    "丰度箱线图": "feature_abundance",
    "特征丰度箱线图": "feature_abundance",
    "vip": "vip_bar",
    "vip scores": "vip_bar",
    "vip score": "vip_bar",
    "vip得分": "vip_bar",
    "vip得分图": "vip_bar",
    "heatmap vip": "heatmap_vip",
    "top vip heatmap": "heatmap_vip",
    "vip heatmap": "heatmap_vip",
    "vip热图": "heatmap_vip",
    "top vip热图": "heatmap_vip",
    "family size": "family_size",
    "molecular family size distribution": "family_size",
    "分子家族大小分布": "family_size",
    "family size distribution": "family_size",
    "degree distribution": "degree_hist",
    "node degree distribution": "degree_hist",
    "度数分布": "degree_hist",
    "节点度数分布": "degree_hist",
    "cosine distribution": "cosine_hist",
    "cosine similarity distribution": "cosine_hist",
    "余弦相似度分布": "cosine_hist",
    "余弦分布": "cosine_hist",
    "network topology": "network_topology",
    "molecular network topology": "network_topology",
    "分子网络拓扑": "network_topology",
    "precursor mass difference": "precursor_mass_diff",
    "前体质量差": "precursor_mass_diff",
    "pearson correlation distribution": "pearson_hist",
    "pearson相关分布": "pearson_hist",
    "chemical class distribution": "chemical_class_distribution",
    "化学类别分布": "chemical_class_distribution",
    "hierarchical clustering": "hca_dendrogram",
    "sample hierarchical clustering": "hca_dendrogram",
    "hca dendrogram": "hca_dendrogram",
    "样本层次聚类": "hca_dendrogram",
    "层次聚类树": "hca_dendrogram",
    "fella result subnetwork": "fella_subnetwork",
    "fella subnetwork": "fella_subnetwork",
    "fella 结果子网络": "fella_subnetwork",
    "fella pathway ranking": "fella_pathway_ranking",
    "fella 通路排序": "fella_pathway_ranking",
    "opls-da permutation test": "oplsda_permutation",
    "oplsda permutation test": "oplsda_permutation",
    "opls-da置换检验": "oplsda_permutation",
    "opls-da 置换检验": "oplsda_permutation",
    "pls-da permutation test": "plsda_permutation",
    "plsda permutation test": "plsda_permutation",
    "pls-da置换检验": "plsda_permutation",
    "pls-da 置换检验": "plsda_permutation",
}

# All lookup keys are stored in the same normalised form as ``_lookup`` input.
_AXIS_TRANSLATIONS = {_phrase(key): value for key, value in _AXIS_TRANSLATIONS.items()}
_LEGEND_TRANSLATIONS = {_phrase(key): value for key, value in _LEGEND_TRANSLATIONS.items()}
_VALUE_TRANSLATIONS = {_phrase(key): value for key, value in _VALUE_TRANSLATIONS.items()}
_TITLE_ALIASES = {_phrase(key): value for key, value in _TITLE_ALIASES.items()}

# Words that only describe a figure, never a specific finding.  A request made
# of these words can be replaced by the canonical title of its plot type.
_GENERIC_TITLE_TOKENS = frozenset(
    {
        "pca",
        "pls",
        "plsda",
        "opls",
        "oplsda",
        "da",
        "score",
        "scores",
        "plot",
        "plots",
        "analysis",
        "volcano",
        "sample",
        "samples",
        "level",
        "feature",
        "features",
        "abundance",
        "distribution",
        "heatmap",
        "top",
        "vip",
        "group",
        "groups",
        "comparison",
        "box",
        "boxplot",
        "of",
        "and",
        "the",
        "by",
        "for",
        "with",
    }
)

_AXIS_SUFFIXES: tuple[tuple[str, str], ...] = (
    (" (predictive)", "（预测成分）"),
    (" (orthogonal)", "（正交成分）"),
)


def _text(key: str, language: str, **fields: object) -> str:
    if key not in _TEXTS:
        raise KeyError(f"Unknown plot text key: {key}")
    english, chinese = _TEXTS[key]
    template = chinese if language == "zh" else english
    return template.format(**fields) if fields else template


def text(key: str, language: Any = None, **fields: object) -> str:
    """Return the generic label/annotation for ``key`` in the given language."""
    return _text(key, normalize_language(language), **fields)


def _lookup(mapping: Mapping[str, str], value: Any) -> str | None:
    normal = _phrase(value)
    return mapping.get(normal)


def axis_text(value: Any, language: Any = None) -> str:
    """Translate a generic axis meaning; identifiers and notation stay verbatim."""
    lang = normalize_language(language)
    if lang == "zh" and str(value).lower() == "difference of transformed means":
        return "变换后均值之差"
    raw = str(value or "")
    if lang == "en":
        if raw == "变换后均值之差":
            return "Difference in transformed means"
        return _english_generic(raw)
    if not raw or lang == "en":
        return raw
    key = _lookup(_AXIS_TRANSLATIONS, raw)
    if key == "vip":
        return raw
    if key:
        return _text(key, lang)
    for suffix, translated in _AXIS_SUFFIXES:
        if raw.endswith(suffix):
            return raw[: -len(suffix)] + translated
    return raw


def legend_text(value: Any, language: Any = None) -> str:
    """Translate a generic legend title (Group/Cluster/Metric ...)."""
    lang = normalize_language(language)
    raw = str(value or "")
    if lang == "en":
        return _english_generic(raw)
    if not raw or lang == "en":
        return raw
    key = _lookup(_LEGEND_TRANSLATIONS, raw)
    return _text(key, lang) if key else raw


def value_text(value: Any, language: Any = None) -> str:
    """Translate a generic categorical value (volcano/selection/evidence labels)."""
    lang = normalize_language(language)
    raw = str(value or "")
    if lang == "en":
        return _english_generic(raw)
    if not raw or lang == "en":
        return raw
    key = _lookup(_VALUE_TRANSLATIONS, raw)
    return _text(key, lang) if key else raw


def _english_generic(value: str) -> str:
    """Translate known display labels; leave unknown data identifiers intact."""
    for english, chinese in _TEXTS.values():
        if value == chinese and "{" not in chinese:
            return english
    return value


def audit_svg_text(paths: list[Path]) -> dict[str, Any]:
    """Audit visible vector text, excluding metadata, paths and requested titles.

    Unknown Chinese identifiers are reported, never renamed or removed. Raster-only
    images cannot be proven English by this check and remain explicitly unverified.
    """
    findings = []
    errors = []
    checked = 0
    for path in paths:
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as exc:
            errors.append({"file": str(path), "reason": str(exc)})
            continue
        checked += 1
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] == "text":
                value = "".join(node.itertext()).strip()
                if has_cjk(value):
                    findings.append({"file": str(path), "text": value})
    return {
        "language": "en",
        "status": "fail" if findings else "unverified" if errors or not checked else "pass",
        "checked_svg_files": checked,
        "findings": findings,
        "errors": errors,
        "scope": "Visible SVG text; raster-only text requires separate review.",
    }


def counted(label: str, count: int, language: Any = None) -> str:
    """``label (n)`` / ``label（n）`` without touching the numeric count."""
    lang = normalize_language(language)
    return f"{label}（{int(count)}）" if lang == "zh" else f"{label} ({int(count)})"


def thresholds_note(parts: list[str], language: Any = None) -> str:
    """Localized threshold annotation; numeric/statistical parts stay verbatim."""
    lang = normalize_language(language)
    joined = ("，" if lang == "zh" else ", ").join(parts)
    return _text("thresholds_note", lang, parts=joined)


def rule_label(kind: str, number: float, language: Any = None, *, precision: int = 2) -> str:
    """``Mean (1.23)`` / ``均值（1.23）`` for reference-line labels."""
    lang = normalize_language(language)
    key = _lookup(_VALUE_TRANSLATIONS, kind) or _lookup(_LEGEND_TRANSLATIONS, kind)
    label = _text(key, lang) if key else str(kind)
    value = f"{number:.{precision}f}"
    return f"{label}（{value}）" if lang == "zh" else f"{label} ({value})"


def others_label(count: int, language: Any = None) -> str:
    """Aggregated 'others' bar label; the group/feature prefix is preserved."""
    lang = normalize_language(language)
    return f"其他（{int(count)}）" if lang == "zh" else f"others ({int(count)})"


def page_title(
    title: str,
    *,
    page: int,
    total: int,
    rows: int,
    language: Any = None,
) -> str:
    """Heatmap page suffix in the target language (counts unchanged)."""
    lang = normalize_language(language)
    if lang == "zh":
        return f"{title}（第 {page}/{total} 页，{rows} 行）"
    return f"{title} (page {page}/{total}, {rows} rows)"


def page_scope_note(
    title: str,
    *,
    total: int,
    selected: int,
    language: Any = None,
) -> str:
    """Main-view scope suffix (page 1/N of a complete selection)."""
    lang = normalize_language(language)
    if lang == "zh":
        return f"{title}（第 1/{total} 页，共 {selected} 个入选特征）"
    return f"{title} (page 1/{total} of {selected} selected features)"


def figure_label(figure_id: Any, language: Any = None) -> str:
    """``Figure 2`` -> ``图2`` for Chinese captions; other IDs stay verbatim."""
    lang = normalize_language(language)
    raw = str(figure_id or "").strip()
    match = re.fullmatch(r"Figure\s+([0-9]+[A-Za-z]?)", raw, flags=re.IGNORECASE)
    if lang == "zh" and match:
        return f"图{match.group(1)}"
    return raw


def title_for(plot_type: Any, requested: Any, language: Any = None) -> str:
    """Return a target-language figure title.

    A title already written in the target language is kept verbatim.  A known
    generic phrase (or any custom title in the other language) falls back to the
    canonical title of its plot type instead of leaving an untranslated English
    sentence in a Chinese figure.  The caller must keep ``requested`` in its
    audit: :func:`title_audit` reports whether the original was replaced and
    flags plot types that have no canonical title as untranslated/partial.
    """
    lang = normalize_language(language)
    key = str(plot_type or "").strip()
    canonical = _TITLES.get(key, ("", ""))[1 if lang == "zh" else 0]
    raw = str(requested or "").strip()
    if not raw:
        return canonical or key
    if (lang == "zh") == has_cjk(raw):
        return raw
    alias = _lookup(_TITLE_ALIASES, raw)
    if alias:
        return _TITLES[alias][1 if lang == "zh" else 0]
    if canonical:
        return canonical
    # No canonical title is registered for this plot type.  Keep the source
    # text rather than inventing a translation; ``title_audit`` marks it partial.
    return raw


def title_audit(
    plot_type: Any,
    requested: Any,
    language: Any = None,
    *,
    default: Any = None,
) -> dict[str, Any]:
    """Describe title rendering for audits without modifying figure text.

    ``requested`` is always preserved in the returned dict.  ``status`` is one
    of ``verbatim`` (already target language), ``canonical_alias`` (known
    generic phrase), ``canonical_for_foreign_custom`` (custom source title
    replaced by the plot-type canonical title), ``untranslated_no_canonical``
    (no canonical title exists; the source text was retained) or
    ``localized_default`` (no requested title).
    """
    lang = normalize_language(language)
    key = str(plot_type or "").strip()
    raw = str(requested or "").strip()
    canonical = _TITLES.get(key, ("", ""))[1 if lang == "zh" else 0]
    if raw:
        rendered = title_for(key, raw, lang)
        if (lang == "zh") == has_cjk(raw):
            status = "verbatim"
        elif _lookup(_TITLE_ALIASES, raw) or _is_generic_title(raw):
            status = "canonical_alias"
        elif rendered != raw:
            status = "canonical_for_foreign_custom"
        else:
            status = "untranslated_no_canonical"
    else:
        default_text = str(default or "").strip()
        rendered = default_text or canonical or key
        status = "localized_default"
    return {
        "plot_type": key,
        "language": lang,
        "requested": raw,
        "rendered": rendered,
        "canonical": canonical,
        "status": status,
        "original_preserved": bool(raw),
        "translation_complete": status != "untranslated_no_canonical",
    }


def _is_generic_title(value: str) -> bool:
    tokens = re.findall(r"[a-z0-9]+", value.casefold())
    return bool(tokens) and all(token in _GENERIC_TITLE_TOKENS for token in tokens)
