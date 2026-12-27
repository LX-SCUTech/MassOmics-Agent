"""Bind full 03 statistics to lossless 04 candidates at the 05 boundary."""
from __future__ import annotations

import hashlib
import os
import secrets
import json
import re
from pathlib import Path

import pandas as pd

from src.annotation_contracts import normalize_annotations, structure_identities, structure_resolution
from src.measurement_provenance import load_feature_views
from src.result_tables import StatisticsAnnotationJoin, join_statistics_annotations, resolve_result_table
from src.table_contracts import column_key, read_table, read_table_header, validate_feature_keys

_KEYS = ["feature_namespace", "feature_id"]
BIOCYC_COLUMNS = ("biocyc_id", "biocyc_compound_id", "metacyc_id", "metacyc_compound_id",
                  "meta_compound_id", "biocyc")
_GENERIC_COMPOUND_COLUMNS = {"cpdid", "cpd", "compoundid"}
_MAPPING_ALIASES = {
    "kegg_id": {"keggid", "kegg", "keggcompoundid"} | _GENERIC_COMPOUND_COLUMNS,
    "chebi_id": {"chebiid", "chebi", "chebicompoundid"},
    "hmdb_id": {"hmdbid", "hmdb", "hmdbaccession", "hmdbcompoundid"},
    "biocyc_id": {name.replace("_", "") for name in BIOCYC_COLUMNS},
    "chemical_class": {"chemicalclass", "class", "category", "netidclass"},
}


