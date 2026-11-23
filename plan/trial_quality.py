"""Observation-only quality metrics for one LC-MS candidate trial output.

``collect_trial_quality`` reads *only* the files declared by the current candidate's
``output_dir`` (``feature_table*.csv``, ``ms2_feature_links.csv``, ``spectra.mgf``) and
the sample roles of an explicit metadata table.  Every metric is a fact:

- ``status`` is ``observed`` when the value is a genuine measurement of a declared
  artifact, otherwise ``unavailable`` with a ``reason`` and a ``None`` value;
- every fact names its ``source`` artifact and the exact ``method`` used;
- nothing is imputed, no peak shape/width/noise is invented from an intensity table,
  no sample role is guessed from a file name, and no threshold, ranking or tool
  preference is applied.

The returned mapping always contains exactly :data:`ALL_METRICS`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import json

import numpy as np
import pandas as pd

from src.table_contracts import (
    column_key,
    normalize_feature_table,
    read_table,
    sample_name,
)

__all__ = ["collect_trial_quality", "ALL_METRICS"]

ALL_METRICS: tuple[str, ...] = (
    "peak_shape",
    "peak_width",
    "rt_drift",
    "noise",
    "intensity_distribution",
    "missing_rate",
    "qc_repeatability",
    "blank_contamination",
    "rt_alignment",
    "ms2_pairing",
    "library_availability",
)

_FEATURE_TABLE_GLOB = "feature_table*.csv"
_FEATURE_TABLE_CANONICAL = "feature_table.csv"
_MS2_LINKS_NAME = "ms2_feature_links.csv"
_MGF_NAME = "spectra.mgf"

_QC_ROLES = frozenset({"qc", "quality control", "quality_control", "pool"})
_BLANK_ROLES = frozenset({"blank", "solvent"})
_EMPTY_TOKENS = frozenset({"", "na", "n/a", "nan", "none", "null", "missing", "-"})

# Columns a producer must expose before a metric can be called *observed*.  A
# feature x sample intensity matrix cannot stand in for any of them.
_EXPLICIT_COLUMNS: dict[str, tuple[str, ...]] = {
    "peak_shape": (
        "peak_shape", "shape", "peak_symmetry", "symmetry", "asymmetry",
        "tailing_factor", "tailing", "gaussian_similarity",
    ),
    "peak_width": (
        "peak_width", "width", "fwhm", "rt_width", "peak_width_seconds",
        "peak_width_min", "peak_width_points",
    ),
    "noise": (
        "noise", "noise_level", "baseline_noise", "baseline", "noise_estimate",
        "noise_amplitude", "noise_std",
    ),
    "rt_drift": ("rt_drift", "rt_shift", "drift", "rt_delta"),
    "rt_alignment": (
        "alignment_score", "rt_alignment", "rt_alignment_error",
        "alignment_quality", "rt_deviation", "alignment_error",
    ),
}
_ALIGNMENT_PREFIXES = ("alignment_scores:",)
_MS2_ID_KEYS = ("feature_id", "featureid", "peak_id", "row_id", "feature", "id")
_LIBRARY_COLUMNS = (
    "library", "library_id", "library_name", "ref_library", "library_match",
    "match_source", "annotation_source", "database", "db",
)


# ---------------------------------------------------------------------------
# fact primitives
# ---------------------------------------------------------------------------
def _fact(status: str, value: Any, source: str, method: str, reason: str) -> dict[str, Any]:
    return {"status": status, "value": value, "source": source, "method": method, "reason": reason}


def _observed(value: Any, source: str, method: str) -> dict[str, Any]:
    return _fact("observed", value, source, method, "")


def _unavailable(source: str, method: str, reason: str) -> dict[str, Any]:
    return _fact("unavailable", None, source, method, reason)


def _is_present(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() not in _EMPTY_TOKENS


def _find_column(frame: pd.DataFrame, keys: tuple[str, ...],
                 prefixes: tuple[str, ...] = ()) -> str | None:
    for column in frame.columns:
        key = column_key(column)
        if key in keys or any(key.startswith(prefix) for prefix in prefixes):
            return column
    return None


def _finite_values(series: pd.Series) -> np.ndarray:
    numeric = pd.to_numeric(series, errors="coerce")
    array = np.asarray(numeric, dtype=float)
    return array[np.isfinite(array)]


def _distribution(values: Any) -> dict[str, Any] | None:
    array = np.asarray([float(v) for v in values if v is not None and np.isfinite(v)], dtype=float)
    if array.size == 0:
        return None
    return {
        "count": int(array.size),
        "min": float(np.min(array)),
        "p25": float(np.percentile(array, 25.0)),
        "median": float(np.median(array)),
        "p75": float(np.percentile(array, 75.0)),
        "max": float(np.max(array)),
    }


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------
def _declared_paths(output_dir: Any) -> tuple[Path | None, list[Path], Path | None, Path | None]:
    """Return the current candidate root and its declared declared artifact paths."""
    if not output_dir:
        return None, [], None, None
    root = Path(str(output_dir))
    if not root.is_dir():
        return root, [], None, None
    feature_tables = sorted(p for p in root.glob(_FEATURE_TABLE_GLOB) if p.is_file())
    links = root / _MS2_LINKS_NAME
    mgf = root / _MGF_NAME
    return (root, feature_tables,
            links if links.is_file() else None,
            mgf if mgf.is_file() else None)


def _select_feature_table(root: Path | None,
                          feature_tables: list[Path]) -> tuple[Path | None, str]:
    """Pick one declared feature table without ranking tables by their content."""
    if not feature_tables or root is None:
        return None, f"no declared feature table ({_FEATURE_TABLE_GLOB}) in output_dir"
    canonical = root / _FEATURE_TABLE_CANONICAL
    if canonical.is_file():
        return canonical, ""
    if len(feature_tables) == 1:
        return feature_tables[0], ""
    return None, (
        f"{len(feature_tables)} {_FEATURE_TABLE_GLOB} files and no canonical "
        f"{_FEATURE_TABLE_CANONICAL}; refusing to choose one")


# ---------------------------------------------------------------------------
# metadata roles
# ---------------------------------------------------------------------------
def _read_metadata(metadata_path: Any) -> tuple[dict[str, str], str]:
    """Return ``normalized sample -> role`` only from explicit metadata columns.

    A role is never inferred from a file or column name.  ``Sample``, ``Group`` and a
    ``Role``-like column (``SampleType``/``Sample_Type``/``Role``/``Type``) must all be
    present; any missing column makes the whole role index unavailable.
    """
    if not metadata_path:
        return {}, "metadata_path not provided"
    path = Path(str(metadata_path))
    if not path.is_file():
        return {}, "metadata file not found"
    try:
        frame = read_table(path)
    except (OSError, ValueError, TypeError) as exc:
        return {}, f"read_table: {type(exc).__name__}: {exc}"
    keys = {column_key(c): c for c in frame.columns}
    sample = next((keys[k] for k in ("sample", "sample_id") if k in keys), None)
    group = keys.get("group")
    role = next((keys[k] for k in ("sampletype", "sample_type", "role", "type") if k in keys), None)
    if not sample or not group or not role:
        return {}, "metadata must declare Sample, Group and Role columns"
    roles = frame[role].astype(str).str.strip().str.casefold()
    if "is_qc" in keys:
        qc = (frame[keys["is_qc"]].astype(str).str.strip().str.casefold()
              .isin({"true", "1", "yes", "t"}))
        roles = roles.mask(qc, "qc")
    index: dict[str, str] = {}
    for value, role_value in zip(frame[sample], roles):
        if sample_name(value) in index:
            return {}, "metadata has duplicate normalized sample identity"
        index[sample_name(value)] = str(role_value).strip().casefold()
    return index, ""


# ---------------------------------------------------------------------------
# explicit-column metrics
# ---------------------------------------------------------------------------
def _explicit_distribution_metric(raw: pd.DataFrame | None, metric: str, source: str,
                                  raw_error: str) -> dict[str, Any]:
    method = (f"read an explicit {metric} column {list(_EXPLICIT_COLUMNS[metric])} from the "
              "declared feature table; feature x sample intensities are never used as a proxy")
    if raw is None:
        return _unavailable(source, method, raw_error or "feature table not readable")
    column = _find_column(raw, _EXPLICIT_COLUMNS[metric])
    if column is None:
        return _unavailable(source, method,
                            f"no explicit {metric} column in the declared feature table; "
                            f"an intensity matrix cannot measure {metric}")
    distribution = _distribution(_finite_values(raw[column]))
    if distribution is None:
        return _unavailable(source, method, f"column {column!r} has no finite numeric value")
    return _observed(distribution, source, method + f" (column {column!r})")


def _rt_drift_metric(raw: pd.DataFrame | None, source: str, raw_error: str) -> dict[str, Any]:
    method = ("per-feature difference between explicit rt_corrected and rt_original/rt_raw "
              "columns, or an explicit drift column; drift is never inferred from a single "
              "retention-time column")
    if raw is None:
        return _unavailable(source, method, raw_error or "feature table not readable")
    explicit = _find_column(raw, _EXPLICIT_COLUMNS["rt_drift"])
    if explicit is not None:
        distribution = _distribution(_finite_values(raw[explicit]))
        if distribution is not None:
            return _observed(distribution, source, method + f" (column {explicit!r})")
    corrected = _find_column(raw, ("rt_corrected",))
    reference = _find_column(raw, ("rt_original", "rt_raw"))
    if corrected is not None and reference is not None:
        delta = (pd.to_numeric(raw[corrected], errors="coerce")
                 - pd.to_numeric(raw[reference], errors="coerce"))
        distribution = _distribution(np.asarray(delta, dtype=float))
        if distribution is not None:
            return _observed(distribution, source,
                             method + f" ({corrected!r} - {reference!r})")
    return _unavailable(source, method,
                        "no explicit drift column and no rt_corrected + rt_original/rt_raw "
                        "pair in the declared feature table")


def _rt_alignment_metric(raw: pd.DataFrame | None, source: str, raw_error: str) -> dict[str, Any]:
    method = ("read an explicit alignment column (alignment_score*/rt_alignment*/rt_deviation) "
              "from the declared feature table; alignment is never re-derived by re-aligning peaks")
    if raw is None:
        return _unavailable(source, method, raw_error or "feature table not readable")
    column = _find_column(raw, _EXPLICIT_COLUMNS["rt_alignment"], _ALIGNMENT_PREFIXES)
    if column is None:
        return _unavailable(source, method,
                            "no explicit alignment column in the declared feature table")
    distribution = _distribution(_finite_values(raw[column]))
    if distribution is None:
        return _unavailable(source, method, f"column {column!r} has no finite numeric value")
    return _observed(distribution, source, method + f" (column {column!r})")


# ---------------------------------------------------------------------------
# feature x sample matrix metrics
# ---------------------------------------------------------------------------
def _intensity_metric(matrix: pd.DataFrame | None, source: str,
                      matrix_error: str) -> dict[str, Any]:
    method = "distribution of all finite intensities in the normalized feature x sample matrix"
    if matrix is None:
        return _unavailable(source, method, matrix_error or "no feature x sample intensity matrix")
    array = matrix.to_numpy(dtype=float)
    distribution = _distribution(array[np.isfinite(array)])
    if distribution is None:
        return _unavailable(source, method, "feature x sample matrix contains no finite intensity")
    return _observed(distribution, source, method)


def _missing_metric(matrix: pd.DataFrame | None, source: str,
                    matrix_error: str) -> dict[str, Any]:
    method = "NaN cells / all feature x sample matrix cells (missing kept as NaN, never imputed)"
    if matrix is None:
        return _unavailable(source, method, matrix_error or "no feature x sample intensity matrix")
    array = matrix.to_numpy(dtype=float)
    total = int(array.size)
    if total == 0:
        return _unavailable(source, method, "feature x sample matrix has no cells")
    missing = int(np.isnan(array).sum())
    return _observed({"missing_count": missing, "total_cells": total,
                      "fraction": missing / total}, source, method)


def _qc_metric(matrix: pd.DataFrame | None, samples: list[str], roles: dict[str, str],
               roles_error: str, source: str, matrix_error: str) -> dict[str, Any]:
    method = ("per-feature RSD = std(ddof=1)/mean over matched QC sample columns; requires "
              ">=3 matched QC samples (trial repeatability) and >=3 finite QC values per "
              "feature with a positive finite mean")
    if not roles:
        return _unavailable(source, method, roles_error or "metadata sample roles unavailable")
    qc_columns = [c for c in samples if roles.get(sample_name(c)) in _QC_ROLES]
    if len(qc_columns) < 3:
        return _unavailable(source, method,
                            f"trial repeatability requires >=3 matched QC samples, "
                            f"found {len(qc_columns)}")
    if matrix is None:
        return _unavailable(source, method, matrix_error or "no feature x sample intensity matrix")
    values: list[float] = []
    for row in matrix[qc_columns].to_numpy(dtype=float):
        finite = row[np.isfinite(row)]
        if finite.size < 3:
            continue
        mean = float(np.mean(finite))
        if not np.isfinite(mean) or mean <= 0:
            continue
        std = float(np.std(finite, ddof=1))
        if not np.isfinite(std):
            continue
        values.append(std / mean)
    distribution = _distribution(values)
    if distribution is None:
        return _unavailable(source, method,
                            "no feature had >=3 finite QC values with a positive finite mean")
    return _observed({"qc_sample_count": len(qc_columns), **distribution}, source, method)


def _blank_metric(matrix: pd.DataFrame | None, samples: list[str], roles: dict[str, str],
                  roles_error: str, source: str, matrix_error: str) -> dict[str, Any]:
    method = ("per-feature mean(blank)/mean(biological) over matched non-control sample "
              "columns; reported as a ratio only, with no pollution label or threshold")
    if not roles:
        return _unavailable(source, method, roles_error or "metadata sample roles unavailable")
    blank_columns = [c for c in samples if roles.get(sample_name(c)) in _BLANK_ROLES]
    biological_columns = [
        c for c in samples
        if sample_name(c) in roles
        and roles[sample_name(c)] not in _QC_ROLES
        and roles[sample_name(c)] not in _BLANK_ROLES
    ]
    if not blank_columns or not biological_columns:
        return _unavailable(source, method,
                            "requires >=1 matched blank and >=1 matched biological sample, "
                            f"found blank={len(blank_columns)} "
                            f"biological={len(biological_columns)}")
    if matrix is None:
        return _unavailable(source, method, matrix_error or "no feature x sample intensity matrix")
    blanks = matrix[blank_columns].to_numpy(dtype=float)
    biological = matrix[biological_columns].to_numpy(dtype=float)
    values: list[float] = []
    for blank_row, biological_row in zip(blanks, biological):
        finite_blank = blank_row[np.isfinite(blank_row)]
        finite_biological = biological_row[np.isfinite(biological_row)]
        if finite_blank.size == 0 or finite_biological.size == 0:
            continue
        blank_mean = float(np.mean(finite_blank))
        biological_mean = float(np.mean(finite_biological))
        if np.isfinite(blank_mean) and np.isfinite(biological_mean) and biological_mean > 0:
            values.append(blank_mean / biological_mean)
    distribution = _distribution(values)
    if distribution is None:
        return _unavailable(source, method,
                            "no feature had a finite blank mean and a positive finite "
                            "biological mean")
    return _observed({"blank_sample_count": len(blank_columns),
                      "biological_sample_count": len(biological_columns), **distribution},
                     source, method)


# ---------------------------------------------------------------------------
# MS2 / library metrics
# ---------------------------------------------------------------------------
def _mgf_spectrum_count(mgf: Path | None) -> int | None:
    if mgf is None:
        return None
    try:
        count = 0
        with open(mgf, "rb") as handle:
            for line in handle:
                if line.strip() == b"BEGIN IONS":
                    count += 1
        return count
    except OSError:
        return None


def _ms2_pairing_metric(links: Path | None, mgf: Path | None, feature_ids: list[str],
                        feature_error: str, feature_source: str,
                        links_source: str) -> dict[str, Any]:
    method = ("distinct feature ids present in ms2_feature_links.csv divided by the feature ids "
              "of the declared feature table; the MGF spectrum count is read separately and is "
              "never the pairing denominator")
    if links is None:
        return _unavailable(links_source, method,
                            "ms2_feature_links.csv not declared in output_dir")
    if not feature_ids:
        return _unavailable(str(links), method,
                            feature_error or "no declared feature table to pair against")
    try:
        raw = read_table(links)
    except (OSError, ValueError, TypeError) as exc:
        return _unavailable(str(links), method, f"read_table: {type(exc).__name__}: {exc}")
    id_column = _find_column(raw, _MS2_ID_KEYS)
    if id_column is None:
        return _unavailable(str(links), method,
                            "ms2_feature_links.csv has no feature-id column")
    status_column = _find_column(raw, ("match_status", "status", "matched"))
    valid = raw
    if status_column is not None:
        valid = raw[raw[status_column].astype(str).str.lower().isin(
            {"matched", "linked", "true", "1", "success", "ok"})]
    linked = {str(v).strip() for v in valid[id_column] if _is_present(v)}
    feature_set = set(feature_ids)
    paired = linked & feature_set
    denominator = len(feature_ids)
    return _observed({
        "feature_count": denominator,
        "linked_feature_count": len(paired),
        "pairing_fraction": (len(paired) / denominator) if denominator else None,
        "unmatched_link_ids": sorted(linked - feature_set),
        "ms2_spectrum_count": _mgf_spectrum_count(mgf),
    }, str(links), method)


def _library_metric(links: Path | None, fallback_source: str) -> dict[str, Any]:
    audit_path = (links.parent if links else Path(fallback_source).parent) / "reference_library_audit.json"
    if audit_path.is_file():
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            loaded = audit.get("total_spectra_loaded")
            if isinstance(loaded, int) and not isinstance(loaded, bool) and loaded >= 0:
                return _observed({"available": loaded > 0, "spectra_loaded": loaded,
                                  "libraries": audit.get("libraries", [])}, str(audit_path),
                                 "read actual library-loading audit; no library names inferred")
        except (OSError, ValueError, TypeError):
            pass
    method = ("fraction of ms2_feature_links.csv rows carrying a non-empty explicit "
              "library/database identifier; no library is assumed from file names")
    if links is None:
        return _unavailable(fallback_source, method,
                            "ms2_feature_links.csv not declared in output_dir")
    try:
        raw = read_table(links)
    except (OSError, ValueError, TypeError) as exc:
        return _unavailable(str(links), method, f"read_table: {type(exc).__name__}: {exc}")
    column = _find_column(raw, _LIBRARY_COLUMNS)
    if column is None:
        return _unavailable(str(links), method,
                            "ms2_feature_links.csv has no explicit library/database column")
    total = int(len(raw))
    if total == 0:
        return _unavailable(str(links), method, "ms2_feature_links.csv has no rows")
    labels = [str(v).strip() for v in raw[column] if _is_present(v)]
    return _unavailable(str(links), method,
                        "library labels describe matches, not installed/loaded spectral resource availability")


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def collect_trial_quality(output_dir: str, metadata_path: str = "",
                          input_dir: str = "") -> dict[str, Any]:
    """Collect observed/unavailable trial-quality facts from one candidate output_dir.

    Parameters
    ----------
    output_dir:
        The current candidate run directory.  Only ``feature_table*.csv``,
        ``ms2_feature_links.csv`` and ``spectra.mgf`` directly inside it are read; the
        directory is never walked recursively and historical outputs are not consulted.
    metadata_path:
        Explicit metadata table used for sample roles.  ``Sample``, ``Group`` and a
        ``Role``-like column must all be present, otherwise QC/blank facts are
        ``unavailable``.
    input_dir:
        Accepted for interface parity with the trial runner.  It is not read here: the
        comparison is made only against the candidate's own declared artifacts.

    Returns
    -------
    dict[str, Any]
        A mapping with exactly :data:`ALL_METRICS` keys.  Each value is a fact with
        ``status`` (``observed``/``unavailable``), ``value``, ``source``, ``method`` and
        ``reason``.
    """
    root, feature_tables, links, mgf = _declared_paths(output_dir)
    roles, roles_error = _read_metadata(metadata_path)
    feature_path, feature_error = _select_feature_table(root, feature_tables)
    feature_source = (str(feature_path) if feature_path is not None
                      else (str(root) if root is not None else str(output_dir)))
    links_source = str(links) if links is not None else feature_source

    raw: pd.DataFrame | None = None
    raw_error = feature_error
    if feature_path is not None:
        try:
            raw = read_table(feature_path)
            raw_error = ""
        except (OSError, ValueError, TypeError) as exc:
            raw_error = f"read_table: {type(exc).__name__}: {exc}"

    normalized: pd.DataFrame | None = None
    samples: list[str] = []
    feature_ids: list[str] = []
    matrix_error = ""
    if raw is not None:
        try:
            normalized, samples = normalize_feature_table(raw, require_samples=True)
        except (ValueError, KeyError, TypeError) as exc:
            matrix_error = f"normalize_feature_table: {type(exc).__name__}: {exc}"
    else:
        matrix_error = raw_error or feature_error or "feature table not readable"
    matrix = normalized[samples] if normalized is not None and samples else None
    if normalized is not None:
        feature_ids = [str(v).strip() for v in normalized["feature_id"]]

    return {
        "peak_shape": _explicit_distribution_metric(raw, "peak_shape", feature_source, raw_error),
        "peak_width": _explicit_distribution_metric(raw, "peak_width", feature_source, raw_error),
        "rt_drift": _rt_drift_metric(raw, feature_source, raw_error),
        "noise": _explicit_distribution_metric(raw, "noise", feature_source, raw_error),
        "intensity_distribution": _intensity_metric(matrix, feature_source, matrix_error),
        "missing_rate": _missing_metric(matrix, feature_source, matrix_error),
        "qc_repeatability": _qc_metric(matrix, samples, roles, roles_error,
                                       feature_source, matrix_error),
        "blank_contamination": _blank_metric(matrix, samples, roles, roles_error,
                                             feature_source, matrix_error),
        "rt_alignment": _rt_alignment_metric(raw, feature_source, raw_error),
        "ms2_pairing": _ms2_pairing_metric(links, mgf, feature_ids, feature_error,
                                           feature_source, links_source),
        "library_availability": _library_metric(links, feature_source),
    }
