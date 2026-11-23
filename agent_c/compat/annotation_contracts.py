"""Normalize annotation fields at consumer boundaries without rewriting sources."""

import numpy as np
import pandas as pd

_ALIASES = {
    "feature_id": ("feature_id", "Feature", "Feature_ID", "id", "peak_id", "row_id", "featureid"),
    "compound_name": ("compound_name", "match", "name"),
    "smiles": ("smiles", "ref_smiles", "CanonicalSMILES"),
}


def _key(value: str) -> str:
    return value.strip().casefold().replace("_", "").replace(" ", "")


def normalize_annotations(df: pd.DataFrame, *, require_id: bool = True) -> pd.DataFrame:
    """Return canonical aliases; reject contradictory aliases and preserve extra fields."""
    result = df.copy()
    for canonical, aliases in _ALIASES.items():
        keys = {_key(alias) for alias in aliases}
        columns = [column for column in result.columns if _key(str(column)) in keys]
        if not columns:
            continue
        combined = result[columns[0]].astype("string").str.strip().replace("", pd.NA)
        for column in columns[1:]:
            values = result[column].astype("string").str.strip().replace("", pd.NA)
            conflict = combined.notna() & values.notna() & combined.ne(values)
            if conflict.any():
                raise ValueError(f"Conflicting annotation aliases for {canonical}: {columns}")
            combined = combined.fillna(values)
        result = result.drop(columns=columns)
        result[canonical] = combined
    if "feature_id" not in result:
        if require_id:
            raise ValueError("Annotation table requires feature_id / Feature / Feature_ID")
    else:
        if result["feature_id"].isna().any():
            raise ValueError("Annotation feature_id contains empty identifiers")
        result = result[["feature_id", *[c for c in result if c != "feature_id"]]]
    return result


def best_annotations(df: pd.DataFrame) -> pd.DataFrame:
    """One candidate per feature: rank ascending, otherwise comparable score descending.

    Ranking different sources together is undefined. Reject that ambiguity rather than
    silently replacing an annotation with a candidate from an incomparable score scale.
    """
    df = normalize_annotations(df)
    if not df["feature_id"].duplicated().any():
        return df
    columns = {_key(str(column)): column for column in df}
    rank_col = next((columns[k] for k in ("candidaterank", "rank") if k in columns), None)
    score_col = next((columns[k] for k in ("consensusscore", "score", "siriusscore") if k in columns), None)
    source_cols = [columns[k] for k in ("source", "tool", "library", "mode") if k in columns]
    selected = []
    for feature_id, candidates in df.groupby("feature_id", sort=False):
        if len(candidates) == 1:
            selected.append(candidates.iloc[[0]])
            continue
        if any(candidates[c].nunique(dropna=False) > 1 for c in source_cols):
            raise ValueError(f"Feature {feature_id}: candidate sources differ; choose one annotation source")
        ranked = candidates
        if rank_col:
            ranks = pd.to_numeric(ranked[rank_col], errors="coerce")
            valid = ranks.notna() & np.isfinite(ranks) & (ranks >= 1)
            if valid.any():
                ranked = ranked.loc[valid & ranks.eq(ranks[valid].min())]
        if len(ranked) > 1 and score_col:
            scores = pd.to_numeric(ranked[score_col], errors="coerce")
            valid = scores.notna() & np.isfinite(scores)
            if valid.any():
                ranked = ranked.loc[valid & scores.eq(scores[valid].max())]
        if len(ranked) > 1:
            identity = [c for c in ("compound_name", "smiles", "Candidate_ID", "ref_id",
                                   "MolecularFormula", "formula", "InChIKey") if c in ranked]
            if not identity or len(ranked[identity].drop_duplicates()) > 1:
                raise ValueError(f"Feature {feature_id}: ambiguous candidates; provide rank or comparable score")
        selected.append(ranked.iloc[[0]])
    return pd.concat(selected, ignore_index=True)


