"""Normalize annotation fields at consumer boundaries without rewriting sources."""

from dataclasses import dataclass
from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd

from src.table_contracts import normalize_inchikey, validate_feature_keys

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


def normalize_annotation_candidates(
    df: pd.DataFrame, *, require_identity: bool = False
) -> pd.DataFrame:
    """Normalize candidate aliases while preserving every candidate row."""
    result = normalize_annotations(df, require_id=True)
    identity_columns = {
        _key(str(column)) for column in result.columns
    } & {"inchikey", "refinchikey", "smiles", "refsmiles", "canonicalsmiles", "refid"}
    if require_identity and not identity_columns:
        raise ValueError("annotation candidates require InChIKey, SMILES, or reference ID")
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


@dataclass(frozen=True)
class AnnotationConsensus:
    """Lossless candidate evidence plus per-feature exact-identity agreement."""

    candidates: pd.DataFrame
    feature_consensus: pd.DataFrame


def annotation_consensus(
    tables: pd.DataFrame | Iterable[pd.DataFrame], *, tools: Sequence[str] | None = None
) -> AnnotationConsensus:
    """Retain every tool candidate and report exact InChIKey agreement per feature.

    Scores remain in their source columns and are never averaged. Missing or
    malformed structure identities remain unresolved; tool agreement never
    changes an MSI field.
    """
    frames = [tables] if isinstance(tables, pd.DataFrame) else list(tables)
    if not frames:
        raise ValueError("at least one annotation table is required")
    if tools is not None and len(tools) != len(frames):
        raise ValueError("tools must name each annotation table")
    normalized = []
    for index, frame in enumerate(frames):
        current = normalize_annotation_candidates(frame)
        current = validate_feature_keys(current, unique=False)
        if tools is not None:
            tool_name = str(tools[index]).strip()
            if not tool_name:
                raise ValueError("tool names must be non-empty")
            source_columns = [column for column in current.columns
                              if _key(str(column)) in {"tool", "source", "platform"}]
            for column in source_columns:
                source_values = current[column].astype("string").str.strip()
                if source_values.isna().any() or source_values.eq("").any():
                    raise ValueError("candidate tool column contains empty names")
                if not source_values.eq(tool_name).all():
                    raise ValueError("tool argument conflicts with candidate tool column")
            if source_columns:
                current = current.drop(columns=[c for c in source_columns if c != "tool"])
            current["tool"] = tool_name
        normalized.append(current)
    candidates = pd.concat(normalized, ignore_index=True, sort=False)
    identity_col = next((column for column in candidates.columns
                         if _key(str(column)) in {"inchikey", "refinchikey"}), None)
    candidates["structure_identity_key"] = (
        candidates[identity_col].map(normalize_inchikey) if identity_col
        else pd.Series([None] * len(candidates), dtype=object)
    )
    summaries = []
    for (namespace, feature_id), group in candidates.groupby(
        ["feature_namespace", "feature_id"], sort=False, dropna=False
    ):
        identities = list(dict.fromkeys(group.structure_identity_key.dropna().tolist()))
        tool_col = next((column for column in group.columns
                         if _key(str(column)) in {"tool", "source", "platform"}), None)
        named_tools = (group[tool_col].astype("string").str.strip().replace("", pd.NA).dropna().unique()
                       if tool_col else [])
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
    normalized = normalize_annotation_candidates(candidates)
    tool_col = next((column for column in normalized.columns
                     if _key(str(column)) in {"tool", "source", "platform"}), None)
    if tool_col is None:
        raise ValueError("annotation candidates require a named tool column")
    normalized["tool"] = normalized[tool_col].astype("string").str.strip()
    observed = set(normalized["tool"].dropna())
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
                                       "structure_identity_key"]].copy(),
    }
