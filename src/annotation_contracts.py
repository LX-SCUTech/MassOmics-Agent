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
