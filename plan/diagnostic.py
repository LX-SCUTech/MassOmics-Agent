"""Structured, observation-only scientific diagnostics shared by A/B/C.

The diagnostic records measurable facts about the artifacts declared by the *current*
run manifest.  It deliberately:

- never imputes a missing value, never re-runs a statistical/clustering step and never
  selects an analysis method;
- treats the ``artifacts`` argument as an explicit list of files; it never walks
  historical output directories and never picks an arbitrary "latest" file;
- keeps every fact scoped to one artifact (``source``), so a preprocessing, statistics
  or annotation table cannot silently be merged into one number;
- marks each fact ``observed`` / ``unavailable`` / ``failed`` and stores ``None`` for
  anything that was not actually measured.

Reused contracts: ``src.table_contracts`` (``read_table``, ``normalize_feature_table``,
``sample_name``) for peak tables and ``agent_b.artifact_bridge.inspect_metadata_design``
for the metadata roles (QC/blank/pool/solvent are excluded from biological groups).
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


from src.table_contracts import (
    FEATURE_ALIASES,
    column_key,
    normalize_feature_table,
    read_table,
    sample_name,
)


def changed_scientific_parameters(before: Mapping, after: Mapping) -> set[str]:
    """Compare scientific fields across direct and nested frontdoor arguments.

    ``parameters`` is a transport envelope. Reasons must name each changed
    scientific field inside it, including fields removed from the new request.
    """
    missing = object()

    def changes(old, new, prefix=""):
        if isinstance(old, Mapping) or isinstance(new, Mapping):
            old_fields = old if isinstance(old, Mapping) else {}
            new_fields = new if isinstance(new, Mapping) else {}
            result = set()
            for name in old_fields.keys() | new_fields.keys():
                path = prefix if name == "parameters" and not prefix else (
                    f"{prefix}.{name}" if prefix else str(name))
                result.update(changes(old_fields.get(name, missing),
                                      new_fields.get(name, missing), path))
            return result
        if old == new or prefix.rsplit(".", 1)[-1] in {"n_cores", "threads", "parallel"}:
            return set()
        return {prefix}

    return changes(before, after)


SCHEMA_VERSION = 1

_CONTROL_ROLES = frozenset({"qc", "quality control", "pool", "blank", "solvent"})
_EMPTY_TOKENS = frozenset({"", "na", "n/a", "nan", "none", "null", "missing", "-"})
_ANNOTATION_NAME_HINTS = (
    "annotation", "library_match", "deepmass", "sirius", "kegg", "cfm_id",
    "csu_ms2", "spectral_annotation", "ms2_annotation",
)
_FEATURE_TABLE_HINTS = (
    "feature_table", "peak_table", "all_peaks", "all_peak_table",
    "peak_alignment", "feature_filtering", "missing_value_imputation", "redundant_feature",
    "camera", "mzannotation", "xcms",
)
_CANDIDATE_COLUMNS = frozenset({
    "compound_name", "compound", "name", "match", "title", "candidate", "candidate_name",
    "annotation", "library", "compoundname",
})
_ANNOTATION_ID_COLUMNS = frozenset({
    "smiles", "canonicalsmiles", "ref_smiles", "inchikey", "ref_inchikey", "formula",
    "molecularformula", "ref_formula", "kegg_id", "keggid", "hmdb_id", "hmdbid",
    "chebi_id", "chebiid", "biocyc_id", "metacyc_id", "pubchem", "cas",
})
_ANNOTATION_COUNT_COLUMNS = frozenset({
    "n_annotations", "num_annotations", "n_candidates", "candidate_count", "n_matches",
})
_VARIANCE_KEYS = frozenset({
    "explained_variance", "variance", "variance_explained", "proportion_variance",
    "prop_var", "eig", "eigenvalue", "eigenvalues", "percent_variance", "percent_var",
    "explained_var",
})
_DISTANCE_KEYS = frozenset({
    "distance", "dist", "height", "merge_height", "cophenetic", "linkage_distance",
})
_PC_PATTERN = re.compile(r"^pc[_-]?\d+$")
_TABLE_SUFFIXES = frozenset({".csv", ".tsv", ".txt"})

_MATRIX_FAILED_KEYS = (
    ("n_features", "features", "feature×sample matrix"),
    ("n_samples", "samples", "feature×sample matrix"),
    ("missing_count", "cells", "feature×sample matrix"),
    ("missing_fraction", "fraction", "feature×sample matrix"),
    ("zero_count", "cells", "feature×sample matrix"),
    ("zero_fraction", "fraction", "feature×sample matrix"),
    ("nonfinite_count", "cells", "feature×sample matrix"),
    ("sample_coverage", "fraction", "feature×sample matrix vs metadata"),
    ("feature_to_sample_ratio", "features per sample", "feature×sample matrix"),
    ("min_group_n", "samples", "biological groups"),
    ("supervised_ready", "boolean", "biological groups"),
    ("qc_rsd", "ratio", "features × QC samples"),
    ("blank_intensity_ratio", "ratio", "features × blank vs biological samples"),
)
_MATRIX_ABSENT_KEYS = (
    ("missing_count", "cells", "feature×sample matrix"),
    ("missing_fraction", "fraction", "feature×sample matrix"),
    ("zero_count", "cells", "feature×sample matrix"),
    ("zero_fraction", "fraction", "feature×sample matrix"),
    ("nonfinite_count", "cells", "feature×sample matrix"),
)

_QUALITY_KEYS = (
    "raw_nonfinite_count", "nonfinite_count", "missing_count", "missing_fraction",
    "all_missing_feature_count", "duplicate_profile_feature_count",
    "zero_count", "zero_fraction", "qc_sample_count", "qc_rsd",
    "qc_no_finite_feature_count", "qc_constant_finite_feature_count",
    "blank_sample_count", "blank_intensity_ratio",
)
_READINESS_KEYS = (
    "n_features", "n_samples", "feature_to_sample_ratio", "sample_coverage",
    "min_group_n", "supervised_ready",
)


# ---------------------------------------------------------------------------
# fact primitives
# ---------------------------------------------------------------------------
def _fact(value: Any = None, *, status: str = "observed", source: str = "", method: str = "",
          unit: str = "", scope: str = "", error: str = "") -> dict[str, Any]:
    fact = {"value": value, "status": status, "source": source, "method": method,
            "unit": unit, "scope": scope}
    if error:
        fact["error"] = error
    return fact


def _observed(value: Any, *, source: str = "", method: str = "", unit: str = "",
              scope: str = "") -> dict[str, Any]:
    return _fact(value, status="observed", source=source, method=method, unit=unit, scope=scope)


def _unavailable(*, source: str = "", method: str = "", unit: str = "", scope: str = "",
                 reason: str = "") -> dict[str, Any]:
    return _fact(None, status="unavailable", source=source, method=method, unit=unit,
                 scope=scope, error=reason)


def _failed(*, source: str = "", method: str = "", unit: str = "", scope: str = "",
            reason: str = "") -> dict[str, Any]:
    return _fact(None, status="failed", source=source, method=method, unit=unit,
                 scope=scope, error=reason)


def _state_fact(state: str, value: Any, *, source: str = "", method: str = "", unit: str = "",
                scope: str = "", reason: str = "") -> dict[str, Any]:
    if state == "observed":
        return _observed(value, source=source, method=method, unit=unit, scope=scope)
    if state == "failed":
        return _failed(source=source, method=method, unit=unit, scope=scope, reason=reason)
    return _unavailable(source=source, method=method, unit=unit, scope=scope, reason=reason)


def _safe_ratio(numerator: int | float | None, denominator: int | float | None) -> float | None:
    if not denominator:
        return None
    return float(numerator) / float(denominator)


def _distribution(values: Any, *, source: str, method: str, unit: str, scope: str,
                  reason: str) -> dict[str, Any]:
    array = np.asarray([float(v) for v in values if v is not None and np.isfinite(v)], dtype=float)
    if array.size == 0:
        return _unavailable(source=source, method=method, unit=unit, scope=scope, reason=reason)
    return _observed({
        "count": int(array.size),
        "min": float(np.min(array)),
        "p25": float(np.percentile(array, 25.0)),
        "median": float(np.median(array)),
        "p75": float(np.percentile(array, 75.0)),
        "max": float(np.max(array)),
    }, source=source, method=method, unit=unit, scope=scope)


def _is_present(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() not in _EMPTY_TOKENS


def _count_nonfinite(frame: pd.DataFrame) -> int:
    total = 0
    for column in frame.columns:
        numeric = pd.to_numeric(frame[column], errors="coerce")
        array = np.asarray(numeric, dtype=float)
        total += int(np.isinf(array).sum())
    return total


def _rsd_values(matrix: pd.DataFrame, columns: list[str]) -> list[float]:
    """Per-feature RSD over the declared sample scope.

    Uses a positive finite mean and ``ddof=1``; rows with fewer than two finite values
    are skipped instead of being imputed.
    """
    result: list[float] = []
    for row in matrix[columns].to_numpy(dtype=float):
        finite = row[np.isfinite(row)]
        if finite.size < 2:
            continue
        mean = float(np.mean(finite))
        if not np.isfinite(mean) or mean <= 0:
            continue
        std = float(np.std(finite, ddof=1))
        if not np.isfinite(std):
            continue
        result.append(std / mean)
    return result


def _blank_ratio_values(matrix: pd.DataFrame, blank_columns: list[str],
                        biological_columns: list[str]) -> list[float]:
    """Per-feature blank/biological mean ratio; no pollution label is attached."""
    blanks = matrix[blank_columns].to_numpy(dtype=float)
    biological = matrix[biological_columns].to_numpy(dtype=float)
    result: list[float] = []
    for blank_row, biological_row in zip(blanks, biological):
        blank_finite = blank_row[np.isfinite(blank_row)]
        biological_finite = biological_row[np.isfinite(biological_row)]
        if blank_finite.size == 0 or biological_finite.size == 0:
            continue
        blank_mean = float(np.mean(blank_finite))
        biological_mean = float(np.mean(biological_finite))
        if not (np.isfinite(blank_mean) and np.isfinite(biological_mean)):
            continue
        if biological_mean <= 0:
            continue
        result.append(blank_mean / biological_mean)
    return result


# ---------------------------------------------------------------------------
# artifact listing / classification
# ---------------------------------------------------------------------------
def _artifact_paths(artifacts: Any) -> list[Path]:
    paths: list[Path] = []
    seen: set[str] = set()
    for item in artifacts or []:
        value: Any = None
        if isinstance(item, Mapping):
            for key in ("path", "file", "file_path", "output_path", "artifact"):
                if item.get(key):
                    value = item[key]
                    break
        elif item is not None:
            value = item
        if value is None:
            continue
        path = Path(str(value))
        key = str(path)
        if key not in seen:
            seen.add(key)
            paths.append(path)
    return paths


def _name_hint(name: str) -> str | None:
    lowered = name.lower()
    if any(hint in lowered for hint in _ANNOTATION_NAME_HINTS):
        return "annotation"
    if "pca" in lowered:
        return "pca"
    if any(hint in lowered for hint in ("hca", "dendrogram", "hclust")):
        return "hca"
    return None


def _looks_like_feature_table_name(name: str) -> bool:
    lowered = name.lower()
    return any(hint in lowered for hint in _FEATURE_TABLE_HINTS)


# ---------------------------------------------------------------------------
# metadata
# ---------------------------------------------------------------------------
def _metadata_design(metadata_csv: str) -> dict[str, Any]:
    if not metadata_csv:
        return {"note": "metadata_csv not provided"}
    try:
        from agent_b.artifact_bridge import inspect_metadata_design
    except Exception as exc:  # pragma: no cover - import guard only
        return {"note": f"inspect_metadata_design unavailable: {type(exc).__name__}: {exc}"}
    try:
        return inspect_metadata_design(str(metadata_csv))
    except Exception as exc:  # pragma: no cover - defensive
        return {"note": f"inspect_metadata_design failed: {type(exc).__name__}: {exc}"}


def _sample_role_index(metadata_csv: str) -> tuple[dict[str, str], str]:
    """Row-level ``sample -> role`` mapping with the same rules as inspect_metadata_design."""
    if not metadata_csv:
        return {}, "metadata_csv not provided"
    path = Path(str(metadata_csv))
    if not path.is_file():
        return {}, "metadata file not found"
    try:
        frame = read_table(path)
    except (OSError, ValueError, TypeError) as exc:
        return {}, f"{type(exc).__name__}: {exc}"
    keys = {str(c).strip().lower(): c for c in frame.columns}
    if "sample" not in keys or "group" not in keys:
        # inspect_metadata_design requires both Sample and Group; without them the
        # design is failed and its roles must not be used for QC/blank detection.
        return {}, "metadata is missing a Sample or Group column"
    role_column = next((keys[c] for c in ("sampletype", "sample_type", "role", "type") if c in keys), None)
    if role_column is None:
        return {}, "explicit metadata roles unavailable; Group or file name is not a role"
    roles = (frame[role_column].astype(str).str.strip().str.lower()
             if role_column else pd.Series("sample", index=frame.index))
    roles = roles.replace({"quality control": "qc", "quality_control": "qc", "pool": "qc",
                           "biological": "sample", "biological sample": "sample", "study sample": "sample",
                           "solvent": "blank", "background": "blank"})
    if "is_qc" in keys:
        qc = frame[keys["is_qc"]].astype(str).str.lower().isin({"true", "1", "yes", "t"})
        roles = roles.mask(qc, "qc")
    index: dict[str, str] = {}
    for sample, role in zip(frame[keys["sample"]], roles):
        index[sample_name(sample)] = str(role)
    return index, ""


# ---------------------------------------------------------------------------
# per-artifact records
# ---------------------------------------------------------------------------
def _add_sample_coverage(facts: dict[str, Any], source: str, samples: list[str],
                         role_index: Mapping[str, str]) -> None:
    if not role_index:
        facts["sample_coverage"] = _unavailable(
            source=source,
            method="match normalized sample columns to metadata samples via sample_name",
            unit="fraction", scope="feature×sample matrix vs metadata",
            reason="metadata sample roles unavailable")
        return
    metadata_names = set(role_index)
    matrix_names = {sample_name(s) for s in samples}
    matched = matrix_names & metadata_names
    facts["sample_coverage"] = _observed(
        {
            "matrix_samples": len(matrix_names),
            "metadata_samples": len(metadata_names),
            "matched_samples": len(matched),
            "fraction": _safe_ratio(len(matched), len(metadata_names)),
            "unmatched_matrix_samples": sorted(matrix_names - metadata_names),
            "metadata_samples_absent_from_matrix": sorted(metadata_names - matrix_names),
        },
        source=source,
        method="match normalized sample columns to metadata rows via sample_name; "
               "denominator = metadata sample rows",
        unit="fraction", scope="feature×sample matrix vs metadata")


def _add_qc_blank(facts: dict[str, Any], source: str, matrix: pd.DataFrame | None,
                  samples: list[str], role_index: Mapping[str, str]) -> None:
    qc_columns = [s for s in samples if role_index.get(sample_name(s)) == "qc"]
    blank_columns = [s for s in samples if role_index.get(sample_name(s)) == "blank"]
    biological_columns = [
        s for s in samples
        if sample_name(s) in role_index and role_index[sample_name(s)] not in _CONTROL_ROLES
    ]
    if not role_index:
        reason = "metadata sample roles unavailable"
        facts["qc_sample_count"] = _unavailable(
            source=source, method="count matrix columns whose metadata role is qc",
            unit="samples", scope="feature×sample matrix", reason=reason)
        facts["blank_sample_count"] = _unavailable(
            source=source, method="count matrix columns whose metadata role is blank",
            unit="samples", scope="feature×sample matrix", reason=reason)
    else:
        facts["qc_sample_count"] = _observed(
            len(qc_columns), source=source,
            method="count matrix columns whose metadata role is qc",
            unit="samples", scope="feature×sample matrix")
        facts["blank_sample_count"] = _observed(
            len(blank_columns), source=source,
            method="count matrix columns whose metadata role is blank",
            unit="samples", scope="feature×sample matrix")

    if matrix is not None and len(qc_columns) >= 2:
        qc_values = matrix[qc_columns].to_numpy(dtype=float)
        finite = np.isfinite(qc_values)
        for key, count, method in (
            ("qc_no_finite_feature_count", int((~finite.any(axis=1)).sum()),
             "count feature rows with no finite QC intensity before any new imputation"),
            ("qc_constant_finite_feature_count",
             int((finite.all(axis=1) & (np.ptp(qc_values, axis=1) == 0)).sum()),
             "count feature rows with all QC intensities finite and exactly constant"),
        ):
            facts[key] = _observed(count, source=source, method=method,
                                   unit="features", scope="current saved matrix × QC columns; finite is not extraction-state evidence")
        facts["qc_rsd"] = _distribution(
            _rsd_values(matrix, qc_columns), source=source,
            method="per-feature RSD = std(ddof=1)/mean over matched QC samples; "
                   "features require >=2 finite QC values and a positive finite mean",
            unit="ratio", scope="features × QC samples",
            reason="no feature had >=2 finite QC values with a positive finite mean")
    else:
        for key in ("qc_no_finite_feature_count", "qc_constant_finite_feature_count"):
            facts[key] = _unavailable(
                source=source, method="QC response training-domain inspection",
                unit="features", scope="current saved matrix × QC columns",
                reason=f"requires a matrix and >=2 matched QC samples, found {len(qc_columns)}")
        facts["qc_rsd"] = _unavailable(
            source=source,
            method="per-feature RSD = std(ddof=1)/mean over matched QC samples",
            unit="ratio", scope="features × QC samples",
            reason=f"requires >=2 matched QC samples, found {len(qc_columns)}")

    if matrix is not None and blank_columns and biological_columns:
        facts["blank_intensity_ratio"] = _distribution(
            _blank_ratio_values(matrix, blank_columns, biological_columns), source=source,
            method="per-feature mean(blank)/mean(biological) over matched blank and "
                   "non-control samples; requires a positive finite biological mean; "
                   "reported as a ratio only, no pollution label",
            unit="ratio", scope="features × blank vs biological samples",
            reason="no feature had both a finite blank mean and a positive finite biological mean")
    else:
        facts["blank_intensity_ratio"] = _unavailable(
            source=source,
            method="per-feature mean(blank)/mean(biological) over matched samples",
            unit="ratio", scope="features × blank vs biological samples",
            reason="requires >=1 blank and >=1 biological matched sample, "
                   f"found blank={len(blank_columns)} biological={len(biological_columns)}")


def _add_readiness(facts: dict[str, Any], source: str, n_features: int, n_samples: int,
                   groups: Mapping[str, int], metadata_source: str) -> None:
    if n_samples:
        facts["feature_to_sample_ratio"] = _observed(
            n_features / n_samples, source=source,
            method="normalized feature count / sample column count",
            unit="features per sample", scope="feature×sample matrix")
    else:
        facts["feature_to_sample_ratio"] = _unavailable(
            source=source, method="normalized feature count / sample column count",
            unit="features per sample", scope="feature×sample matrix",
            reason="artifact has no sample columns")
    if groups:
        min_n = min(int(v) for v in groups.values())
        facts["min_group_n"] = _observed(
            min_n, source=metadata_source,
            method="minimum biological group n from inspect_metadata_design "
                   "(QC/blank/pool/solvent excluded)",
            unit="samples", scope="biological groups")
        facts["supervised_ready"] = _observed(
            min_n >= 2, source=metadata_source,
            method="readiness fact only: minimum biological group n >= 2; no model is fitted here",
            unit="boolean", scope="biological groups")
    else:
        reason = "no biological group counts available from metadata"
        facts["min_group_n"] = _unavailable(
            source=metadata_source, method="minimum biological group n from metadata",
            unit="samples", scope="biological groups", reason=reason)
        facts["supervised_ready"] = _unavailable(
            source=metadata_source, method="minimum biological group n >= 2",
            unit="boolean", scope="biological groups", reason=reason)


def _manifest_matrix_schema(views: list[Mapping[str, Any]], raw: pd.DataFrame) -> dict[str, Any]:
    """Bind canonical producer axes, without guessing sample/feature roles."""
    view = views[0]
    identity = ("feature_ids", "sample_ids", "feature_namespace", "quantity", "intensity_scale", "feature_entity")
    if any(any(other.get(key) != view.get(key) for key in identity) for other in views[1:]):
        return {"_diagnostic_error": "conflicting manifest measurement identities for one matrix path"}
    features, samples = view.get("feature_ids"), view.get("sample_ids")
    if not isinstance(features, list) or not features or not isinstance(samples, list) or not samples:
        return {"_diagnostic_error": "manifest measurement view lacks explicit feature_ids/sample_ids"}
    if not all(isinstance(value, str) and value.strip() for value in [*features, *samples]):
        return {"_diagnostic_error": "manifest measurement identities must be nonempty textual IDs"}
    if len(set(features)) != len(features) or len(set(samples)) != len(samples):
        return {"_diagnostic_error": "manifest measurement view has duplicate feature_ids/sample_ids"}
    # A statistics_input view stores normalized IDs, not the original CSV header.
    # XCMS's ordinary coordinate peak table remains a peak table: validate its
    # existing normalization contract and the view's exact identities together.
    fields = {column_key(column) for column in raw}
    coordinate_peak = all(fields.intersection(column_key(alias) for alias in FEATURE_ALIASES[key])
                          for key in ("mz", "rt_med"))
    if coordinate_peak:
        try:
            frame, actual_samples = normalize_feature_table(raw, require_samples=True)
            if set(frame.feature_id.astype(str)) != set(features) or set(actual_samples) != set(samples):
                raise ValueError("manifest feature/sample identities do not match the coordinate peak table")
        except (ValueError, KeyError, TypeError) as exc:
            return {"_diagnostic_error": str(exc)}
        return {}
    coordinates = {key: field for key, field in (("mz", "mz"), ("rt", "rt_med")) if field in raw}
    if coordinates:
        coordinates["rt_unit"] = "seconds"
    return {"schema_version": 1, "orientation": "feature_by_sample", "feature_id_column": "feature_id",
            "sample_columns": samples, "metadata_columns": [], "coordinates": coordinates or None,
            "feature_roles": {str(feature): "measurement" for feature in features},
            "provenance": {key: view[key] for key in ("quantity", "intensity_scale", "feature_entity") if key in view}}


def _is_statistics_table(raw: pd.DataFrame) -> bool:
    fields = {column_key(column) for column in raw}
    metrics = {"vip", "pvalue", "p_value", "pval", "padj", "p.adjust", "fdr", "statistic", "log2fc", "logfc", "log2foldchange", "foldchange", "fold_change", "fc"}
    identity = {column_key(alias) for alias in FEATURE_ALIASES["feature_id"]}
    allowed = identity | metrics | {"significant", "selected", "neglog10p", "loadingp1", "loading_p1", "pcorr", "mz", "rt", "rtmed", "rt_med"}
    return bool(fields & identity) and bool(fields & metrics) and fields <= allowed


def _diagnostic_matrix(path: Path, raw: pd.DataFrame, quantitative: bool):
    if quantitative:
        from src.quantitative_matrix import resolve_quantitative_matrix
        schema = quantitative if isinstance(quantitative, Mapping) else None
        if schema and schema.get("_diagnostic_error"):
            raise ValueError(schema["_diagnostic_error"])
        frame, samples, details = resolve_quantitative_matrix(path, matrix_schema=schema)
        if schema and set(frame.feature_id) != set(schema["feature_roles"]):
            raise ValueError("manifest feature IDs do not match the declared measurement matrix")
        return frame, samples, details
    frame, samples = normalize_feature_table(raw, require_samples=False)
    return frame, samples, {}


def _quantitative_mapping(path: Path, raw: pd.DataFrame, declared: set[str], data_path: str) -> bool:
    """Use explicit mapping identity, never infer axes from numeric columns."""
    from src.quantitative_matrix import SCHEMA_FILE
    sidecar = path.parent / SCHEMA_FILE
    if not sidecar.is_file():
        return False
    if (str(path.resolve()) in declared or path.name in {
            "feature_table.csv", "feature_table_filtered_imputed.csv"}
            or (data_path and path.resolve() == Path(data_path).resolve())):
        return True
    try:
        schema = json.loads(sidecar.read_text(encoding="utf-8-sig"))
        axes = ([schema.get("sample_id_column"), *schema.get("feature_columns", [])]
                if schema.get("orientation") == "sample_by_feature" else
                [schema.get("feature_id_column"), *schema.get("sample_columns", [])])
        coordinates = schema.get("coordinates") or {}
        expected = {*axes, *schema.get("metadata_columns", []),
                    *[coordinates[key] for key in ("mz", "rt") if coordinates.get(key)]}
        return set(raw.columns) == expected
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _manifest_bindings(manifest: Any) -> list[dict[str, Any]]:
    if not isinstance(manifest, Mapping):
        return []
    return [{key: record.get(key) for key in ("logical_name", "output_dir", "files",
                                             "producer_stage", "tool_name", "feature_views", "status", "success")}
            for record in manifest.get("artifacts", []) if isinstance(record, Mapping)]


def _feature_table_record(path: Path, raw: pd.DataFrame, role_index: Mapping[str, str],
                          groups: Mapping[str, int], metadata_source: str,
                          *, quantitative: bool = False) -> dict[str, Any]:
    source = str(path)
    facts: dict[str, Any] = {
        "n_rows": _observed(len(raw), source=source, method="read_table row count",
                            unit="rows", scope="artifact"),
        "n_columns": _observed(len(raw.columns), source=source, method="read_table column count",
                               unit="columns", scope="artifact"),
        "raw_nonfinite_count": _observed(
            _count_nonfinite(raw), source=source,
            method="count +/-inf cells after numeric coercion of every raw column",
            unit="cells", scope="raw artifact"),
    }
    record = {"source": source, "role": "quantitative_matrix" if quantitative else "feature_table", "status": "observed", "error": "",
              "facts": facts}
    try:
        frame, samples, details = _diagnostic_matrix(path, raw, quantitative)
        if quantitative:
            record["role"] = "quantitative_matrix"
            facts["matrix_contract"] = _observed(
                {"feature_ids": frame.feature_id.tolist(),
                 "feature_namespace": details["feature_namespace"],
                 "feature_entity": details["feature_entity"],
                 "quantity": details["quantity"], "intensity_scale": details["intensity_scale"],
                 "coordinate_availability": details["coordinate_availability"],
                 "internal_standard_ids": details["internal_standard_ids"],
                 "feature_roles": details["matrix_schema"]["feature_roles"]},
                source=source, method="explicit quantitative matrix schema and bound provenance",
                unit="identity and measurement contract", scope="this measurement matrix only; no identification inferred")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        record["status"] = "failed"
        contract = "resolve_quantitative_matrix" if quantitative else "normalize_feature_table"
        record["error"] = f"{contract}: {type(exc).__name__}: {exc}"
        for key, unit, scope in _MATRIX_FAILED_KEYS:
            facts[key] = _failed(source=source, method=contract,
                                 unit=unit, scope=scope, reason=record["error"])
        return record

    n_features = int(len(frame))
    n_samples = int(len(samples))
    facts["n_features"] = _observed(n_features, source=source, method="normalized table row count",
                                    unit="features", scope="feature×sample matrix")
    facts["n_samples"] = _observed(n_samples, source=source, method="count of normalized intensity columns",
                                   unit="samples", scope="feature×sample matrix")
    facts["sample_names"] = _observed([str(s) for s in samples], source=source,
                                      method=("resolve_quantitative_matrix explicitly mapped sample IDs"
                                              if quantitative else "normalize_feature_table sample columns "
                                              "(file suffixes stripped)"),
                                      unit="names", scope="feature×sample matrix")

    matrix = frame[samples] if samples else None
    if matrix is not None:
        array = matrix.to_numpy(dtype=float)
        total = int(array.size)
        missing_count = int(np.isnan(array).sum())
        zero_count = int((array == 0).sum())
        nonfinite_count = int(np.isinf(array).sum())
        facts["all_missing_feature_count"] = _observed(
            int(np.isnan(array).all(axis=1).sum()), source=source,
            method="count feature rows with no observed sample intensity",
            unit="features", scope="feature×sample matrix")
        facts["duplicate_profile_feature_count"] = _observed(
            int(matrix.duplicated(keep=False).sum()), source=source,
            method="exact duplicate abundance profiles; observation only, not proof of imputation artifacts",
            unit="features", scope="feature×sample matrix")
        facts["missing_count"] = _observed(
            missing_count, source=source,
            method="count NaN cells in the feature×sample matrix (missing kept as NaN, never imputed)",
            unit="cells", scope="feature×sample matrix")
        facts["missing_fraction"] = _observed(
            _safe_ratio(missing_count, total), source=source,
            method="missing cells / all feature×sample matrix cells",
            unit="fraction", scope="feature×sample matrix")
        facts["zero_count"] = _observed(
            zero_count, source=source,
            method="count exact zero cells; NaN is counted as missing, not as zero",
            unit="cells", scope="feature×sample matrix")
        facts["zero_fraction"] = _observed(
            _safe_ratio(zero_count, total), source=source,
            method="exact zero cells / all feature×sample matrix cells",
            unit="fraction", scope="feature×sample matrix")
        facts["nonfinite_count"] = _observed(
            nonfinite_count, source=source,
            method="count +/-inf cells in the normalized matrix (the contract rejects "
                   "nonfinite values, so an observed value is 0)",
            unit="cells", scope="feature×sample matrix")
    else:
        for key, unit, scope in _MATRIX_ABSENT_KEYS:
            facts[key] = _unavailable(
                source=source, method="src.table_contracts.normalize_feature_table",
                unit=unit, scope=scope,
                reason="artifact has no feature×sample intensity matrix")

    _add_sample_coverage(facts, source, samples, role_index)
    _add_qc_blank(facts, source, matrix, samples, role_index)
    _add_readiness(facts, source, n_features, n_samples, groups, metadata_source)
    return record


def _pca_record(path: Path, raw: pd.DataFrame) -> dict[str, Any]:
    source = str(path)
    facts: dict[str, Any] = {
        "n_rows": _observed(len(raw), source=source, method="read_table row count",
                            unit="rows", scope="existing PCA artifact"),
        "columns": _observed([str(c) for c in raw.columns], source=source,
                             method="read_table header", unit="names",
                             scope="existing PCA artifact"),
    }
    pc_columns = [c for c in raw.columns if _PC_PATTERN.match(column_key(c))]
    if pc_columns:
        facts["n_components"] = _observed(
            len(pc_columns), source=source, method="count PC<n> score columns",
            unit="components", scope="samples × components")
    else:
        facts["n_components"] = _unavailable(
            source=source, method="count PC<n> score columns", unit="components",
            scope="samples × components", reason="no PC<n> score column found")
    sample_column = next((c for c in raw.columns
                          if column_key(c) in {"sample", "sample_name", "sample_id"}), None)
    if sample_column is not None:
        facts["n_samples"] = _observed(
            int(raw[sample_column].notna().sum()), source=source,
            method=f"count non-empty rows in column {sample_column!r}",
            unit="samples", scope="existing PCA artifact")
    if sample_column is None and len(raw.columns) and str(raw.columns[0]).startswith("Unnamed:"):
        sample_column = raw.columns[0]
    if sample_column is not None and pc_columns:
        scores = raw[[sample_column, *pc_columns]].rename(columns={sample_column: "sample"})
        facts["sample_scores"] = _observed(
            scores.astype(object).where(pd.notna(scores), None).to_dict(orient="records"), source=source,
            method="read existing PCA score rows and explicit sample ids; no refitting",
            unit="component scores", scope="samples × components")

    variance_column = next((c for c in raw.columns if column_key(c) in _VARIANCE_KEYS), None)
    if variance_column is not None:
        values = pd.to_numeric(raw[variance_column], errors="coerce")
        values = [float(v) for v in values if np.isfinite(v)]
        facts["explained_variance"] = _observed(
            values, source=source,
            method=f"read column {variance_column!r} from the existing PCA artifact (no re-fit)",
            unit="as produced by the PCA step", scope="components")
    else:
        facts["explained_variance"] = _unavailable(
            source=source, method="read an explained-variance column from the existing PCA artifact",
            unit="as produced by the PCA step", scope="components",
            reason="no explained-variance column found")
    return {"source": source, "role": "pca", "status": "observed", "error": "", "facts": facts}


def _hca_record(path: Path, raw: pd.DataFrame) -> dict[str, Any]:
    source = str(path)
    facts: dict[str, Any] = {
        "n_rows": _observed(len(raw), source=source, method="read_table row count",
                            unit="rows", scope="existing HCA artifact"),
        "columns": _observed([str(c) for c in raw.columns], source=source,
                             method="read_table header", unit="names",
                             scope="existing HCA artifact"),
    }
    distance_column = next((c for c in raw.columns if column_key(c) in _DISTANCE_KEYS), None)
    if distance_column is not None:
        values = pd.to_numeric(raw[distance_column], errors="coerce")
        values = [float(v) for v in values if np.isfinite(v)]
        facts["distances"] = _distribution(
            values, source=source,
            method=f"read column {distance_column!r} from the existing HCA artifact (no re-clustering)",
            unit="as produced by the HCA step", scope="existing HCA artifact",
            reason=f"column {distance_column!r} contains no finite value")
    else:
        facts["distances"] = _unavailable(
            source=source, method="read a distance/height column from the existing HCA artifact",
            unit="as produced by the HCA step", scope="existing HCA artifact",
            reason="no distance/height column found")
    return {"source": source, "role": "hca", "status": "observed", "error": "", "facts": facts}


def _annotation_record(path: Path, raw: pd.DataFrame) -> dict[str, Any]:
    source = str(path)
    facts: dict[str, Any] = {
        "denominator": _observed(
            len(raw), source=source,
            method="number of rows in the declared annotation artifact (explicit denominator)",
            unit="rows", scope="annotation table"),
    }
    keys = {column_key(c): c for c in raw.columns}
    feature_column = next((keys[k] for k in FEATURE_ALIASES["feature_id"] if k in keys), None)
    candidate_columns = [c for c in raw.columns if column_key(c) in _CANDIDATE_COLUMNS]
    identifier_columns = [c for c in raw.columns if column_key(c) in _ANNOTATION_ID_COLUMNS]
    label_columns = candidate_columns + identifier_columns

    if label_columns:
        annotated = sum(
            1 for _, row in raw.iterrows()
            if any(_is_present(row[c]) for c in label_columns))
        facts["annotated_feature_count"] = _observed(
            annotated, source=source,
            method="rows with a non-empty compound name, structure or database identifier",
            unit="rows", scope="annotation table")
        facts["coverage_fraction"] = _observed(
            _safe_ratio(annotated, len(raw)), source=source,
            method="annotated rows / total rows in this annotation artifact",
            unit="fraction", scope="annotation table")
    else:
        reason = "no compound name/structure/database-identifier column found"
        facts["annotated_feature_count"] = _unavailable(
            source=source, method="count rows with an annotation label", unit="rows",
            scope="annotation table", reason=reason)
        facts["coverage_fraction"] = _unavailable(
            source=source, method="annotated rows / declared annotation-table rows",
            unit="fraction", scope="annotation table", reason=reason)

    count_column = next((c for c in raw.columns if column_key(c) in _ANNOTATION_COUNT_COLUMNS), None)
    ambiguity: int | None = None
    ambiguity_method = ""
    if feature_column is not None and candidate_columns:
        ambiguity = 0
        for _, group in raw.groupby(feature_column, sort=False):
            labels: set[str] = set()
            for _, row in group.iterrows():
                labels |= {str(row[c]).strip().lower() for c in candidate_columns if _is_present(row[c])}
            if len(labels) > 1:
                ambiguity += 1
        ambiguity_method = ("count feature ids with more than one distinct non-empty candidate label "
                            f"among {candidate_columns}")
    elif candidate_columns:
        ambiguity = sum(
            1 for _, row in raw.iterrows()
            if len({str(row[c]).strip().lower() for c in candidate_columns if _is_present(row[c])}) > 1)
        ambiguity_method = "count rows with more than one distinct non-empty candidate label"
    elif count_column is not None:
        counts = pd.to_numeric(raw[count_column], errors="coerce")
        ambiguity = int((counts > 1).sum())
        ambiguity_method = f"count rows where column {count_column!r} is greater than 1"

    if ambiguity is None:
        reason = "no feature id/candidate or candidate-count column found"
        facts["ambiguous_feature_count"] = _unavailable(
            source=source, method="count features with multiple candidate annotations",
            unit="features", scope="annotation table", reason=reason)
        facts["ambiguity_fraction"] = _unavailable(
            source=source, method="ambiguous features / declared annotation-table rows",
            unit="fraction", scope="annotation table", reason=reason)
    else:
        facts["ambiguous_feature_count"] = _observed(
            ambiguity, source=source, method=ambiguity_method,
            unit="features", scope="annotation table")
        facts["ambiguity_fraction"] = _observed(
            _safe_ratio(ambiguity, len(raw)), source=source,
            method="ambiguous features / total rows in this annotation artifact",
            unit="fraction", scope="annotation table")
    return {"source": source, "role": "annotation", "status": "observed", "error": "",
            "facts": facts}


def _mgf_record(path: Path) -> dict[str, Any]:
    source = str(path)
    try:
        count = _count_begin_ions(path)
    except OSError as exc:
        return {"source": source, "role": "mgf", "status": "failed", "error": str(exc),
                "facts": {"ms2_spectrum_count": _failed(
                    source=source,
                    method="stream the declared MGF and count exact 'BEGIN IONS' lines",
                    unit="spectra", scope="declared MGF artifact", reason=str(exc))}}
    from src.tools.step10_library_matching import _parse_mgf
    feature_ids = sorted({str(s.feature_id) for s in _parse_mgf(str(path))})
    return {"source": source, "role": "mgf", "status": "observed", "error": "",
            "feature_ids": feature_ids,
            "facts": {"ms2_feature_count": _observed(
                len(feature_ids), source=source, method="distinct feature identities parsed from declared MGF",
                unit="features", scope="declared MS2 feature set"),
                "ms2_spectrum_count": _observed(
                count, source=source,
                method="stream the declared MGF and count exact 'BEGIN IONS' lines",
                unit="spectra", scope="declared MGF artifact")}}


def _count_begin_ions(path: Path) -> int:
    from src.tools._artifact_resolve import count_mgf_spectra

    with open(path, "rb") as handle:  # verify readability so a failure is not silently 0
        handle.read(1)
    return int(count_mgf_spectra(path))


# ---------------------------------------------------------------------------
# summaries / execution
# ---------------------------------------------------------------------------
def _project(records: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    projected = []
    for record in records:
        facts = {key: record["facts"][key] for key in keys if key in record.get("facts", {})}
        projected.append({"source": record.get("source", ""), "status": record.get("status", ""),
                          "error": record.get("error", ""), "facts": facts})
    return projected


def _observed_values(records: list[dict[str, Any]], fact_key: str) -> list[tuple[str, Any]]:
    values = []
    for record in records:
        fact = record.get("facts", {}).get(fact_key)
        if isinstance(fact, Mapping) and fact.get("status") == "observed":
            values.append((record.get("source", ""), fact.get("value")))
    return values


def _execution_facts(execution_summary: Any) -> dict[str, Any]:
    source = "execution_summary"
    method = "read execution_summary['tool_usage'] real keys success/status/qc_metrics/output_dir"
    if not isinstance(execution_summary, Mapping):
        reason = "execution_summary not provided"
        return {"tool_usage": _unavailable(source=source, method=method, unit="tools",
                                           scope="execution summary", reason=reason),
                "tool_count": _unavailable(source=source, method="count tool_usage entries",
                                           unit="tools", scope="execution summary", reason=reason),
                "failed_tool_count": _unavailable(source=source, method="count failed entries",
                                                  unit="tools", scope="execution summary", reason=reason)}
    usage = execution_summary.get("tool_usage")
    records: list[dict[str, Any]] = []
    if isinstance(usage, Mapping):
        records = [_tool_usage_record(str(name), info) for name, info in usage.items()]
    elif isinstance(usage, (list, tuple)):
        for index, info in enumerate(usage):
            name = ""
            if isinstance(info, Mapping):
                name = str(info.get("tool") or info.get("tool_name") or info.get("name") or f"tool_{index}")
            records = [*records, _tool_usage_record(name, info)]
    else:
        reason = "execution_summary has no 'tool_usage' mapping or list"
        return {"tool_usage": _unavailable(source=source, method=method, unit="tools",
                                           scope="execution summary", reason=reason),
                "tool_count": _unavailable(source=source, method="count tool_usage entries",
                                           unit="tools", scope="execution summary", reason=reason),
                "failed_tool_count": _unavailable(source=source, method="count failed entries",
                                                  unit="tools", scope="execution summary", reason=reason)}
    failed = sum(1 for record in records
                 if record["success"] is False
                 or str(record.get("status", "")).lower() in {"failed", "error", "failure"})
    return {
        "tool_usage": _observed(records, source=source, method=method, unit="tools",
                                scope="execution summary"),
        "tool_count": _observed(len(records), source=source, method="count tool_usage entries",
                                unit="tools", scope="execution summary"),
        "failed_tool_count": _observed(failed, source=source,
                                       method="count entries with success=false or a failed status",
                                       unit="tools", scope="execution summary"),
    }


def _tool_usage_record(name: str, info: Any) -> dict[str, Any]:
    if not isinstance(info, Mapping):
        return {"tool": name, "success": None, "status": None, "output_dir": None, "qc_metrics": None}
    return {"tool": name, "success": info.get("success"), "status": info.get("status"),
            "output_dir": info.get("output_dir"), "qc_metrics": info.get("qc_metrics"),
            "errors": list(info.get("errors") or []), "issues": list(info.get("issues") or []),
            "warnings": list(info.get("warnings") or []), "qc_issues": list(info.get("qc_issues") or [])}


# ---------------------------------------------------------------------------
# limitations
# ---------------------------------------------------------------------------
def _collect_limitations(node: Any, path: tuple[Any, ...] = ()) -> list[str]:
    found: list[str] = []
    if isinstance(node, Mapping):
        if "status" in node and "value" in node and node.get("status") != "observed":
            label = ".".join(str(part) for part in path) or "diagnostic"
            reason = str(node.get("error") or "")
            found.append(f"{label}: {node.get('status')}" + (f" ({reason})" if reason else ""))
        else:
            for key, value in node.items():
                found.extend(_collect_limitations(value, (*path, key)))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            found.extend(_collect_limitations(value, (*path, index)))
    return found


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def _matrix_source_key(value: Any) -> str:
    return str(Path(str(value)).resolve()) if value else ""


def _bound_matrix_records(target: str, diagnostic: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Resolve observed identity using the same primary table contract as B.

    Exact files bind only themselves. Manifest directory/logical aliases may
    select a primary, but never invent an observed source for a new plan name.
    """
    key = _matrix_source_key(target)
    records = diagnostic.get("preprocessing_facts", {}).get("feature_tables", [])
    artifacts = diagnostic.get("artifact_bindings", [])

    def conflict(reason):
        return [{"source": str(target), "status": "binding_conflict", "error": reason, "facts": {}}]

    def namespaces(owners, paths):
        values = {view.get("feature_namespace") for owner in owners
                  for view in owner.get("feature_views") or []
                  if _matrix_source_key(view.get("path")) in paths and view.get("feature_namespace")}
        for record in records:
            if _matrix_source_key(record.get("source")) in paths:
                namespace = (record.get("facts", {}).get("matrix_contract", {}).get("value") or {}).get("feature_namespace")
                if namespace:
                    values.add(namespace)
        return values

    exact = [record for record in records if key and _matrix_source_key(record.get("source")) == key]
    if exact:
        owners = [artifact for artifact in artifacts
                  if key in {_matrix_source_key(path) for path in artifact.get("files") or []}]
        if any(owner.get("status") in {"failed", "error", "unavailable"} or owner.get("success") is False
               for owner in owners):
            return conflict("exact matrix belongs to a failed producer binding")
        owner_ids = {(_matrix_source_key(owner.get("output_dir")), owner.get("producer_stage"),
                      owner.get("tool_name")) for owner in owners}
        if len(owner_ids) > 1:
            return conflict("exact matrix has conflicting producer identities")
        if len(namespaces(owners, {key})) > 1:
            return conflict("exact matrix has conflicting feature namespaces")
        return exact

    owners = [artifact for artifact in artifacts if key and key in {
        _matrix_source_key(artifact.get("logical_name")), _matrix_source_key(artifact.get("output_dir"))}]
    if not owners:
        # Existing directly observed input directories can also be consumers;
        # they do not manufacture aliases for completed plan outputs.
        direct = [record for record in records
                  if record.get("source") and _matrix_source_key(Path(record["source"]).parent) == key]
        return direct
    if any(owner.get("status") in {"failed", "error", "unavailable"} or owner.get("success") is False
           for owner in owners):
        return conflict("matrix alias belongs to a failed producer binding")
    identities = {(_matrix_source_key(owner.get("output_dir")), owner.get("producer_stage"),
                   owner.get("tool_name")) for owner in owners}
    if len(identities) > 1:
        return conflict("matrix alias belongs to multiple producers")
    files = {_matrix_source_key(path) for owner in owners for path in owner.get("files") or []}
    matched = [record for record in records if _matrix_source_key(record.get("source")) in files]
    if not matched:
        return []
    if len(namespaces(owners, {_matrix_source_key(record.get("source")) for record in matched})) > 1:
        return conflict("matrix alias crosses feature namespaces")
    output_dir = owners[0].get("output_dir")
    root = Path(str(output_dir)) if output_dir else None
    if root is not None and root.is_dir() and any(record.get("role") == "feature_table" for record in matched):
        from src.tools._artifact_resolve import resolve_feature_table_csv
        try:
            primary = _matrix_source_key(resolve_feature_table_csv(root))
        except (OSError, ValueError) as exc:
            return conflict(f"runtime primary table is unavailable or ambiguous: {exc}")
        chosen = [record for record in matched if _matrix_source_key(record.get("source")) == primary]
        if primary not in files or len(chosen) != 1:
            return conflict("runtime primary table lacks one declared observation")
        return chosen  # failed primary remains failed; never pick its readable sibling
    if len(matched) != 1:
        return conflict("manifest alias binds multiple matrices without a unique runtime primary")
    return matched


