"""Controlled file roles for full statistics, selected features and annotations."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.table_contracts import (
    FEATURE_ALIASES,
    column_key,
    normalize_inchikey,
    read_table,
    validate_feature_keys,
)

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
# D2: real output names/roles for the two production tools, shared by the QC engine
# (src/quality_engine.py) and the planner prompt (plan/planner.py). Reuse these names
# instead of building a separate artifact registry.
MIXOMICS_FULL_STATISTICS_NAME = "differential_feature_table.csv"
MIXOMICS_BINARY_SUBSET_NAME = "differential_metabolites.csv"
MIXOMICS_MULTI_SUBSET_NAME = "statistical_analysis_mixomics_differential.csv"
MUMMICHOG_RESULT_NAME = "enrichment_analysis_mummichog_result.csv"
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
    elif role == "annotation_candidates":
        identity_fields = {
            "inchikey", "refinchikey", "smiles", "canonicalsmiles", "ref_smiles",
            "compound_id",
        }
        if not (keys & (FEATURE_ALIASES["feature_id"] - {"compound"})):
            raise ValueError(f"注释候选表缺少 feature_id: {path}")
        if not keys & identity_fields:
            raise ValueError(f"注释候选表缺少结构或化合物标识: {path}")
    elif role == "pathway_result":
        pathway_fields = {"pathway_id", "pathway", "id", "description"}
        pvalue_fields = {"pvalue", "p_value", "pval", "p-value", "raw_p"}
        if not keys & pathway_fields or not keys & pvalue_fields:
            raise ValueError(f"通路结果表需要 pathway_id/pathway 与 pvalue: {path}")
        if not {"status", "reason"}.issubset(keys):
            result = read_table(path)
            if not result.empty:
                return
            summary = Path(path).with_name(Path(path).name.replace("_result.csv", "_summary.txt"))
            if not summary.is_file():
                raise ValueError(f"通路结果需在表格或配套摘要中记录状态与原因: {path}")
            summary_text = summary.read_text(encoding="utf-8", errors="replace").casefold()
            has_status = any(marker in summary_text for marker in (
                "状态:", "status:", "result_rows:", "无显著通路", "富集通路数:",
            ))
            has_reason = any(marker in summary_text for marker in (
                "原因:", "reason:", "note:", "无显著通路", "结果为空",
            ))
            if not has_status or not has_reason:
                raise ValueError(f"通路结果配套摘要需要状态与原因: {summary}")
            return
        result = read_table(path)
        status_col = next(c for c in result.columns if column_key(c) == "status")
        reason_col = next(c for c in result.columns if column_key(c) == "reason")
        status = result[status_col].astype("string").str.strip()
        reason = result[reason_col].astype("string").str.strip()
        allowed = {"success", "not_applicable", "blocked", "failed"}
        if result.empty:
            raise ValueError(f"通路结果表为空且没有 status/reason 记录，无法区分无命中与缺少资源: {path}")
        if status.isna().any() or not set(status).issubset(allowed):
            raise ValueError(f"通路结果表 status 必须是 {sorted(allowed)} 之一: {path}")
        if reason.isna().any() or reason.eq("").any():
            raise ValueError(f"通路结果表每一行都必须提供 reason: {path}")
        if status.nunique() != 1:
            raise ValueError(f"单个通路结果文件不能混合多个 status: {path}")
        pathway_col = next(c for c in result.columns if column_key(c) in pathway_fields)
        pvalue_col = next(c for c in result.columns if column_key(c) in pvalue_fields)
        state = status.iloc[0]
        has_pathway = result[pathway_col].notna() & result[pathway_col].astype("string").str.strip().ne("")
        has_pvalue = pd.to_numeric(result[pvalue_col], errors="coerce").notna()
        sentinel = ~has_pathway & ~has_pvalue
        if state == "success":
            if sentinel.all():
                if len(result) != 1:
                    raise ValueError(f"无命中 success 必须使用单行 status/reason 记录: {path}")
            elif not (has_pathway & has_pvalue).all():
                raise ValueError(f"成功通路结果必须同时包含 pathway ID 和 pvalue: {path}")
        elif not sentinel.all() or len(result) != 1:
            raise ValueError(f"{state} 结果只能含一行无 pathway/pvalue 的状态记录: {path}")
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
    elif role == "differential":
        groups = [tuple(name for name in DIFFERENTIAL_NAMES if name not in ("differential_selection_up.csv", "differential_selection_down.csv")), FULL_STATISTICS_NAMES, ("statistical_analysis_dl_result.csv",)]
    elif role == "annotation":
        groups = [ANNOTATION_NAMES, ("differential_feature_table.csv",)]
    elif role == "annotation_candidates":
        groups = [("annotation_candidates.csv",)]
    elif role == "pathway_result":
        groups = [PATHWAY_RESULT_NAMES]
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
    summaries = []
    for row in full[keys].itertuples(index=False, name=None):
        subset = matched.loc[
            matched.feature_namespace.eq(row[0]) & matched.feature_id.eq(row[1])
        ]
        if subset.empty:
            status = "unidentified"
        else:
            id_col = next((column for column in subset.columns
                           if _is_structure_identity_column(column)), None)
            identities = (subset[id_col].map(normalize_inchikey).dropna().unique().tolist()
                          if id_col else [])
            if len(identities) > 1:
                status = "conflict"
            elif len(identities) == 1 and subset[id_col].map(normalize_inchikey).notna().all():
                status = "annotated"
            else:
                status = "ambiguous"
        summaries.append({"feature_namespace": row[0], "feature_id": row[1],
                          "annotation_status": status,
                          "candidate_count": int(len(subset))})
    summary = pd.DataFrame(summaries)
    background = full.merge(summary, on=keys, how="left", validate="one_to_one")
    structured = 0
    id_col = next((column for column in matched.columns if _is_structure_identity_column(column)), None)
    if id_col:
        structured = int(matched.loc[matched[id_col].map(normalize_inchikey).notna(), keys]
                         .drop_duplicates().shape[0])
    audit = {
        "n_background_features": int(len(full)),
        "n_annotated_features": int(background.annotation_status.ne("unidentified").sum()),
        "n_structurally_identified_features": structured,
        "n_unresolved_structure_features": int(len(full) - structured),
        "n_candidate_rows": int(len(matched)),
        "n_unmatched_annotation_rows": int(len(candidates) - len(matched)),
        "candidate_rows_are_not_background_counts": True,
    }
    identity_col = next((column for column in matched.columns if _is_structure_identity_column(column)), None)
    identities = matched[identity_col].map(normalize_inchikey) if identity_col else pd.Series(dtype=object)
    valid_identity = identities.notna()
    mapped = matched.loc[valid_identity].assign(_identity=identities.loc[valid_identity].values)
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


def _is_structure_identity_column(column: object) -> bool:
    return column_key(column).replace("_", "") in {
        "inchikey", "refinchikey", "identitykey", "structureidentitykey",
    }


def mapped_compound_universe(
    annotations: pd.DataFrame,
    *,
    id_column: str,
    namespace: str | None = None,
    identity_key: str | None = None,
) -> pd.DataFrame:
    """Return unique explicitly mapped compounds; reject multi-ID feature ambiguity."""
    if id_column not in annotations.columns:
        raise ValueError(f"mapped compound ID column is missing: {id_column}")
    checked = validate_feature_keys(annotations, unique=False)
    if namespace is not None:
        checked = checked.loc[checked.feature_namespace.eq(str(namespace).strip())].copy()
        if checked.empty:
            raise ValueError(f"no annotations for feature namespace: {namespace}")
    elif checked.feature_namespace.nunique() > 1:
        raise ValueError("a single feature namespace is required for a compound universe")
    mapped = checked.loc[checked[id_column].notna()].copy()
    mapped[id_column] = mapped[id_column].astype("string").str.strip()
    mapped = mapped.loc[mapped[id_column].ne("")]
    uses_inchikey = identity_key == "inchikey27" or _is_structure_identity_column(id_column)
    if identity_key is not None and identity_key != "inchikey27":
        raise ValueError("identity_key must be 'inchikey27' when explicitly provided")
    if uses_inchikey:
        normalized_ids = mapped[id_column].map(normalize_inchikey)
        invalid = mapped[id_column].notna() & normalized_ids.isna()
        if invalid.any():
            raise ValueError("InChIKey mappings must contain complete 27-character keys")
        mapped[id_column] = normalized_ids
    counts = mapped.groupby(["feature_namespace", "feature_id"], sort=False)[id_column].nunique()
    if counts.gt(1).any():
        raise ValueError("ambiguous pathway compound mapping for one feature")
    result = mapped.drop_duplicates(["feature_namespace", id_column])
    return result[["feature_namespace", id_column]].rename(columns={id_column: "compound_id"})
