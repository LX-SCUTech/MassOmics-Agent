"""Bind full 03 statistics to lossless 04 candidates at the 05 boundary."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pandas as pd

from src.annotation_contracts import normalize_annotations
from src.measurement_provenance import load_feature_views
from src.result_tables import StatisticsAnnotationJoin, join_statistics_annotations, resolve_result_table
from src.table_contracts import column_key, normalize_inchikey, read_table, validate_feature_keys

_KEYS = ["feature_namespace", "feature_id"]
_IDENTITY_ALIASES = {"inchikey", "refinchikey", "structureidentitykey", "identitykey"}
_MAPPING_ALIASES = {
    "kegg_id": {"keggid", "kegg", "keggcompoundid"},
    "chebi_id": {"chebiid", "chebi"},
    "hmdb_id": {"hmdbid", "hmdb", "hmdbaccession", "hmdbcompoundid"},
    "biocyc_id": {"biocycid", "biocyc", "metacycid", "metacyccompoundid", "biocyccompoundid"},
    "chemical_class": {"chemicalclass", "class", "category", "netidclass"},
}


def _column_token(value):
    return column_key(value).replace("_", "")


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


def _coalesce_identity(frame):
    columns = [c for c in frame if _column_token(c) in _IDENTITY_ALIASES]
    result = pd.Series(None, index=frame.index, dtype=object)
    for column in columns:
        values = frame[column].map(normalize_inchikey)
        conflict = result.notna() & values.notna() & result.ne(values)
        if conflict.any():
            raise ValueError("contradictory full InChIKey aliases in annotation candidate")
        result = result.fillna(values)
    return result


def _local_structure_identifiers(keys, compound_key_tsv, kegg_cross_tsv):
    """Resolve explicit headerless HMDB exports without names, mass or SMILES inference."""
    from collections import defaultdict
    from src.tools.shared.pathway_resources import mapping_audit

    if compound_key_tsv is None or kegg_cross_tsv is None:
        raise ValueError("local_compound_key_tsv and local_kegg_cross_tsv are required together")
    files = {"compound_key": mapping_audit(compound_key_tsv),
             "kegg_cross": mapping_audit(kegg_cross_tsv)}
    key_hmdb, hmdb_keys, hmdb_kegg, kegg_hmdb = (defaultdict(set) for _ in range(4))
    with Path(compound_key_tsv).open(encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 3:
                raise ValueError("local_compound_key_tsv requires headerless HMDB/InChIKey/SMILES rows")
            hmdb, raw_key, _ = fields
            key = normalize_inchikey(raw_key)
            if hmdb.strip() and key:
                key_hmdb[key].add(hmdb.strip())
                hmdb_keys[hmdb.strip()].add(key)
    with Path(kegg_cross_tsv).open(encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 2 or not re.fullmatch(r"C\d{5}", fields[0].removeprefix("cpd:")) or not fields[1].strip():
                raise ValueError("local_kegg_cross_tsv requires headerless KEGG/HMDB rows")
            kegg, hmdb = fields[0].removeprefix("cpd:"), fields[1].strip()
            hmdb_kegg[hmdb].add(kegg)
            kegg_hmdb[kegg].add(hmdb)
    identifiers, ambiguous = {}, {}
    for key in sorted(keys):
        hmdb_ids = key_hmdb[key]
        kegg_ids = {k for h in hmdb_ids for k in hmdb_kegg[h]}
        reverse_keys = {s for k in kegg_ids for h in kegg_hmdb[k] for s in hmdb_keys[h]}
        if not hmdb_ids:
            continue
        if len(hmdb_ids) != 1 or any(len(hmdb_keys[h]) != 1 for h in hmdb_ids) or len(kegg_ids) > 1 or len(reverse_keys) > 1:
            ambiguous[key] = {"hmdb_ids": sorted(hmdb_ids), "kegg_ids": sorted(kegg_ids),
                              "linked_structure_keys": sorted(reverse_keys | {s for h in hmdb_ids for s in hmdb_keys[h]})}
            continue
        identifiers[key] = {"hmdb_id": next(iter(hmdb_ids))}
        if len(kegg_ids) == 1:
            identifiers[key]["kegg_id"] = next(iter(kegg_ids))
    return identifiers, {"status": "explicit_local_exact_key", "files": files,
                         "n_requested_structures": len(keys), "n_resolved_structures": len(identifiers),
                         "ambiguous_structures": ambiguous,
                         "scope": "unique complete InChIKey27 correspondence; no name/mass/SMILES inference"}


def prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir, *,
                          pvalue_cutoff=0.05, background_scope="feature",
                          local_compound_key_tsv=None, local_kegg_cross_tsv=None):
    """Retain every statistics row/candidate; expose only unambiguous identities.

    No candidate is selected by rank or score. Conflicting/incomplete structures
    remain in evidence and are excluded from the condensed mapping. Selection
    follows 03's explicit selected/significant flag, otherwise its raw p value.
    """
    statistics_path = Path(resolve_result_table(input_dir, role="statistics"))
    annotation_root = Path(annotation_candidates_dir)
    canonical = annotation_root / "annotation_candidates.csv"
    annotation_path = (annotation_root if annotation_root.is_file() else canonical if canonical.is_file() else
                       Path(resolve_result_table(annotation_root, role="annotation")))
    statistics = _with_namespace(normalize_annotations(read_table(statistics_path)), statistics_path,
                                 full_background=True)
    candidates = _with_namespace(normalize_annotations(read_table(annotation_path)), annotation_path)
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
    candidates["structure_identity_key"] = _coalesce_identity(candidates)
    from src.tools.shared.pathway_resources import exact_structure_identifiers
    keys = candidates.structure_identity_key.dropna().unique()
    explicit_local = local_compound_key_tsv is not None or local_kegg_cross_tsv is not None
    if explicit_local:
        identifiers, mapping_evidence = _local_structure_identifiers(
            keys, local_compound_key_tsv, local_kegg_cross_tsv)
    else:
        identifiers, mapping_evidence = exact_structure_identifiers(keys)
    fills = {}
    for name in ("kegg_id", "hmdb_id"):
        # Explicit candidate mapping columns remain authoritative. Resolve only
        # absent fields, preserving conflicting aliases for the normal checks.
        aliases = [c for c in candidates if _column_token(c) in _MAPPING_ALIASES[name]]
        if aliases and not explicit_local:
            continue
        values = candidates.structure_identity_key.map(lambda key: identifiers.get(key, {}).get(name))
        existing = pd.Series(None, index=candidates.index, dtype=object)
        for column in aliases:
            supplied = candidates[column].astype("string").str.strip().replace("", pd.NA)
            if name == "kegg_id":
                supplied = supplied.str.removeprefix("cpd:")
            conflict = supplied.notna() & values.notna() & supplied.ne(values)
            if explicit_local and conflict.any():
                raise ValueError(f"conflicting local exact structure {name} mapping in annotation candidate")
            existing = existing.fillna(supplied)
        fills[name] = int((existing.isna() & values.notna()).sum())
        candidates[name] = existing.fillna(values)
    # The existing join checks namespaces and prevents candidate multiplication
    # from changing the feature background. Keep the canonical identity first.
    candidates = candidates[[*_KEYS, "structure_identity_key",
                             *[c for c in candidates if c not in {*_KEYS, "structure_identity_key"}]]]
    joined = join_statistics_annotations(statistics, candidates)
    full = joined.full_background.copy()
    matched = joined.candidate_annotations
    joint_views = [v for v in load_feature_views(statistics_path) if v.get("kind") == "joint_selected"]
    selection_source = next((c for c in ("selected", "significant") if c in full), None)
    if "selected" not in full and joint_views:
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
    elif selection_source:
        full["is_hit"] = _boolean_flags(full[selection_source], selection_source)
    else:
        pcol = next((c for c in full if _column_token(c) in {"pvalue", "pval", "p"}), None)
        if pcol is None:
            raise ValueError("pathway query requires selected/significant or pvalue")
        pvalues = pd.to_numeric(full[pcol], errors="coerce")
        full["is_hit"] = pvalues.notna() & pvalues.lt(pvalue_cutoff)
        selection_source = f"{pcol} < {pvalue_cutoff}"

    # Mapping columns from 03 cannot silently override the explicit 04 source.
    for name in [*_MAPPING_ALIASES, "InChIKey"]:
        full[name] = pd.NA
    grouped = {key: rows for key, rows in matched.groupby(_KEYS, sort=False)}
    excluded = 0
    unresolved_mappings = {name: 0 for name in _MAPPING_ALIASES}
    for index, row in full.iterrows():
        group = grouped.get((row.feature_namespace, row.feature_id))
        if group is None or group.empty:
            continue
        identities = group.structure_identity_key.dropna().unique()
        if len(identities) != 1 or group.structure_identity_key.isna().any():
            excluded += 1
            continue
        if identities[0] in mapping_evidence.get("ambiguous_structures", {}):
            excluded += 1
            continue
        full.at[index, "InChIKey"] = identities[0]
        for name, aliases in _MAPPING_ALIASES.items():
            columns = [c for c in group if _column_token(c) in aliases]
            values = set()
            for column in columns:
                values.update(str(v).strip() for v in group[column].dropna() if str(v).strip())
            if name == "kegg_id":
                values = {v.removeprefix("cpd:") for v in values}
                if any(not re.fullmatch(r"C\d{5}", v) for v in values):
                    raise ValueError("candidate kegg_id requires a single exact KEGG compound ID")
            if len(values) == 1:
                full.at[index, name] = next(iter(values))
            elif len(values) > 1:
                unresolved_mappings[name] += 1
            # Multiple identifiers/classes for one structure remain unresolved.

    # Equal database IDs must not collapse distinct complete structures.
    for name in ("kegg_id", "chebi_id", "hmdb_id", "biocyc_id"):
        mapping = full.dropna(subset=[name])
        if not mapping.empty and mapping.groupby(name).InChIKey.nunique().gt(1).any():
            raise ValueError(f"{name} collapses different full InChIKey identities")
        if not mapping.empty and mapping.groupby("InChIKey")[name].nunique().gt(1).any():
            raise ValueError(f"one full InChIKey has conflicting {name} identifiers")
    if "log2FC" not in full and "log2fc" not in full and "fc" in full and "fc_definition" in full:
        if full.fc_definition.eq("log2_mean_ratio").all():
            full["log2FC"] = full["fc"]
    full = full[["feature_id", *[c for c in full if c != "feature_id"]]]
    mapped = full.dropna(subset=["kegg_id"])
    query = mapped.loc[mapped.is_hit]
    audit = {**joined.audit, "status": "success", "background_scope": background_scope,
             "contrast_id": str(contrast.iloc[0]), "selection_source": selection_source,
             "n_selected_features": int(full.is_hit.sum()),
             "mapping_policy": "only complete, unambiguous InChIKey27; all candidates retained as evidence",
             "n_excluded_ambiguous_features": excluded,
             "n_features_with_conflicting_mapping": unresolved_mappings,
             "n_all_annotation_rows": int(len(candidates)),
             "exact_structure_mapping": {**mapping_evidence, "n_filled_candidate_rows": fills},
             "background_completeness": ("producer_view_checked" if any(
                 v.get("kind") in {"statistics_full", "statistics_input"}
                 and v.get("feature_ids") is not None for v in load_feature_views(statistics_path))
                 else "caller_declared_full_table; no producer feature list available"),
             "n_mapped_compounds": int(mapped.InChIKey.nunique()),
             "n_query_compounds": int(query.InChIKey.nunique()),
             "n_mapped_features": int(len(mapped)),
             "mapping_status": ("no_mapping" if mapped.empty else "no_query_hits" if query.empty else "mapped"),
             "observed_universe": sorted(mapped.kegg_id.unique().tolist()),
             "query_compounds": sorted(query.kegg_id.unique().tolist()),
             "annotation_scope": "putative candidates; no identity confirmation implied",
             "statistics_path": str(statistics_path), "annotation_path": str(annotation_path),
             "statistics_sha256": hashlib.sha256(statistics_path.read_bytes()).hexdigest(),
             "annotation_sha256": hashlib.sha256(annotation_path.read_bytes()).hexdigest()}
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    full.to_csv(directory / "pathway_statistics_background.csv", index=False)
    # Preserve unmatched annotations too, with their original evidence columns.
    candidates.to_csv(directory / "pathway_annotation_candidates.csv", index=False)
    matched.merge(statistics, on=_KEYS, how="left", validate="many_to_one",
                  suffixes=("_annotation", "")).to_csv(directory / "pathway_statistics_annotation_join.csv", index=False)
    (directory / "pathway_input_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    return StatisticsAnnotationJoin(full, candidates, audit)


def database_compound_sets(frame, id_column, output_dir, observed_universe=None):
    """Unique exact identities per contrast; explicit backgrounds may only narrow detection."""
    mapped = frame.dropna(subset=[id_column]).copy()
    if mapped.empty:
        raise ValueError(f"no unambiguous {id_column} mapping in the detected background")
    if id_column == "chebi_id":
        mapped[id_column] = mapped[id_column].astype(str).str.removeprefix("CHEBI:")
    background = set(mapped[id_column].astype(str))
    if observed_universe is not None:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe must be a compound ID list")
        supplied = {str(v).strip().removeprefix("cpd:").removeprefix("CHEBI:")
                    for v in observed_universe}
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
                 n_mapped_features=int(mapped[id_column].isin(background).sum()),
                 n_unmapped_features=int(len(frame) - mapped[id_column].isin(background).sum()))
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    return query, sorted(background)


def write_pathway_mapping_audit(frame, id_column, output_dir, path2compounds, *,
                                observed_universe=None, min_gs=1, max_gs=1000000):
    """Audit feature/candidate multiplicity separately from the unique ORA count."""
    mapped = frame.dropna(subset=[id_column, "InChIKey"]).copy()
    mapped[id_column] = mapped[id_column].astype(str).str.removeprefix("cpd:").str.removeprefix("CHEBI:")
    universe = set(mapped[id_column])
    if observed_universe is not None:
        universe &= set(map(str, observed_universe))
    mapped = mapped.loc[mapped[id_column].isin(universe)]
    rows = []
    for pathway, compounds in sorted(path2compounds.items()):
        members = {str(v).removeprefix("cpd:").removeprefix("CHEBI:") for v in compounds} & universe
        if not min_gs <= len(members) <= max_gs:
            continue
        hits = mapped.loc[mapped[id_column].isin(members) & mapped.is_hit]
        rows.append({"pathway_id": str(pathway).removeprefix("path:"),
                     "hits_rows": len(hits),
                     "hits_candidate_rows": int(hits.candidate_count.sum()),
                     "hits_unique_identities": int(hits.InChIKey.nunique()),
                     "background_unique_identities": int(mapped.loc[
                         mapped[id_column].isin(members), "InChIKey"].nunique())})
    columns = ["pathway_id", "hits_rows", "hits_candidate_rows", "hits_unique_identities",
               "background_unique_identities"]
    path = Path(output_dir) / "pathway_mapping_audit.csv"
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False)
    audit_path = Path(output_dir) / "pathway_input_audit.json"
    audit = json.loads(audit_path.read_text())
    audit.update(mapping_audit=str(path), counting_note=(
        "Multiple candidate/feature hits for the same complete identity count once in ORA"),
        n_unmapped_features=int(len(frame) - len(mapped)),
        n_mapped_features=int(len(mapped)))
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2))


def audit_database_pathways(frame, id_column, output_dir, mapping_tsv, observed_universe,
                            min_gs, max_gs):
    pathways = {}
    with open(mapping_tsv, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) >= 2:
                pathways.setdefault(parts[1], set()).add(parts[0])
    write_pathway_mapping_audit(frame, id_column, output_dir, pathways,
        observed_universe=observed_universe, min_gs=min_gs, max_gs=max_gs)


def prepare_graph_input(input_dir, annotation_candidates_dir, output_dir, *, kegg_crossrefs_path=None):
    """Keep the full audit while passing only explicitly mapped ChEBI to a graph."""
    prepared = prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                                     background_scope="mapped_compound")
    full = prepared.full_background.copy()
    crossref_audit = None
    if kegg_crossrefs_path is not None:
        from src.tools.pathway_enrichment._reaction_graph import _kegg_crossrefs, _sha
        mapping, ambiguous = _kegg_crossrefs(kegg_crossrefs_path)
        proposed = full.kegg_id.astype("string").map(mapping)
        existing = full.chebi_id.astype("string")
        conflict = existing.notna() & proposed.notna() & existing.ne(proposed)
        if conflict.any():
            raise ValueError("candidate ChEBI conflicts with explicit KEGG cross-reference")
        full["chebi_id"] = existing.fillna(proposed)
        crossref_audit = {"path": str(Path(kegg_crossrefs_path).resolve()),
                          "sha256": _sha(kegg_crossrefs_path),
                          "n_unique_mappings": len(mapping), "n_ambiguous_kegg_ids": len(ambiguous),
                          "n_features_filled": int((existing.isna() & proposed.notna()).sum()),
                          "n_features_ambiguous": int(full.kegg_id.isin(ambiguous).sum())}
        for name in ("kegg_id", "chebi_id", "hmdb_id", "biocyc_id"):
            mapped_ids = full.dropna(subset=[name])
            if mapped_ids.groupby(name).InChIKey.nunique().gt(1).any():
                raise ValueError(f"{name} collapses different full InChIKey identities")
            if mapped_ids.groupby("InChIKey")[name].nunique().gt(1).any():
                raise ValueError(f"one full InChIKey has conflicting {name} identifiers")
        audit_path = Path(output_dir) / "pathway_input_audit.json"
        audit = json.loads(audit_path.read_text())
        audit["kegg_chebi_cross_reference"] = crossref_audit
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2))
        full.to_csv(Path(output_dir) / "pathway_statistics_background.csv", index=False)
    mapped = full.dropna(subset=["chebi_id"])
    if mapped.empty:
        raise ValueError("no unambiguous ChEBI identity in the statistics/annotation join")
    database_compound_sets(full, "chebi_id", output_dir)
    path = Path(output_dir) / "pathway_graph_input.csv"
    mapped.to_csv(path, index=False)
    return str(path)
