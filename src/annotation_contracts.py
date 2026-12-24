"""Normalize annotation fields at consumer boundaries without rewriting sources."""

from dataclasses import dataclass
from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd

from src.table_contracts import normalize_inchikey, read_table, validate_feature_keys

_ALIASES = {
    "feature_id": ("feature_id", "Feature", "Feature_ID", "id", "peak_id", "row_id", "featureid"),
    "compound_name": ("compound_name", "match", "name"),
    "smiles": ("smiles", "ref_smiles", "CanonicalSMILES"),
}


def _key(value: str) -> str:
    return value.strip().casefold().replace("_", "").replace(" ", "")


def is_id_mapping_header(columns: Iterable[str]) -> bool:
    """A session table can be offered for explicit mapping, never selected by name."""
    names = {str(c).strip() for c in columns}
    return bool({_key(c) for c in names} & {_key(c) for c in _ALIASES["feature_id"]}) and (
        len(names & {"cluster", "compound_id"}) == 1
    )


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


def structure_identities(frame: pd.DataFrame) -> pd.Series:
    """Combine exact keys row by row, never match on connectivity alone."""
    identity = pd.Series(None, index=frame.index, dtype=object)
    for column in frame:
        if _key(str(column)) not in {"inchikey", "refinchikey", "structureidentitykey", "identitykey"}:
            continue
        keys = frame[column].map(normalize_inchikey)
        if (identity.notna() & keys.notna() & identity.ne(keys)).any():
            raise ValueError("contradictory full InChIKey aliases in annotation candidate")
        identity = identity.where(identity.notna(), keys)
    return identity


def candidate_tools(frame: pd.DataFrame, *, tools=()) -> pd.Series:
    """Keep the producer separate from its database. Legacy aliases must agree."""
    columns = [c for c in frame if _key(str(c)) == "tool"]
    if not columns:
        columns = [c for c in frame if _key(str(c)) in {"source", "platform"}]
    result = pd.Series(pd.NA, index=frame.index, dtype="string")
    for col in columns:
        values = frame[col].astype("string").str.strip().replace("", pd.NA)
        if (result.notna() & values.notna() & result.ne(values)).any():
            raise ValueError("candidate tool columns conflict")
        result = result.fillna(values)
    # A database name is independent evidence. A second named producer must agree.
    for col in frame:
        if _key(str(col)) in {"source", "platform"} and tools:
            other = frame[col].astype("string").str.strip()
            if (other.isin(tools) & result.notna() & result.ne(other)).any():
                raise ValueError("candidate tool columns conflict")
    return result


def best_annotations(df: pd.DataFrame) -> pd.DataFrame:
    """One candidate per feature: rank ascending, otherwise comparable score descending.

    Ranking different sources together is undefined. Reject that ambiguity rather than
    silently replacing an annotation with a candidate from an incomparable score scale.
    """
    df = normalize_annotations(df)
    group_keys = [c for c in ("feature_namespace", "feature_id") if c in df]
    if not df.duplicated(group_keys).any():
        return df
    columns = {_key(str(column)): column for column in df}
    rank_col = next((columns[k] for k in ("candidaterank", "rank") if k in columns), None)
    score_col = next((columns[k] for k in ("consensusscore", "score", "siriusscore") if k in columns), None)
    source_cols = [columns[k] for k in ("source", "tool", "library", "mode") if k in columns]
    selected = []
    for feature_id, candidates in df.groupby(group_keys, sort=False, dropna=False):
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
            keys = structure_identities(ranked)
            identity = [c for c in ranked if _key(c) in {
                "compoundname", "smiles", "candidateid", "refid", "molecularformula", "formula"}]
            if (keys.nunique(dropna=False) > 1 or
                    (not identity and keys.isna().all()) or
                    (identity and len(ranked[identity].drop_duplicates()) > 1)):
                raise ValueError(f"Feature {feature_id}: ambiguous candidates; provide rank or comparable score")
        selected.append(ranked.iloc[[0]])
    return pd.concat(selected, ignore_index=True)


@dataclass(frozen=True)
class AnnotationConsensus:
    """Lossless candidate evidence plus per-feature exact-identity agreement."""

    candidates: pd.DataFrame
    feature_consensus: pd.DataFrame