def publish_audit(path: Path, audit: dict, *, directory_fd=None, exclusive=False):
    """Write and validate in the same directory before publishing a complete audit."""
    if not audit.get("status"):
        raise ValueError(f"Missing audit status: {path}")
    data = json.dumps(audit, ensure_ascii=False, indent=2, allow_nan=False)
    own_fd = directory_fd is None
    if own_fd:
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = f".{path.name}.{secrets.token_hex(12)}.tmp"
    try:
        fd = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o666, dir_fd=directory_fd)
        try:
            with os.fdopen(fd, "w+", encoding="utf-8") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
                handle.seek(0)
                if handle.read() != data:
                    raise OSError(f"Audit verification failed: {path}")
            if exclusive:
                os.link(temp, path.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            else:
                os.replace(temp, path.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
                temp = None
        finally:
            if temp is not None:
                os.unlink(temp, dir_fd=directory_fd)
    finally:
        if own_fd:
            os.close(directory_fd)


def _column_token(value):
    return column_key(value).replace("_", "")


def biocyc_columns(frame):
    return [col for col in frame if _column_token(col) in _MAPPING_ALIASES["biocyc_id"]]


def biocyc_ids(value):
    """保留 BioCyc 标识原文和大小写，只有本地映射表能确认通路成员。"""
    if pd.isna(value):
        return []
    tokens = re.split(r"[;|,/\s]+", str(value).strip())
    ids = [re.sub(r"^cpd:", "", token, flags=re.I) for token in tokens]
    return [identifier for identifier in ids if identifier.casefold() not in {"", "na", "nan", "none"}]


def _with_namespace(frame, path, *, full_background=False):
    """A namespace can come from this producer's own sidecar, never from its peer."""
    views = load_feature_views(path)
    namespaces = {str(v["feature_namespace"]) for v in views
                  if v.get("feature_namespace")}
    if len(namespaces) > 1:
        raise ValueError(f"ambiguous feature_namespace in producer views: {path}")
    namespace = next(iter(namespaces), None)
    result = validate_feature_keys(frame, namespace=namespace, unique=False)
    if result.feature_namespace.nunique() > 1:
        raise ValueError("one feature_namespace is required per pathway input")
    if namespace and not result.feature_namespace.eq(namespace).all():
        raise ValueError("feature_namespace conflicts with the producer's own view")
    if full_background:
        declared = [v for v in views if v.get("kind") in {"statistics_full", "statistics_input"}]
        for view in declared:
            ids = view.get("feature_ids")
            if ids is not None and set(map(str, ids)) != set(result.feature_id):
                raise ValueError("full statistics background differs from its producer view")
    return result


def _boolean_flags(values, label):
    text = values.astype("string").str.strip().str.lower()
    if text.isna().any() or not text.isin(["true", "false", "1", "0"]).all():
        raise ValueError(f"{label} must contain explicit true/false/1/0 values")
    return text.isin(["true", "1"])


_EVIDENCE_FILES = ("pathway_input_audit.json", "pathway_statistics_background.csv",
                   "pathway_annotation_candidates.csv", "pathway_statistics_annotation_join.csv")


def preflight_pathway_outputs(output_dir, *extra_names):
    """Check the entire intended output set before publishing the first file."""
    directory = Path(output_dir)
    for name in (*_EVIDENCE_FILES, *extra_names):
        path = directory / name
        if os.path.lexists(path):
            raise FileExistsError(path)


def normalize_chebi(value):
    match = re.fullmatch(r"(?:CHEBI:)?([0-9]+)", str(value).strip(), re.I)
    if not match or not int(match[1]):
        raise ValueError(f"Missing, ambiguous or invalid ChEBI identity: {value}")
    return f"CHEBI:{int(match[1])}"


def compound_key(value, column=None):
    """Return the membership key used in background, mapping tables and R."""
    token = re.sub(r"^cpd:", "", str(value).strip(), flags=re.I).strip()
    if column == "chebi_id" or (column is None and token.lower().startswith("chebi:")):
        return normalize_chebi(token).split(":")[1]
    if column in (None, "hmdb_id"):
        token = re.sub(r"^HMDB:(?=HMDB)", "", token, flags=re.I)
    return token


def _candidate_id(value, name, column=None):
    if pd.isna(value) or str(value).strip().casefold() in {"", "na", "nan", "none", "null", "n/a"}:
        return None
    if name == "chebi_id":
        return normalize_chebi(value)
    if name in ("kegg_id", "hmdb_id"):
        token = compound_key(value, name)
        pattern = r"C[0-9]{5}" if name == "kegg_id" else r"HMDB[0-9]+"
        if not re.fullmatch(pattern, token):
            # Generic compound columns may carry identifiers from other libraries.
            if name == "kegg_id" and _column_token(column) in _GENERIC_COMPOUND_COLUMNS:
                return None
            raise ValueError(f"candidate {name} requires a single exact compound ID: {value}")
        return token
    return str(value).strip()


def _complete_identifiers(candidates, targets, compound_key_tsv, kegg_cross_tsv, *, graph=False):
    from src.tools.shared.pathway_resources import exact_structure_identifiers

    explicit = compound_key_tsv is not None or kegg_cross_tsv is not None
    if explicit:
        targets = ("kegg_id", "hmdb_id")
    keys = candidates.structure_identity_key
    requested = set(keys.dropna()) if explicit else set()
    eligible = keys.notna()
    if graph:
        for column in candidates:
            if _column_token(column) in _MAPPING_ALIASES["chebi_id"]:
                eligible &= candidates[column].map(lambda v: _candidate_id(v, "chebi_id")).isna()
    supplied = {}
    for name in targets:
        existing = pd.Series(None, index=candidates.index, dtype=object)
        for column in candidates:
            if _column_token(column) in _MAPPING_ALIASES[name]:
                values = candidates[column].map(lambda v: _candidate_id(v, name, column))
                existing = existing.fillna(values)
        supplied[name] = existing
        missing = existing.isna()
        requested.update(keys[eligible & missing])
    if explicit:
        identifiers, evidence = exact_structure_identifiers(
            requested, compound_key_tsv=compound_key_tsv, kegg_cross_tsv=kegg_cross_tsv)
    elif requested:
        identifiers, evidence = exact_structure_identifiers(requested)
    else:
        return {"status": "not_required", "n_filled_candidate_rows": {}}
    fills = {}
    for name, existing in supplied.items():
        values = keys.map(lambda key: identifiers.get(key, {}).get(name))
        if explicit:
            for column in candidates:
                if _column_token(column) in _MAPPING_ALIASES[name]:
                    direct = candidates[column].map(lambda v: _candidate_id(v, name, column))
                    if (direct.notna() & values.notna() & direct.ne(values)).any():
                        raise ValueError(f"conflicting local exact structure {name} mapping in annotation candidate")
        fills[name] = int((existing.isna() & values.notna()).sum())
        candidates[name] = existing.fillna(values)
    return {**evidence, "n_filled_candidate_rows": fills}


def _check_identities(full):
    for name in ("kegg_id", "chebi_id", "hmdb_id", "biocyc_id"):
        mapping = full.dropna(subset=[name])
        if mapping.groupby(name).InChIKey.nunique().gt(1).any():
            raise ValueError(f"{name} collapses different full InChIKey identities")
        if mapping.groupby("InChIKey")[name].nunique().gt(1).any():
            raise ValueError(f"one full InChIKey has conflicting {name} identifiers")


def _complete_graph_ids(full, path, conflicting):
    from ._reaction_graph import _kegg_crossrefs, _sha

    mapping, ambiguous = _kegg_crossrefs(path)
    proposed = full.kegg_id.map(mapping).mask(full.index.isin(conflicting))
    existing = full.chebi_id
    if (existing.notna() & proposed.notna() & existing.ne(proposed)).any():
        raise ValueError("candidate ChEBI conflicts with explicit KEGG cross-reference")
    full["chebi_id"] = existing.fillna(proposed)
    return {"path": str(Path(path).resolve()), "sha256": _sha(path),
            "n_unique_mappings": len(mapping), "n_ambiguous_kegg_ids": len(ambiguous),
            "n_features_filled": int((existing.isna() & proposed.notna()).sum()),
            "n_features_ambiguous": int(full.kegg_id.isin(ambiguous).sum())}


def prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir, *,
                          pvalue_cutoff=0.05, background_scope="feature",
                          local_compound_key_tsv=None, local_kegg_cross_tsv=None,
                          require_query_selection=True, selection_mode="ora",
                          mapping_targets=("kegg_id",), database_id_column="kegg_id",
                          kegg_crossrefs_path=None):
    """Join full statistics and candidates without selecting a best candidate.

    Graphs require explicit selection, Mummichog uses raw P, and rank-based
    GSEA has no query subset. Only ORA permits raw P as a selection fallback.
    """
    preflight_pathway_outputs(output_dir)
    if selection_mode not in {"ora", "mummichog", "graph"}:
        raise ValueError(f"unknown selection mode: {selection_mode}")
    if not require_query_selection and selection_mode != "ora":
        raise ValueError("only GSEA can bypass query selection")
    statistics_path = Path(resolve_result_table(input_dir, role="statistics"))
    annotation_root = Path(annotation_candidates_dir)
    canonical = annotation_root / "annotation_candidates.csv"
    annotation_path = (annotation_root if annotation_root.is_file() else canonical if canonical.is_file() else
                       Path(resolve_result_table(annotation_root, role="annotation")))
    source = read_table(statistics_path, text_columns=("group1", "group2", "contrast_id"))
    statistics = _with_namespace(normalize_annotations(source), statistics_path, full_background=True)
    _, header = read_table_header(annotation_path)
    id_columns = [c for c in header if any(_column_token(c) in aliases for aliases in _MAPPING_ALIASES.values())]
    annotation = read_table(annotation_path, text_columns=("contrast_id", *id_columns))
    candidates = _with_namespace(normalize_annotations(annotation), annotation_path)
    if statistics.empty:
        raise ValueError("full statistics background is empty")
    if "contrast_id" in statistics:
        contrast = statistics.contrast_id.astype("string").str.strip()
        if contrast.isna().any() or contrast.eq("").any() or contrast.nunique() != 1:
            raise ValueError("pathway input must contain one explicit contrast_id")
    else:
        contrast = pd.Series("", index=statistics.index)
    if "contrast_id" in candidates and not candidates.empty:
        declared = candidates.contrast_id.dropna().astype(str).str.strip()
        if not declared.eq(contrast.iloc[0]).all():
            raise ValueError("annotation/statistics contrast_id mismatch")
    candidates = candidates.copy()
    candidates["structure_identity_key"] = structure_identities(candidates)
    mapping_evidence = _complete_identifiers(
        candidates, mapping_targets, local_compound_key_tsv, local_kegg_cross_tsv,
        graph=selection_mode == "graph")
    # The existing join checks namespaces and prevents candidate multiplication
    # from changing the feature background. Keep the canonical identity first.
    candidates = candidates[[*_KEYS, "structure_identity_key",
                             *[c for c in candidates if c not in {*_KEYS, "structure_identity_key"}]]]
    joined = join_statistics_annotations(statistics, candidates)
    full = joined.full_background.copy()
    matched = joined.candidate_annotations
    joint_views = [v for v in load_feature_views(statistics_path) if v.get("kind") == "joint_selected"]
    selection_source = next((c for c in ("selected", "significant") if c in full), None)
    if not require_query_selection:
        full["is_hit"] = pd.Series(pd.NA, index=full.index, dtype="boolean")
        selection_source = "not_applicable:rank_based_gsea"
    elif selection_mode != "mummichog" and "selected" not in full and joint_views:
        if len(joint_views) != 1:
            raise ValueError("ambiguous joint_selected producer views for pathway query")
        view = joint_views[0]
        ids = view.get("feature_ids")
        if ids is None:
            raise ValueError("joint_selected producer view requires explicit feature_ids")
        ids = set(map(str, ids))
        if ids - set(full.feature_id):
            raise ValueError("joint_selected producer view contains features outside full background")
        if view.get("contrast_id") and str(view["contrast_id"]) != str(contrast.iloc[0]):
            raise ValueError("joint_selected producer contrast_id mismatch")
        full["is_hit"] = full.feature_id.isin(ids)
        selection_source = "producer_view:joint_selected"
    elif selection_mode != "mummichog" and selection_source:
        full["is_hit"] = _boolean_flags(full[selection_source], selection_source)
    else:
        if selection_mode == "graph":
            raise ValueError("graph input requires explicit selected/significant or joint_selected view")
        columns = {re.sub(r"[ /-]", "", str(c).lower()): c for c in full}
        pcol = next((columns[k] for k in ("pvalue", "p_value", "pval", "p") if k in columns), None)
        if pcol is None:
            raise ValueError("Mummichog requires pvalue" if selection_mode == "mummichog"
                             else "pathway query requires selected/significant or pvalue")
        if pd.api.types.is_bool_dtype(full[pcol]):
            raise ValueError("pvalue must be numeric, not boolean")
        pvalues = pd.to_numeric(full[pcol], errors="coerce")
        allowed_missing = pd.Series(False, index=full.index)
        if selection_mode == "ora" and "selection_status" in full:
            allowed_missing = full.selection_status.eq("untestable").fillna(False) & full[pcol].isna()
        if (~pvalues.between(0, 1).fillna(False) & ~allowed_missing).any():
            raise ValueError(f"{pcol} requires finite pvalue in [0,1] for every testable feature")
        full["is_hit"] = pvalues.lt(pvalue_cutoff).fillna(False)
        selection_source = f"{pcol} < {pvalue_cutoff}"

    # Mapping columns from 03 cannot silently override the explicit 04 source.
    for name in [*_MAPPING_ALIASES, "InChIKey"]:
        full[name] = pd.NA
    grouped = {key: rows for key, rows in matched.groupby(_KEYS, sort=False)}
    excluded = 0
    conflicting_chebi = set()
    unresolved_mappings = {name: 0 for name in _MAPPING_ALIASES}
    for index, row in full.iterrows():
        group = grouped.get((row.feature_namespace, row.feature_id))
        if group is None or group.empty:
            continue
        identity, _ = structure_resolution(group.structure_identity_key)
        if not identity or identity in mapping_evidence.get("ambiguous_structures", {}):
            excluded += 1
            continue
        full.at[index, "InChIKey"] = identity
        for name, aliases in _MAPPING_ALIASES.items():
            columns = [c for c in group if _column_token(c) in aliases]
            values = {_candidate_id(v, name, column) for column in columns for v in group[column].dropna()}
            values.discard(None)
            if name == "biocyc_id":
                values = {identifier for value in values for identifier in biocyc_ids(value)}
            if len(values) == 1:
                full.at[index, name] = next(iter(values))
            elif len(values) > 1:
                unresolved_mappings[name] += 1
                if name == "chebi_id":
                    conflicting_chebi.add(index)

    crossref = None
    if kegg_crossrefs_path is not None:
        crossref = _complete_graph_ids(full, kegg_crossrefs_path, conflicting_chebi)
    _check_identities(full)
    if "log2FC" not in full and "log2fc" not in full and "fc" in full and "fc_definition" in full:
        if full.fc_definition.eq("log2_mean_ratio").fillna(False).all():
            full["log2FC"] = full["fc"]
    full = full[["feature_id", *[c for c in full if c != "feature_id"]]]
    mapped = full.dropna(subset=[database_id_column])
    if selection_mode == "graph" and mapped.empty:
        raise ValueError("no unambiguous ChEBI identity in the statistics/annotation join")
    query = mapped.loc[mapped.is_hit.fillna(False)]

    def identifiers(rows):
        return sorted({compound_key(v, database_id_column) for v in rows[database_id_column]})

    n_selected = int(full.is_hit.sum()) if require_query_selection else None
    audit = {**joined.audit, "status": "success", "background_scope": background_scope,
             "contrast_id": str(contrast.iloc[0]), "selection_source": selection_source,
             "n_selected_features": n_selected,
             "mapping_policy": "only complete, unambiguous InChIKey27; all candidates retained as evidence",
             "n_excluded_ambiguous_features": excluded,
             "n_features_with_conflicting_mapping": unresolved_mappings,
             "n_all_annotation_rows": int(len(candidates)),
             "exact_structure_mapping": mapping_evidence,
             "background_completeness": ("producer_view_checked" if any(
                 v.get("kind") in {"statistics_full", "statistics_input"}
                 and v.get("feature_ids") is not None for v in load_feature_views(statistics_path))
                 else "caller_declared_full_table; no producer feature list available"),
             "n_mapped_compounds": int(mapped.InChIKey.nunique()),
             "database_id_column": database_id_column,
             "n_query_compounds": int(query.InChIKey.nunique()) if require_query_selection else None,
             "n_mapped_features": int(len(mapped)), "n_unmapped_features": int(len(full) - len(mapped)),
             "mapping_status": ("no_mapping" if mapped.empty else
                                "no_query_hits" if require_query_selection and query.empty else "mapped"),
             "observed_universe": identifiers(mapped),
             "query_compounds": identifiers(query) if require_query_selection else None,
             "annotation_scope": "putative candidates; no identity confirmation implied",
             "statistics_path": str(statistics_path), "annotation_path": str(annotation_path),
             "statistics_sha256": hashlib.sha256(statistics_path.read_bytes()).hexdigest(),
             "annotation_sha256": hashlib.sha256(annotation_path.read_bytes()).hexdigest()}
    if crossref is not None:
        audit["kegg_chebi_cross_reference"] = crossref
    from ._pathway_views import comparison_groups
    groups = comparison_groups(statistics_path, statistics, audit["contrast_id"])
    if groups:
        audit["ordered_groups"] = groups
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    full.to_csv(directory / "pathway_statistics_background.csv", index=False, mode="x")
    # Preserve unmatched annotations too, with their original evidence columns.
    candidates.to_csv(directory / "pathway_annotation_candidates.csv", index=False, mode="x")
    matched.merge(statistics, on=_KEYS, how="left", validate="many_to_one",
                  suffixes=("_annotation", "")).to_csv(directory / "pathway_statistics_annotation_join.csv", index=False, mode="x")
    publish_audit(directory / "pathway_input_audit.json", audit, exclusive=True)
    return StatisticsAnnotationJoin(full, candidates, audit)


def database_compound_sets(frame, id_column, output_dir, observed_universe=None):
    """Unique exact identities per contrast; explicit backgrounds may only narrow detection."""
    mapped = frame.dropna(subset=[id_column]).copy()
    mapped[id_column] = mapped[id_column].map(lambda v: compound_key(v, id_column))
    mapped = mapped.loc[mapped[id_column].ne("")]
    if mapped.empty:
        raise ValueError(f"no unambiguous {id_column} mapping in the detected background")
    background = set(mapped[id_column])
    if observed_universe is not None:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe must be a compound ID list")
        supplied = {compound_key(v, id_column) for v in observed_universe}
        if supplied - background:
            raise ValueError("observed_universe contains identities outside the detected background")
        background &= supplied
    if not background:
        raise ValueError("observed_universe is empty after the statistics/annotation join")
    query = sorted(set(mapped.loc[mapped.is_hit, id_column].astype(str)) & background)
    path = Path(output_dir) / "pathway_input_audit.json"
    audit = json.loads(path.read_text())
    audit.update(database_id_column=id_column, background_scope="mapped_compound",
                 observed_universe=sorted(background), query_compounds=query,
                 n_mapped_compounds=len(background), n_query_compounds=len(query),
                 mapping_status="no_query_hits" if not query else "mapped",
                 n_mapped_features=int(mapped[id_column].isin(background).sum()),
                 n_unmapped_features=int(len(frame) - mapped[id_column].isin(background).sum()))
    publish_audit(path, audit)
    return query, sorted(background)


def write_pathway_mapping_audit(frame, id_column, output_dir, path2compounds, *,
                                observed_universe=None, min_gs=1, max_gs=1000000, reactome=None,
                                pathway_resource=None, ora_sets=None):
    """Audit feature/candidate multiplicity separately from the unique ORA count."""
    mapped = frame.dropna(subset=[id_column, "InChIKey"]).copy()
    mapped[id_column] = mapped[id_column].map(lambda v: compound_key(v, id_column))
    universe = set(mapped[id_column])
    if observed_universe is not None:
        universe &= {compound_key(v, id_column) for v in observed_universe}
    mapped = mapped.loc[mapped[id_column].isin(universe)]
    from collections import Counter
    from ._pathway_views import direction_counts, impact_key, reactome_scope

    audit_path = Path(output_dir) / "pathway_input_audit.json"
    audit = json.loads(audit_path.read_text())
    directions = direction_counts(mapped, id_column, audit)
    scope = reactome_scope(audit, reactome)
    if set(audit["observed_universe"]) != universe:
        scope = None  # Topology and ORA must use exactly the same observed identities.
    query = sorted(set(mapped.loc[mapped.is_hit, id_column]))
    tested = dict(observed_universe=sorted(universe), query_compounds=query,
                  n_mapped_compounds=len(universe), n_query_compounds=len(query),
                  n_mapped_features=len(mapped), n_unmapped_features=len(frame) - len(mapped),
                  mapping_status="mapped" if query else "no_query_hits")
    # The existing zero-hit QC contract checks the requested detection list,
    # except for clusterProfiler KEGG where it checks the TERM2GENE intersection.
    audit["tested_background"] = tested
    if pathway_resource is not None:
        audit.update(pathway_resource=pathway_resource, offline=True)
        if id_column == "kegg_id":
            audit["requested_background"] = {key: audit[key] for key in tested}
            audit.update(tested)
    if reactome:
        audit["reactome_resource"] = reactome
    if ora_sets is not None:
        from scipy.stats import hypergeom
        if ora_sets != (universe, set(query)):
            raise ValueError("ORA and mapping audit must use the same compound sets")
    rows, da = [], []
    for pathway, compounds in sorted(path2compounds.items()):
        members = compounds & universe
        if not min_gs <= len(members) <= max_gs:
            continue
        hits = mapped.loc[mapped[id_column].isin(members) & mapped.is_hit]
        rows.append({"pathway_id": str(pathway).removeprefix("path:"),
                     "hits_rows": len(hits),
                     "hits_candidate_rows": int(hits.candidate_count.sum()),
                     "hits_unique_identities": int(hits.InChIKey.nunique()),
                     "background_unique_identities": int(mapped.loc[
                         mapped[id_column].isin(members), "InChIKey"].nunique())})
        if ora_sets is not None:
            size, draws = len(members), len(query)
            overlap = sorted(members.intersection(query))
            rows[-1].update(hit_compounds=";".join(overlap), background_compounds=size,
                            query_hits=len(overlap), minimum_raw_p=float(hypergeom.sf(
                                min(size, draws) - 1, len(universe), size, draws)))
        pid = rows[-1]["pathway_id"]
        if scope:
            rows[-1]["impact_key"] = impact_key(scope, pid, members)
        if directions:
            counts = Counter(directions[c] for c in members)
            total = counts["up"] + counts["down"] + counts["unchanged"]
            if total:
                first, second = audit["ordered_groups"]
                da.append(dict(pathway_id=pid, contrast_id=audit["contrast_id"],
                               comparison=f"{second} vs {first}", n_up=counts["up"],
                               n_down=counts["down"], n_total=total, n_conflict=counts["conflict"],
                               n_missing=counts["missing"], da_score=(counts["up"] - counts["down"]) / total))
    columns = ["pathway_id", "hits_rows", "hits_candidate_rows", "hits_unique_identities",
               "background_unique_identities"]
    if ora_sets is not None:
        columns.extend(["hit_compounds", "background_compounds", "query_hits", "minimum_raw_p"])
        audit["ora_bound"] = {"eligible_pathways": len(rows), "method": "one-sided hypergeometric",
                              "minimum_raw_p": min((r["minimum_raw_p"] for r in rows), default=None)}
    if scope:
        columns.append("impact_key")
    da_path = Path(output_dir) / "pathway_da_scores.csv"
    if os.path.lexists(da_path):
        raise FileExistsError(da_path)
    path = Path(output_dir) / "pathway_mapping_audit.csv"
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False, mode="x")
    audit["da"] = {
        "status": "computed" if da else "no_eligible_members" if directions else "no_pairwise_direction_or_selection",
        "denominator": "distinct measured structures with unambiguous direction in each pathway",
        "numerator": "selected positive minus selected negative structures",
        "conflicting_ids": sorted(k for k, v in directions.items() if v == "conflict"),
        "missing_ids": sorted(k for k, v in directions.items() if v == "missing"),
        "pathway_count": len(da),
    }
    if da:
        pd.DataFrame(da).to_csv(da_path, index=False, mode="x")
    audit.update(mapping_audit=str(path), counting_note=(
        "Multiple candidate/feature hits for the same complete identity count once in ORA"))
    publish_audit(audit_path, audit)