def materialized_source_bindings(diagnostic: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Bind manifest aliases to their own observed matrix, never the raw mapping.

    Multiple observed matrices for one alias remain an explicit conflict. Only
    declared files are considered; provenance matrices and historical directories
    cannot become substitute primary inputs.
    """
    records = diagnostic.get("preprocessing_facts", {}).get("feature_tables", [])
    aliases = set()
    for artifact in diagnostic.get("artifact_bindings", []):
        files = {str(Path(str(path)).resolve()) for path in artifact.get("files") or []}
        aliases.update(filter(None, [artifact.get("logical_name"), artifact.get("output_dir")]))
        aliases.update(record["source"] for record in records if record.get("source")
                       and _matrix_source_key(record["source"]) in files)
    bindings: dict[str, dict[str, Any]] = {}
    for alias in aliases:
        matched = _bound_matrix_records(str(alias), diagnostic)
        if not matched:
            continue
        sources = sorted({_matrix_source_key(record.get("source")) for record in matched})
        value: dict[str, Any] = {"sources": sources}
        if len(matched) != 1 or matched[0].get("status", "observed") != "observed":
            value.update(status="binding_conflict", reason=(matched[0].get("error")
                         or "manifest alias lacks one valid observed matrix"))
        else:
            record = matched[0]
            source = sources[0]
            quantitative = record.get("role") == "quantitative_matrix"
            value.update(status="observed", source_path=source,
                         artifact_types=["quantitative_matrix" if quantitative else "feature_table"])
            sidecar = Path(source).parent / "quantitative_matrix.schema.json"
            if quantitative and sidecar.is_file():
                value["matrix_schema"] = str(sidecar)
        bindings[_matrix_source_key(alias)] = value
    return bindings


def finite_input_issues(steps: Any, diagnostic: Mapping[str, Any], *,
                        completed_keys: set[tuple[str, int]] | None = None) -> list[dict[str, Any]]:
    """Validate each pending finite-input consumer against its actual dependency.

    Planned registered acquisition-to-matrix production and imputation can defer
    validation to their real output boundary; they are not observed finite results.
    Existing diagnostic-less callers retain their legacy behavior; B always emits
    ``preprocessing_facts`` and therefore must supply scoped observed facts.
    """
    if "preprocessing_facts" not in diagnostic:
        return []
    completed = completed_keys or set()
    rows = [step.model_dump() if hasattr(step, "model_dump") else dict(step) for step in steps]
    records = diagnostic.get("preprocessing_facts", {}).get("feature_tables", [])
    bindings = diagnostic.get("artifact_bindings", [])
    from src.table_contracts import statistical_primary_input
    from plan.type_repair import endpoints, find_entry, resolve_flow, step_params
    from src.type_planner import artifact_compatible
    design = diagnostic.get("data_inventory", {}).get("sample_design", {})
    metadata_source = design.get("source") if design.get("status") == "observed" else None

    def primary(row):
        return statistical_primary_input(row, metadata_path=metadata_source)

    def names(value):
        return value if isinstance(value, list) else [value] if value else []

    def same(left, right):
        return bool(left and right) and (str(left) == str(right)
                                         or Path(str(left)).resolve() == Path(str(right)).resolve())

    def matching(target):
        return _bound_matrix_records(target, diagnostic)

    def observed_finite(matched, allow_missing=False):
        if len(matched) != 1:
            return False
        record = matched[0]
        if record.get("status", "observed") != "observed":
            return False
        for key in ("missing_count", "nonfinite_count"):
            fact = record.get("facts", {}).get(key, {})
            value = fact.get("value")
            if (fact.get("status") != "observed" or not isinstance(value, (int, float))
                    or isinstance(value, bool) or not math.isfinite(value) or value < 0
                    or (value != 0 and not (allow_missing and key == "missing_count"))):
                return False
        return True

    def registered_port(row):
        tools = row.get("tools") or []
        selected = row.get("selected_output_tool") if row.get("mode") == "comparison" else None
        entries = [find_entry(row.get("stage", ""), tool) for tool in tools]
        if selected:
            chosen = find_entry(row.get("stage", ""), selected)
            entries = [chosen] if chosen is not None and chosen in entries else []
        if not entries or any(entry is None or entry.get("support_status") != "supported" for entry in entries):
            return None
        if any(entry != entries[0] for entry in entries[1:]):
            return None
        entry = entries[0]
        parameters = step_params(row, entry)
        return entry, parameters, endpoints(entry, parameters)[0]["artifact_type"]

    inventory = diagnostic.get("data_inventory", {})
    declared = inventory.get("declared_artifacts", {})
    declared_files = {str(Path(item["source"]).resolve())
                      for item in declared.get("value") or []
                      if declared.get("status") == "observed" and item.get("source") and item.get("exists") is True}
    acquisitions = {str(Path(item["source"]).resolve()): item
                    for item in inventory.get("converted_acquisition", []) if item.get("source")}

    def observed_acquisition(target):
        aliases = [binding for binding in bindings
                   if same(target, binding.get("logical_name")) or same(target, binding.get("output_dir"))]
        if any(binding.get("status") in {"failed", "error", "unavailable"}
               or binding.get("success") is False for binding in aliases):
            return False
        candidates = {str(Path(path).resolve()) for binding in aliases for path in binding.get("files") or []}
        candidates |= {path for path in acquisitions if same(target, Path(path).parent)}
        candidates &= set(acquisitions)
        if not candidates:
            return False
        for path in candidates:
            record = acquisitions[path]
            failed_scan = any(fact.get("status") == "failed" or "unreadable" in str(fact.get("reason", "")).lower()
                              for fact in record.get("scan_facts", {}).values() if isinstance(fact, Mapping))
            if (path not in declared_files or not Path(path).is_file()
                    or not path.lower().endswith((".mzml", ".mzml.gz"))
                    or record.get("status") in {"failed", "error", "unavailable"}
                    or record.get("success") is False or record.get("error") or failed_scan):
                return False
        return True

    def matrix_type(artifact_type):
        return artifact_type == "quantitative_matrix" or artifact_compatible(artifact_type, "feature_table_directory")

    source_types = {}
    for record in records:
        if record.get("status", "observed") == "observed" and record.get("source"):
            kind = "quantitative_matrix" if record.get("role") == "quantitative_matrix" else "feature_table_directory"
            source_types[str(Path(record["source"]).resolve())] = {"artifact_types": [kind]}
    for row in rows:
        source = primary(row)
        if source and observed_acquisition(source):
            source_types[str(Path(source).resolve())] = {"artifact_types": ["mzml_directory"]}
    type_flow, _ = resolve_flow(rows, source_bindings=source_types)

    def handles_missing_input(entry, parameters):
        names = set(entry.get("mcp_tools") or [])
        # Current 02 recipes always run KNN before publishing any consumer view.
        if names & {"pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline",
                    "pre_statistics_general_pipeline"}:
            return True
        if "preprocess_feature_matrix" in names:
            return parameters.get("imputation_method") == "min_fraction"
        return entry.get("stage") == "missing_value_imputation"

    def dependency_finite(target, before, seen, allow_missing=False, required_type=None):
        matched = matching(target)
        if matched:
            return observed_finite(matched, allow_missing)
        key = str(target)
        if key in seen:
            return False
        producers = [(index, row) for index, row in enumerate(rows[:before])
                     if any(same(target, output) for output in names(row.get("output_filename")))]
        if len(producers) != 1:
            return False
        index, producer = producers[0]
        if (producer.get("phase", ""), producer.get("step_number")) in completed:
            return False  # completed output needs actual observed facts, never stage-name inference
        port = registered_port(producer)
        if port is None:
            return False
        entry, producer_values, input_type = port
        flow = type_flow[index]
        outputs = flow["output_types"]
        if flow["input_types"] and not any(artifact_compatible(actual, input_type) for actual in flow["input_types"]):
            return False
        if required_type and not any(artifact_compatible(output, required_type) for output in outputs):
            return False
        source = primary(producer)
        if (source and required_type and not matrix_type(input_type)
                and artifact_compatible("mzml_directory", input_type)
                and any(matrix_type(output) and artifact_compatible(output, required_type) for output in outputs)
                and observed_acquisition(source)):
            return True  # deferred production permission only; no observed finite facts are created
        handles_missing = handles_missing_input(entry, producer_values)
        return bool(source) and dependency_finite(source, index, seen | {key},
            allow_missing=allow_missing or handles_missing, required_type=input_type)

    issues = []
    for index, step in enumerate(rows):
        if ((step.get("phase", ""), step.get("step_number")) in completed
                or step.get("stage") not in {"statistical_analysis", "batch_effect_correction"}):
            continue
        sources = names(step.get("input_filename"))
        source = primary(step)
        port = registered_port(step)
        required_type = port[2] if port else None
        allow_missing = handles_missing_input(port[0], port[1]) if port else False
        if not source or not dependency_finite(source, index, set(), allow_missing=allow_missing,
                                                required_type=required_type):
            issues.append({"step": step.get("step_number"), "tool": ",".join(step.get("tools") or []),
                           "status": "error", "note":
                "实测特征矩阵存在缺失值，或有限性尚未证实：该步骤实际依赖输入 "
                + repr(sources) + " 必须绑定对应 observed 且 missing_count/nonfinite_count 均为0的矩阵，"
                "或依赖明确的待执行缺失处理；不相关分支及unavailable不能代替此输入的有限性证据。"})
    return issues


def build_scientific_diagnostic(*, run_id: str, phase_id: str, metadata_csv: str = "",
                                data_path: str = "", artifacts: list[str] | None = None,
                                execution_summary: dict[str, Any] | None = None,
                                artifact_manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build observation-only facts from the declared files and execution receipts.

    Missing metrics are ``unavailable`` with a ``None`` value; unreadable or contract
    violating inputs are ``failed`` so a caller can tell "not measured" from "broken".
    Nothing is imputed and no analysis method is selected.
    """
    paths = _artifact_paths(artifacts)
    bindings = _manifest_bindings(artifact_manifest)
    measurement_views = {}
    statistical_paths = set()
    for record in (artifact_manifest or {}).get("artifacts", []):
        if str(record.get("producer_stage", "")).split(":", 1)[0] == "statistical_analysis":
            statistical_paths.update(str(Path(path).resolve()) for path in record.get("files", []))
        for view in record.get("feature_views", []):
            if isinstance(view, Mapping) and view.get("path") and view.get("kind") == "statistics_input":
                key = str(Path(view["path"]).resolve())
                measurement_views.setdefault(key, []).append(view)
    declared_quantitative = set(measurement_views)
    # Value-origin companions are never intensity matrices or candidate tables.
    paths = [path for path in paths if path.name not in {
        "feature_measurement_state.csv", "imputation_events.csv", "acquisition_samples.csv"}
        and not {"_plsda_fold_inputs", "_plsda_fold_runs"}.intersection(path.parts)]
    design = _metadata_design(metadata_csv)
    role_index, _role_error = _sample_role_index(metadata_csv)

    if not metadata_csv:
        metadata_state, metadata_reason = "unavailable", "metadata_csv not provided"
    elif not Path(str(metadata_csv)).is_file():
        metadata_state, metadata_reason = "unavailable", "metadata file not found"
    elif "note" in (design or {}):
        metadata_state, metadata_reason = "failed", str(design.get("note", "metadata design unreadable"))
    else:
        metadata_state, metadata_reason = "observed", ""
    metadata_source = str(metadata_csv) if metadata_csv else ""
    groups = ({str(k): int(v) for k, v in (design.get("biological_groups") or {}).items()}
              if metadata_state == "observed" else {})

    data_inventory: dict[str, Any] = {}
    if not data_path:
        data_inventory["data_path"] = _unavailable(
            method="runtime input path", unit="path", scope="input", reason="data_path not provided")
    else:
        data_path_obj = Path(str(data_path))
        if data_path_obj.is_file():
            data_inventory["data_path"] = _observed(
                {"path": str(data_path_obj), "kind": "file", "size_bytes": int(data_path_obj.stat().st_size)},
                source=str(data_path_obj), method="file existence", unit="path", scope="input")
        elif data_path_obj.is_dir():
            data_inventory["data_path"] = _observed(
                {"path": str(data_path_obj), "kind": "directory"},
                source=str(data_path_obj), method="file existence", unit="path", scope="input")
        else:
            data_inventory["data_path"] = _failed(
                source=str(data_path_obj), method="file existence", unit="path", scope="input",
                reason="data_path does not exist")

    data_inventory["metadata_csv"] = _state_fact(
        metadata_state, metadata_source if metadata_source else None, source=metadata_source,
        method="file existence", unit="path", scope="input", reason=metadata_reason)
    if metadata_state == "observed":
        original_metadata = read_table(metadata_csv)
        data_inventory["sample_design"] = _observed(
            original_metadata.astype(object).where(pd.notna(original_metadata), None).to_dict(orient="records"),
            source=metadata_source, method="read original metadata rows without regrouping",
            unit="sample records", scope="all metadata samples and roles")
    else:
        data_inventory["sample_design"] = _state_fact(
            metadata_state, None, source=metadata_source, method="read original metadata rows",
            unit="sample records", scope="all metadata samples and roles", reason=metadata_reason)
    data_inventory["metadata_n_samples"] = _state_fact(
        metadata_state, design.get("n_samples") if metadata_state == "observed" else None,
        source=metadata_source, method="inspect_metadata_design row count", unit="rows",
        scope="metadata", reason=metadata_reason)
    data_inventory["sample_roles"] = _state_fact(
        metadata_state,
        ({str(k): int(v) for k, v in (design.get("roles") or {}).items()}
         if metadata_state == "observed" else None),
        source=metadata_source,
        method="inspect_metadata_design role counts (qc/blank/pool/solvent kept as roles, "
               "not biological groups)",
        unit="samples", scope="metadata", reason=metadata_reason)
    data_inventory["biological_groups"] = _state_fact(
        metadata_state, groups if metadata_state == "observed" else None,
        source=metadata_source,
        method="inspect_metadata_design original group counts excluding QC/blank/pool/solvent",
        unit="samples", scope="biological samples", reason=metadata_reason)
    data_inventory["control_groups"] = _state_fact(
        metadata_state,
        ([str(x) for x in (design.get("control_groups") or [])]
         if metadata_state == "observed" else None),
        source=metadata_source, method="inspect_metadata_design control group names",
        unit="groups", scope="metadata", reason=metadata_reason)
    data_inventory["metadata_columns"] = _state_fact(
        metadata_state,
        ([str(c) for c in (design.get("columns") or [])] if metadata_state == "observed" else None),
        source=metadata_source, method="inspect_metadata_design column names",
        unit="names", scope="metadata", reason=metadata_reason)

    table_records: list[dict[str, Any]] = []
    pca_records: list[dict[str, Any]] = []
    hca_records: list[dict[str, Any]] = []
    annotation_records: list[dict[str, Any]] = []
    mgf_records: list[dict[str, Any]] = []
    statistical_records: list[dict[str, Any]] = []
    auxiliary_records: list[dict[str, Any]] = []
    acquisition_records: list[dict[str, Any]] = []
    measured_quality: dict[str, Any] = {}
    uninterpreted: list[dict[str, str]] = []

    for path in paths:
        if not path.is_file():
            uninterpreted.append({"source": str(path), "reason": "declared artifact not found"})
            continue
        if "_provenance" in path.parts and str(path.resolve()) not in measurement_views:
            auxiliary_records.append({"source": str(path), "role": "measurement_provenance",
                                      "facts": {"not_a_statistics_input": True}})
            continue
        if "_diagnostic_inputs" in path.parts or path.name in {
                "source_survey_seeds.csv", "eic_points.csv", "lcms_signal_diagnostics.csv"}:
            auxiliary_records.append({"source": str(path), "role": "source_signal_diagnostic",
                                      "facts": {"not_a_statistics_input": True}})
            continue
        suffix = path.suffix.lower()
        if path.name.lower().endswith((".mzml", ".mzml.gz")):
            from plan.inspect_data import _scan_facts
            acquisition_records.append({"source": str(path), "scan_facts": _scan_facts(str(path))})
            continue
        if suffix == ".txt" and "summary" in path.name.lower():
            from src.tool_quality import read_quality_summary
            measured_quality.update(read_quality_summary(path))
            continue
        if suffix == ".txt" and str(path.resolve()) in statistical_paths:
            auxiliary_records.append({"source": str(path), "role": "model_runtime_record",
                                      "facts": {"not_a_statistics_input": True}})
            continue
        if suffix == ".mgf":
            mgf_records.append(_mgf_record(path))
            continue
        if suffix not in _TABLE_SUFFIXES:
            uninterpreted.append({"source": str(path), "reason": f"unsupported artifact type {suffix or '(none)'}"})
            continue
        try:
            raw = read_table(path)
        except (OSError, ValueError, TypeError) as exc:
            reason = f"read_table: {type(exc).__name__}: {exc}"
            hint = _name_hint(path.name)
            if hint == "annotation":
                annotation_records.append({"source": str(path), "role": "annotation",
                                           "status": "failed", "error": reason, "facts": {}})
            elif hint == "pca":
                pca_records.append({"source": str(path), "role": "pca", "status": "failed",
                                    "error": reason, "facts": {}})
            elif hint == "hca":
                hca_records.append({"source": str(path), "role": "hca", "status": "failed",
                                    "error": reason, "facts": {}})
            else:
                uninterpreted.append({"source": str(path), "reason": reason})
            continue

        hint = _name_hint(path.name)
        if path.name == "plsda_metrics.csv" and {"component", "R2X", "R2Y", "Q2"} <= set(raw):
            values = raw.astype(object).where(pd.notna(raw), None).to_dict(orient="records")
            statistical_records.append({"source": str(path), "role": "model_metrics", "facts": {
                "component_metrics": _observed(values, source=str(path),
                    method="read existing fitted-model cumulative metrics; no refit or component selection",
                    unit="variance fractions and permutation p-values",
                    scope="declared fitted model and its validation")}})
            continue
        if path.name.endswith("_feature_decisions.csv") and {"decision", "reason"} <= set(raw):
            auxiliary_records.append({"source": str(path), "role": "feature_decisions", "facts": {
                "decision_counts": _observed(raw["decision"].value_counts().to_dict(), source=str(path),
                    method="read explicit per-feature filtering audit decisions", unit="features",
                    scope="input features to this preprocessing step")}})
            continue
        if hint == "pca":
            pca_records.append(_pca_record(path, raw))
            continue
        if hint == "hca":
            hca_records.append(_hca_record(path, raw))
            continue
        if hint == "annotation":
            annotation_records.append(_annotation_record(path, raw))

        feature_like = _looks_like_feature_table_name(path.name)
        quantitative = _quantitative_mapping(path, raw, declared_quantitative, data_path)
        views = measurement_views.get(str(path.resolve()), [])
        if views and not quantitative:
            quantitative = _manifest_matrix_schema(views, raw)
        if not quantitative and _is_statistics_table(raw):
            statistical_records.append({"source": str(path), "role": "feature_statistics", "facts": {
                "n_features": _observed(len(raw), source=str(path),
                    method="existing typed statistics/selection table rows", unit="features",
                    scope="this statistics or selected-feature output"),
                "statistic_columns": _observed([str(column) for column in raw.columns], source=str(path),
                    method="read statistical result fields; not sample abundances", unit="column names",
                    scope="this result table only; finite measurement input is assessed separately")}})
            continue
        if not quantitative and not feature_like and str(path.resolve()) in statistical_paths:
            statistical_records.append({"source": str(path), "role": "model_output", "facts": {
                "n_rows": _observed(len(raw), source=str(path), method="declared statistical producer output rows",
                    unit="rows", scope="this model output; not a feature×sample input matrix"),
                "columns": _observed([str(column) for column in raw.columns], source=str(path),
                    method="declared statistical producer output headers", unit="column names",
                    scope="this model output; no missingness or detection inferred")}})
            continue
        record = _feature_table_record(path, raw, role_index, groups, metadata_source,
                                       quantitative=quantitative)
        if record.get("status") == "observed" and record["facts"].get("n_samples", {}).get("value"):
            from src.measurement_provenance import load_measurement_state, state_counts
            matrix, samples, _ = _diagnostic_matrix(path, raw, quantitative)
            try:
                states, state_meta = load_measurement_state(path.parent, matrix.feature_id.tolist(), samples)
                record["facts"]["measurement_state"] = _observed(
                    {"state_counts": state_counts(states), "namespace": state_meta.get("namespace"),
                     "provenance_status": state_meta["status"]}, source=state_meta.get("path") or str(path),
                    method="explicit extraction-state companion; finite intensity is not detection",
                    unit="cells and identity", scope="this feature/sample matrix")
                qc_names = [sample for sample in samples if role_index.get(sample) in {"qc", "pool", "quality control"}]
                if qc_names and state_meta["status"] == "observed":
                    qc = matrix.set_index("feature_id")[qc_names].where(states[qc_names].eq("detected"))
                    n = qc.notna().sum(axis=1)
                    rsd = (qc.std(axis=1, ddof=1) / qc.mean(axis=1).where(qc.mean(axis=1) > 0)).where(n >= 2)
                    record["facts"]["detected_qc_rsd"] = _distribution(
                        rsd.dropna().to_numpy(), source=str(path),
                        method="RSD on truly detected QC support in this declared matrix and its produced scale; n>=2",
                        unit="ratio", scope="features with sufficient detected QC support",
                        reason="no feature has two finite detected QC observations")
            except ValueError as exc:
                record["facts"]["measurement_state"] = _failed(
                    source=str(path), method="feature/sample extraction-state binding", unit="identity",
                    scope="this matrix", reason=str(exc))
        statistics_columns = {column_key(c) for c in raw}.intersection({"vip", "pvalue", "padj", "statistic"})
        if (record["status"] == "observed" and record["facts"]["n_samples"].get("value") == 0
                and statistics_columns):
            statistical_records.append({"source": str(path), "role": "feature_statistics", "facts": {
                "n_features": _observed(len(raw), source=str(path), method="existing statistics/selection table rows",
                    unit="features", scope="this statistics or selected-feature output"),
                "statistic_columns": _observed(sorted(statistics_columns), source=str(path),
                    method="read table headers; these are statistics, not sample abundances",
                    unit="column names", scope="this output")}})
            continue
        if record["status"] == "observed" or feature_like or quantitative:
            table_records.append(record)
        elif hint is None:
            uninterpreted.append({"source": str(path),
                                  "reason": record.get("error") or "not a feature×sample matrix"})

    declared = [{"source": str(p), "exists": p.is_file(),
                 "size_bytes": int(p.stat().st_size) if p.is_file() else None,
                 "suffix": p.suffix.lower().lstrip(".")} for p in paths]
    data_inventory["declared_artifacts"] = _observed(
        declared, source="run manifest",
        method="explicit artifact list only; no directory recursion",
        unit="files", scope="declared run manifest")
    data_inventory["converted_acquisition"] = acquisition_records
    if acquisition_records:
        # Index is a transparent tool contract, not a selected reference.
        # Repeated role strata remain explicit so compact prompts retain all QCs.
        reference_candidates = {}
        ordered_files = sorted(acquisition_records, key=lambda record: Path(record["source"]).name)
        for index, record in enumerate(ordered_files, 1):
            name = sample_name(Path(record["source"]).name)
            role = role_index.get(name, "unavailable")
            if isinstance(role, dict):
                role = role.get("role", "unavailable")
            reference_candidates.setdefault(str(role), []).append({
                "index_1based": index, "file": Path(record["source"]).name,
                "spectrum_counts": record["scan_facts"].get("spectrum_counts", {}).get("value"),
                "acquisition_start": record["scan_facts"].get("acquisition_start", {}).get("value")})
        data_inventory["alignment_reference_candidates"] = _observed(reference_candidates,
            source="declared mzML files and metadata roles",
            method="sorted file index and observed acquisition fields; no reference selected",
            unit="1-based file indices",
            scope="declared converted files; index must be recomputed if input directory/subset changes")
    for name in ("ms1_ms2", "profile_centroid", "polarity"):
        observed = [record["scan_facts"].get(name, {}) for record in acquisition_records
                    if record["scan_facts"].get(name, {}).get("status") == "observed"]
        if observed:
            data_inventory[name] = _observed(sorted({v for record in observed for v in record["value"]}),
                source=[record["source"] for record in observed], method="read converted mzML CV terms",
                unit="CV categories", scope="current declared converted files")
    data_inventory["uninterpreted_artifacts"] = _observed(
        uninterpreted, source="run manifest",
        method="declared artifacts that were neither a feature matrix nor a recognized "
               "PCA/HCA/annotation/MGF output",
        unit="files", scope="declared run manifest")

    preprocessing_facts: dict[str, Any] = {"feature_tables": table_records, "decision_audits": auxiliary_records}
    feature_counts = _observed_values(table_records, "n_features")
    preprocessing_facts["feature_counts"] = (
        _observed([{"source": s, "n_features": v} for s, v in feature_counts],
                  source="declared feature tables",
                  method="normalized feature count per declared feature table",
                  unit="features", scope="per artifact")
        if feature_counts else
        _unavailable(source="declared feature tables",
                     method="normalized feature count per declared feature table",
                     unit="features", scope="per artifact",
                     reason="no declared artifact was a readable feature×sample table"))

    quality_facts = {"feature_tables": _project(table_records, _QUALITY_KEYS)}
    # These quantities require chromatograms or explicit tool quality artifacts;
    # feature counts and file names cannot stand in for those observations.
    for name in ("peak_width", "rt_drift", "noise_distribution", "intensity_distribution",
                 "alignment_quality", "ms2_pairing_rate", "library_availability", "mass_grouping",
                 "source_signal_observation"):
        quality_facts[name] = _unavailable(
            source="declared artifacts", method="explicit tool quality metric", unit="as produced",
            scope="current run", reason="no verified metric artifact was observed")
        usage = (execution_summary or {}).get("tool_usage", [])
        usage = list(usage.values()) if isinstance(usage, dict) else usage
        for result in usage:
            metrics = result.get("metrics") or {} if isinstance(result, dict) else {}
            value = metrics.get(name)
            if isinstance(value, dict) and value.get("status") == "observed" and "value" in value:
                quality_facts[name] = value
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                quality_facts[name] = _observed(value, source=str(result.get("output_dir") or "run summary"),
                    method="read explicit tool metric", unit="as produced", scope="current run")
    quality_facts.update(measured_quality)
    quality_facts["outlier_samples"] = _unavailable(
        source="declared artifacts",
        method="read sample-level outlier flags from an existing QC artifact",
        unit="samples", scope="biological samples",
        reason="no declared QC artifact exposed outlier flags; outliers are not re-derived "
               "by this observation-only diagnostic because that would require choosing a "
               "detection method")

    exploration_facts: dict[str, Any] = {"pca": pca_records, "hca": hca_records,
                                       "statistical_outputs": statistical_records}
    variance = [{"source": s, "explained_variance": v}
                for s, v in _observed_values(pca_records, "explained_variance")]
    exploration_facts["pca_explained_variance"] = (
        _observed(variance, source="declared PCA artifacts",
                  method="explained-variance column read from existing PCA artifacts only",
                  unit="as produced by the PCA step", scope="components")
        if variance else
        _unavailable(source="declared PCA artifacts",
                     method="explained-variance column read from existing PCA artifacts only",
                     unit="as produced by the PCA step", scope="components",
                     reason="no declared PCA artifact exposed explained variance"))
    distances = [{"source": s, "distances": v}
                 for s, v in _observed_values(hca_records, "distances")]
    exploration_facts["hca_distances"] = (
        _observed(distances, source="declared HCA artifacts",
                  method="distance column read from existing HCA artifacts only",
                  unit="as produced by the HCA step", scope="existing HCA artifact")
        if distances else
        _unavailable(source="declared HCA artifacts",
                     method="distance column read from existing HCA artifacts only",
                     unit="as produced by the HCA step", scope="existing HCA artifact",
                     reason="no declared HCA artifact exposed a distance column"))

    model_readiness: dict[str, Any] = {"feature_tables": _project(table_records, _READINESS_KEYS)}
    model_readiness["group_n"] = _state_fact(
        metadata_state, groups if metadata_state == "observed" else None,
        source=metadata_source,
        method="inspect_metadata_design biological group counts (QC/blank/pool/solvent excluded)",
        unit="samples", scope="biological groups", reason=metadata_reason)
    if groups:
        min_n = min(int(v) for v in groups.values())
        model_readiness["min_group_n"] = _observed(
            min_n, source=metadata_source,
            method="minimum biological group n from inspect_metadata_design",
            unit="samples", scope="biological groups")
        model_readiness["biological_sample_count"] = _observed(
            sum(int(v) for v in groups.values()), source=metadata_source,
            method="sum of biological group counts (QC/blank/pool/solvent excluded)",
            unit="samples", scope="biological samples")
    else:
        model_readiness["min_group_n"] = _state_fact(
            metadata_state, None, source=metadata_source,
            method="minimum biological group n from inspect_metadata_design",
            unit="samples", scope="biological groups", reason=metadata_reason)
        model_readiness["biological_sample_count"] = _state_fact(
            metadata_state, None, source=metadata_source,
            method="sum of biological group counts (QC/blank/pool/solvent excluded)",
            unit="samples", scope="biological samples", reason=metadata_reason)

    annotation_facts: dict[str, Any] = {"ms2_spectra": mgf_records,
                                        "annotation_tables": annotation_records}
    spectrum_counts = _observed_values(mgf_records, "ms2_spectrum_count")
    annotation_facts["ms2_spectrum_count"] = (
        _observed({"total": int(sum(v for _, v in spectrum_counts)),
                   "per_file": [{"source": s, "count": v} for s, v in spectrum_counts]},
                  source="declared MGF artifacts",
                  method="exact 'BEGIN IONS' counts streamed from the declared MGF files only",
                  unit="spectra", scope="declared MGF artifacts")
        if spectrum_counts else
        _unavailable(source="declared MGF artifacts",
                     method="exact 'BEGIN IONS' counts streamed from declared MGF files only",
                     unit="spectra", scope="declared MGF artifacts",
                     reason="no declared readable MGF artifact"))
    # A matched-candidate table omits unmatched queries; its fill fraction is
    # never the library search coverage. Multiple unresolved MS2 universes must
    # not be joined merely because their local numeric feature IDs overlap.
    observed_mgf = [r for r in mgf_records if r.get("status") == "observed"]
    ms2_ids = set(observed_mgf[0].get("feature_ids", [])) if len(observed_mgf) == 1 else None
    coverage = []
    for record in annotation_records:
        record["facts"]["annotation_row_fill_fraction"] = dict(
            record["facts"].get("coverage_fraction") or {})
        if ms2_ids is None or not ms2_ids:
            continue
        raw = read_table(record["source"])
        identity = next((c for c in raw if column_key(c) in FEATURE_ALIASES["feature_id"]), None)
        labels = [c for c in raw if column_key(c) in _CANDIDATE_COLUMNS | _ANNOTATION_ID_COLUMNS]
        if identity is None or not labels:
            continue
        named = raw[labels].apply(lambda col: col.map(_is_present)).any(axis=1)
        annotated_ids = set(raw.loc[named, identity].dropna().astype(str))
        coverage.append({"source": record["source"],
                         "annotated_feature_count": len(annotated_ids & ms2_ids),
                         "denominator": len(ms2_ids),
                         "denominator_source": observed_mgf[0]["source"],
                         "coverage_fraction": len(annotated_ids & ms2_ids) / len(ms2_ids)})
    annotation_facts["library_coverage"] = (
        _observed(coverage, source="declared annotation and unique MS2 artifacts",
                  method="distinct named feature intersection / explicit MS2 feature universe",
                  unit="fraction", scope="declared unique MS2 feature set")
        if coverage else
        _unavailable(source="declared annotation and MS2 artifacts",
                     method="distinct named feature intersection / explicit MS2 feature universe",
                     unit="fraction", scope="declared unique MS2 feature set",
                     reason="a unique nonempty MS2 feature universe and named candidate identities are required"))
    ambiguity = [{"source": record["source"],
                  "ambiguous_feature_count": record["facts"]["ambiguous_feature_count"].get("value"),
                  "denominator": record["facts"]["denominator"].get("value"),
                  "ambiguity_fraction": record["facts"]["ambiguity_fraction"].get("value")}
                 for record in annotation_records
                 if record.get("facts", {}).get("ambiguous_feature_count", {}).get("status") == "observed"]
    annotation_facts["candidate_ambiguity"] = (
        _observed(ambiguity, source="declared annotation tables",
                  method="features with more than one candidate / explicit annotation-table denominator",
                  unit="features", scope="declared annotation tables")
        if ambiguity else
        _unavailable(source="declared annotation tables",
                     method="features with more than one candidate / explicit annotation-table denominator",
                     unit="features", scope="declared annotation tables",
                     reason="no declared annotation artifact exposed candidate ambiguity"))

    diagnostic: dict[str, Any] = {
        "trial_evidence": (execution_summary or {}).get("trials", {}),
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "phase_id": phase_id,
        "data_inventory": data_inventory,
        "preprocessing_facts": preprocessing_facts,
        "quality_facts": quality_facts,
        "exploration_facts": exploration_facts,
        "model_readiness": model_readiness,
        "annotation_facts": annotation_facts,
        "available_artifacts": [str(p) for p in paths],
        "artifact_bindings": bindings,
        "execution_facts": _execution_facts(execution_summary),
    }

    limitations = _collect_limitations(diagnostic)
    for item in uninterpreted:
        limitations.append(f"uninterpreted artifact {item['source']}: {item['reason']}")
    diagnostic["limitations"] = list(dict.fromkeys(limitations))
    return diagnostic


def save_scientific_diagnostic(path: str | Path, diagnostic: dict[str, Any]) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(diagnostic, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(target)
