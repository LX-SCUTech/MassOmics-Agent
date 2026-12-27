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


def structure_resolution(keys):
    """Resolve one feature's complete key set, independent of display rank."""
    present = set(keys.dropna())
    if len(present) > 1:
        return None, ("same_connectivity" if len({k[:14] for k in present}) == 1 else "different_connectivity")
    if not present or keys.isna().any():
        return None, "incomplete"
    return next(iter(present)), "unique_full_key"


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


SEED_AUDIT_COLUMNS = (
    "feature_namespace",
    "feature_id",
    "sources",
    "raw_candidate_count",
    "top_candidate_count",
    "structure_identities",
    "status",
    "identity_basis",
    "unresolved_reason",
    "selected_compound_name",
)


@dataclass(frozen=True)
class SeedAnnotationResolution:
    """Deterministic per-feature propagation seed selection plus full audit."""

    selected: pd.DataFrame
    audit: pd.DataFrame


def _nonempty_mask(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(False, index=frame.index)
    return frame[column].astype("string").str.strip().replace("", pd.NA).notna()


def _pick_representative(frame: pd.DataFrame) -> pd.DataFrame:
    has_smiles = _nonempty_mask(frame, "smiles")
    has_name = _nonempty_mask(frame, "compound_name")
    both = frame.loc[has_smiles & has_name]
    if not both.empty:
        return both.iloc[[0]]
    only_smiles = frame.loc[has_smiles]
    if not only_smiles.empty:
        return only_smiles.iloc[[0]]
    only_name = frame.loc[has_name]
    if not only_name.empty:
        return only_name.iloc[[0]]
    return frame.iloc[[0]]


def _normalized_text_frame(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    return frame[columns].astype("string").apply(lambda col: col.str.strip().replace("", pd.NA))


def _select_within_scope(
    sub: pd.DataFrame,
    sub_ids: pd.Series,
    rank_col: str | None,
    score_col: str | None,
    text_identity_cols: list[str],
):
    ranked = sub
    had_rank_or_score = False
    if rank_col:
        ranks = pd.to_numeric(ranked[rank_col], errors="coerce")
        valid = ranks.notna() & np.isfinite(ranks) & (ranks >= 1)
        if valid.any():
            had_rank_or_score = True
            ranked = ranked.loc[valid & ranks.eq(ranks[valid].min())]
    if len(ranked) > 1 and score_col:
        scores = pd.to_numeric(ranked[score_col], errors="coerce")
        valid = scores.notna() & np.isfinite(scores)
        if valid.any():
            had_rank_or_score = True
            ranked = ranked.loc[valid & scores.eq(scores[valid].max())]
    r_ids = sub_ids.loc[ranked.index]
    non_null_ids = list(dict.fromkeys(r_ids.dropna().tolist()))
    if len(non_null_ids) == 1 and r_ids.notna().all():
        return ("selected", _pick_representative(ranked), non_null_ids[0], "structure_identity", "", ranked)
    if len(ranked) == 1:
        has_id = bool(non_null_ids)
        return (
            "selected",
            ranked.iloc[[0]],
            non_null_ids[0] if has_id else None,
            "structure_identity" if has_id else "name_or_class_only",
            "",
            ranked,
        )
    if (
        len(non_null_ids) <= 1
        and text_identity_cols
        and len(_normalized_text_frame(ranked, text_identity_cols).drop_duplicates()) == 1
    ):
        has_id = bool(non_null_ids) and r_ids.notna().all()
        return (
            "selected",
            _pick_representative(ranked),
            non_null_ids[0] if has_id else None,
            "structure_identity" if has_id else "name_or_class_only",
            "",
            ranked,
        )
    reason = "tied_top_score" if had_rank_or_score else "unranked_ambiguity"
    return ("unresolved", None, None, "unresolved", reason, ranked)


def resolve_seed_annotations(df: pd.DataFrame) -> SeedAnnotationResolution:
    """Resolve deterministic per-feature seeds without failing the whole table on local ambiguity.

    1. Group by ``feature_namespace`` (when present) and ``feature_id``.
    2. Inside each comparable scope (tool / source / library_source / mode / scoring method),
       select top candidate(s) by valid ascending rank, then descending score.
    3. Across scopes, require exact full-InChIKey agreement among each scope's top selection
       (or identical name/class text when no scope carries a full InChIKey).
    4. Unresolved features are excluded from ``selected`` and recorded in ``audit`` with reason.
    """
    df = normalize_annotations(df)
    if df.empty:
        return SeedAnnotationResolution(df.copy(), pd.DataFrame(columns=SEED_AUDIT_COLUMNS))
    identities = structure_identities(df)
    columns = {_key(str(column)): column for column in df.columns}
    group_keys = [c for c in ("feature_namespace", "feature_id") if c in df.columns]
    rank_col = next((columns[k] for k in ("candidaterank", "rank", "refrank") if k in columns), None)
    score_col = next((columns[k] for k in ("consensusscore", "score", "siriusscore") if k in columns), None)
    scope_cols = list(
        dict.fromkeys(
            columns[k]
            for k in ("tool", "source", "platform", "librarysource", "library", "mode", "scoremethod", "scoringmethod")
            if k in columns
        )
    )
    text_identity_cols = [
        c
        for c in df.columns
        if _key(str(c))
        in {
            "compoundname",
            "smiles",
            "candidateid",
            "refid",
            "molecularformula",
            "formula",
            "chemicalclass",
            "chemicalcategory",
            "classyfireclass",
        }
    ]
    selected_rows: list[pd.DataFrame] = []
    audit_rows: list[dict] = []

    for group_vals, candidates in df.groupby(group_keys, sort=False, dropna=False):
        vals = group_vals if isinstance(group_vals, tuple) else (group_vals,)
        group_map = dict(zip(group_keys, vals))
        namespace = "" if pd.isna(group_map.get("feature_namespace", "")) else str(group_map.get("feature_namespace", ""))
        feature_id = "" if pd.isna(group_map.get("feature_id", "")) else str(group_map.get("feature_id", ""))

        scope_items = []
        source_labels: list[str] = []
        if scope_cols:
            for scope_vals, sub in candidates.groupby(scope_cols, sort=False, dropna=False):
                sv = scope_vals if isinstance(scope_vals, tuple) else (scope_vals,)
                label = "|".join(str(v).strip() for v in sv if pd.notna(v) and str(v).strip())
                if label and label not in source_labels:
                    source_labels.append(label)
                scope_items.append(sub)
        else:
            scope_items.append(candidates)

        outcomes = [
            _select_within_scope(sub, identities.loc[sub.index], rank_col, score_col, text_identity_cols)
            for sub in scope_items
        ]
        top_frames = pd.concat([o[5] for o in outcomes], ignore_index=False)
        top_ids = list(dict.fromkeys(identities.loc[top_frames.index].dropna().tolist()))

        chosen = None
        if len(outcomes) == 1:
            status, chosen, _, basis, reason, _ = outcomes[0]
        else:
            all_resolved = all(o[0] == "selected" for o in outcomes)
            if all_resolved:
                winners = pd.concat([o[1] for o in outcomes], ignore_index=False)
                winner_ids = [o[2] for o in outcomes]
                non_null_winner_ids = list(dict.fromkeys(w for w in winner_ids if w is not None))
                if len(non_null_winner_ids) == 1 and all(w is not None for w in winner_ids):
                    status, chosen, basis, reason = "selected", _pick_representative(winners), "structure_identity", ""
                elif (
                    not non_null_winner_ids
                    and text_identity_cols
                    and len(_normalized_text_frame(winners, text_identity_cols).drop_duplicates()) == 1
                ):
                    status, chosen, basis, reason = "selected", _pick_representative(winners), "name_or_class_only", ""
                else:
                    status, chosen, basis, reason = "unresolved", None, "unresolved", "cross_scope_conflict"
            else:
                unresolved_reasons = [o[4] for o in outcomes if o[0] != "selected" and o[4]]
                if "tied_top_score" in unresolved_reasons:
                    reason = "tied_and_cross_scope_conflict"
                else:
                    reason = unresolved_reasons[0] if unresolved_reasons else "unresolved"
                status, chosen, basis = "unresolved", None, "unresolved"

        selected_name = ""
        if status == "selected" and chosen is not None:
            selected_rows.append(chosen)
            if "compound_name" in chosen.columns:
                raw_name = chosen.iloc[0]["compound_name"]
                if pd.notna(raw_name):
                    selected_name = str(raw_name).strip()

        audit_rows.append(
            {
                "feature_namespace": namespace,
                "feature_id": feature_id,
                "sources": "; ".join(source_labels),
                "raw_candidate_count": int(len(candidates)),
                "top_candidate_count": int(len(top_frames)),
                "structure_identities": "; ".join(top_ids),
                "status": status,
                "identity_basis": basis,
                "unresolved_reason": reason,
                "selected_compound_name": selected_name,
            }
        )

    selected_df = pd.concat(selected_rows, ignore_index=True) if selected_rows else df.iloc[0:0].copy()
    audit_df = pd.DataFrame(audit_rows, columns=SEED_AUDIT_COLUMNS)
    return SeedAnnotationResolution(selected=selected_df, audit=audit_df)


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