def merge_annotation_sources(paths, *, feature_ids=None, feature_namespace=None):
    """Keep comparable rankings inside each source and all cross-source conflicts.

    This is an evidence table, not a meta-score or an identification upgrade.
    Formula-only and unsuccessful rows are retained in the audit counts, not
    passed off as structure candidates. Inputs are never rewritten.
    """
    import hashlib
    import json
    from pathlib import Path

    rows, sources = [], []
    allowed = set(map(str, feature_ids)) if feature_ids is not None else None
    for value in dict.fromkeys(map(str, paths)):
        path = Path(value)
        frame = normalize_annotations(pd.read_csv(path, dtype=str, keep_default_na=False)).fillna("")
        columns = {_key(str(c)): c for c in frame}
        def column(*names):
            return next((columns[_key(n)] for n in names if _key(n) in columns), None)
        score_col = column("score", "Consensus Score", "SiriusScore")
        rank_col = column("rank", "Candidate_Rank", "ref_rank")
        identity_col = column("InChIKey", "ref_inchi_key")
        candidate_col = column("Candidate_ID", "ref_id")
        name_col = column("compound_name")
        formula_col = column("MolecularFormula", "formula", "ref_formula")
        tool_col = column("tool", "mode", "annotation_source")
        source = {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "input_rows": len(frame), "structure_candidate_rows": 0, "formula_rows": 0,
                  "unavailable_rows": 0, "outside_feature_scope": 0}
        for _, record in frame.iterrows():
            fid = str(record.feature_id)
            if allowed is not None and fid not in allowed:
                source["outside_feature_scope"] += 1
                continue
            namespace = str(record.get("feature_namespace", "")).strip()
            if namespace and feature_namespace and namespace != feature_namespace:
                raise ValueError("Annotation source feature namespace differs from the selected statistics producer")
            smiles = str(record.get("smiles", "") or "").strip()
            name = str(record.get(name_col, "") or "").strip() if name_col else ""
            identity = str(record.get(identity_col, "") or "").strip() if identity_col else ""
            formula = str(record.get(formula_col, "") or "").strip() if formula_col else ""
            score = pd.to_numeric(record.get(score_col, ""), errors="coerce") if score_col else np.nan
            if not (smiles or identity or name) or not np.isfinite(score):
                source["formula_rows" if formula and np.isfinite(score) else "unavailable_rows"] += 1
                continue
            tool = str(record.get(tool_col, "")) if tool_col else path.stem
            rows.append({"feature_id": fid, "feature_namespace": namespace, "compound_name": name,
                         "smiles": smiles, "score": float(score),
                         "candidate_rank": record.get(rank_col, "") if rank_col else "",
                         "candidate_structure_id": smiles or identity,
                         "candidate_id": record.get(candidate_col, "") if candidate_col else "",
                         "annotation_source": tool, "annotation_source_file": str(path.resolve()),
                         "source_score_field": score_col, "source_rank_field": rank_col or "",
                         "source_candidate_json": json.dumps(record.to_dict(), ensure_ascii=False),
                         "ref_sources": record.get("ref_sources", ""),
                         "ref_library": record.get("ref_library", ""),
                         "formula": formula, "adduct": record.get("Adduct", record.get("adduct", "")),
                         "ionmode": record.get("ionmode", ""),
                         "mz": record.get("query_precursor_mz", record.get("mz", "")),
                         "rt": record.get("rt_med", record.get("rt", "")),
                         "evidence_type": "experimental_library_candidate" if path.name.startswith("library_match_")
                         else "computational_structure_candidate"})
            source["structure_candidate_rows"] += 1
        sources.append(source)
    columns = ["feature_id", "compound_name", "smiles", "score", "candidate_rank",
               "candidate_structure_id", "annotation_source", "annotation_source_file", "evidence_type"]
    merged = pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns)
    if "feature_namespace" in merged and len(set(merged.feature_namespace) - {""}) > 1:
        raise ValueError("Cannot merge annotation sources from different feature namespaces")
    conflicts = {}
    for fid, candidates in merged.groupby("feature_id", sort=False):
        identities = list(dict.fromkeys(value for value in candidates.candidate_structure_id if value))
        if len(identities) > 1:
            conflicts[str(fid)] = identities
    audit = {"sources": sources, "candidate_rows": len(merged),
             "annotated_features": int(merged.feature_id.nunique()),
             "unique_candidate_structures": int(merged.loc[merged.candidate_structure_id.ne(""), "candidate_structure_id"].nunique()),
             "conflicts": conflicts, "scores_combined": False,
             "evidence_level": "candidate; no automatic MSI level assignment",
             "identity_count_basis": "declared structure identifiers; names are not confirmed structures"}
    return merged, audit
