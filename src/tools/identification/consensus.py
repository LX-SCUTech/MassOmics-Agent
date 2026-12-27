"""Candidate consensus for module 04.

The single consensus implementation lives in :func:`src.annotation_contracts.
build_annotation_consensus` (owned by the interface author). This module only
re-exports it and adds the additive evidence columns that make the retained data
explicit at the 04 boundary:

* candidates from different tools keep their own score columns (never averaged);
* an MSI field found in an input table is carried through untouched (tool
  agreement never raises or rewrites an evidence level);
* the pre-14-character InChIKey skeleton block is published as a diagnostic so
  callers can see that same-name isomers are *not* merged.

Inputs that lose information are rejected instead of silently folded:

* duplicate column labels from concatenated tables (pandas suffixing both as
  ``Score``) mean a score scale can no longer be attributed to one tool;
* a pre-14 skeleton shared by two different full InChIKeys on one feature with no
  distinct candidate identifier means the candidate rows are indistinguishable
  and MSI/structural evidence cannot be attributed to one candidate.
"""

from collections.abc import Sequence
from typing import Any

import pandas as pd

from src.annotation_contracts import build_annotation_consensus as _build_annotation_consensus


def publish_pathway_candidates(input_dir, output_dir, candidate_csv, *, tool):
    """Publish lossless native candidates with their own input's feature origin.

    Missing provenance stays unavailable; the 05 consumer will require it.
    This does not promote spectral candidates or assign database IDs by name/mass.
    """
    import hashlib
    import json
    from pathlib import Path
    from src.annotation_contracts import normalize_annotations
    from src.measurement_provenance import build_feature_view, load_feature_views, write_feature_views
    from src.table_contracts import normalize_inchikey, read_table

    source = Path(candidate_csv)
    if not source.is_file():
        return
    candidates = normalize_annotations(read_table(source))
    diagnostic_rows = 0
    if "CFM_ID_raw" in candidates:
        diagnostics = candidates.CFM_ID_raw.fillna("").str.match(
            r"^(?:NO_CANDIDATES|NO_RANKED_OUTPUT|TIMEOUT|ERROR)(?:\b|:)")
        diagnostic_rows = int(diagnostics.sum())
        candidates = candidates.loc[~diagnostics].copy()
    views = load_feature_views(input_dir)
    namespaces = {str(v["feature_namespace"]) for v in views if v.get("feature_namespace")}
    if "feature_namespace" in candidates:
        namespaces.update(candidates.feature_namespace.dropna().astype(str).str.strip())
        namespaces.discard("")
    if len(namespaces) > 1:
        raise ValueError("annotation candidates conflict with their own input feature namespace")
    namespace = next(iter(namespaces), None)
    candidates["feature_namespace"] = namespace
    if "tool" not in candidates:
        candidates["tool"] = tool
    if "identity_status" not in candidates:
        candidates["identity_status"] = "putative_candidate"
    existing_key = candidates.get("structure_identity_key", pd.Series(pd.NA, index=candidates.index))
    candidates["structure_identity_key"] = existing_key.map(normalize_inchikey)
    full_keys = [c for c in candidates if str(c).lower().replace("_", "")
                 in {"inchikey", "refinchikey", "identitykey"}]
    for column in full_keys:
        keys = candidates[column].map(normalize_inchikey)
        current = candidates.structure_identity_key
        if (current.notna() & keys.notna() & current.ne(keys)).any():
            raise ValueError("conflicting full structure identifiers in candidate output")
        candidates["structure_identity_key"] = current.fillna(keys)
    smiles_column = next((c for c in candidates if str(c).lower() in {"smiles", "ref_smiles"}), None)
    if smiles_column and candidates[smiles_column].notna().any():
        try:
            from rdkit import Chem
            from rdkit.Chem import inchi
        except ImportError:
            pass  # No installation or invented identity; full keys remain required by 05.
        else:
            def key(value):
                molecule = Chem.MolFromSmiles(str(value)) if pd.notna(value) else None
                return inchi.MolToInchiKey(molecule) if molecule is not None else None
            keys = candidates[smiles_column].map(key)
            current = candidates.structure_identity_key
            conflict = current.notna() & keys.notna() & current.ne(keys)
            candidates["structure_identity_conflict"] = conflict
            candidates["structure_identity_key"] = current.fillna(keys).mask(conflict)
            # Retain original fields as evidence, but prevent a conflicting alias
            # from being treated as a usable identity by downstream coalescing.
            for column in full_keys:
                candidates[f"reported_{column}"] = candidates[column]
                candidates[column] = candidates[column].mask(conflict)
    from src.annotation_contracts import structure_resolution

    grouped = candidates.groupby(["feature_namespace", "feature_id"], dropna=False, sort=False)
    candidates["structure_resolution"] = grouped.structure_identity_key.transform(lambda keys: structure_resolution(keys)[1])
    if tool == "GNPS" and "score" in candidates:
        candidates["spectral_score_rank"] = grouped.score.rank(method="min", ascending=False)
        if "library_path" in candidates:
            candidates["supporting_libraries"] = candidates.groupby(
                ["feature_namespace", "feature_id", "structure_identity_key"], dropna=False
            ).library_path.transform("nunique").where(candidates.structure_identity_key.notna())
    destination = Path(output_dir) / "annotation_candidates.csv"
    candidates.to_csv(destination, index=False)
    audit = {"candidate_source": str(source.resolve()),
             "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
             "n_candidate_rows": len(candidates), "n_diagnostic_rows": diagnostic_rows, "tool": tool,
             "feature_namespace": namespace, "provenance_source": str(input_dir),
             "identity_scope": "putative candidates, no confirmation or automatic name/mass mapping"}
    (Path(output_dir) / "annotation_candidates_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2))
    if namespace:
        write_feature_views(output_dir, [build_feature_view(
            view_id=f"{namespace}:{tool}:candidates", path=str(destination),
            kind="annotation_candidates", feature_ids=candidates.feature_id,
            namespace=namespace, parent_view_ids=[v["view_id"] for v in views if v.get("view_id")],
            extra={"identity_key": "inchikey27"})])

CONSENSUS_SOURCE = "src.annotation_contracts.build_annotation_consensus"

_MSI_COLUMNS = ("msi_level", "msi", "msi_status")
_EXTERNAL_ID_COLUMNS = ("ref_id", "candidate_id", "ref_accession", "accession", "candidate_rank")


def build_annotation_consensus(
    candidates: pd.DataFrame, *, tools: Sequence[str]
) -> dict[str, Any]:
    """Identifier of the delegated existing implementation (not a second algorithm)."""
    return _build_annotation_consensus(candidates, tools=tools)


def _column_key(column: object) -> str:
    return str(column).strip().casefold().replace("_", "").replace(" ", "")


def _value_is_set(value: object) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip() != ""


def _evidence_columns(frame: pd.DataFrame, aliases: tuple[str, ...]) -> list[str]:
    found = []
    for alias in aliases:
        matches = [column for column in frame.columns if _column_key(column) == _column_key(alias)]
        for column in matches:
            if column not in found:
                found.append(column)
        if len(matches) > 1:
            _coalesce_evidence(frame, matches)
    return found


def _coalesce_evidence(frame: pd.DataFrame, columns: list[str]) -> pd.Series:
    merged = pd.Series([None] * len(frame), index=frame.index, dtype=object)
    for column in columns:
        values = frame[column]
        both = merged.map(_value_is_set) & values.map(_value_is_set)
        if (merged[both].map(lambda v: str(v).strip()) !=
                values[both].map(lambda v: str(v).strip())).any():
            raise ValueError(f"contradictory evidence aliases: {columns}")
        merged = merged.where(merged.map(_value_is_set), values)
    return merged


def _msi_column(frame: pd.DataFrame) -> str | None:
    found = _evidence_columns(frame, _MSI_COLUMNS)
    return found[0] if found else None


def _external_identifiers(frame: pd.DataFrame, index: pd.Index) -> pd.Series:
    found = _evidence_columns(frame, _EXTERNAL_ID_COLUMNS)
    identifiers = pd.Series([""] * len(index), index=index, dtype=object)
    for column in found:
        values = frame[column].reindex(index).map(
            lambda value: "" if not _value_is_set(value) else str(value).strip()
        )
        identifiers = identifiers.where(identifiers.ne(""), values)
    return identifiers


def _skeleton_conflicts(candidates: pd.DataFrame, key: pd.Series,
                        identifiers: pd.Series) -> list[dict[str, Any]]:
    work = pd.DataFrame({
        "feature_namespace": candidates["feature_namespace"],
        "feature_id": candidates["feature_id"],
        "tool": candidates["tool"],
        "structure_identity_key": key,
        "candidate_identifier": identifiers,
    })
    work = work.loc[work["structure_identity_key"].notna()]
    work = work.assign(skeleton=work["structure_identity_key"].str.slice(0, 14))
    conflicts = []
    for (namespace, feature_id, skeleton), group in work.groupby(
        ["feature_namespace", "feature_id", "skeleton"], sort=False, dropna=False
    ):
        identities = sorted(set(group["structure_identity_key"]))
        if len(identities) < 2:
            continue
        if group["candidate_identifier"].ne("").all() and \
                group["candidate_identifier"].is_unique:
            continue
        conflicts.append({
            "feature_namespace": namespace,
            "feature_id": feature_id,
            "skeleton": skeleton,
            "identities": identities,
            "tools": sorted(set(group["tool"])),
            "reason": "pre14_skeleton_shared_without_distinct_candidate_identifier",
        })
    return conflicts


def _skeleton_diagnostics(candidates: pd.DataFrame, key: pd.Series) -> pd.DataFrame:
    work = pd.DataFrame({
        "feature_namespace": candidates["feature_namespace"],
        "feature_id": candidates["feature_id"],
        "structure_identity_key": key,
    }).loc[key.notna()].assign(
        skeleton=lambda frame: frame["structure_identity_key"].str.slice(0, 14)
    )
    rows = []
    for (namespace, feature_id, skeleton), group in work.groupby(
        ["feature_namespace", "feature_id", "skeleton"], sort=False
    ):
        identities = sorted(set(group["structure_identity_key"]))
        rows.append({
            "feature_namespace": namespace,
            "feature_id": feature_id,
            "skeleton": skeleton,
            "identity_count": len(identities),
            "distinct_isomers": len(identities) > 1,
        })
    return pd.DataFrame(
        rows, columns=["feature_namespace", "feature_id", "skeleton", "identity_count", "distinct_isomers"]
    )


def build_candidate_consensus_evidence(
    candidates: pd.DataFrame, *, tools: Sequence[str]
) -> dict[str, Any]:
    """Delegate to :func:`build_annotation_consensus` and append explicit evidence.

    Returns the unchanged dict from the existing implementation plus:

    ``msi_level``
        Input MSI level column carried through per candidate row (``None`` when the
        input has none); never derived from tool agreement.
    ``tool_agreement``
        Per feature ``agreement``/``conflict`` status copied unchanged from the
        existing implementation, with ``msi_changed_by_agreement`` always ``False``
        (the existing function only exports these two statuses).
    ``identity_diagnostics``
        Pre-14 InChIKey skeleton groups, marking same-skeleton isomers.
    ``skeleton_conflicts``
        Same-skeleton, different-InChIKey candidates on one feature that carry no
        distinct candidate identifier.
    """
    if not isinstance(candidates, pd.DataFrame):
        raise TypeError("candidates must be a pandas DataFrame")
    duplicated = {str(column) for column, repeated in
                  zip(candidates.columns, candidates.columns.duplicated()) if repeated}
    if duplicated:
        raise ValueError(
            "candidate table has duplicate columns, so scores cannot be attributed to "
            f"a tool: {sorted(duplicated)}; keep each tool's score column distinct"
        )
    msi_columns = _evidence_columns(candidates, _MSI_COLUMNS)

    result = _build_annotation_consensus(candidates, tools=tools)
    long = result["candidates_long"]
    key = long["structure_identity_key"]
    identifiers = _external_identifiers(long, long.index)

    result["msi_level"] = (
        [None if not _value_is_set(value) else value
         for value in _coalesce_evidence(long, msi_columns)]
        if msi_columns else None
    )

    agreement = result["agreements"].copy()
    conflict = result["conflicts"].copy()
    agreement["tool_agreement"] = "agreement"
    conflict["tool_agreement"] = "conflict"
    tool_agreement = pd.concat([agreement, conflict], ignore_index=True, sort=False)
    tool_agreement["msi_changed_by_agreement"] = False
    result["tool_agreement"] = tool_agreement

    result["identity_diagnostics"] = _skeleton_diagnostics(long, key)
    result["skeleton_conflicts"] = _skeleton_conflicts(long, key, identifiers)
    return result