def annotation_consensus(
    tables: pd.DataFrame | Iterable[pd.DataFrame]
) -> AnnotationConsensus:
    """Retain every tool candidate and report exact InChIKey agreement per feature.

    Scores remain in their source columns and are never averaged. Missing or
    malformed structure identities remain unresolved; tool agreement never
    changes an MSI field.
    """
    frames = [tables] if isinstance(tables, pd.DataFrame) else list(tables)
    if not frames:
        raise ValueError("at least one annotation table is required")
    normalized = []
    for frame in frames:
        current = validate_feature_keys(normalize_annotations(frame), unique=False)
        tools = candidate_tools(current)
        if tools.notna().any():
            current["tool"] = tools
        normalized.append(current)
    candidates = pd.concat(normalized, ignore_index=True, sort=False)
    candidates["structure_identity_key"] = structure_identities(candidates)
    summaries = []
    for (namespace, feature_id), group in candidates.groupby(
        ["feature_namespace", "feature_id"], sort=False, dropna=False
    ):
        identities = list(dict.fromkeys(group.structure_identity_key.dropna().tolist()))
        named_tools = group["tool"].dropna().unique() if "tool" in group else []
        if len(identities) > 1:
            status = "conflict"
        elif len(identities) == 1 and group.structure_identity_key.notna().all():
            status = "agreement" if len(named_tools) > 1 else "single_source"
        else:
            status = "unresolved"
        summaries.append({"feature_namespace": namespace, "feature_id": feature_id,
                          "consensus_status": status, "candidate_count": int(len(group)),
                          "identity_count": len(identities)})
    return AnnotationConsensus(candidates, pd.DataFrame(summaries))


def build_annotation_consensus(candidates: pd.DataFrame, *, tools: Sequence[str]) -> dict:
    """Build lossless candidate evidence and exact-identity consensus by named tool."""
    selected_tools = tuple(dict.fromkeys(str(tool).strip() for tool in tools if str(tool).strip()))
    if not selected_tools:
        raise ValueError("at least one tool name is required")
    normalized = normalize_annotations(candidates)
    normalized["tool"] = candidate_tools(normalized, tools=selected_tools)
    if normalized["tool"].isna().all():
        raise ValueError("annotation candidates require a named tool column")
    observed = set(normalized["tool"].dropna())
    if normalized["tool"].isna().any() or "" in observed:
        raise ValueError("candidate row has no named tool")
    if not observed.issubset(set(selected_tools)):
        raise ValueError("candidate tool column contains a tool outside the requested tools")
    missing = set(selected_tools) - observed
    if missing:
        raise ValueError(f"requested tools have no candidate rows: {sorted(missing)}")
    result = annotation_consensus(normalized)
    agreements = result.feature_consensus.loc[
        result.feature_consensus.consensus_status.eq("agreement")
    ].copy()
    conflicts = result.feature_consensus.loc[
        result.feature_consensus.consensus_status.eq("conflict")
    ].copy()
    return {
        "candidates_long": result.candidates,
        "agreements": agreements,
        "conflicts": conflicts,
        "evidence": result.candidates[["feature_namespace", "feature_id", "tool",
                                       "structure_identity_key"]].merge(
            result.feature_consensus[["feature_namespace", "feature_id", "consensus_status"]],
            on=["feature_namespace", "feature_id"], how="left", validate="many_to_one"),
    }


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
        frame = normalize_annotations(read_table(path)).fillna("")
        columns = {_key(str(c)): c for c in frame}
        def column(*names):
            return next((columns[_key(n)] for n in names if _key(n) in columns), None)
        score_col = column("score", "Consensus Score", "SiriusScore")
        rank_col = column("rank", "Candidate_Rank", "ref_rank")
        frame["structure_identity_key"] = structure_identities(frame).fillna("")
        candidate_col = column("Candidate_ID", "ref_id")
        name_col = column("compound_name")
        formula_col = column("MolecularFormula", "formula", "ref_formula")
        tool_col = column("tool", "annotation_source", "platform", "source")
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
            identity = record["structure_identity_key"]
            formula = str(record.get(formula_col, "") or "").strip() if formula_col else ""
            score = pd.to_numeric(record.get(score_col, ""), errors="coerce") if score_col else np.nan
            if not (smiles or identity or name) or not np.isfinite(score):
                source["formula_rows" if formula and np.isfinite(score) else "unavailable_rows"] += 1
                continue
            tool = str(record.get(tool_col, "")) if tool_col else ""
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
                         "evidence_type": record.get("evidence_type") or "structure_candidate"})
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
