"""C 和网页共用图型定义与源表解析。各入口只列出自己能处理的图型。"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from src.active_artifacts import is_invalidated_artifact


@dataclass(frozen=True)
class PlotSpec:
    plot_type: str
    stem_prefix: str
    default_title: str
    data_files: tuple[str, ...]
    color_keys_hint: str
    data_mode: str = "all"
    category: str = "other"
    label_zh: str = ""
    label_en: str = ""


PLOT_SPECS: tuple[PlotSpec, ...] = (
    PlotSpec("feature_abundance", "feature_abundance", "Sample-level feature abundance",
             ("sample_abundance.csv", "abundance_statistics.csv"), "sample groups",
             category="abundance", label_zh="样本特征丰度"),
    PlotSpec("hca_dendrogram", "hca_dendrogram", "Sample hierarchical clustering",
             ("hca_samples.csv", "hca_linkage.csv"), "sample groups",
             category="heatmap", label_zh="样本聚类树"),
    PlotSpec("annotated_heatmap", "annotated_heatmap", "Annotated selected feature abundance",
             ("annotated_abundance.csv", "feature_annotations.csv", "sample_annotations.csv"), "abundance",
             category="heatmap", label_zh="注释热图"),
    PlotSpec("annotated_network", "annotated_network", "Annotated molecular network",
             ("network_nodes.csv", "network_edges.csv", "network_layout.csv"), "chemical classes",
             category="network", label_zh="注释网络"),
    PlotSpec("chemical_class_bar", "chemical_class_bar", "Candidate chemical classes",
             ("chemical_class_counts.csv",), "chemical classes",
             category="annotation", label_zh="化学类别柱状图"),
    PlotSpec("rf_importance", "rf_importance", "Feature Importance", ("statistical_analysis_dl_result.csv",), "bar_color",
             category="stats", label_zh="特征重要性"),
    PlotSpec("pca", "pca_plot", "PCA", ("pca_scores.csv",), "分组名（metadata Group）",
             category="scores", label_zh="PCA得分图"),
    PlotSpec("plsda", "plsda_plot", "PLS-DA", ("plsda_scores.csv",), "分组名（metadata Group）",
             category="scores", label_zh="PLS-DA得分图"),
    PlotSpec("oplsda", "oplsda_plot", "OPLS-DA", ("oplsda_scores.csv",), "分组名（metadata Group）",
             category="scores", label_zh="OPLS-DA得分图"),
    PlotSpec("oplsda_permutation", "oplsda_permutation", "OPLS-DA Permutation Test",
             ("statistical_analysis_simca_permutation.csv",), "R2Y/Q2 versus response similarity",
             category="scores", label_zh="OPLS-DA置换检验"),
    # A model-metrics bar panel must not be dispatched to the OPLS-DA/PLS-DA
    # score plot merely because the plan text mentions the model name.
    PlotSpec("oplsda_model_metrics", "oplsda_model_metrics", "OPLS-DA Model Metrics",
             ("statistical_analysis_simca_model_summary.csv",), "metric / value bars",
             category="scores", label_zh="OPLS-DA模型指标"),
    PlotSpec("plsda_model_metrics", "plsda_model_metrics", "PLS-DA Model Metrics",
             ("plsda_metrics.csv",), "final-component metric / value bars",
             category="scores", label_zh="PLS-DA模型指标"),
    # Structural and pathway result views added for PCAtest/FELLA. Their source
    # schemas are consumed defensively; the exact producer schema is audited.
    PlotSpec("pcatest_global", "pcatest_global", "PCAtest Global Structure Test",
             ("pcatest_global.csv",), "global p-value; not a group-difference test",
             category="scores", label_zh="PCA整体结构检验"),
    PlotSpec("pcatest_axes", "pcatest_axes", "PCAtest Axis Structure Test",
             ("pcatest_axes.csv",), "axis p-values from the permutation distribution",
             category="scores", label_zh="PCA各轴结构检验"),
    PlotSpec("fella_pathway_ranking", "fella_pathway_ranking", "FELLA Pathway Ranking",
             ("pathway_analysis_fella_result.csv",), "FELLA p-score; not BH-FDR",
             category="pathway", label_zh="FELLA通路排名"),
    PlotSpec("fella_subnetwork", "fella_subnetwork", "FELLA 结果子网络",
             ("pathway_analysis_fella_subnetwork_nodes.csv",
              "pathway_analysis_fella_subnetwork_edges.csv", "pathway_analysis_fella_audit.json"),
             "KEGG node types and input compounds; knowledge relations, not MS/MS similarity",
             category="pathway", label_zh="FELLA 结果子网络", label_en="FELLA subnetwork"),
    PlotSpec(
        "volcano",
        "volcano_plot",
        "Volcano Plot",
        ("volcano_results.csv",),
        "significant / nonsignificant",
        category="stats", label_zh="火山图",
    ),
    PlotSpec(
        "vip_bar",
        "vip_scores",
        "VIP Scores",
        ("vip_scores.csv",),
        "bar 主色 bar_color",
        category="stats", label_zh="VIP得分图",
    ),
    PlotSpec(
        "heatmap_vip",
        "heatmap_top_vip",
        "Top VIP Heatmap",
        ("heatmap_top_vip_matrix.csv",),
        "热图色标",
        category="heatmap", label_zh="VIP热图",
    ),
    PlotSpec(
        "family_size",
        "family_size_distribution",
        "Molecular Family Size Distribution",
        ("network_nodes.csv",),
        "bar 类别名（分子家族名）",
        category="network", label_zh="分子家族大小分布",
    ),
    PlotSpec(
        "degree_hist",
        "degree_distribution",
        "Node Degree Distribution",
        ("network_nodes.csv",),
        "直方图主色 histogram_color",
        category="network", label_zh="节点度分布",
    ),
    PlotSpec(
        "cosine_hist",
        "cosine_distribution",
        "Cosine Similarity Distribution",
        ("network_edges.csv",),
        "直方图主色 histogram_color",
        category="network", label_zh="余弦相似度分布",
    ),
    PlotSpec(
        "network_topology",
        "network_topology",
        "Molecular Network Topology",
        ("network_layout.csv",),
        "分子家族调色板",
        category="network", label_zh="分子网络拓扑",
    ),
    PlotSpec(
        "precursor_mass_diff",
        "precursor_mass_diff",
        "Precursor Mass Difference",
        ("network_nodes.csv", "network_edges.csv"),
        "histogram_color",
        category="network", label_zh="母离子质量差",
    ),
    PlotSpec(
        "pearson_hist",
        "pearson_distribution",
        "Pearson Correlation Distribution",
        ("network_edges.csv",),
        "histogram_color / scatter",
        category="network", label_zh="相关系数分布",
    ),
    PlotSpec(
        "mass2motif_association", "mass2motif_association", "Measured feature–Mass2Motif associations",
        ("spectra_motif_scores.csv", "mass2motifs.csv"), "关联权重色带",
        category="heatmap", label_zh="Mass2Motif 双表关联总览",
    ),
    PlotSpec(
        "mass2motif_overview",
        "mass2motif_overview",
        "Mass2Motif Overview",
        ("mass2motifs.csv",),
        "bar 主色 / n_top_spectra 色标",
        category="network", label_zh="Mass2Motif 载荷柱状图", label_en="Mass2Motif load bars",
    ),
    PlotSpec(
        "mass2motif_fragments",
        "mass2motif_fragments",
        "Mass2Motif Top Fragments",
        ("mass2motifs.csv",),
        "fragment_color / loss_color",
        category="network", label_zh="Mass2Motif碎片",
    ),
    PlotSpec(
        "motif_spectrum_heatmap",
        "motif_spectrum_heatmap",
        "Spectrum–Mass2Motif Association",
        ("spectra_motif_scores.csv",),
        "热图色标",
        category="heatmap", label_zh="谱图与Mass2Motif关联",
    ),
    PlotSpec(
        "chemical_class_distribution",
        "chemical_class_distribution",
        "Chemical Class Distribution",
        ("chemical_class_distribution.csv",),
        "化学类别调色板",
        category="annotation", label_zh="化学类别分布",
    ),
    PlotSpec(
        "family_chemical_consensus",
        "family_chemical_consensus",
        "Family Chemical Consensus",
        ("chemical_class_distribution.csv",),
        "化学类别调色板",
        category="annotation", label_zh="家族化学共识",
    ),
    PlotSpec(
        "annotation_propagation",
        "annotation_propagation_summary",
        "Annotation Propagation Summary",
        ("enhanced_nodes.csv",),
        "direct / propagated",
        category="annotation", label_zh="注释传播",
    ),
    PlotSpec(
        "kegg_bubble",
        "kegg_compound_bubble",
        "KEGG Compound Pathway Enrichment",
        ("pathway_analysis_kegg_result.csv",),
        "点大小为命中数，颜色依照结果表的显著性指标",
        category="pathway", label_zh="KEGG富集气泡图",
    ),
    PlotSpec(
        "kegg_dotplot",
        "kegg_compound_dotplot",
        "KEGG Compound Enrichment Dotplot",
        ("pathway_analysis_kegg_result.csv",),
        "点大小 / 颜色",
        category="pathway", label_zh="KEGG富集点图",
    ),
    PlotSpec(
        "kegg_barplot",
        "kegg_compound_barplot",
        "KEGG Compound Enrichment Barplot",
        ("pathway_analysis_kegg_result.csv",),
        "bar_color",
        category="pathway", label_zh="KEGG富集柱状图",
    ),
    PlotSpec(
        "fbmn_group_intensity",
        "fbmn_group_intensity",
        "FBMN Group Intensity Comparison",
        ("fbmn_group_intensity.csv",),
        "分组调色板",
        category="abundance", label_zh="FBMN组间强度比较",
    ),
    PlotSpec(
        "mass2motif_network",
        "mass2motif_network",
        "Mass2Motif–Spectrum Network",
        ("mass2motif_network_nodes.csv", "mass2motif_network_edges.csv"),
        "motif / spectrum",
        category="network", label_zh="Mass2Motif谱图网络",
    ),
    PlotSpec(
        "plsda_permutation",
        "fig05d_permutation",
        "PLS-DA Permutation Test",
        ("plsda_permutation.csv",),
        "R2/Q2 scatter",
        category="scores", label_zh="PLS-DA置换检验",
    ),
    PlotSpec("constituent_bar", "fig01_constituents", "Constituent assay values",
             ("tea_constituents.csv",), "group palette and observed error bars",
             category="assay", label_zh="成分测定柱状图"),
    PlotSpec("relative_abundance_heatmap", "fig_diff_abundance", "Relative abundance heatmap",
             ("differential_metabolites_abundance.csv", "volatile_differential_abundance.csv"),
             "log1p for non-negative linear abundance", "any",
             category="heatmap", label_zh="相对丰度热图"),
    PlotSpec("hca_heatmap", "fig05b_hca", "Hierarchical clustering heatmap",
             ("hca_matrix.csv",), "sample clustering matrix",
             category="heatmap", label_zh="层次聚类热图"),
    PlotSpec("correlation_heatmap", "fig08_correlation", "Correlation heatmap",
             ("correlation_matrix.csv",), "Correlation and matching p-value annotations",
             category="heatmap", label_zh="相关性热图"),
    PlotSpec("bioactivity_bar", "fig06_bioactivity", "Bioactivity assay values",
             ("bioactivity_assays.csv",), "group palette and observed error bars",
             category="assay", label_zh="生物活性测定"),
    PlotSpec("sensory_scores", "fig07_sensory", "Sensory scores",
             ("sensory_scores.csv",), "grouped observed scores",
             category="assay", label_zh="感官评分"),
)

# 网页独有的交互图。通用表格图由 C 和网页共用。
_WEB_ONLY_SPECS = (
    PlotSpec(
        "feature_group_plot",
        "feature_group_plot",
        "Features by group",
        ("differential_metabolites_abundance.csv", "heatmap_top_vip_matrix.csv"),
        "组别颜色与 PCA 一致",
        "any",
        category="abundance", label_zh="分组特征丰度",
    ),
    PlotSpec(
        "ordered_group_trend",
        "ordered_group_trend",
        "Ordered group trend",
        ("differential_metabolites_abundance.csv", "heatmap_top_vip_matrix.csv"),
        "有序组别",
        "any",
        category="abundance", label_zh="组间趋势",
    ),
    PlotSpec(
        "class_subset_bar",
        "class_subset_bar",
        "Chemical class subset",
        ("chemical_class_distribution.csv",),
        "化学类别",
        category="annotation", label_zh="化学类别子集",
    ),
    PlotSpec(
        "splot",
        "statistical_analysis_simca_splot",
        "OPLS-DA S-plot",
        ("statistical_analysis_simca_result.csv",),
        "significant / nonsignificant",
        category="scores", label_zh="OPLS-DA S图",
    ),
    PlotSpec(
        "opls_outlier",
        "statistical_analysis_simca_outlier_plot",
        "Observation Diagnostics (SD/OD)",
        ("statistical_analysis_simca_outlier_distances.csv",),
        "outlier / normal",
        category="scores", label_zh="OPLS-DA异常值诊断",
    ),
    PlotSpec(
        "roc_auc_hist",
        "statistical_analysis_metax_roc_plot",
        "Univariate ROC AUC Distribution",
        ("statistical_analysis_metax_roc.csv",),
        "histogram_color / threshold_color",
        category="stats", label_zh="ROC曲线下面积分布",
    ),
    PlotSpec(
        "significance_venn",
        "statistical_analysis_metax_significance_venn",
        "Significance Set Intersections",
        ("statistical_analysis_metax_significance_sets.csv",),
        "集合名（t.test / wilcox.test / VIP）",
        category="stats", label_zh="显著集合交集",
    ),
    PlotSpec(
        "log2fc_hist",
        "statistical_analysis_metax_log2fc_hist",
        "log2(Ratio) Distribution",
        ("statistical_analysis_metax_quant_table.csv",),
        "histogram_color / threshold_color",
        category="stats", label_zh="倍数变化分布",
    ),
)

TABLE_COMPANIONS = {"correlation_heatmap": "correlation_pvalue.csv", "hca_heatmap": "metadata.csv"}
TABLE_PLOT_TYPES = frozenset({
    "constituent_bar",
    "relative_abundance_heatmap",
    "hca_heatmap",
    "correlation_heatmap",
    "bioactivity_bar",
    "sensory_scores",
})
_SHARED_TYPES = frozenset({
    "rf_importance", "mass2motif_association",
    "oplsda_permutation",
    "pca",
    "plsda",
    "volcano",
    "vip_bar",
    "heatmap_vip",
    "family_size",
    "degree_hist",
    "cosine_hist",
    "network_topology",
    "precursor_mass_diff",
    "pearson_hist",
    "mass2motif_overview",
    "mass2motif_fragments",
    "motif_spectrum_heatmap",
    "chemical_class_distribution",
    "family_chemical_consensus",
    "annotation_propagation",
    "kegg_bubble",
    "kegg_dotplot",
    "kegg_barplot",
    "fbmn_group_intensity",
    "mass2motif_network",
    "plsda_permutation",
    *TABLE_PLOT_TYPES,
})
WEB_PLOT_SPECS = tuple(s for s in PLOT_SPECS if s.plot_type in _SHARED_TYPES) + _WEB_ONLY_SPECS

# Agent B 的同型异名产物（metaX/SIMCA/MetaboAnalyst/sklearn 变体、Act 流水线短名）。
# 这些 PNG 与已注册图型同型，仅前缀不同，直接复用同一 plot_type 与渲染器。
PLOT_STEM_ALIASES: dict[str, str] = {
    "statistical_analysis_metax_pca_plot": "pca",
    "statistical_analysis_metax_volcano_plot": "volcano",
    "statistical_analysis_sklearn_volcano_plot": "volcano",
    "statistical_analysis_metaboanalyst_volcano_plot": "volcano",
    "statistical_analysis_simca_vip_plot": "vip_bar",
    "plsda_score_plot": "plsda",
    "plsda_permutation_plot": "plsda_permutation",
}

PLOT_ALIASES: dict[str, str] = {
    "pca": "pca_plot",
    "主成分": "pca_plot",
    "plsda": "plsda_plot",
    "pls-da": "plsda_plot",
    "oplsda permutation": "oplsda_permutation",
    "opls-da permutation": "oplsda_permutation",
    "opls-da置换": "oplsda_permutation",
    "opls-da 置换": "oplsda_permutation",
    "oplsda置换": "oplsda_permutation",
    "oplsda 置换": "oplsda_permutation",
    "火山": "volcano_plot",
    "volcano": "volcano_plot",
    "vip": "vip_scores",
    "vip得分": "vip_scores",
    "vip分数": "vip_scores",
    "vip热图": "heatmap_top_vip",
    "heatmap": "heatmap_top_vip",
    "热图": "heatmap_top_vip",
    "家族大小": "family_size_distribution",
    "family size": "family_size_distribution",
    "分子家族": "family_size_distribution",
    "度数分布": "degree_distribution",
    "degree": "degree_distribution",
    "余弦": "cosine_distribution",
    "cosine": "cosine_distribution",
    "相似度分布": "cosine_distribution",
    "余弦分布": "cosine_distribution",
    "gnps余弦": "cosine_distribution",
    "gnps 余弦": "cosine_distribution",
    "网络拓扑": "network_topology",
    "topology": "network_topology",
    "network topology": "network_topology",
    # 方案里常见的是 chart_type 文本（Molecular Network Graph / 分子网络图），
    # 这些别名统一映射到 network_topology；比 "network" 更长的既有别名
    # （network topology / motif network）优先命中，不受影响。
    "molecular network": "network_topology",
    "network graph": "network_topology",
    "分子网络": "network_topology",
    "network": "network_topology",
    "pearson": "pearson_distribution",
    "皮尔逊": "pearson_distribution",
    "precursor": "precursor_mass_diff",
    "质量差": "precursor_mass_diff",
    "fbmn": "fbmn_group_intensity",
    "组强度": "fbmn_group_intensity",
    "mass2motif": "mass2motif_association",
    "motif overview": "mass2motif_association",
    "motif load": "mass2motif_overview",
    "mass2motif载荷柱状图": "mass2motif_overview",
    "mass2motif 谱图关联热图": "motif_spectrum_heatmap",
    "mass2motif谱图关联热图": "motif_spectrum_heatmap",
    "mass2motif heatmap": "motif_spectrum_heatmap",
    "mass2motif network": "mass2motif_network",
    "mass2motif fragments": "mass2motif_fragments",
    "载荷柱": "mass2motif_overview",
    "谱图关联热图": "motif_spectrum_heatmap",
    "随机森林": "rf_importance",
    "rf importance": "rf_importance",
    "motif fragments": "mass2motif_fragments",
    "碎片": "mass2motif_fragments",
    "motif heatmap": "motif_spectrum_heatmap",
    "motif network": "mass2motif_network",
    "化学类别": "chemical_class_distribution",
    "chemical class": "chemical_class_distribution",
    "化学共识": "family_chemical_consensus",
    "注释传播": "annotation_propagation_summary",
    "annotation": "annotation_propagation_summary",
    "kegg": "kegg_compound_bubble",
    "气泡图": "kegg_compound_bubble",
    "kegg dot": "kegg_compound_dotplot",
    "kegg bar": "kegg_compound_barplot",
    "富集气泡": "kegg_compound_bubble",
    "富集柱状": "kegg_compound_barplot",
    "permutation": "fig05d_permutation",
    "置换检验": "fig05d_permutation",
    "tpc": "fig01_constituents",
    "tfaa": "fig01_constituents",
    "成分柱图": "fig01_constituents",
    "constituent": "fig01_constituents",
    "相对丰度": "fig_diff_abundance",
    "relative abundance": "fig_diff_abundance",
    "hca": "fig05b_hca",
    "层次聚类": "fig05b_hca",
    "correlation heatmap": "fig08_correlation",
    "相关热图": "fig08_correlation",
    "pearson correlation": "fig08_correlation",
    "bioactivity": "fig06_bioactivity",
    "抗氧化": "fig06_bioactivity",
    "感官": "fig07_sensory",
    "sensory": "fig07_sensory",
    "s-plot": "statistical_analysis_simca_splot",
    "splot": "statistical_analysis_simca_splot",
    "s 图": "statistical_analysis_simca_splot",
    "opls": "statistical_analysis_simca_splot",
    "离群": "statistical_analysis_simca_outlier_plot",
    "outlier": "statistical_analysis_simca_outlier_plot",
    "roc": "statistical_analysis_metax_roc_plot",
    "auc": "statistical_analysis_metax_roc_plot",
    "venn": "statistical_analysis_metax_significance_venn",
    "韦恩": "statistical_analysis_metax_significance_venn",
    "维恩": "statistical_analysis_metax_significance_venn",
    "log2fc分布": "statistical_analysis_metax_log2fc_hist",
    "倍数变化分布": "statistical_analysis_metax_log2fc_hist",
}

# FBMN / MolNetEnhancer / KEGG / Agent B step8 变体的数据文件别名。
# 同一逻辑数据在不同工具下文件名不同，按候选顺序取第一个存在的。
_NETWORK_DATA_ALIASES: dict[str, tuple[str, ...]] = {
    "pca_scores.csv": ("pca_scores.csv", "scores.csv", "statistical_analysis_metax_pca_scores.csv"),
    "volcano_results.csv": (
        "volcano_results.csv",
        "differential_feature_table.csv",
        "statistical_analysis_metax_result.csv",
        "statistical_analysis_sklearn_result.csv",
        "statistical_analysis_metaboanalyst_result.csv",
        "statistical_analysis_simca_result.csv",
    ),
    "vip_scores.csv": (
        "vip_scores.csv",
        "statistical_analysis_metaboanalyst_vip.csv",
        "statistical_analysis_simca_result.csv",
    ),
    "plsda_permutation.csv": (
        "plsda_permutation.csv",
        "statistical_analysis_simca_permutation.csv",
    ),
    "network_nodes.csv": ("network_nodes.csv", "fbmn_nodes.csv", "enhanced_nodes.csv"),
    "network_edges.csv": ("network_edges.csv", "fbmn_edges.csv"),
    "chemical_class_distribution.csv": (
        "chemical_class_distribution.csv",
        "enhanced_nodes.csv",
    ),
    "enhanced_nodes.csv": ("enhanced_nodes.csv",),
    "pathway_analysis_kegg_result.csv": ("pathway_analysis_kegg_result.csv", "kegg_compound_enrich.csv"),
    "mass2motifs.csv": ("mass2motifs.csv",),
    "spectra_motif_scores.csv": ("spectra_motif_scores.csv",),
    # 下面三类 Agent B 只写上游表，坐标/聚合表由 semantic_plot_renderer 现算
    "network_layout.csv": (
        "network_layout.csv",
        "network_nodes.csv",
        "fbmn_nodes.csv",
        "enhanced_nodes.csv",
    ),
    "fbmn_group_intensity.csv": (
        "fbmn_group_intensity.csv",
        "fbmn_nodes.csv",
        "network_nodes.csv",
    ),
    "mass2motif_network_nodes.csv": (
        "mass2motif_network_nodes.csv",
        "spectra_motif_scores.csv",
    ),
    "mass2motif_network_edges.csv": (
        "mass2motif_network_edges.csv",
        "spectra_motif_scores.csv",
    ),
    "heatmap_top_vip_matrix.csv": ("heatmap_top_vip_matrix.csv",),
    "differential_metabolites_abundance.csv": (
        "differential_metabolites_abundance.csv",
        "volatile_differential_abundance.csv",
    ),
    "volatile_differential_abundance.csv": (
        "volatile_differential_abundance.csv",
        "differential_metabolites_abundance.csv",
    ),
}


def _current_pca_scores(path: Path, *, variance: Path | None = None) -> bool:
    """只用当前结果表的来源记录，单份回执不能盖过相互矛盾的记录。"""
    from agent_b.plan_facts import current_calls
    from src.run_directories import TIMESTAMP_PATTERN

    if path.is_symlink() or (variance is not None and variance.is_symlink()):
        # 目录内的回执不能为链接指向的另一份数据作证。
        return False
    root = path.parent.resolve()
    target = root / path.name
    paired = variance is None
    identities: set[str] = set()
    damaged: set[Path] = set()

    def read(source: Path) -> dict | None:
        # None 表示没有这份记录。损坏的记录仍标记运行边界。
        try:
            if source.is_symlink():
                raise ValueError
            data = json.loads(source.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError):
            pass
        damaged.add(source)
        return {}

    def collect(source, *names):
        valid = {name.strip() for name in names if isinstance(name, str) and name.strip()}
        if not valid or any(name is not None and not isinstance(name, str) for name in names):
            damaged.add(source)
        identities.update(valid)

    def matches(source: Path, paths, *targets: Path) -> bool:
        if not isinstance(paths, list):
            damaged.add(source)
            return False
        names = {item.name for item in targets}
        for value in paths:
            if not isinstance(value, str) or not value.strip() or "\x00" in value:
                damaged.add(source)
                continue
            try:
                candidate = source.parent / value
                # 大清单中只有同名表和对应目录需要访问文件系统。
                if candidate.name not in names and candidate.name != "..":
                    continue
                if "_invalidated" not in candidate.parts and candidate.resolve() in targets:
                    return True
            except (OSError, ValueError, RuntimeError):
                damaged.add(source)
        return False

    def rows(source, document, key):
        if document is None:
            return
        items = document.get(key)
        if not isinstance(items, list):
            damaged.add(source)
            return
        for item in items:
            if isinstance(item, dict):
                yield item
            else:
                damaged.add(source)

    receipt = root / "python_callable_result.json"
    data = read(receipt)
    if data is not None:
        collect(receipt, data.get("tool"))

    for ancestor in (root, *root.parents):
        manifest = ancestor / "artifact_manifest.json"
        plan = ancestor / "plan_final.json"
        published, final = read(manifest), read(plan)
        for record in rows(manifest, published, "artifacts"):
            files = record.get("files", [])
            # 仅在没有逐文件清单时，才按独立的结果目录核对归属。
            if files == []:
                bound = matches(manifest, [record.get("output_dir")], root)
            else:
                bound = matches(manifest, files, target)
            if variance is not None and files:
                includes_variance = matches(manifest, files, root / variance.name)
                if includes_variance != bound:
                    return False
                if bound:
                    paired = True
            if bound:
                collect(manifest, record.get("tool_name"), record.get("method_identity"))
        for step in rows(plan, final, "steps"):
            try:
                # 复用 B 的当前调用选择，排除已切换的工具和重跑前的记录。
                # 旧记录可能没有步骤号，这里只取调用内容。
                item = step if "step_number" in step else dict(step, step_number=None)
                for _, _, call in current_calls({"steps": [item]}):
                    if call.get("status") == "success" and matches(
                            plan, call.get("output_paths", []), target, root):
                        collect(plan, call.get("tool_name"), call.get("method_identity"))
            except (KeyError, TypeError, ValueError, AttributeError):
                damaged.add(plan)
        if published is not None or final is not None or TIMESTAMP_PATTERN.fullmatch(ancestor.name):
            break

    logger = logging.getLogger(__name__)
    for source in sorted(damaged):
        logger.warning("核对 %s 时发现来源记录损坏或无法读取：%s", target, source)
    if len(identities) > 1:
        logger.warning("%s 的来源记录冲突，不能用于 PCA 重绘", target)
    return paired and identities == {"statistics_unsupervised_pca"}


def current_pca_variance_file(scores: Path) -> Path | None:
    """网页重绘只接收与得分表在同一条交接记录中的解释率表。"""
    variance = scores.with_name("result_explained_variance.csv")
    if (scores.name == "scores.csv" and scores.is_file() and variance.is_file()
            and not is_invalidated_artifact(scores) and not is_invalidated_artifact(variance)
            and _current_pca_scores(scores, variance=variance)):
        return variance
    return None


def _has_volcano_fold_change(path: Path) -> bool:
    """Require an observed finite log2 fold change; omnibus statistics have no FC."""
    import numpy as np
    import pandas as pd

    try:
        frame = pd.read_csv(path, usecols=lambda name: name in {"log2FC", "log2fc", "log2FoldChange"})
        return any(np.isfinite(pd.to_numeric(frame[column], errors="coerce")).any() for column in frame)
    except (OSError, ValueError):
        return False


def resolve_plot_data_file(data_dir: Path, filename: str) -> Path | None:
    """在 data_dir 中解析语义数据文件（含 FBMN 别名）。"""
    root = Path(data_dir)
    for candidate in _NETWORK_DATA_ALIASES.get(filename, (filename,)):
        path = root / candidate
        if path.is_file() and not is_invalidated_artifact(path):
            if filename == "pca_scores.csv" and candidate == "scores.csv" and not _current_pca_scores(path):
                return None
            if candidate == "statistical_analysis_simca_permutation.csv":
                from src.plot_contract import supervised_permutation_file_schema

                expected = "plsda" if filename == "plsda_permutation.csv" else "oplsda"
                if supervised_permutation_file_schema(path) != expected:
                    continue
            return path
    return None


def plot_data_files_ready(data_dir: Path, data_files: tuple[str, ...], mode: str = "all") -> bool:
    def ready(name: str) -> bool:
        path = resolve_plot_data_file(data_dir, name)
        if path is None:
            return False
        if name == "volcano_results.csv":
            return _has_volcano_fold_change(path)
        if name == "plsda_permutation.csv":
            from agent_c.plotting.plsda_permutation import read_permutation

            # Use the same current/legacy inputs and observed metrics as the renderer.
            try:
                read_permutation(path)
            except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError):
                return False
        return True

    check = any if mode == "any" else all
    return bool(data_files) and check(ready(name) for name in data_files)


_SIMCA_PERMUTATION = "statistical_analysis_simca_permutation_plot"
_SIMCA_SCORE = "statistical_analysis_simca_score_plot"


def _simca_type(stem: str, data_dir: Path | None) -> str | None:
    """Both supervised methods write these image names. Refuse conflicting evidence."""
    if data_dir is None or is_invalidated_artifact(data_dir):
        return None
    root = Path(data_dir)
    methods = set()
    receipt = root / "python_callable_result.json"
    if receipt.is_file():
        if is_invalidated_artifact(receipt):
            return None
        try:
            record = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict):
            return None
        from src.plot_contract import _CURRENT_SUPERVISED_MODELS

        method = _CURRENT_SUPERVISED_MODELS.get(str(record.get("tool")))
        if method:
            methods.add(method)
    if stem == _SIMCA_PERMUTATION:
        from src.plot_contract import supervised_permutation_file_schema

        table = root / "statistical_analysis_simca_permutation.csv"
        if table.is_file():
            if is_invalidated_artifact(table):
                return None
            method = supervised_permutation_file_schema(table)
            if not method:
                return None
            methods.add(method)
    else:
        for method in ("plsda", "oplsda"):
            if resolve_plot_data_file(root, f"{method}_scores.csv") is not None:
                methods.add(method)
    if len(methods) != 1:
        return None
    method = methods.pop()
    return f"{method}_permutation" if stem == _SIMCA_PERMUTATION else method


def heatmap_matrix_name(source_file: str | None) -> str:
    from agent_c.plotting.heatmap_data import DIFFERENTIAL_HEATMAP_SOURCE

    name = source_file if source_file is not None else "heatmap_top_vip_matrix.csv"
    if name not in ("heatmap_top_vip_matrix.csv", DIFFERENTIAL_HEATMAP_SOURCE):
        raise ValueError("热图配置未指向支持的矩阵")
    return name


def plot_spec_data_ready(
    data_dir: Path, spec: PlotSpec, *, source_stem: str = "", config: dict | None = None,
) -> bool:
    """An identified image need not have a matching editor for its original form."""
    for candidate in plot_stem_candidates(source_stem):
        if candidate.startswith((_SIMCA_PERMUTATION, _SIMCA_SCORE, "plsda_score_plot", "plsda_permutation_plot")):
            # A saved config cannot override an ambiguous B filename.
            if plot_type_from_stem(candidate, data_dir) != spec.plot_type:
                return False
            # B's histograms (including the SIMCA copy) cannot be edited
            # faithfully by the scatter-plot renderer.
            if spec.plot_type == "plsda_permutation":
                return False
    if spec.plot_type == "heatmap_vip":
        # A selected revision takes precedence over the original image's sidecar.
        try:
            if config is None and source_stem:
                if Path(source_stem).name != source_stem:
                    return False
                side = data_dir / (source_stem + ".plot_config.json")
                if side.is_symlink():
                    return False
                if side.exists():
                    config = json.loads(side.read_text(encoding="utf-8-sig"))
                    if not isinstance(config, dict):
                        return False
            matrix = data_dir / heatmap_matrix_name((config or {}).get("source_file"))
            return matrix.is_file() and not matrix.is_symlink() and not is_invalidated_artifact(matrix)
        except (OSError, ValueError):
            return False
    return plot_data_files_ready(data_dir, spec.data_files, spec.data_mode)


_FIGURE_FILE_PREFIX = re.compile(r"^figure_\d+__", re.IGNORECASE)


def plot_stem_candidates(stem: str) -> list[str]:
    """Figure_2__pca_plot 与 pca_plot 都要能对上同一类图。"""
    text = str(stem or "").strip()
    if not text:
        return []
    found = [text]
    stripped = _FIGURE_FILE_PREFIX.sub("", text)
    if stripped and stripped not in found:
        found.append(stripped)
    if "__" in text:
        tail = text.split("__")[-1]
        if tail and tail not in found:
            found.append(tail)
    return found


class PlotRegistry:
    """共享查找规则，避免把别的入口专有的图型误报为可绘制。"""

    def __init__(self, specs: tuple[PlotSpec, ...]):
        self.by_type = {s.plot_type: s for s in specs}
        stems = {s.stem_prefix: s.plot_type for s in specs}
        stems.update({k: v for k, v in PLOT_STEM_ALIASES.items() if v in self.by_type})
        self.stems = dict(sorted(stems.items(), key=lambda item: len(item[0]), reverse=True))

    def plot_type_from_stem(self, stem: str, data_dir: Path | None = None) -> str | None:
        for candidate in plot_stem_candidates(stem):
            for prefix in (_SIMCA_PERMUTATION, _SIMCA_SCORE):
                if candidate == prefix or candidate.startswith(prefix + "_"):
                    key = _simca_type(prefix, data_dir)
                    return key if key in self.by_type else None
            for prefix, plot_type in self.stems.items():
                if candidate == prefix or candidate.startswith(f"{prefix}_"):
                    return plot_type
        return None

    def stem_prefix_for_plot_type(self, plot_type: str) -> str | None:
        spec = self.by_type.get(plot_type)
        return spec.stem_prefix if spec else None

    def get_plot_spec(self, plot_type: str) -> PlotSpec | None:
        return self.by_type.get(plot_type)

    def plot_type_from_source(self, root: Path | None, rel: str) -> str | None:
        """Resolve optional source evidence only within the supplied run."""
        path = Path(rel)
        if root is None:
            return self.plot_type_from_stem(path.stem)
        root = Path(root).resolve()
        if path.is_absolute() or ".." in path.parts:
            return None
        source = (root / path).resolve()
        if not source.is_relative_to(root) or is_invalidated_artifact(source):
            return None
        return self.plot_type_from_stem(path.stem, source.parent)


WEB_REGISTRY = PlotRegistry(WEB_PLOT_SPECS)
_registry = PlotRegistry(PLOT_SPECS)
get_plot_spec = _registry.get_plot_spec
plot_type_from_stem = _registry.plot_type_from_stem
stem_prefix_for_plot_type = _registry.stem_prefix_for_plot_type
