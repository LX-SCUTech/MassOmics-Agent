"""Source-bound annotation evidence; input labels are not identification results."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def _path(value, root):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value)
    return path if path.is_absolute() else root / path if root else None


def _ids(frame):
    column = next((c for c in frame.columns if str(c).casefold() in {"feature_id", "feature", "id"}), None)
    if column is None:
        raise ValueError("annotation identity column unavailable")
    ids = frame[column].astype(str).str.strip()
    if ids.eq("").any():
        raise ValueError("empty annotation feature identity")
    return ids


def annotation_evidence(audit: dict, data_dir=None, *, feature_namespace=None) -> dict:
    """Validate only the explicitly referenced asset and the current saved selection.

    A directly supplied annotation view needs explicit candidate counts. Chemical
    names alone cannot turn an author-labelled matrix into a candidate result.
    """
    import pandas as pd
    import numpy as np

    root = Path(data_dir) if data_dir else None
    result = {"status": "unavailable", "source": None, "source_sha256": None,
              "evidence_level": "unknown", "candidate_features": None, "candidate_rows": None,
              "reason": "annotation evidence not provided"}
    file_status = audit.get("annotation_file_status")
    if (audit.get("annotation_evidence_status") == "unavailable" or
            file_status in {"missing", "missing_allowed", "annotation_file_missing"}):
        return result
    source = _path(audit.get("annotation_file"), root)
    provided_view = source is None and not file_status and root is not None
    if provided_view:
        source = root / "feature_annotations.csv"
    if source is None or not source.is_file():
        return result
    result["source"] = str(source.resolve())
    try:
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        result["source_sha256"] = digest
        expected = audit.get("annotation_source_sha256")
        if expected and expected != digest:
            return {**result, "status": "conflict", "reason": "annotation source hash changed"}
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
        ids = _ids(frame)
        score = next((c for c in frame if "score" in str(c).casefold()), None)
        counted_view = score is None and "candidate_count" in frame
        if (provided_view and not counted_view) or (not provided_view and score is None and not counted_view):
            return {**result, "reason": "provided names are labels, not candidate evidence"}
        if score is not None:
            names = {str(c).casefold() for c in frame}
            if not names & {"match", "compound_name", "ref_smiles", "smiles"}:
                return {**result, "reason": "scored result lacks candidate identity fields"}
            scores = pd.to_numeric(frame[score], errors="coerce")
            if not np.isfinite(scores).all():
                raise ValueError("candidate scores must be finite")
        selection = _path(audit.get("selection_file"), root)
        abundance = root / "annotated_abundance.csv" if root else None
        scoped = None
        if selection and selection.is_file():
            scoped = pd.read_csv(selection, dtype=str, keep_default_na=False)
        elif abundance and abundance.is_file():
            scoped = pd.read_csv(abundance, dtype=str, keep_default_na=False)
        elif provided_view:
            scoped = frame
        if scoped is None:
            return {**result, "reason": "annotation selection identities unavailable"}
        selected_ids = set(_ids(scoped))
        if feature_namespace is None and selection is not None:
            provenance = input_label_provenance(selection.parent, audit)
            if provenance.get("status") == "conflict":
                return {**result, "status": "conflict", "reason": "selection identities conflict with producer"}
            feature_namespace = provenance.get("feature_namespace")
        if "feature_namespace" in scoped:
            spaces = set(scoped["feature_namespace"]) - {""}
            if len(spaces) > 1 or (feature_namespace and spaces and spaces != {feature_namespace}):
                return {**result, "status": "conflict", "reason": "selection namespace conflict"}
            feature_namespace = feature_namespace or next(iter(spaces), None)
        selected = frame.loc[ids.isin(selected_ids)].copy()
        if "feature_namespace" in selected:
            spaces = set(selected["feature_namespace"]) - {""}
            if len(spaces) > 1 or (feature_namespace and spaces and spaces != {feature_namespace}):
                return {**result, "status": "conflict", "reason": "annotation namespace conflict"}
        if counted_view:
            if _ids(selected).duplicated().any():
                return {**result, "status": "conflict", "reason": "duplicate provided annotation identities"}
            counts = pd.to_numeric(selected["candidate_count"], errors="coerce")
            if not np.isfinite(counts).all() or (counts < 0).any() or (counts % 1 != 0).any():
                raise ValueError("candidate counts must be finite nonnegative integers")
            candidate_rows = int(counts.sum())
            candidate_features = int(counts.gt(0).sum())
        else:
            # The explicitly provided library-result file owns candidate rows;
            # do not count unrelated features or names in a statistical matrix.
            candidate_rows, candidate_features = len(selected), _ids(selected).nunique()
        result.update(status="observed", evidence_level="candidate", candidate_features=int(candidate_features),
                      candidate_rows=int(candidate_rows), reason="provided candidate evidence",
                      origin="provided_annotation_view" if provided_view else "referenced_annotation_result",
                      feature_namespace=feature_namespace)
        if "candidate_structure_id" in selected:
            structures = set(selected["candidate_structure_id"]) - {""}
            result["unique_candidate_structures"] = len(structures)
            result["structure_count_basis"] = "declared InChIKey/SMILES; not confirmed metabolites"
        if isinstance(audit.get("annotation_sources"), dict):
            result["source_evidence"] = audit["annotation_sources"]
    except (OSError, ValueError, TypeError) as exc:
        result.update(status="invalid", reason=str(exc))
    return result


def input_label_provenance(producer_dir, audit: dict) -> dict:
    """Read declared label provenance from the exact statistical producer only."""
    import pandas as pd

    unknown = {"status": "unknown"}
    if producer_dir is None:
        return unknown
    root = Path(producer_dir)
    source = root / "_provenance/feature_views.json"
    try:
        views = json.loads(source.read_text(encoding="utf-8")).get("views", [])
        candidates = [v for v in views if v.get("kind") == "statistics_input"]
        if len(candidates) != 1:
            return unknown
        view = candidates[0]
        selected = _path(audit.get("selection_file"), root)
        if selected and selected.is_file():
            ids = set(_ids(pd.read_csv(selected, dtype=str, keep_default_na=False)))
            if not ids <= set(map(str, view.get("feature_ids") or [])):
                return {"status": "conflict"}
        entity = view.get("feature_entity") or {}
        if entity.get("source") != "declared":
            return {**unknown, "feature_namespace": view.get("feature_namespace")}
        return {"status": "declared", "source": str(source.resolve()),
                "feature_namespace": view.get("feature_namespace"), "entity_type": entity.get("type"),
                "evidence_ref": entity.get("evidence_ref") or "unknown"}
    except (OSError, ValueError, TypeError):
        return unknown
