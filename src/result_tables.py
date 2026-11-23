"""Controlled file roles for full statistics, selected features and annotations."""
from __future__ import annotations

from pathlib import Path

from src.table_contracts import FEATURE_ALIASES, column_key, read_table

FULL_STATISTICS_NAMES = (
    "differential_feature_table_library_match_clean&add.csv",
    "differential_feature_table_library_match.csv",
    "differential_feature_table.csv",
    "statistical_analysis_metax_result.csv",
    "statistical_analysis_sklearn_result.csv",
    "statistical_analysis_simca_result.csv",
    "statistical_analysis_metaboanalyst_result.csv",
)
# D2: real output names/roles for the two production tools, shared by the QC engine
# (src/quality_engine.py) and the planner prompt (plan/planner.py). Reuse these names
# instead of building a separate artifact registry.
MIXOMICS_FULL_STATISTICS_NAME = "differential_feature_table.csv"
MIXOMICS_BINARY_SUBSET_NAME = "differential_metabolites.csv"
MIXOMICS_MULTI_SUBSET_NAME = "statistical_analysis_mixomics_differential.csv"
MUMMICHOG_RESULT_NAME = "enrichment_analysis_mummichog_result.csv"
MIXOMICS_SELECTED_SUBSET_NAMES = (MIXOMICS_BINARY_SUBSET_NAME, MIXOMICS_MULTI_SUBSET_NAME)
# Old plan names for the mixOmics selected subset; they must never resolve to the full
# statistics table (D2 item 2).
MIXOMICS_SELECTED_ALIASES = ("diff_metabolites.csv", MIXOMICS_BINARY_SUBSET_NAME)

STATISTICAL_OUTPUT_ROLES_PROMPT = (
    "\n\n统计与富集产物的真实名称与角色（quality_check 引用产物文件名时必须使用这些真实名称）：\n"
    "- statistical_analysis_simca (ropls) 全量表: statistical_analysis_simca_result.csv；VIP-only: vip_selected_features.csv；联合筛选: statistical_analysis_simca_differential.csv（允许零命中）；PLS-DA另产出canonical PCA/PLS scores及plsda_permutation.csv。\n"
    f"- statistical_analysis_mixomics 全量统计表: {MIXOMICS_FULL_STATISTICS_NAME}"
    "（含全部特征，默认至少 1 行，用作下游富集的全量背景）；\n"
    f"- statistical_analysis_mixomics 两组筛选子集: {MIXOMICS_BINARY_SUBSET_NAME}"
    "（按阈值筛选后，允许仅有表头 0 行）；\n"
    f"- statistical_analysis_mixomics 多组筛选子集: {MIXOMICS_MULTI_SUBSET_NAME}"
    "（整体多组筛选后，允许仅有表头 0 行）；\n"
    "  筛选子集与全量统计表是不同角色：空子集只有在配套全量背景与列结构有效时才算合法零命中，"
    "不能把全量统计表当成筛选子集。\n"
    f"- enrichment_analysis_mummichog 通路富集结果: {MUMMICHOG_RESULT_NAME}"
    "（合法零命中可仅有表头，但需结果列结构与摘要证据）。"
    "\n- library_match_cosine 注释结果: library_match_cosine_result.csv；"
    "molecular_networking_fbmn 网络结果: fbmn_nodes.csv、fbmn_edges.csv、fbmn_network.graphml。"
    "其他名称不是这些工具的实际输出，不得臆造 matched_library.csv、network.zip 等文件要求。"
)

DIFFERENTIAL_NAMES = (
    "statistical_analysis_simca_differential.csv",
    MIXOMICS_BINARY_SUBSET_NAME,
    "statistical_analysis_metax_differential.csv",
    "statistical_analysis_sklearn_differential.csv",
    MIXOMICS_MULTI_SUBSET_NAME,
)
ANNOTATION_NAMES = (
    "differential_feature_table_library_match_clean&add.csv",
    "differential_feature_table_library_match.csv",
    "deepmass_summary.csv",
    "sirius_annotation_result.csv",
    "cfm_id_annotation_result.csv",
    "csu_ms2_annotation_result.csv",
    *(f"library_match_{tool}_result.csv" for tool in
      ("jaccard", "cosine", "spectral_entropy", "spec2vec", "ms2deepscore", "blink", "msbert")),
    "kegg_annotation.csv", "kegg_compound_annotation.csv",
)


def validate_result_table(path: str | Path, role: str) -> None:
    keys = {column_key(c) for c in read_table(path, nrows=0).columns}
    if role in {"statistics", "enrichment_query"}:
        if role == "statistics" and Path(path).name in (*DIFFERENTIAL_NAMES, "vip_selected_features.csv"):
            raise ValueError(f"已筛选显著子集不能作为全量统计背景，请选择原始全量统计表: {path}")
        if not keys & {"pvalue", "p_value", "p-value", "pval", "p", "log2fc", "logfc", "log2_fc",
                       "log2foldchange"}:
            raise ValueError(f"全量统计表缺少 pvalue/log2FC；重要度或纯鉴定不能代替差异统计: {path}")
    elif role == "differential":
        if not keys & (FEATURE_ALIASES["feature_id"] - {"compound"}):
            raise ValueError(f"差异表缺少 feature_id/Feature: {path}")
    elif role == "annotation":
        fields = {"compound_name", "name", "match", "title", "smiles", "canonicalsmiles", "ref_smiles",
                  "kegg_id", "kegg", "hmdb_id", "hmdb", "chebi_id", "chebi", "biocyc_id", "metacyc_id",
                  "molecularformula", "formula", "molecular_formula", "hmdb_accession", "hmdbid",
                  "keggid", "cpd_id", "cpd", "compound_id", "kegg_compound_id", "chebiid",
                  "metacyc", "biocyc", "metacyc_compound_id", "biocyc_compound_id", "meta_compound_id",
                  "hmdb_compound_id", "chebi_compound_id"}
        fields |= FEATURE_ALIASES["mz"]
        if not keys & fields:
            raise ValueError(f"表中没有化合物名称、结构或数据库标识，不能作为注释表: {path}")
    else:
        raise ValueError(f"Unknown table role: {role}")


def resolve_result_table(input_path: str | Path, *, role: str) -> str:
    """Resolve only the requested producer; ambiguous producers need an explicit file."""
    root = Path(input_path)
    if root.is_file():
        validate_result_table(root, role)
        return str(root.resolve())
    if role == "statistics":
        groups = [FULL_STATISTICS_NAMES]
    elif role == "enrichment_query":
        groups = [DIFFERENTIAL_NAMES, FULL_STATISTICS_NAMES]
    elif role == "differential":
        groups = [DIFFERENTIAL_NAMES, FULL_STATISTICS_NAMES, ("statistical_analysis_dl_result.csv",)]
    elif role == "annotation":
        groups = [ANNOTATION_NAMES, ("differential_feature_table.csv",)]
    else:
        raise ValueError(f"Unknown table role: {role}")
    for names in groups:
        hits = list(dict.fromkeys((root / name).resolve() for name in names if (root / name).is_file()))
        if len(hits) > 1:
            raise ValueError(f"{role} 产物存在歧义，请指定生产者或具体 CSV: {[str(p) for p in hits]}")
        if hits:
            validate_result_table(hits[0], role)
            return str(hits[0])
    raise FileNotFoundError(f"未找到 {role} 所需表格，不能使用任意 CSV 代替: {input_path}")