def read_pathway_mapping(mapping_tsv, id_column=None):
    """Parse one two-column member list for both feature evidence and R."""
    pathways = {}
    with open(mapping_tsv, encoding="utf-8-sig") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 2 or not all(v.strip() for v in fields):
                raise ValueError(f"通路映射文件第 {number} 行缺少化合物或通路编号，要求两列")
            member = compound_key(fields[0], id_column)
            pathway = re.sub(r"^path:", "", fields[1].strip(), flags=re.I).strip()
            if not member or not pathway:
                raise ValueError(f"通路映射文件第 {number} 行缺少化合物或通路编号")
            pathways.setdefault(pathway, set()).add(member)
    if not pathways:
        raise ValueError(f"通路映射文件没有可用化合物: {mapping_tsv}")
    return pathways


def prepare_graph_input(input_dir, annotation_candidates_dir, output_dir, *, kegg_crossrefs_path=None):
    """Keep the full audit while passing only explicitly mapped ChEBI to a graph."""
    preflight_pathway_outputs(output_dir, "pathway_graph_input.csv")
    prepared = prepare_pathway_input(
        input_dir, annotation_candidates_dir, output_dir,
        background_scope="mapped_compound", selection_mode="graph", database_id_column="chebi_id",
        mapping_targets=("kegg_id",) if kegg_crossrefs_path is not None else (),
        kegg_crossrefs_path=kegg_crossrefs_path)
    mapped = prepared.full_background.dropna(subset=["chebi_id"])
    path = Path(output_dir) / "pathway_graph_input.csv"
    mapped.to_csv(path, index=False, mode="x")
    return str(path)
