"""Controlled file roles for full statistics, selected features and annotations."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.annotation_contracts import structure_identities
from src.table_contracts import (
    column_key,
    read_table,
    validate_feature_keys,
)

# Only classify outputs already registered by the producer. A backend may also
# emit secondary tables with the same columns as the canonical validation data.
EVIDENCE_ROLES = {
    "method_audit.json": "method_audit",
    "plsda_metrics.csv": "component_metrics",
    "plsda_permutation.csv": "permutation_trials",
    "plsda_fold_validation_audit.json": "fold_validation",
    "annotation_candidates_audit.json": "candidate_audit",
    "differential_selection_audit.json": "selection_audit",
}

FULL_STATISTICS_NAMES = (
    "differential_selection_statistics.csv",
    "differential_feature_table_library_match_clean&add.csv",
    "differential_feature_table_library_match.csv",
    "differential_feature_table.csv",
    "statistical_analysis_metax_result.csv",
    "statistical_analysis_sklearn_result.csv",
    "statistical_analysis_simca_result.csv",
    "statistical_analysis_metaboanalyst_result.csv",
)
# Shared by quality checks and readers of already registered outputs.
MIXOMICS_FULL_STATISTICS_NAME = "differential_feature_table.csv"
MIXOMICS_BINARY_SUBSET_NAME = "differential_metabolites.csv"
MIXOMICS_MULTI_SUBSET_NAME = "statistical_analysis_mixomics_differential.csv"
MUMMICHOG_RESULT_NAME = "enrichment_analysis_mummichog_result.csv"
# TextExporter 的多段原始文本保留原文件名，分析使用另行导出的标准定量表。
NATIVE_TEXT_EXPORTS = {
    "ms_preprocessing_openms": ("feature_table.csv", "feature_table_openms.csv"),
}

# These tools publish a fixed primary CSV alongside graph and input evidence.
PRIMARY_CSV_NAMES = {
    "pathway_enrichment_topology": "pathway_topology_result.csv",
    "pathway_enrichment_network": "pathway_network_result.csv",
}
PATHWAY_RESULT_NAMES = (
    "pathway_enrichment_result.csv",
    "pathway_analysis_kegg_result.csv",
    "pathway_analysis_hmdb_result.csv",
    "pathway_analysis_reactome_result.csv",
    "pathway_analysis_biocyc_result.csv",
    "enrichment_analysis_metaboanalyst_result.csv",
    MUMMICHOG_RESULT_NAME,
    "enrichment_analysis_gsea_result.csv",
    "kegg_compound_enrich.csv",
    "enrichment_results.csv",
)
MIXOMICS_SELECTED_SUBSET_NAMES = (MIXOMICS_BINARY_SUBSET_NAME, MIXOMICS_MULTI_SUBSET_NAME)
# Old plan names for the mixOmics selected subset; they must never resolve to the full
# statistics table (D2 item 2).
MIXOMICS_SELECTED_ALIASES = ("diff_metabolites.csv", MIXOMICS_BINARY_SUBSET_NAME)

DIFFERENTIAL_NAMES = (
    "differential_selection_selected.csv",
    "differential_selection_up.csv",
    "differential_selection_down.csv",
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
    header = read_table(path, nrows=0)
    keys = {column_key(c) for c in header.columns}
    if role in {"statistics", "enrichment_query"}:
        if role == "statistics" and Path(path).name in (*DIFFERENTIAL_NAMES, "vip_selected_features.csv"):
            raise ValueError(f"已筛选显著子集不能作为全量统计背景，请选择原始全量统计表: {path}")
        if not keys & {"pvalue", "p_value", "p-value", "pval", "p", "log2fc", "logfc", "log2_fc",
                       "log2foldchange"}:
            raise ValueError(f"全量统计表缺少 pvalue/log2FC；重要度或纯鉴定不能代替差异统计: {path}")
    elif role == "annotation":
        fields = {"compound_name", "name", "match", "title", "smiles", "canonicalsmiles", "ref_smiles",
                  "kegg_id", "kegg", "hmdb_id", "hmdb", "chebi_id", "chebi", "biocyc_id", "metacyc_id",
                  "molecularformula", "formula", "molecular_formula", "hmdb_accession", "hmdbid",
                  "keggid", "cpd_id", "cpd", "compound_id", "kegg_compound_id", "chebiid",
                  "metacyc", "biocyc", "metacyc_compound_id", "biocyc_compound_id", "meta_compound_id",
                  "hmdb_compound_id", "chebi_compound_id"}
        fields |= {"inchikey", "refinchikey", "ref_inchi_key", "inchi_key", "structure_identity_key",
                   "identity_key", "canonical_smiles", "compound", "compoundname"}
        if not keys & fields:
            raise ValueError(f"表中没有名称、结构、外部类别或数据库标识，不能作为注释表: {path}")
    else:
        raise ValueError(f"Unknown table role: {role}")


def resolve_result_table(input_path: str | Path, *, role: str) -> str:
    """Resolve only the requested producer; ambiguous producers need an explicit file."""
    root = Path(input_path)
    if root.is_file():
        validate_result_table(root, role)
        return str(root.resolve())
    if role == "statistics":
        # Native full result files are authoritative; generic handoff aliases
        # can coexist in the same producer directory (and may be reordered).
        native = tuple(name for name in FULL_STATISTICS_NAMES
                       if name == "differential_selection_statistics.csv"
                       or name.startswith("statistical_analysis_"))
        groups = [native, tuple(name for name in FULL_STATISTICS_NAMES if name not in native)]
    elif role == "enrichment_query":
        groups = [tuple(name for name in DIFFERENTIAL_NAMES if name not in ("differential_selection_up.csv", "differential_selection_down.csv")), FULL_STATISTICS_NAMES]
    elif role == "annotation":
        groups = [("annotation_candidates.csv", *ANNOTATION_NAMES), ("result_candidates_long.csv",)]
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


@dataclass(frozen=True)
class StatisticsAnnotationJoin:
    """Non-inflated feature background and a separate candidate evidence table."""

    full_background: pd.DataFrame
    candidate_annotations: pd.DataFrame
    audit: dict


def join_statistics_annotations(
    statistics: pd.DataFrame,
    annotations: pd.DataFrame,
    *,
    namespace: str | None = None,
) -> StatisticsAnnotationJoin:
    """Left-join candidate evidence while keeping one row per full-statistics feature."""
    full = validate_feature_keys(statistics, namespace=namespace)
    candidates = validate_feature_keys(annotations, namespace=namespace, unique=False)
    if not ("feature_namespace" in statistics.columns or namespace is not None):
        raise ValueError("statistics require an explicit feature_namespace")
    if not ("feature_namespace" in annotations.columns or namespace is not None):
        raise ValueError("annotations require an explicit feature_namespace")

    namespaces = set(full.feature_namespace)
    if set(candidates.feature_namespace) - namespaces:
        raise ValueError("annotation feature namespace does not match the statistics background")
    keys = ["feature_namespace", "feature_id"]
    matched = candidates.merge(full[keys], on=keys, how="inner", validate="many_to_one")
    identities = structure_identities(matched)
    summary = matched.assign(_identity=identities).groupby(keys, sort=False).agg(
        candidate_count=("_identity", "size"), known=("_identity", "count"),
        distinct=("_identity", "nunique"))
    summary["annotation_status"] = "ambiguous"
    summary.loc[summary.distinct.gt(1), "annotation_status"] = "conflict"
    resolved = summary.distinct.eq(1) & summary.known.eq(summary.candidate_count)
    summary.loc[resolved, "annotation_status"] = "annotated"
    background = full.merge(summary[["annotation_status", "candidate_count"]], on=keys,
                            how="left", validate="one_to_one")
    background["annotation_status"] = background.annotation_status.fillna("unidentified")
    background["candidate_count"] = background.candidate_count.fillna(0).astype(int)
    structured = int(resolved.sum())
    audit = {
        "n_background_features": int(len(full)),
        "n_annotated_features": int(background.annotation_status.ne("unidentified").sum()),
        "n_structurally_identified_features": structured,
        "n_unresolved_structure_features": int(len(full) - structured),
        "n_candidate_rows": int(len(matched)),
        "n_unmatched_annotation_rows": int(len(candidates) - len(matched)),
        "candidate_rows_are_not_background_counts": True,
    }
    mapped = matched.assign(_identity=identities).merge(
        summary.loc[resolved, []], on=keys, how="inner", validate="many_to_one")
    candidate_rows_per_compound = (
        mapped.groupby("_identity", sort=False).size()
        if not mapped.empty else pd.Series(dtype=int)
    )
    distribution = candidate_rows_per_compound.value_counts().sort_index()
    features_per_compound = (
        mapped.drop_duplicates(["_identity", *keys]).groupby("_identity", sort=False).size()
        if not mapped.empty else pd.Series(dtype=int)
    )
    audit.update({
        "n_unmapped_features": int(len(full) - mapped[keys].drop_duplicates().shape[0]),
        "n_mapped_compounds": int(mapped["_identity"].nunique()),
        "n_candidates_per_compound": {int(k): int(v) for k, v in distribution.items()},
        "n_features_per_compound": {int(k): int(v) for k, v in features_per_compound.value_counts().sort_index().items()},
        "identity_key": "inchikey27",
    })
    return StatisticsAnnotationJoin(background, matched, audit)
