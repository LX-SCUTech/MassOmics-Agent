# XCMS 软件平台族：XCMS centWave 预处理 / obiwarp RT 对齐 / loess-peakgroups RT 对齐 / 特征表 loess 对齐
#
# 自 step2_peak_detection.py（data_preprocessing_xcms_impl）与
# step5_peak_alignment.py（peak_alignment_xcms_loess_impl 及私有 helper）迁出（M15.5）。
# 仅迁移实现代码，注册名 / 参数签名 / 工具描述 / 类别映射 / 输出目录规范一律不变（D-11）。
#
# P03：本文件是 XCMS 实现的唯一来源；``src.tools.XCMS`` 保留为指向本模块的
# 兼容别名（同一模块对象），算法、签名、默认值与输出行为未改动。
import glob
import json
import math
import numbers
import os
import re
import subprocess
import tempfile

import pandas as pd

from src.table_contracts import normalize_feature_table, read_table, sample_name
from src.tools._shared import _get_rscript, _r_libpaths_prefix


_DEFAULT_XCMS_FILE_PATTERN = r"\.mzML$"


def _xcms_file_pattern(file_pattern: str) -> str:
    """Return an R-compatible pattern while preserving custom regex input."""
    if not isinstance(file_pattern, str) or not file_pattern:
        raise ValueError("file_pattern must be a non-empty R regular expression")
    if file_pattern.casefold() in {"*.mzml", ".mzml", "mzml"}:
        return _DEFAULT_XCMS_FILE_PATTERN
    return file_pattern


def _r_string(value: str) -> str:
    """Encode a Python string as a valid R double-quoted string literal."""
    return json.dumps(str(value), ensure_ascii=True)


# ============================= optional metadata-aware grouping =============================
# Backward-compatible grouping modes shared by all three mzML-level XCMS pipelines.
# ``pooled`` reproduces the legacy behaviour (one group for every non-blank file).
# ``metadata_groups`` assigns the metadata-declared Group label to each file, matched by
# normalized sample identity against the actual R-discovered file order. No group, batch or
# role is inferred from file names, group names or subject types.
_GROUPING_SCOPE_POOLED = "pooled"
_GROUPING_SCOPE_METADATA = "metadata_groups"
_VALID_GROUPING_SCOPES = (_GROUPING_SCOPE_POOLED, _GROUPING_SCOPE_METADATA)

_METADATA_SAMPLE_ID_CANDIDATES = ("Sample", "SampleID", "Sample_ID", "sample_id", "sample")
_METADATA_GROUP_CANDIDATES = ("Group", "BiologicalGroup", "biological_group", "group")
_METADATA_ROLE_CANDIDATES = ("SampleType", "Role", "sample_type", "role")
_METADATA_ROLE_VALUES = ("sample", "qc", "blank")


def _normalize_sample_id(value) -> str:
    """Canonical sample identity used to align metadata rows to mzML files.

    Directory components are dropped, a trailing ``.mzML`` acquisition suffix is removed
    and the remainder is lowercased. The generated R code must apply the exact same
    normalization so a metadata row can be bound to the file R actually discovered,
    irrespective of Python/R listing order.
    """
    text = str(value).strip().replace("\\", "/")
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    return sample_name(text).strip().lower()


def _clean_metadata_cell(value) -> str:
    """Return a stripped string, mapping pandas missing values to an empty string."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _resolve_metadata_column(columns, candidates, label, required=True):
    lowered = {str(column).strip().lower(): column for column in columns}
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    if required:
        raise ValueError(
            f"metadata_csv is missing the {label} column; expected one of {list(candidates)}")
    return None


def _discover_metadata_input_files(input_dir: str, file_pattern: str):
    """List input files R will feed to ``list.files``, independent of listing order.

    Python only needs the *set* of file identities for pre-R validation and the audit;
    the actual group assignment is keyed by normalized name inside R, so a difference
    between Python ``os.listdir`` and R ``list.files`` order cannot mis-assign a group.
    """
    if not os.path.isdir(input_dir):
        raise FileNotFoundError(
            f"input_dir does not exist for grouping_scope='metadata_groups': {input_dir}")
    r_pattern = _xcms_file_pattern(file_pattern)
    try:
        regex = re.compile(r_pattern)
    except re.error as exc:
        raise ValueError(
            "grouping_scope='metadata_groups' needs a Python-compatible file_pattern to "
            f"identify input files before R runs: {r_pattern!r}") from exc
    names = [
        name for name in sorted(os.listdir(input_dir))
        if os.path.isfile(os.path.join(input_dir, name)) and regex.search(name)
    ]
    if not names:
        raise FileNotFoundError(
            f"grouping_scope='metadata_groups' found no input files matching {r_pattern!r} "
            f"in {input_dir}")
    return names


def _build_metadata_grouping(metadata_csv: str, input_files):
    """Validate metadata against discovered input files and build a normalized mapping.

    ``input_files`` order is irrelevant for correctness (alignment is by normalized name)
    but is preserved in ``assignments`` so callers/tests can observe the per-file result.
    Raises ValueError for duplicate/missing/unknown identities, null Group, unknown role or
    a metadata file that cannot be parsed, always before any R subprocess is started.
    """
    if not metadata_csv:
        raise ValueError("grouping_scope='metadata_groups' requires metadata_csv")
    path = os.path.abspath(metadata_csv)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"metadata_csv not found: {metadata_csv}")
    frame = pd.read_csv(path, dtype=str)
    if frame.empty:
        raise ValueError(f"metadata_csv has no data rows: {path}")
    sample_col = _resolve_metadata_column(
        frame.columns, _METADATA_SAMPLE_ID_CANDIDATES, "sample id")
    group_col = _resolve_metadata_column(frame.columns, _METADATA_GROUP_CANDIDATES, "Group")
    role_col = _resolve_metadata_column(
        frame.columns, _METADATA_ROLE_CANDIDATES, "SampleType/Role", required=False)

    mapping: dict = {}
    order = []
    for offset, (_, row) in enumerate(frame.iterrows()):
        line_no = offset + 2  # header is line 1
        raw_id = _clean_metadata_cell(row[sample_col])
        if not raw_id:
            raise ValueError(f"metadata_csv line {line_no} has no sample identity")
        key = _normalize_sample_id(raw_id)
        if not key:
            raise ValueError(
                f"metadata_csv line {line_no} normalizes to an empty sample identity")
        if key in mapping:
            raise ValueError(
                f"duplicate normalized sample identity {key!r} in metadata_csv (line "
                f"{line_no}); sample identities must be unique after normalization")
        group = _clean_metadata_cell(row[group_col])
        if not group:
            raise ValueError(
                f"metadata_csv Group is missing/null for sample {raw_id!r} (line {line_no})")
        role = _clean_metadata_cell(row[role_col]) if role_col is not None else ""
        role = role.lower() or None
        if role is not None and role not in _METADATA_ROLE_VALUES:
            raise ValueError(
                f"unsupported SampleType/Role {role!r} for sample {raw_id!r}; expected one "
                f"of {list(_METADATA_ROLE_VALUES)}")
        mapping[key] = {"sample_id": raw_id, "group": group, "role": role}
        order.append(key)

    file_keys = [_normalize_sample_id(name) for name in input_files]
    seen_files: set = set()
    duplicates = []
    for name, key in zip(input_files, file_keys):
        if key in seen_files:
            duplicates.append(name)
        seen_files.add(key)
    if duplicates:
        raise ValueError(f"duplicate normalized input file identity: {duplicates}")
    missing = [name for name, key in zip(input_files, file_keys) if key not in mapping]
    if missing:
        raise ValueError(f"metadata_csv has no entry for input file(s): {missing}")
    unused_metadata_ids = [key for key in order if key not in seen_files]
    order = [key for key in order if key in seen_files]

    assignments = []
    for name, key in zip(input_files, file_keys):
        record = mapping[key]
        effective_role = record["role"] or "sample"
        assignments.append({
            "input_file": name,
            "normalized_id": key,
            "sample_id": record["sample_id"],
            "declared_group": record["group"],
            "role": record["role"],
            "assigned_group": None if effective_role == "blank" else record["group"],
            "excluded_from_grouping": effective_role == "blank",
        })
    return {
        "metadata_csv": path,
        "unused_metadata_ids": unused_metadata_ids,
        "mapping": mapping,
        "ordered_ids": order,
        "assignments": assignments,
        "role_source": "metadata_role" if role_col is not None else "filename_blank_pattern",
        "metadata_blank_ids": [
            key for key in order if (mapping[key]["role"] or "") == "blank"],
        "qc_groups": sorted(
            {mapping[key]["group"] for key in order if (mapping[key]["role"] or "") == "qc"}),
        "groups": sorted({mapping[key]["group"] for key in order}),
    }


# ============================= actual PeakDensity mass tolerances =============================
# xcms 4.4 ``PeakDensityParam()`` ships with ``binSize = 0.25`` (Da) and ``ppm = 0``. A
# pipeline that forwards neither groups detected peaks with a flat ~0.25 Da window, which
# at low m/z is a tolerance of several hundred ppm. The requested grouping tolerances are
# validated here (before R) and the effective values are resolved from the real detected
# peaks inside R; requested and actual values are recorded separately so an audit never
# reports a requested value as observed.
_LEGACY_GROUP_BIN_SIZE = 0.25
_GROUP_BIN_SOURCE_EXPLICIT = "explicit_group_bin_size"
_GROUP_BIN_SOURCE_DERIVED = "derived_from_min_detected_mz"
_GROUP_BIN_SOURCE_LEGACY = "legacy_bin_size_default"
_GROUP_PPM_SOURCE_EXPLICIT = "explicit_group_ppm"
_GROUP_PPM_SOURCE_INHERITED = "inherited_centwave_ppm"


def _coerce_group_mass_value(value, name: str, *, allow_zero: bool):
    """Validate one optional mass-grouping API value, returning ``float`` or ``None``.

    ``None`` means "not requested". Booleans, non-real values, NaN/inf and out-of-range
    numbers are rejected before any R subprocess. ``group_ppm`` may be exactly 0 to
    explicitly request the legacy absolute bin, while ``group_bin_size`` must stay
    strictly positive because ``PeakDensityParam`` needs a positive bin width.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number or None, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite, got {value!r}")
    if number < 0 or (number == 0 and not allow_zero):
        requirement = "non-negative" if allow_zero else "strictly positive"
        raise ValueError(f"{name} must be {requirement}, got {value!r}")
    return number


def _resolve_group_mass_request(centwave_ppm, group_ppm, group_bin_size) -> dict:
    """Resolve requested vs effective PeakDensity m/z tolerances before R runs.

    ``group_ppm=None`` inherits the *actual* centWave ``ppm`` requested by the caller
    (the generic instrument accuracy), so the default grouping is ppm-bounded instead
    of using the xcms 4.4 PeakDensity absolute default. ``group_bin_size=None`` with a
    positive effective ppm derives the bin inside R from the smallest actually detected
    positive m/z; explicit ``group_ppm=0`` with no bin selects the legacy 0.25 Da bin.
    """
    requested_ppm = _coerce_group_mass_value(group_ppm, "group_ppm", allow_zero=True)
    requested_bin = _coerce_group_mass_value(
        group_bin_size, "group_bin_size", allow_zero=False)
    effective_ppm = (_coerce_group_mass_value(centwave_ppm, "centwave ppm", allow_zero=True)
                     if requested_ppm is None else requested_ppm)
    if effective_ppm is None:
        raise ValueError("An inherited grouping tolerance requires numeric centwave ppm")
    if requested_bin is not None:
        effective_bin = requested_bin
        bin_source = _GROUP_BIN_SOURCE_EXPLICIT
    elif isinstance(effective_ppm, numbers.Real) and not isinstance(
            effective_ppm, bool) and effective_ppm > 0:
        effective_bin = None  # resolved inside R from the actual detected m/z
        bin_source = _GROUP_BIN_SOURCE_DERIVED
    else:
        effective_bin = _LEGACY_GROUP_BIN_SIZE
        bin_source = _GROUP_BIN_SOURCE_LEGACY
    return {
        "centwave_ppm": centwave_ppm,
        "requested_group_ppm": requested_ppm,
        "requested_group_bin_size": requested_bin,
        "effective_group_ppm": effective_ppm,
        "effective_group_bin_size": effective_bin,
        "effective_group_bin_size_source": bin_source,
        "effective_group_ppm_source": (
            _GROUP_PPM_SOURCE_EXPLICIT if requested_ppm is not None
            else _GROUP_PPM_SOURCE_INHERITED),
    }


def _render_group_mass_r(resolved: dict) -> str:
    """Render the shared R fragment that resolves and records the applied tolerance."""
    requested_ppm = resolved.get("requested_group_ppm")
    requested_bin = resolved.get("requested_group_bin_size")
    ppm_literal = "NA_real_" if requested_ppm is None else repr(float(requested_ppm))
    bin_literal = "NA_real_" if requested_bin is None else repr(float(requested_bin))
    return (
        "# ============================= actual mass-grouping resolution "
        "=============================\n"
        "# Resolve the effective PeakDensity m/z tolerance from the real detected peaks;\n"
        "# requested and actual values are recorded separately.\n"
        f"groupPpmRequested <- {ppm_literal}\n"
        f"groupBinSizeRequested <- {bin_literal}\n"
        "group_mass <- resolve_group_mass_parameters(\n"
        '    detected_mz = cp_mat[, "mz"],\n'
        "    centwave_ppm = ppm,\n"
        "    requested_ppm = groupPpmRequested,\n"
        "    requested_bin = groupBinSizeRequested,\n"
        "    output_dir = output_dir)\n"
        "groupBinSize <- group_mass$binSize\n"
        "groupPpm <- group_mass$ppm\n"
    )


def _resolve_xcms_grouping(metadata_csv, grouping_scope, input_dir, file_pattern,
                           blank_pattern, min_fraction, min_samples,
                           ppm=10, group_ppm=None, group_bin_size=None):
    """Validate the grouping request and return ``{scope, plan, audit, mass}``.

    ``pooled`` never reads metadata or lists input files, so the legacy contract is
    untouched. ``metadata_groups`` validates everything before R: an invalid scope,
    a missing metadata file, unresolved/missing/unknown identities, a null Group or an
    unknown role all raise instead of silently falling back to pooled grouping. The
    PeakDensity ``group_ppm``/``group_bin_size`` request is validated here too, so an
    invalid mass tolerance also fails before any R subprocess; ``mass`` carries the
    requested/effective decision used to render the R resolution fragment.
    """
    if grouping_scope not in _VALID_GROUPING_SCOPES:
        raise ValueError(
            f"Unsupported grouping_scope {grouping_scope!r}; expected one of "
            f"{list(_VALID_GROUPING_SCOPES)}")
    mass = _resolve_group_mass_request(ppm, group_ppm, group_bin_size)
    mass_audit = {
        "requested": {
            "group_ppm": mass["requested_group_ppm"],
            "group_bin_size": mass["requested_group_bin_size"],
        },
        "resolved": {
            "group_ppm": mass["effective_group_ppm"],
            "group_ppm_source": mass["effective_group_ppm_source"],
            "group_bin_size": mass["effective_group_bin_size"],
            "group_bin_size_source": mass["effective_group_bin_size_source"],
        },
        "actual": None,
        "centwave_ppm": mass["centwave_ppm"],
        "note": ("'requested' holds the API inputs, 'resolved' is the pre-R decision and "
                 "'actual' is what R observed from the real detected peaks. A null "
                 "group_bin_size under 'resolved' is derived inside R."),
    }
    thresholds = {"min_fraction": min_fraction, "min_samples": min_samples}

    if grouping_scope == _GROUPING_SCOPE_POOLED:
        audit = {
            "requested_scope": _GROUPING_SCOPE_POOLED,
            "actual_scope": _GROUPING_SCOPE_POOLED,
            "metadata_csv": None,
            "metadata_csv_ignored": None if metadata_csv is None else str(metadata_csv),
            "file_pattern": file_pattern,
            "blank_pattern": blank_pattern,
            "blank_source": "filename_blank_pattern",
            "samples": [],
            "groups": [],
            "qc_support_group_boundary": [],
            "group_dictionary": {
                "basis": "pooled_single_group",
                "label_informed": False,
                "independent_raw_chain_validation": False,
                "note": ("All non-blank samples share one group; blanks are excluded by the "
                         "explicit blank_pattern."),
            },
            "thresholds": thresholds,
            "mass_grouping": mass_audit,
        }
        return {"scope": _GROUPING_SCOPE_POOLED, "plan": None, "audit": audit, "mass": mass}

    if not metadata_csv:
        raise ValueError("grouping_scope='metadata_groups' requires metadata_csv")
    input_files = _discover_metadata_input_files(input_dir, file_pattern)
    plan = _build_metadata_grouping(metadata_csv, input_files)
    blank_source = (
        "metadata_role:blank" if plan["role_source"] == "metadata_role"
        else "filename_blank_pattern")
    audit = {
        "requested_scope": _GROUPING_SCOPE_METADATA,
        "actual_scope": _GROUPING_SCOPE_METADATA,
        "metadata_csv": plan["metadata_csv"],
        "file_pattern": file_pattern,
        "blank_pattern": blank_pattern,
        "blank_source": blank_source,
        "role_source": plan["role_source"],
        "samples": plan["assignments"],
        "unused_metadata_ids": plan["unused_metadata_ids"],
        "groups": plan["groups"],
        "qc_support_group_boundary": plan["qc_groups"],
        "group_dictionary": {
            "basis": "metadata_declared_Group_by_normalized_sample_id",
            "label_informed": True,
            "independent_raw_chain_validation": False,
            "note": ("Group labels are taken from the user-supplied metadata (label-informed "
                     "raw dictionary); they are not independently validated against the raw "
                     "spectra or the MS1/MS2 feature chain."),
        },
        "thresholds": thresholds,
        "mass_grouping": mass_audit,
    }
    return {"scope": _GROUPING_SCOPE_METADATA, "plan": plan, "audit": audit, "mass": mass}


def _r_character_vector(values) -> str:
    """Render a Python sequence as an R character vector of safely quoted literals."""
    if not values:
        return "character(0)"
    return ", ".join(_r_string(value) for value in values)


def _render_grouping_r(grouping) -> str:
    """Render the shared R grouping fragment used by all three pipeline callers.

    ``pooled`` emits the legacy lines verbatim. ``metadata_groups`` emits an R-side lookup
    keyed by normalized sample identity, so the declared Group is bound to the files R
    actually discovered (``list.files`` order) rather than any Python listing order.
    """
    if grouping["scope"] == _GROUPING_SCOPE_POOLED:
        return (
            "# ============================= sample grouping (pooled) =============================\n"
            "# Legacy behaviour: every non-blank file shares group 1; blanks never group.\n"
            "blank_idx <- grep(blank_pattern, basename(mzml_files), ignore.case = TRUE)\n"
            "sample_idx <- setdiff(seq_along(mzml_files), blank_idx)\n"
            "if (length(sample_idx) == 0) {\n"
            '    stop("No non-blank mzML samples found")\n'
            "}\n"
            "sample_groups <- rep(1L, length(mzml_files))\n"
            "sample_groups[blank_idx] <- NA_integer_\n"
        )

    plan = grouping["plan"]
    ids = plan["ordered_ids"]
    groups = [plan["mapping"][key]["group"] for key in ids]
    lines = [
        "# ============================= sample grouping (metadata_groups) =============================",
        "# Declared Group labels are bound to the files R actually discovered, keyed by",
        "# normalized sample identity; no group or role is inferred from names or subject types.",
        "normalize_sample_id <- function(x) {",
        "    x <- trimws(basename(as.character(x)))",
        "    x <- tools::file_path_sans_ext(x)",
        "    tolower(x)",
        "}",
        f"metadata_ids <- c({_r_character_vector(ids)})",
        f"metadata_groups_vec <- c({_r_character_vector(groups)})",
        f"metadata_blank_ids <- c({_r_character_vector(plan['metadata_blank_ids'])})",
        "file_ids <- normalize_sample_id(basename(mzml_files))",
        "metadata_pos <- match(file_ids, metadata_ids)",
        "if (anyNA(metadata_pos)) {",
        '    stop(sprintf("metadata_groups: no metadata identity for input file(s): %s",',
        '                 paste(basename(mzml_files)[is.na(metadata_pos)], collapse = ", ")))',
        "}",
        "sample_groups <- metadata_groups_vec[metadata_pos]",
    ]
    if plan["role_source"] == "metadata_role":
        lines.append("blank_idx <- which(file_ids %in% metadata_blank_ids)")
    else:
        lines.extend([
            "# SampleType/Role was not declared; the explicit blank_pattern governs the blank",
            "# exclusion only (limited fallback; no role or group inference).",
            "blank_idx <- grep(blank_pattern, basename(mzml_files), ignore.case = TRUE)",
        ])
    lines.extend([
        "sample_groups[blank_idx] <- NA_character_",
        "sample_idx <- setdiff(seq_along(mzml_files), blank_idx)",
        "if (length(sample_idx) == 0) {",
        '    stop("No non-blank mzML samples found")',
        "}",
    ])
    return "\n".join(lines) + "\n"


def _write_grouping_audit(output_dir: str, audit: dict) -> str:
    """Write the companion ``grouping_audit.json`` describing the requested/actual grouping."""
    path = os.path.join(output_dir, "grouping_audit.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return path


def _optional_float(value):
    """Return ``float(value)`` or ``None`` for missing/non-numeric input."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _read_group_mass_parameters(output_dir: str):
    """Read the R-written requested/effective mass parameters, or ``None`` when absent."""
    path = os.path.join(output_dir, "group_mass_parameters.csv")
    if not os.path.isfile(path):
        return None
    try:
        frame = pd.read_csv(path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Unreadable XCMS group mass parameter audit: {path}") from exc
    if not {"parameter", "requested", "effective", "source"} <= set(frame.columns):
        raise ValueError(f"Malformed XCMS group mass parameter audit: {path}")
    actual: dict = {}
    for _, row in frame.iterrows():
        parameter = str(row.get("parameter", "")).strip()
        if not parameter:
            continue
        source = row.get("source")
        actual[parameter] = {
            "requested": _optional_float(row.get("requested")),
            "effective": _optional_float(row.get("effective")),
            "source": None if pd.isna(source) else str(source),
        }
    if set(actual) != {"group_ppm", "group_bin_size"}:
        raise ValueError(f"Incomplete XCMS group mass parameter audit: {path}")
    for key, record in actual.items():
        _coerce_group_mass_value(record["effective"], key, allow_zero=key == "group_ppm")
        if record["effective"] is None:
            raise ValueError(f"Missing effective XCMS mass parameter: {key}")
    return actual


def _finalize_group_mass_audit(output_dir: str):
    """Fold the R-observed mass parameters into ``grouping_audit.json``.

    Returns the parsed actual parameters (``None`` when the R artifact is missing).
    Effective values come from R, never from the requested Python inputs, so the audit
    can distinguish a requested tolerance from what ``PeakDensityParam`` actually used.
    """
    actual = _read_group_mass_parameters(output_dir)
    if actual is None:
        return None
    path = os.path.join(output_dir, "grouping_audit.json")
    if not os.path.isfile(path):
        return actual
    try:
        with open(path, encoding="utf-8") as handle:
            audit = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return actual
    mass = audit.get("mass_grouping")
    if not isinstance(mass, dict):
        mass = {}
        audit["mass_grouping"] = mass
    mass["actual"] = actual
    mass["applied_mass_parameters"] = {
        "group_ppm_effective": actual["group_ppm"]["effective"],
        "group_bin_size_effective": actual["group_bin_size"]["effective"],
    }
    mass["group_mass_parameters_path"] = os.path.join(
        output_dir, "group_mass_parameters.csv")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return actual


def _finalize_xcms_provenance(output_dir: str, namespace: str, operations: dict | None = None):
    """用共享 API 核验并包装 R 写出的 XCMS 状态 sidecar。

    R 侧只按真实 ``peakidx`` + ``is_filled`` 归属写状态；这里读回、按 feature/sample
    身份核验，再写 ``processing_audit.json`` 与 ``feature_views.json``。身份错误明确失败，
    不能把无法核验的提峰输出当成契约已通过。
    """
    try:
        from src.measurement_provenance import (
            build_feature_view,
            load_measurement_state,
            write_feature_views,
            write_measurement_provenance,
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("XCMS measurement provenance module unavailable") from exc
    root = os.path.abspath(output_dir)
    # Fold the R-observed mass tolerances into the grouping audit and the processing
    # audit before provenance is written, so neither reports a requested value as observed.
    actual_mass = _finalize_group_mass_audit(root)
    state_path = os.path.join(root, "_provenance", "feature_measurement_state.csv")
    if not os.path.isfile(state_path):
        raise FileNotFoundError("XCMS extraction did not produce its measurement-state artifact")
    table = next((os.path.join(root, name) for name in ("feature_table.csv", "feature_table_ms1.csv")
                  if os.path.isfile(os.path.join(root, name))), None)
    if table is None:
        return None
    try:
        frame, samples = normalize_feature_table(read_table(table), require_samples=True)
        states, _meta = load_measurement_state(root, frame.feature_id.tolist(), samples)
        applied_operations = dict(operations or {"producer": "xcms"})
        grouping_path = os.path.join(root, "grouping_audit.json")
        if os.path.isfile(grouping_path):
            with open(grouping_path, encoding="utf-8") as handle:
                grouping_audit = json.load(handle)
            applied_operations["xcms_grouping_scope"] = grouping_audit.get("actual_scope")
            applied_operations["grouping_audit_path"] = grouping_path
            applied_operations["group_dictionary"] = grouping_audit.get("group_dictionary")
        if actual_mass is not None:
            applied_operations["xcms_group_mass_parameters"] = actual_mass
            applied_operations["group_mass_parameters_path"] = os.path.join(
                root, "group_mass_parameters.csv")
        result = write_measurement_provenance(
            frame, samples, root, source_path=table, states=states,
            kind="statistics_input", namespace=f"{namespace}:{os.path.realpath(root)}",
            operations=applied_operations)
        feature_namespace = f"{namespace}:{os.path.realpath(root)}"
        full = build_feature_view(
            view_id=f"{feature_namespace}:ms1_full", path=table, kind="ms1_full",
            feature_ids=frame.feature_id.tolist(), sample_ids=samples,
            namespace=feature_namespace, quantity="integrated peak area", intensity_scale="linear",
            rt_unit="seconds", extra={"scope": "aligned MS1 after declared extraction/blank flag"})
        views = [full, result["view"]]
        paired_path = os.path.join(root, "feature_table_ms2.csv")
        if os.path.isfile(paired_path):
            paired, paired_samples = normalize_feature_table(read_table(paired_path), require_samples=False)
            if not set(paired.feature_id).issubset(set(frame.feature_id)):
                raise ValueError("XCMS MS2 feature identities are outside the current aligned MS1 view")
            views.append(build_feature_view(
                view_id=f"{feature_namespace}:ms2_paired", path=paired_path, kind="ms2_paired",
                feature_ids=paired.feature_id.tolist(), sample_ids=paired_samples,
                namespace=feature_namespace, parent_view_ids=[full["view_id"]],
                quantity="integrated peak area", intensity_scale="linear", rt_unit="seconds",
                extra={"mgf_path": os.path.join(root, "spectra.mgf")}))
        write_feature_views(root, views)
        print(f"  [provenance] 测量状态已核验写入: {result['state_path']}")
        return result
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("XCMS measurement provenance contract failed") from exc


# Shared R helpers for MS2 stable-identity binding. Defined at module scope so
# that the generated R script and the regression tests execute exactly the same
# code instead of two drifting copies. A backend subset may return spectra in
# its own acquisition order, so requested scan positions must never be reused as
# positions into the returned object.
_MS2_IDENTITY_R_HELPERS = r"""
# ============================= MS2 stable-identity binding =============================
# Bind the requested source spectrum identities to the identities actually
# returned by the subset, rejecting duplicate/missing identities with context.
bind_ms2_spectrum_positions <- function(requested_names, returned_names) {
    requested_names <- as.character(requested_names)
    returned_names <- as.character(returned_names)
    duplicated_names <- unique(returned_names[duplicated(returned_names)])
    if (length(duplicated_names) > 0) {
        stop(sprintf(
            "MS2 backend returned duplicate spectrum identities (%d): %s",
            length(duplicated_names),
            paste(duplicated_names[seq_len(min(10L, length(duplicated_names)))],
                  collapse = ", ")))
    }
    position <- match(requested_names, returned_names)
    if (anyNA(position)) {
        missing_names <- requested_names[is.na(position)]
        stop(sprintf(
            "MS2 backend did not return %d requested spectrum identities: %s",
            length(missing_names),
            paste(missing_names[seq_len(min(10L, length(missing_names)))],
                  collapse = ", ")))
    }
    position
}

resolve_ms2_spectra <- function(requested_names, returned_names,
                                returned_mz, returned_intensity,
                                returned_charge, returned_polarity,
                                returned_precursor_mz, returned_rt) {
    position <- bind_ms2_spectrum_positions(requested_names, returned_names)
    resolved <- vector("list", length(requested_names))
    names(resolved) <- as.character(requested_names)
    for (k in seq_along(requested_names)) {
        p <- position[[k]]
        resolved[[k]] <- list(
            position = p,
            spectrum_id = as.character(returned_names)[[p]],
            mz = returned_mz[[p]],
            intensity = returned_intensity[[p]],
            charge = returned_charge[[p]],
            polarity = returned_polarity[[p]],
            precursor_mz = returned_precursor_mz[[p]],
            rt = returned_rt[[p]]
        )
    }
    resolved
}

# Verify that the bound spectrum really is the one the official precursor/RT
# criteria selected. A mismatch means the backend returned a different spectrum
# for this stable identity and must fail loudly instead of exporting it.
assert_ms2_identity <- function(feature_id, spectrum_id, actual_precursor_mz,
                                actual_rt, expected_precursor_mz, expected_rt,
                                precursor_tolerance, rt_tolerance) {
    if (length(actual_precursor_mz) != 1L || !is.finite(actual_precursor_mz) ||
        abs(actual_precursor_mz - expected_precursor_mz) > precursor_tolerance) {
        stop(sprintf(
            "MS2 identity mismatch for feature %s (spectrum %s): precursor %s not within %g of %g",
            feature_id, spectrum_id,
            paste(format(actual_precursor_mz), collapse = ","),
            precursor_tolerance, expected_precursor_mz))
    }
    if (length(actual_rt) != 1L || !is.finite(actual_rt) ||
        abs(actual_rt - expected_rt) > rt_tolerance) {
        stop(sprintf(
            "MS2 identity mismatch for feature %s (spectrum %s): RT %s outside %g of %g",
            feature_id, spectrum_id,
            paste(format(actual_rt), collapse = ","),
            rt_tolerance, expected_rt))
    }
    invisible(TRUE)
}
"""


# Shared R helper for the D1 measurement-state sidecar. State comes from the real
# xcms association (featureDefinitions peakidx + chromPeakData is_filled); a
# finite featureValues entry alone never proves detection, so unassigned cells
# stay "unknown". Not a replacement for the numeric matrix contract.
_XCMS_STATE_R_HELPERS = r"""
# ============================= measurement state sidecar (D1) =============================
write_measurement_state <- function(xdata, output_dir, sample_ids) {
    prov_dir <- file.path(output_dir, "_provenance")
    dir.create(prov_dir, showWarnings = FALSE, recursive = TRUE)
    fd <- featureDefinitions(xdata)
    feature_ids <- as.character(rownames(fd))
    sample_ids <- as.character(sample_ids)
    n <- length(feature_ids)
    m <- length(sample_ids)
    state <- matrix("unknown", nrow = n, ncol = m,
                    dimnames = list(feature_ids, sample_ids))
    events <- data.frame(feature_namespace = character(0), feature_id = character(0),
                         sample_id = character(0), method = character(0),
                         step_id = character(0), previous_value_origin = character(0),
                         fit_sample_ids_ref = character(0), stringsAsFactors = FALSE)
    namespace <- Sys.getenv("MOA_MEASUREMENT_NAMESPACE", "xcms")
    # The association below can only be read when both the peak table and the
    # feature definitions are present; anything unprovable remains "unknown".
    ok <- tryCatch({
        peakidx <- fd[["peakidx"]]
        cp <- chromPeaks(xdata)
        cpd <- chromPeakData(xdata)
        if (is.null(peakidx) || nrow(cp) == 0 || nrow(cpd) == 0) {
            FALSE
        } else {
            sample_of_peak <- cp[, "sample"]
            is_filled <- if ("is_filled" %in% colnames(cpd)) {
                as.logical(cpd[, "is_filled"])
            } else {
                rep(FALSE, nrow(cpd))
            }
            event_rows <- vector("list", sum(lengths(peakidx)))
            event_count <- 0L
            for (i in seq_len(n)) {
                idx <- peakidx[[i]]
                if (is.null(idx) || length(idx) == 0) next
                for (p in idx) {
                    if (is.na(p) || p < 1 || p > length(sample_of_peak)) next
                    s <- sample_of_peak[[p]]
                    if (is.na(s) || s < 1 || s > m) next
                    sid <- sample_ids[[s]]
                    if (isTRUE(is_filled[[p]])) {
                        state[i, sid] <- "gap_filled"
                        event_count <- event_count + 1L
                        event_rows[[event_count]] <- c(
                            namespace, feature_ids[[i]], sid,
                            "xcms_fillChromPeaks", "fillChromPeaks", "missing", "")
                    } else {
                        state[i, sid] <- "detected"
                    }
                }
            }
            if (event_count > 0L) {
                column_names <- names(events)
                events <- as.data.frame(do.call(rbind, event_rows[seq_len(event_count)]),
                                        stringsAsFactors = FALSE)
                names(events) <- column_names
            }
            TRUE
        }
    }, error = function(e) {
        cat("measurement state binding unavailable:", conditionMessage(e), "\n")
        FALSE
    })
    out <- data.frame(feature_id = feature_ids, state, check.names = FALSE,
                      stringsAsFactors = FALSE)
    write.csv(out, file.path(prov_dir, "feature_measurement_state.csv"), row.names = FALSE)
    write.csv(events, file.path(prov_dir, "imputation_events.csv"), row.names = FALSE)
    invisible(ok)
}
"""


# Shared R helpers for the actual PeakDensity m/z tolerance. xcms 4.4 constructs
# ``PeakDensityParam()`` with ``binSize = 0.25`` and ``ppm = 0`` when neither is given,
# so the *actually applied* tolerance is resolved from the real detected peaks and
# written next to a per-feature mass audit built from the final detected group members.
# A single definition is used by all three mzML pipelines instead of four drifted copies.
_GROUP_MASS_R_HELPERS = r"""
# ============================= actual mass-grouping resolution =============================
resolve_group_mass_parameters <- function(detected_mz, centwave_ppm,
                                          requested_ppm, requested_bin,
                                          output_dir) {
    detected_mz <- as.numeric(detected_mz)
    positive_mz <- detected_mz[is.finite(detected_mz) & detected_mz > 0]
    effective_ppm <- if (is.na(requested_ppm)) centwave_ppm else requested_ppm
    if (!is.finite(effective_ppm) || effective_ppm < 0) {
        stop("effective group ppm must be a finite, non-negative number")
    }
    min_detected_mz <- if (length(positive_mz) > 0) min(positive_mz) else NA_real_
    ppm_source <- if (is.na(requested_ppm)) "inherited_centwave_ppm" else "explicit_group_ppm"
    if (!is.na(requested_bin)) {
        effective_bin <- as.numeric(requested_bin)
        bin_source <- "explicit_group_bin_size"
    } else if (effective_ppm > 0 && !is.na(min_detected_mz)) {
        # Use the tightest observed ppm-scale width as the positive Da floor.
        # xcms combines this floor and its ppm term; neither is a hard bound on
        # the final group member span, which is audited independently.
        effective_bin <- min_detected_mz * effective_ppm / 1e6
        bin_source <- "derived_from_min_detected_mz"
    } else {
        effective_bin <- 0.25
        bin_source <- "legacy_bin_size_default"
    }
    # The installed grouping implementation needs a strictly positive bin width.
    if (!is.finite(effective_bin) || effective_bin <= 0) {
        stop("effective group bin size must be finite and strictly positive")
    }
    params <- data.frame(
        parameter = c("group_ppm", "group_bin_size"),
        requested = c(if (is.na(requested_ppm)) NA_real_ else as.numeric(requested_ppm),
                      if (is.na(requested_bin)) NA_real_ else as.numeric(requested_bin)),
        effective = c(effective_ppm, effective_bin),
        source = c(ppm_source, bin_source),
        stringsAsFactors = FALSE
    )
    write.csv(params, file.path(output_dir, "group_mass_parameters.csv"), row.names = FALSE)
    list(binSize = effective_bin, ppm = effective_ppm, bin_source = bin_source,
         ppm_source = ppm_source, min_detected_mz = min_detected_mz)
}

# Per-feature mass audit from the final correspondence assignment, restricted to peaks
# that were actually detected (``is_filled`` is not TRUE). The raw member count and the
# detected m/z span are reported next to the effective tolerances so an oversized
# absolute bin is observable from the real grouping result rather than inferred.
write_feature_group_mass_audit <- function(xdata, output_dir, group_bin_size, group_ppm) {
    fd <- featureDefinitions(xdata)
    if (is.null(fd) || nrow(fd) == 0) {
        return(invisible(NULL))
    }
    cp <- chromPeaks(xdata)
    cpd <- chromPeakData(xdata)
    feature_ids <- as.character(rownames(fd))
    peakidx <- fd[["peakidx"]]
    if (is.null(peakidx)) {
        peakidx <- vector("list", length(feature_ids))
    }
    is_filled <- if (!is.null(cpd) && "is_filled" %in% colnames(cpd)) {
        as.logical(cpd[, "is_filled"])
    } else {
        rep(FALSE, nrow(cp))
    }
    peak_mz <- if (nrow(cp) > 0) as.numeric(cp[, "mz"]) else numeric(0)
    n_members <- rep(0L, length(feature_ids))
    n_detected <- rep(0L, length(feature_ids))
    mz_min <- rep(NA_real_, length(feature_ids))
    mz_max <- rep(NA_real_, length(feature_ids))
    mz_span <- rep(NA_real_, length(feature_ids))
    mz_span_ppm <- rep(NA_real_, length(feature_ids))
    for (i in seq_along(feature_ids)) {
        idx <- peakidx[[i]]
        if (is.null(idx) || length(idx) == 0) next
        idx <- idx[!is.na(idx) & idx >= 1 & idx <= length(peak_mz)]
        if (length(idx) == 0) next
        n_members[i] <- length(idx)
        detected_idx <- idx[!(is_filled[idx] %in% TRUE)]
        mz_detected <- peak_mz[detected_idx]
        mz_detected <- mz_detected[is.finite(mz_detected)]
        n_detected[i] <- length(mz_detected)
        if (length(mz_detected) > 0) {
            lo <- min(mz_detected)
            hi <- max(mz_detected)
            span <- hi - lo
            mz_min[i] <- lo
            mz_max[i] <- hi
            mz_span[i] <- span
            if (is.finite(lo) && lo > 0) {
                mz_span_ppm[i] <- span / lo * 1e6
            }
        }
    }
    audit <- data.frame(
        feature_id = feature_ids,
        n_group_members = n_members,
        n_detected_members = n_detected,
        mz_min_detected = mz_min,
        mz_max_detected = mz_max,
        mz_span_detected = mz_span,
        mz_span_ppm_detected = mz_span_ppm,
        group_bin_size_effective = group_bin_size,
        group_ppm_effective = group_ppm,
        stringsAsFactors = FALSE
    )
    write.csv(audit, file.path(output_dir, "feature_group_mass_audit.csv"), row.names = FALSE)
    invisible(audit)
}
"""


# ============================= data_preprocessing_xcms =============================
def data_preprocessing_xcms_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    extract_ms2: bool = False,
    ms2_ppm: float = 20,
    ms2_rt_window: float = 5,
    blank_ratio_threshold: float = 2,
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    bin_size: float = 0.25,
    center: int = 1,
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    refine_peaks: bool = False,
    refine_expand_rt: float = 2.0,
    refine_expand_mz: float = 0.0,
    refine_min_prop: float = 0.75,
    noise: float = 0.0,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
    _subprocess_run=None,
):
    """
    Parameters
    ----------
    input_dir : str
        Directory containing mzML files.
    output_dir : str
        Output directory for feature table and MGF spectra.
    file_pattern : str, default="*.mzML"
        Shell-compatible legacy default; it is normalized to the R regex
        ``\\.mzML$`` before script generation. Custom values are treated as R
        regular expressions.
    blank_pattern : str, default="Blank"
        Keyword used to identify blank samples from file names (case-insensitive).
    extract_ms2 : bool, default=False
        Whether to associate MS2 spectra and export ``spectra.mgf``.
    ms2_ppm : float, default=20
        Precursor mass tolerance (ppm) used to match MS2 spectra to features.
    ms2_rt_window : float, default=5
        Retention time window (seconds) for MS2 matching.
    blank_ratio_threshold : float, default=2
        Official BlankFlag threshold for the sample-to-blank mean abundance ratio.
    n_cores : int or None, default=None
        Number of CPU cores for parallel processing. If None, uses all available cores minus one.
    ppm : float, default=10
        Mass accuracy (ppm) for XCMS peak detection.
    peakwidth : tuple, default=(5, 20)
        Expected chromatographic peak width range in seconds.
    snthresh : float, default=10
        Signal-to-noise ratio threshold for peak detection.
    prefilter : tuple, default=(3, 100)
        Prefilter settings for CentWave: minimum number of scans and minimum intensity.
    noise : float, default=0.0
        Minimum centroid intensity passed to ``CentWaveParam(noise=...)``.
    bin_size : float, default=0.25
        Bin size for retention time alignment.
    center : int, default=1
        1-based reference sample index for the Obiwarp RT alignment, passed
        unchanged to xcms ``ObiwarpParam(centerSample=...)``. The index refers
        to the position in this module's sorted mzML file list (the order
        returned by R ``list.files()`` on ``input_dir``); it is neither a file
        name nor a 0-based offset.
    bw : float, default=5
        Bandwidth for peak grouping.
    min_fraction : float, default=0.5
        Minimum fraction of samples in which a feature must be present.
    min_samples : int, default=2
        Minimum number of samples in which a feature must be present.
    refine_peaks : bool, default=False
        Whether to run xcms::refineChromPeaks with MergeNeighboringPeaksParam
        after peak detection, merging overlapping / artificially split peaks.
    refine_expand_rt : float, default=2.0
        Expansion of peak RT boundaries (seconds) before evaluating merging.
    refine_expand_mz : float, default=0.0
        Expansion of peak m/z boundaries before evaluating merging.
    refine_min_prop : float, default=0.75
        Minimum proportion of the smaller peak's maxo that the valley between
        two candidate peaks must exceed for them to be merged.
    metadata_csv : str or None, default=None
        Optional metadata CSV used only when ``grouping_scope='metadata_groups'``.
        It must provide a sample identity column (``Sample``/``SampleID``/``sample_id``)
        and a ``Group`` column, plus an optional ``SampleType``/``Role`` column whose
        values are ``sample``/``qc``/``blank``. Rows are matched to the R-discovered
        mzML files by normalized sample identity (basename, trailing ``.mzML`` removed,
        lowercased). Ignored for the default pooled scope.
    grouping_scope : str, default="pooled"
        ``"pooled"`` keeps the legacy grouping (single group, blanks excluded by
        ``blank_pattern``). ``"metadata_groups"`` assigns each file the metadata-declared
        Group label; ``blank`` role samples are excluded from grouping, ``qc`` samples
        keep their declared group. Missing/duplicate/unknown identities, a null Group,
        an unknown role or an invalid scope raise before any R subprocess instead of
        silently falling back to pooled grouping.
    group_bin_size : float or None, default=None
        Absolute m/z bin size for ``PeakDensityParam``. ``None`` (default) derives the
        bin inside R from the smallest actually detected positive m/z times the effective
        ppm; an explicit strictly positive value is used as given. Boolean, zero, negative
        and non-finite values raise before R. ``bin_size`` (Obiwarp RT alignment) is a
        separate parameter and is never reused here.
    group_ppm : float or None, default=None
        m/z-dependent mass accuracy (ppm) for ``PeakDensityParam``. ``None`` (default)
        inherits the actual centWave ``ppm`` requested for this run. Explicit ``0``
        disables the ppm term; with no ``group_bin_size`` that selects the legacy 0.25 Da
        bin. Negative, non-finite and boolean values raise before R.
    """

    print("\nProcessing LC-MS/MS data with XCMS...")

    os.makedirs(output_dir, exist_ok=True)

    output_csv = os.path.join(output_dir, "feature_table.csv")
    output_ms1_csv = os.path.join(output_dir, "feature_table_ms1.csv")
    output_ms2_csv = os.path.join(output_dir, "feature_table_ms2.csv")
    output_mgf = os.path.join(output_dir, "spectra.mgf")

    namespace = "xcms:centwave"

    if n_cores is None:
        n_cores = max(1, os.cpu_count() - 1)  # type: ignore[operator]

    r_file_pattern = _xcms_file_pattern(file_pattern)

    grouping = _resolve_xcms_grouping(
        metadata_csv, grouping_scope, input_dir, file_pattern, blank_pattern,
        min_fraction, min_samples, ppm=ppm, group_ppm=group_ppm,
        group_bin_size=group_bin_size)
    grouping_r_code = _render_grouping_r(grouping)
    group_mass_r_code = _render_group_mass_r(grouping["mass"])
    _write_grouping_audit(output_dir, grouping["audit"])

    r_script = f"""
# ============================= packages =============================
library(xcms)
library(MSnbase)
library(foreach)
library(doParallel)
library(BiocParallel)

{_MS2_IDENTITY_R_HELPERS}

{_XCMS_STATE_R_HELPERS}

{_GROUP_MASS_R_HELPERS}

# ============================= parameters =============================
input_dir <- "{input_dir.replace(os.sep, '/')}"
output_dir <- "{output_dir.replace(os.sep, '/')}"
output_csv <- "{output_csv.replace(os.sep, '/')}"
output_ms1_csv <- "{output_ms1_csv.replace(os.sep, '/')}"
output_ms2_csv <- "{output_ms2_csv.replace(os.sep, '/')}"
output_mgf <- "{output_mgf.replace(os.sep, '/')}"

file_pattern <- {_r_string(r_file_pattern)}
blank_pattern <- {_r_string(blank_pattern)}
extract_ms2 <- {"TRUE" if extract_ms2 else "FALSE"}
ms2_ppm <- {ms2_ppm}
ms2_rt_window <- {ms2_rt_window}
blank_ratio_threshold <- {blank_ratio_threshold}
n_cores <- {n_cores}

ppm <- {ppm}
peakwidth <- c({peakwidth[0]}, {peakwidth[1]})
snthresh <- {snthresh}
prefilter <- c({prefilter[0]}, {prefilter[1]})
noise <- {noise}
binSize <- {bin_size}
center <- {center}
bw <- {bw}
minFraction <- {min_fraction}
minSamples <- {min_samples}

refine_peaks <- { "TRUE" if refine_peaks else "FALSE" }
refine_expand_rt <- {refine_expand_rt}
refine_expand_mz <- {refine_expand_mz}
refine_min_prop <- {refine_min_prop}


# ============================= read data =============================
mzml_files <- list.files(path = input_dir, pattern = file_pattern, full.names = TRUE)

if (length(mzml_files) == 0) {{
    stop("No .mzML files found in input_dir")
}}

{grouping_r_code}

raw_data <- readMSData(mzml_files, msLevel. = 1:2, mode = "onDisk", verbose = FALSE)


# ============================= peak detection =============================
# Register multicore backend — findChromPeaks uses bpparam() at call time.
register(MulticoreParam(workers = n_cores))
cwp <- CentWaveParam(
    ppm = ppm,
    peakwidth = peakwidth,
    snthresh = snthresh,
    prefilter = prefilter,
    mzCenterFun = "wMean",
    integrate = 1,
    noise = noise
)
# Keep MS2 spectra in the same object. xcms then applies the Obiwarp mapping to
# all retained MS levels, so later MS2 matching uses the adjusted RT coordinate.
xdata <- findChromPeaks(raw_data, param = cwp, msLevel = 1L)

# xcms 4.4.0's chromPeaks() accessor itself errors for an object with no
# peaks. Check the official predicate first so an unsuitable input/parameter
# set gets an actionable error instead of `invalid 'times' argument`.
if (!hasChromPeaks(xdata)) {{
    stop("CentWave detected no chromatographic peaks; check centroided input, peakwidth, snthresh, prefilter, and noise")
}}


# ============================= optional peak refinement =============================
if (refine_peaks) {{
    xdata <- refineChromPeaks(
        xdata,
        MergeNeighboringPeaksParam(
            expandRt = refine_expand_rt,
            expandMz = refine_expand_mz,
            minProp = refine_min_prop
        )
    )
    cat("Peaks after refineChromPeaks:", nrow(chromPeaks(xdata)), "\\n")
}}


# ============================= peak detection QC stats =============================
quality_summary_path <- file.path(output_dir, "data_preprocessing_xcms_quality_summary.txt")

cp_mat <- chromPeaks(xdata)
qs_lines <- c(
    "XCMS CentWave preprocessing quality summary",
    "============================================",
    sprintf("Input files: %d", length(mzml_files)),
    sprintf("Total detected peaks: %d", nrow(cp_mat))
)

if (nrow(cp_mat) > 0) {{
    pw <- cp_mat[, "rtmax"] - cp_mat[, "rtmin"]
    pw_q <- quantile(pw, probs = c(0, 0.25, 0.5, 0.75, 1))
    qs_lines <- c(qs_lines, sprintf(
        "Peak width (rtmax-rtmin, s) quantiles: 0%%=%.2f 25%%=%.2f 50%%=%.2f 75%%=%.2f 100%%=%.2f",
        pw_q[1], pw_q[2], pw_q[3], pw_q[4], pw_q[5]))

    # per-file peak count + median width. Iterate files explicitly so that a
    # file with zero detected peaks is reported as peaks=0 instead of being
    # silently dropped by split.data.frame on the (sparse) sample index.
    for (i in seq_along(mzml_files)) {{
        idx <- which(cp_mat[, "sample"] == i)
        if (length(idx) == 0) {{
            qs_lines <- c(qs_lines, sprintf("  %s: peaks=0", basename(mzml_files[i])))
        }} else {{
            w_i <- pw[idx]
            qs_lines <- c(qs_lines, sprintf(
                "  %s: peaks=%d median_width=%.2fs",
                basename(mzml_files[i]), length(idx), median(w_i)))
        }}
    }}

    # warnings: per-file peak count outliers vs median
    file_counts <- vapply(seq_along(mzml_files), function(i) sum(cp_mat[, "sample"] == i), integer(1))
    med_count <- median(file_counts)
    low_files <- which(file_counts < 0.3 * med_count)
    if (length(low_files) > 0) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: unusually low peak count in file(s): %s (median=%d)",
            paste(basename(mzml_files[low_files]), collapse = ", "), med_count))
    }}

    # warnings: median peak width outside the configured peakwidth range
    if (pw_q[3] < peakwidth[1] || pw_q[3] > peakwidth[2]) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: median peak width %.2fs outside configured peakwidth c(%g, %g)s",
            pw_q[3], peakwidth[1], peakwidth[2]))
    }}
}}

# Pre-adjustment (raw) peak RT, captured before adjustRtime rewrites the
# peak "rt" column with aligned values. xcms 4.x has no rawChromPeaks()
# accessor (removed from the 3.x API), so this is the only reliable way
# to quantify the RT correction.
raw_peak_rt <- if (nrow(cp_mat) > 0) cp_mat[, "rt"] else numeric(0)

{group_mass_r_code}


# ============================= RT alignment =============================
xdata <- adjustRtime(
    xdata,
    param = ObiwarpParam(
        binSize = binSize,
        centerSample = center
    )
)


# ============================= alignment QC stats =============================
if (length(raw_peak_rt) > 0 && nrow(chromPeaks(xdata)) == length(raw_peak_rt)) {{
    adj_rt <- chromPeaks(xdata)[, "rt"]
    rt_shift <- abs(adj_rt - raw_peak_rt)
    qs_lines <- c(qs_lines, sprintf(
        "RT correction: median abs shift = %.3fs, max = %.3fs (n=%d)",
        median(rt_shift), max(rt_shift), length(rt_shift)))
}}



# ============================= Peak grouping =============================
pdp <- PeakDensityParam(
    sampleGroups = sample_groups,
    bw = bw,
    minFraction = minFraction,
    minSamples = minSamples,
    binSize = groupBinSize,
    ppm = groupPpm
)

xdata <- groupChromPeaks(xdata, param = pdp)


# ============================= Gap filling =============================
xdata <- fillChromPeaks(xdata, param = ChromPeakAreaParam())

# Final actual correspondence: audit the effective m/z tolerance against the
# actually detected group members (gap-filled cells are excluded).
write_feature_group_mass_audit(xdata, output_dir, groupBinSize, groupPpm)


# ============================= gap-filling QC =============================
cpd <- chromPeakData(xdata)
if (nrow(cpd) > 0) {{
    filled <- sum(cpd$is_filled %in% TRUE)
    qs_lines <- c(qs_lines, sprintf(
        "Gap-filling: %d/%d peaks filled (%.1f%%)",
        filled, nrow(cpd), 100 * filled / nrow(cpd)))
}}


# ============================= Feature matrix and definitions =============================
feature_matrix <- featureValues(xdata, value = "into")
feature_def <- featureDefinitions(xdata)


write_measurement_state(xdata, output_dir, colnames(feature_matrix))

# ============================= official blank flag + compatibility correction =============================
if (length(blank_idx) > 0) {{
    # XCMS BlankFlag semantics: flag features whose mean abundance in study
    # samples is below threshold times the mean abundance in blanks. The
    # calculation is kept local for XCMSnExp compatibility (newer xcms
    # filterFeatures dispatches BlankFlag on XcmsResult/XcmsExperiment).
    sample_means <- rowMeans(feature_matrix[, sample_idx, drop = FALSE], na.rm = TRUE)
    blank_means <- rowMeans(feature_matrix[, blank_idx, drop = FALSE], na.rm = TRUE)
    # A blank feature with no observed blank intensity has no measurable
    # background.  Keep the biological signal instead of propagating NaN.
    blank_means[!is.finite(blank_means)] <- 0
    possible_contaminants <- !is.na(sample_means) & !is.na(blank_means) &
        sample_means < blank_ratio_threshold * blank_means
    feature_def$possible_contaminants <- possible_contaminants
}} else {{
    possible_contaminants <- rep(FALSE, nrow(feature_def))
}}
possible_contaminants[is.na(possible_contaminants)] <- FALSE
keep_final <- !possible_contaminants

if (length(blank_idx) > 0) {{
    blank_means <- rowMeans(feature_matrix[, blank_idx, drop = FALSE], na.rm = TRUE)
    blank_means[!is.finite(blank_means)] <- 0
    intensity_corrected <- sweep(
        feature_matrix[, sample_idx, drop = FALSE],
        1,
        blank_means,
        FUN = "-"
    )
    intensity_corrected[intensity_corrected < 0] <- 0
    qs_lines <- c(qs_lines, "Blank-corrected matrix written as compatibility data")
}} else {{
    intensity_corrected <- NULL
    qs_lines <- c(qs_lines, "No blank samples detected; official BlankFlag skipped")
}}

qs_lines <- c(qs_lines, sprintf(
    "Features passing official blank flag: %d / %d",
    sum(keep_final), nrow(feature_matrix)))

# Canonical XCMS artifacts retain blank flags and object-level metadata that
# cannot be represented by the compact compatibility CSV.
saveRDS(xdata, file.path(output_dir, "xcms_object.rds"))
write.csv(
    data.frame(feature_id = rownames(feature_def),
               lapply(feature_def, function(column) {{
                   if (is.list(column)) {{
                       vapply(column, function(value) paste(value, collapse = ";"), "")
                   }} else column
               }}),
               check.names = FALSE),
    file.path(output_dir, "feature_definitions.csv"),
    row.names = FALSE
)
write.csv(
    data.frame(feature_id = rownames(feature_matrix), feature_matrix,
               check.names = FALSE),
    file.path(output_dir, "feature_values_into.csv"),
    row.names = FALSE
)
writeLines(
    capture.output(processHistory(xdata)),
    file.path(output_dir, "xcms_process_history.txt")
)

selected_ids <- rownames(feature_matrix)[keep_final]

if (length(selected_ids) == 0) {{
    stop("No features passed blank filtering")
}}

ms1_mat <- if (!is.null(intensity_corrected)) {{
    intensity_corrected[selected_ids, , drop = FALSE]
}} else {{
    feature_matrix[selected_ids, , drop = FALSE]
}}
ms1_tab <- data.frame(
    feature_id = selected_ids, mz = feature_def[selected_ids, "mzmed"],
    rt_med = feature_def[selected_ids, "rtmed"], ms1_mat, check.names = FALSE
)
write.csv(ms1_tab, output_csv, row.names = FALSE)
write.csv(ms1_tab, output_ms1_csv, row.names = FALSE)
write.csv(data.frame(
    feature_id = rownames(feature_matrix),
    blank_observed_count = if (length(blank_idx))
        rowSums(is.finite(feature_matrix[, blank_idx, drop = FALSE])) else 0L,
    background_status = if (length(blank_idx))
        ifelse(rowSums(is.finite(feature_matrix[, blank_idx, drop = FALSE])) > 0,
               "observed_blank", "no_observed_blank") else "no_blank_samples",
    retained = keep_final
), file.path(output_dir, "feature_background_audit.csv"), row.names = FALSE)


# ============================= Official feature-aware MS2 extraction =============================

if (extract_ms2) {{

if (FALSE) {{
    # Legacy global MS2 matching retained only as a migration reference.

cat("Extracting MS2 spectra...\n")

# Robust extraction: avoid spectra(ms2_data), which may fail if featureData
# lacks required columns such as fileIdx, spIdx, acquisitionNum, etc.
ms2_spectra <- vector("list", length(ms2_data))

for (i in seq_len(length(ms2_data))) {{
    sp <- tryCatch(
        ms2_data[[i]],
        error = function(e) NULL
    )
    ms2_spectra[[i]] <- sp
}}

# Remove invalid spectra
valid_idx <- vapply(
    ms2_spectra,
    function(sp) {{
        !is.null(sp) &&
        length(mz(sp)) > 0 &&
        length(intensity(sp)) > 0
    }},
    logical(1)
)

ms2_spectra <- ms2_spectra[valid_idx]

if (length(ms2_spectra) == 0) {{
    stop("No valid MS2 spectra found")
}}

cat("Valid MS2 spectra:", length(ms2_spectra), "\n")

# Extract retention time and precursor m/z
ms2_rt <- vapply(
    ms2_spectra,
    function(sp) {{
        rt <- rtime(sp)
        if (length(rt) == 0 || is.na(rt[1])) {{
            NA_real_
        }} else {{
            rt[1]
        }}
    }},
    numeric(1)
)

ms2_premz <- vapply(
    ms2_spectra,
    function(sp) {{
        pmz <- precursorMz(sp)
        if (length(pmz) == 0 || is.na(pmz[1])) {{
            NA_real_
        }} else {{
            pmz[1]
        }}
    }},
    numeric(1)
)

# Keep only spectra with valid precursor metadata
valid_meta <- !is.na(ms2_rt) & !is.na(ms2_premz)

ms2_spectra <- ms2_spectra[valid_meta]
ms2_rt <- ms2_rt[valid_meta]
ms2_premz <- ms2_premz[valid_meta]

if (length(ms2_spectra) == 0) {{
    stop("No MS2 spectra with valid precursor metadata found")
}}

cat("MS2 spectra with valid precursor metadata:",
    length(ms2_spectra), "\n")


match_ms2 <- function(
    mz,
    rt,
    ms2_rt,
    ms2_premz,
    ms2_sp,
    ppm,
    rt_win
) {{
    mz_err <- (ppm / 1e6) * mz

    rt_ok <- ms2_rt >= (rt - rt_win) &
             ms2_rt <= (rt + rt_win)

    if (!any(rt_ok)) {{
        return(NULL)
    }}

    premz_ok <- !is.na(ms2_premz) &
                ms2_premz >= (mz - mz_err) &
                ms2_premz <= (mz + mz_err)

    idx <- which(rt_ok & premz_ok)

    if (length(idx) == 0) {{
        return(NULL)
    }}

    # If multiple spectra match, choose the closest in RT
    if (length(idx) > 1) {{
        idx <- idx[which.min(abs(ms2_rt[idx] - rt))]
    }}

    sp <- ms2_sp[[idx]]

    keep <- intensity(sp) > 0

    if (sum(keep) == 0) {{
        return(NULL)
    }}

    list(
        mz = mz(sp)[keep],
        int = intensity(sp)[keep]
    )
}}


# End of legacy global MS2 matching block.
}}

# ============================= Features retained after blank filtering =============================
feat_sub <- feature_def[selected_ids, , drop = FALSE]
feat_list <- split(feat_sub, seq_len(nrow(feat_sub)))


# ============================= Feature-aware MS2 association =============================
# featureSpectra(..., features=selected_ids) scans the complete on-disk data once per
# feature in xcms 4.4.  Use the same precursor/RT criteria with a sorted precursor
# index, then load only the selected spectra in one batch.
ms2_scan_idx <- which(msLevel(xdata) == 2L)
ms2_rt <- rtime(xdata)[ms2_scan_idx]
ms2_premz <- precursorMz(xdata)[ms2_scan_idx]
valid_ms2 <- is.finite(ms2_rt) & is.finite(ms2_premz)
ms2_scan_idx <- ms2_scan_idx[valid_ms2]
ms2_rt <- ms2_rt[valid_ms2]
ms2_premz <- ms2_premz[valid_ms2]

ms2_order <- order(ms2_premz)
sorted_premz <- ms2_premz[ms2_order]
target_mz <- feature_def[selected_ids, "mzmed"]
target_rt <- feature_def[selected_ids, "rtmed"]
mz_error <- target_mz * ms2_ppm / 1e6
lower_idx <- findInterval(target_mz - mz_error, sorted_premz) + 1L
upper_idx <- findInterval(target_mz + mz_error, sorted_premz)

selected_scan_idx <- vapply(seq_along(selected_ids), function(i) {{
    if (lower_idx[i] > upper_idx[i]) return(NA_integer_)
    candidates <- lower_idx[i]:upper_idx[i]
    rt_delta <- abs(ms2_rt[ms2_order[candidates]] - target_rt[i])
    within_window <- which(rt_delta <= ms2_rt_window)
    if (length(within_window) == 0) return(NA_integer_)
    best <- candidates[within_window[which.min(rt_delta[within_window])]]
    ms2_scan_idx[ms2_order[best]]
}}, integer(1))

matched_scan_idx <- unique(selected_scan_idx[!is.na(selected_scan_idx)])
matched_source_names <- featureNames(xdata)[matched_scan_idx]
selected_spectra <- xdata[matched_scan_idx]

# xcms/MSnbase may return the subset in its own acquisition order, so the
# requested scan positions cannot be reused as positions into the returned
# object. Bind the requested stable spectrum identities to the identities
# actually returned; duplicate/missing identities are rejected with context
# instead of silently writing the wrong spectrum into the MGF.
ms2_payload <- resolve_ms2_spectra(
    requested_names = matched_source_names,
    returned_names = featureNames(selected_spectra),
    returned_mz = mz(selected_spectra),
    returned_intensity = intensity(selected_spectra),
    returned_charge = precursorCharge(selected_spectra),
    returned_polarity = polarity(selected_spectra),
    returned_precursor_mz = precursorMz(selected_spectra),
    # Subsetting XCMSnExp discards preprocessing results, including RT
    # correction. Preserve the parent's adjusted coordinate by stable ID.
    returned_rt = rtime(xdata)[match(featureNames(selected_spectra), featureNames(xdata))]
)

cat("Feature-associated MS2 spectra:", sum(!is.na(selected_scan_idx)), "\n")


# ============================= Compatibility MGF projection =============================
results <- lapply(seq_along(selected_ids), function(i) {{
    feature_id <- selected_ids[i]
    scan_idx <- selected_scan_idx[i]
    if (is.na(scan_idx)) return(NULL)
    scan_name <- as.character(featureNames(xdata)[scan_idx])
    spectrum <- ms2_payload[[scan_name]]
    if (is.null(spectrum)) {{
        stop(sprintf(
            "Internal MS2 identity error: feature %s has no bound spectrum %s",
            feature_id, scan_name))
    }}

    # The bound spectrum must be the one chosen by the official precursor/RT
    # criteria; a mismatch means the backend returned a different spectrum for
    # this stable identity and must fail loudly instead of exporting it.
    actual_precursor_mz <- spectrum$precursor_mz
    actual_rt <- spectrum$rt
    assert_ms2_identity(
        feature_id = feature_id,
        spectrum_id = scan_name,
        actual_precursor_mz = actual_precursor_mz,
        actual_rt = actual_rt,
        expected_precursor_mz = target_mz[i],
        expected_rt = target_rt[i],
        precursor_tolerance = mz_error[i],
        rt_tolerance = ms2_rt_window
    )

    sp_mz <- spectrum$mz
    sp_int <- spectrum$intensity
    keep <- !is.na(sp_mz) & !is.na(sp_int) & sp_int > 0
    if (!any(keep)) return(NULL)

    charge <- tryCatch(as.integer(spectrum$charge), error = function(e) NA_integer_)
    if (length(charge) != 1L || is.na(charge) || charge == 0L) charge <- 1L
    pol <- tryCatch(as.integer(spectrum$polarity), error = function(e) 1L)
    if (length(pol) != 1L || is.na(pol)) pol <- 1L
    # MSnbase uses 0 for negative and 1 for positive polarity.
    charge_sign <- if (pol == 0L || pol < 0L) "-" else "+"

    peak_str <- paste(
        paste(sp_mz[keep], sp_int[keep], sep = " "),
        collapse = "\\n"
    )
    block <- c(
        "BEGIN IONS",
        paste0("TITLE=", feature_id),
        sprintf("PEPMASS=%f", feature_def[feature_id, "mzmed"]),
        sprintf("RTINSECONDS=%f", feature_def[feature_id, "rtmed"]),
        sprintf("CHARGE=%d%s", abs(charge), charge_sign),
        peak_str,
        "END IONS"
    )
    list(
        feature_id = feature_id,
        spectrum_id = scan_name,
        ms2_precursor_mz = actual_precursor_mz,
        ms2_rt = actual_rt,
        mgf = block
    )
}})


# ============================= collect matched spectra =============================
success_ids <- c()
mgf_lines <- c()

# Stable source identity per selected feature (NA when unmatched), plus the
# precursor/RT actually observed on the bound spectrum. These come from the same
# object that produced the MGF peaks, so the links table is auditable.
selected_scan_names <- rep(NA_character_, length(selected_scan_idx))
has_scan <- !is.na(selected_scan_idx)
if (any(has_scan)) {{
    selected_scan_names[has_scan] <- as.character(featureNames(xdata)[selected_scan_idx[has_scan]])
}}
linked_precursor_mz <- rep(NA_real_, length(selected_ids))
linked_rt <- rep(NA_real_, length(selected_ids))
for (i in seq_along(selected_ids)) {{
    name_i <- selected_scan_names[i]
    if (!is.na(name_i)) {{
        bound <- ms2_payload[[name_i]]
        if (!is.null(bound)) {{
            linked_precursor_mz[i] <- bound$precursor_mz
            linked_rt[i] <- bound$rt
        }}
    }}
}}

for (r in results) {{
    if (!is.null(r)) {{
        success_ids <- c(success_ids, r$feature_id)
        mgf_lines <- c(mgf_lines, r$mgf)
    }}
}}

scan_uses <- table(selected_scan_idx)
write.csv(data.frame(
    feature_id = selected_ids,
    scan_index = selected_scan_idx,
    feature_precursor_mz = target_mz,
    ms2_precursor_mz = linked_precursor_mz,
    precursor_delta_da = abs(linked_precursor_mz - target_mz),
    feature_rt_seconds = target_rt,
    ms2_rt_seconds = linked_rt,
    rt_delta_seconds = abs(linked_rt - target_rt),
    scan_feature_count = as.integer(scan_uses[as.character(selected_scan_idx)]),
    status = ifelse(selected_ids %in% success_ids, "matched", "unmatched"),
    spectrum_id = selected_scan_names
), file.path(output_dir, "ms2_feature_links.csv"), row.names = FALSE)

qs_lines <- c(qs_lines, sprintf(
    "Features with matched MS2: %d / %d (%.1f%%)",
    length(success_ids), sum(keep_final),
    100 * length(success_ids) / sum(keep_final)))

writeLines(mgf_lines, output_mgf)
cat("MGF written:", output_mgf, "\\n")


# ============================= final feature table =============================

# CSV 表格 只保留有 MS2 图谱的特征, 保证 CSV 行数 = MGF 条目数, 一一对应，不会错乱

if (exists("intensity_corrected") &&
    !is.null(intensity_corrected)) {{

    final_mat <- intensity_corrected[
        success_ids,
        ,
        drop = FALSE
    ]

    final_tab <- data.frame(
        feature_id = rownames(final_mat),
        mz = feature_def[success_ids, "mzmed"],
        rt_med = feature_def[success_ids, "rtmed"],
        final_mat,
        stringsAsFactors = FALSE,
        check.names = FALSE
    )

}} else {{
    raw_quant <- feature_matrix[success_ids, , drop = FALSE]
    # 构建最终表格
    final_tab <- data.frame(
        feature_id = rownames(raw_quant),
        mz = feature_def[success_ids, "mzmed"],
        rt_med = feature_def[success_ids, "rtmed"],
        raw_quant,
        stringsAsFactors = FALSE,
        check.names = FALSE
    )
}}

# Only the network table is restricted to features with MS2 evidence.
write.csv(final_tab, file = output_ms2_csv, row.names = FALSE)

cat("CSV written:", output_csv, "\\n")
cat(
    paste(
        "Final CSV rows:",
        nrow(ms1_tab),
        "| MGF entries:",
        length(success_ids)
    ),
    "\\n"
)

if (nrow(final_tab) == length(success_ids)) {{
    cat("✓ Row count matches MGF entries.\\n")
}}


}} else {{
    if (exists("intensity_corrected") && !is.null(intensity_corrected)) {{
        final_mat <- intensity_corrected[selected_ids, , drop = FALSE]
    }} else {{
        final_mat <- feature_matrix[selected_ids, , drop = FALSE]
    }}
    final_tab <- data.frame(
        feature_id = rownames(final_mat),
        mz = feature_def[selected_ids, "mzmed"],
        rt_med = feature_def[selected_ids, "rtmed"],
        final_mat,
        stringsAsFactors = FALSE,
        check.names = FALSE
    )
    write.csv(final_tab, file = output_ms1_csv, row.names = FALSE)
    write.csv(final_tab, file = output_csv, row.names = FALSE)
    qs_lines <- c(qs_lines, "MS2 association skipped (extract_ms2=FALSE)")
    cat("CSV written without MS2 filtering:", output_csv, "\\n")
}}

# ============================= write quality summary =============================
writeLines(qs_lines, quality_summary_path)
for (line in qs_lines) cat(line, "\\n")
cat("Quality summary written:", quality_summary_path, "\\n")
"""

    # 写入临时 R 脚本
    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False) as f:
        f.write(r_script)
        r_file = f.name

    # 运行 R 脚本
    try:
        run_subprocess = _subprocess_run or subprocess.run
        result = run_subprocess(
            [_get_rscript(), r_file],
            capture_output=True,
            encoding='utf-8',
            env={**os.environ, "MOA_MEASUREMENT_NAMESPACE": f"{namespace}:{os.path.realpath(output_dir)}"},
        )
        if result.returncode != 0:
            print(f"\n[R ERROR] XCMS processing failed (exit code {result.returncode}):")
            print(result.stderr)
            print(result.stdout)
            # 把 R 侧 stderr 尾部带入异常消息, 供调用方 (error.txt / MCP) 直接呈现具体报错
            stderr = result.stderr[-3000:] if result.stderr else ""
            raise RuntimeError(
                f"Rscript (XCMS CentWave) 执行失败，退出码 {result.returncode}:\n{stderr}"
            )

    finally:
        os.unlink(r_file)
    _finalize_xcms_provenance(output_dir, namespace)


# ============================ peak_alignment_xcms_obiwarp（mzML 级 obiwarp RT 对齐）============================
def peak_alignment_xcms_obiwarp_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    bin_size: float = 1.0,
    center_sample: int | None = None,
    dist_fun: str = "cor_opt",
    local_alignment: bool = False,
    rtime_difference_threshold: float = 5.0,
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
):
    """XCMS 保留时间对齐（ObiwarpParam 曲线法，mzML 级）。

    mzML → CentWave 峰检测 → Obiwarp RT 对齐 → 峰分组 → 补峰 →
    feature_table.csv + peak_alignment_xcms_obiwarp_quality_summary.txt。

    Parameters
    ----------
    input_dir : str
        Directory containing mzML files.
    output_dir : str
        Output directory for feature table and quality summary.
    file_pattern : str, default="*.mzML"
        Pattern to match mzML files in the input directory.
    blank_pattern : str, default="Blank"
        Case-insensitive filename pattern used to exclude blank samples from
        correspondence grouping.
    n_cores : int or None, default=None
        Number of CPU cores for parallel processing. If None, uses all
        available cores minus one.
    ppm : float, default=10
        Mass accuracy (ppm) for XCMS peak detection.
    peakwidth : tuple, default=(5, 20)
        Expected chromatographic peak width range in seconds.
    snthresh : float, default=10
        Signal-to-noise ratio threshold for peak detection.
    prefilter : tuple, default=(3, 100)
        Prefilter settings for CentWave: minimum number of scans and
        minimum intensity.
    bin_size : float, default=1.0
        Bin size for the obiwarp alignment.
    center_sample : int or None, default=None
        Index of the reference sample for alignment. None lets xcms pick
        the sample closest to the median automatically.
    dist_fun : str, default="cor_opt"
        Distance function used by obiwarp.
    local_alignment : bool, default=False
        Whether local alignment is enabled.
    rtime_difference_threshold : float, default=5.0
        Maximum acceptable RT difference (seconds) between samples.
    bw : float, default=5
        Bandwidth for peak grouping.
    min_fraction : float, default=0.5
        Minimum fraction of samples in which a feature must be present.
    min_samples : int, default=2
        Minimum number of samples in which a feature must be present.
    metadata_csv : str or None, default=None
        Optional metadata CSV used only when ``grouping_scope='metadata_groups'``
        (sample identity + ``Group`` columns, optional ``SampleType``/``Role``).
    grouping_scope : str, default="pooled"
        ``"pooled"`` keeps the legacy single-group grouping. ``"metadata_groups"``
        binds each R-discovered mzML file to its metadata-declared Group by normalized
        sample identity; ``blank`` role samples are excluded, ``qc`` samples keep their
        declared group, and invalid/missing metadata raises before any R subprocess.
    group_bin_size : float or None, default=None
        Absolute m/z bin size for every ``PeakDensityParam`` in this pipeline. ``None``
        (default) derives the bin inside R from the smallest actually detected positive
        m/z times the effective ppm; an explicit strictly positive value is used as
        given. Boolean, zero, negative and non-finite values raise before R. ``bin_size``
        (the Obiwarp alignment parameter) is separate and is never reused here.
    group_ppm : float or None, default=None
        m/z-dependent mass accuracy (ppm) for every ``PeakDensityParam``. ``None``
        (default) inherits the actual centWave ``ppm`` requested for this run; explicit
        ``0`` disables the ppm term and, with no ``group_bin_size``, selects the legacy
        0.25 Da bin. Negative, non-finite and boolean values raise before R.
    """

    print("\nProcessing XCMS obiwarp RT alignment...")

    os.makedirs(output_dir, exist_ok=True)

    output_csv = os.path.join(output_dir, "feature_table.csv")
    quality_summary_path = os.path.join(
        output_dir, "peak_alignment_xcms_obiwarp_quality_summary.txt")

    namespace = "xcms:obiwarp"

    if n_cores is None:
        n_cores = max(1, os.cpu_count() - 1)  # type: ignore[operator]

    r_file_pattern = _xcms_file_pattern(file_pattern)

    grouping = _resolve_xcms_grouping(
        metadata_csv, grouping_scope, input_dir, file_pattern, blank_pattern,
        min_fraction, min_samples, ppm=ppm, group_ppm=group_ppm,
        group_bin_size=group_bin_size)
    grouping_r_code = _render_grouping_r(grouping)
    group_mass_r_code = _render_group_mass_r(grouping["mass"])
    _write_grouping_audit(output_dir, grouping["audit"])

    # centerSample 为 None 时不传该参数, 让 R 取官方默认 auto
    # （自动选最接近样本数中位数的样本作为参考）。
    center_sample_assignment = (
        ""
        if center_sample is None
        else f"obiwarp_args$centerSample <- as.integer({center_sample})"
    )

    r_script = f"""
# ============================= packages =============================
library(xcms)
library(MSnbase)
library(BiocParallel)

{_XCMS_STATE_R_HELPERS}

{_GROUP_MASS_R_HELPERS}

# ============================= parameters =============================
input_dir <- "{input_dir.replace(os.sep, '/')}"
output_dir <- "{output_dir.replace(os.sep, '/')}"
output_csv <- "{output_csv.replace(os.sep, '/')}"
quality_summary_path <- "{quality_summary_path.replace(os.sep, '/')}"

file_pattern <- {_r_string(r_file_pattern)}
blank_pattern <- {_r_string(blank_pattern)}
n_cores <- {n_cores}

ppm <- {ppm}
peakwidth <- c({peakwidth[0]}, {peakwidth[1]})
snthresh <- {snthresh}
prefilter <- c({prefilter[0]}, {prefilter[1]})

binSize <- {bin_size}
distFun <- "{dist_fun}"
localAlignment <- {"TRUE" if local_alignment else "FALSE"}
rtimeDifferenceThreshold <- {rtime_difference_threshold}

bw <- {bw}
minFraction <- {min_fraction}
minSamples <- {min_samples}


# ============================= read data =============================
mzml_files <- list.files(path = input_dir, pattern = file_pattern, full.names = TRUE)

if (length(mzml_files) == 0) {{
    stop("No .mzML files found in input_dir")
}}

{grouping_r_code}

raw_data <- readMSData(mzml_files, msLevel. = 1, mode = "onDisk", verbose = FALSE)


# ============================= peak detection =============================
ms1_data <- filterMsLevel(raw_data, 1)

# Register multicore backend — findChromPeaks uses bpparam() at call time.
register(MulticoreParam(workers = n_cores))
cwp <- CentWaveParam(
    ppm = ppm,
    peakwidth = peakwidth,
    snthresh = snthresh,
    prefilter = prefilter,
    mzCenterFun = "wMean",
    integrate = 1
)
xdata <- findChromPeaks(ms1_data, param = cwp)


# ============================= peak detection QC stats =============================
cp_mat <- chromPeaks(xdata)
qs_lines <- c(
    "XCMS obiwarp RT alignment quality summary",
    "==========================================",
    sprintf("Input files: %d", length(mzml_files)),
    sprintf("Total detected peaks: %d", nrow(cp_mat))
)

if (nrow(cp_mat) > 0) {{
    pw <- cp_mat[, "rtmax"] - cp_mat[, "rtmin"]
    pw_q <- quantile(pw, probs = c(0, 0.25, 0.5, 0.75, 1))
    qs_lines <- c(qs_lines, sprintf(
        "Peak width (rtmax-rtmin, s) quantiles: 0%%=%.2f 25%%=%.2f 50%%=%.2f 75%%=%.2f 100%%=%.2f",
        pw_q[1], pw_q[2], pw_q[3], pw_q[4], pw_q[5]))

    # per-file peak count + median width. Iterate files explicitly so that a
    # file with zero detected peaks is reported as peaks=0 instead of being
    # silently dropped by split.data.frame on the (sparse) sample index.
    for (i in seq_along(mzml_files)) {{
        idx <- which(cp_mat[, "sample"] == i)
        if (length(idx) == 0) {{
            qs_lines <- c(qs_lines, sprintf("  %s: peaks=0", basename(mzml_files[i])))
        }} else {{
            w_i <- pw[idx]
            qs_lines <- c(qs_lines, sprintf(
                "  %s: peaks=%d median_width=%.2fs",
                basename(mzml_files[i]), length(idx), median(w_i)))
        }}
    }}

    # warnings: per-file peak count outliers vs median
    file_counts <- vapply(seq_along(mzml_files), function(i) sum(cp_mat[, "sample"] == i), integer(1))
    med_count <- median(file_counts)
    low_files <- which(file_counts < 0.3 * med_count)
    if (length(low_files) > 0) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: unusually low peak count in file(s): %s (median=%d)",
            paste(basename(mzml_files[low_files]), collapse = ", "), med_count))
    }}

    # warnings: median peak width outside the configured peakwidth range
    if (pw_q[3] < peakwidth[1] || pw_q[3] > peakwidth[2]) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: median peak width %.2fs outside configured peakwidth c(%g, %g)s",
            pw_q[3], peakwidth[1], peakwidth[2]))
    }}
}}

# Pre-adjustment (raw) peak RT, captured before adjustRtime rewrites the
# peak "rt" column with aligned values. xcms 4.x has no rawChromPeaks()
# accessor, so this is the only reliable way to quantify the RT correction.
raw_peak_rt <- if (nrow(cp_mat) > 0) cp_mat[, "rt"] else numeric(0)

{group_mass_r_code}


# ============================= RT alignment (obiwarp) =============================
# 官方 ObiwarpParam 参数: binSize / centerSample / distFun / localAlignment /
# rtimeDifferenceThreshold; gapInit/gapExtend 等其余参数取官方默认。
obiwarp_args <- list(
    binSize = binSize,
    distFun = distFun,
    localAlignment = localAlignment,
    rtimeDifferenceThreshold = rtimeDifferenceThreshold
)
{center_sample_assignment}
xdata <- adjustRtime(xdata, param = do.call(ObiwarpParam, obiwarp_args))


# ============================= alignment QC stats =============================
if (length(raw_peak_rt) > 0 && nrow(chromPeaks(xdata)) == length(raw_peak_rt)) {{
    adj_rt <- chromPeaks(xdata)[, "rt"]
    rt_shift <- abs(adj_rt - raw_peak_rt)
    qs_lines <- c(qs_lines, sprintf(
        "RT correction: median abs shift = %.3fs, max = %.3fs (n=%d)",
        median(rt_shift), max(rt_shift), length(rt_shift)))
}}


# ============================= Peak grouping =============================
pdp <- PeakDensityParam(
    sampleGroups = sample_groups,
    bw = bw,
    minFraction = minFraction,
    minSamples = minSamples,
    binSize = groupBinSize,
    ppm = groupPpm
)
xdata <- groupChromPeaks(xdata, param = pdp)


# ============================= Gap filling =============================
xdata <- fillChromPeaks(xdata, param = ChromPeakAreaParam())

# Final actual correspondence: audit the effective m/z tolerance against the
# actually detected group members (gap-filled cells are excluded).
write_feature_group_mass_audit(xdata, output_dir, groupBinSize, groupPpm)


# ============================= gap-filling QC =============================
cpd <- chromPeakData(xdata)
if (nrow(cpd) > 0) {{
    filled <- sum(cpd$is_filled %in% TRUE)
    qs_lines <- c(qs_lines, sprintf(
        "Gap-filling: %d/%d peaks filled (%.1f%%)",
        filled, nrow(cpd), 100 * filled / nrow(cpd)))
}}


# ============================= Feature matrix and definitions =============================
feature_matrix <- featureValues(xdata, value = "into")
feature_def <- featureDefinitions(xdata)
write_measurement_state(xdata, output_dir, colnames(feature_matrix))

saveRDS(xdata, file.path(output_dir, "xcms_object.rds"))
feature_def_export <- as.data.frame(lapply(feature_def, function(column) {{
    if (is.list(column))
        vapply(column, function(value) paste(value, collapse = ";"), "")
    else column
}}), check.names = FALSE)
write.csv(
    cbind(feature_id = rownames(feature_def), feature_def_export),
    file.path(output_dir, "feature_definitions.csv"),
    row.names = FALSE
)
write.csv(
    data.frame(feature_id = rownames(feature_matrix), feature_matrix,
               check.names = FALSE),
    file.path(output_dir, "feature_values_into.csv"),
    row.names = FALSE
)
writeLines(
    capture.output(processHistory(xdata)),
    file.path(output_dir, "xcms_process_history.txt")
)

qs_lines <- c(qs_lines, sprintf("Features: %d", nrow(feature_def)))


# ============================= final feature table =============================
final_tab <- data.frame(
    feature_id = rownames(feature_matrix),
    mz = feature_def[, "mzmed"],
    rt_med = feature_def[, "rtmed"],
    feature_matrix,
    stringsAsFactors = FALSE,
    check.names = FALSE
)
write.csv(final_tab, file = output_csv, row.names = FALSE)

cat("CSV written:", output_csv, "\\n")
cat(paste("Final CSV rows:", nrow(final_tab)), "\\n")


# ============================= write quality summary =============================
writeLines(qs_lines, quality_summary_path)
for (line in qs_lines) cat(line, "\\n")
cat("Quality summary written:", quality_summary_path, "\\n")
"""

    # 写入临时 R 脚本
    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False) as f:
        f.write(r_script)
        r_file = f.name

    # 运行 R 脚本
    try:
        result = subprocess.run(
            [_get_rscript(), r_file],
            capture_output=True,
            encoding='utf-8',
            env={**os.environ, "MOA_MEASUREMENT_NAMESPACE": f"{namespace}:{os.path.realpath(output_dir)}"},
        )
        if result.returncode != 0:
            print(f"\n[R ERROR] XCMS obiwarp alignment failed (exit code {result.returncode}):")
            print(result.stderr)
            print(result.stdout)
            # 把 R 侧 stderr 尾部带入异常消息, 供调用方 (error.txt / MCP) 直接呈现具体报错
            stderr = result.stderr[-3000:] if result.stderr else ""
            raise RuntimeError(
                f"Rscript (XCMS obiwarp) 执行失败，退出码 {result.returncode}:\n{stderr}"
            )
    finally:
        os.unlink(r_file)
    _finalize_xcms_provenance(output_dir, namespace)


# ======================== peak_alignment_xcms_loess_peakgroups（mzML 级 PeakGroups RT 对齐）========================
def peak_alignment_xcms_loess_peakgroups_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    span: float = 0.2,
    peakgroups_min_fraction: float = 0.9,
    extra_peaks: float = 1,
    family: str = "gaussian",
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
):
    """XCMS 保留时间对齐（PeakGroupsParam LOESS 法，mzML 级）。

    mzML → CentWave 峰检测 → 初始分组（hook peaks）→ PeakGroups LOESS RT 对齐
    → 最终再分组 → 补峰 → feature_table.csv +
    peak_alignment_xcms_loess_peakgroups_quality_summary.txt。

    Parameters
    ----------
    input_dir : str
        Directory containing mzML files.
    output_dir : str
        Output directory for feature table and quality summary.
    file_pattern : str, default="*.mzML"
        Pattern to match mzML files in the input directory.
    blank_pattern : str, default="Blank"
        Case-insensitive filename pattern used to exclude blank samples from
        correspondence grouping.
    n_cores : int or None, default=None
        Number of CPU cores for parallel processing. If None, uses all
        available cores minus one.
    ppm : float, default=10
        Mass accuracy (ppm) for XCMS peak detection.
    peakwidth : tuple, default=(5, 20)
        Expected chromatographic peak width range in seconds.
    snthresh : float, default=10
        Signal-to-noise ratio threshold for peak detection.
    prefilter : tuple, default=(3, 100)
        Prefilter settings for CentWave: minimum number of scans and
        minimum intensity.
    span : float, default=0.2
        LOESS 平滑参数 span（PeakGroupsParam）。
    peakgroups_min_fraction : float, default=0.9
        初始分组（hook peaks）所需的最小样本比例，供 PeakGroupsParam 定义参考峰群。
    extra_peaks : float, default=1
        每个参考峰群额外允许的峰数（PeakGroupsParam extraPeaks）。
    family : str, default="gaussian"
        LOESS 拟合使用的分布族（"gaussian" 或 "symmetric"）。
    bw : float, default=5
        Bandwidth for peak grouping.
    min_fraction : float, default=0.5
        Minimum fraction of samples in which a feature must be present.
    min_samples : int, default=2
        Minimum number of samples in which a feature must be present.
    metadata_csv : str or None, default=None
        Optional metadata CSV used only when ``grouping_scope='metadata_groups'``
        (sample identity + ``Group`` columns, optional ``SampleType``/``Role``).
    grouping_scope : str, default="pooled"
        ``"pooled"`` keeps the legacy single-group grouping. ``"metadata_groups"``
        binds each R-discovered mzML file to its metadata-declared Group by normalized
        sample identity; ``blank`` role samples are excluded, ``qc`` samples keep their
        declared group, and invalid/missing metadata raises before any R subprocess.
    group_bin_size : float or None, default=None
        Absolute m/z bin size for every ``PeakDensityParam`` in this pipeline. ``None``
        (default) derives the bin inside R from the smallest actually detected positive
        m/z times the effective ppm; an explicit strictly positive value is used as
        given. Boolean, zero, negative and non-finite values raise before R. ``bin_size``
        (the Obiwarp alignment parameter) is separate and is never reused here.
    group_ppm : float or None, default=None
        m/z-dependent mass accuracy (ppm) for every ``PeakDensityParam``. ``None``
        (default) inherits the actual centWave ``ppm`` requested for this run; explicit
        ``0`` disables the ppm term and, with no ``group_bin_size``, selects the legacy
        0.25 Da bin. Negative, non-finite and boolean values raise before R.
    """

    print("\nProcessing XCMS loess peakgroups RT alignment...")

    os.makedirs(output_dir, exist_ok=True)

    output_csv = os.path.join(output_dir, "feature_table.csv")
    quality_summary_path = os.path.join(
        output_dir, "peak_alignment_xcms_loess_peakgroups_quality_summary.txt")

    namespace = "xcms:loess_peakgroups"

    if n_cores is None:
        n_cores = max(1, os.cpu_count() - 1)  # type: ignore[operator]

    r_file_pattern = _xcms_file_pattern(file_pattern)

    grouping = _resolve_xcms_grouping(
        metadata_csv, grouping_scope, input_dir, file_pattern, blank_pattern,
        min_fraction, min_samples, ppm=ppm, group_ppm=group_ppm,
        group_bin_size=group_bin_size)
    grouping_r_code = _render_grouping_r(grouping)
    group_mass_r_code = _render_group_mass_r(grouping["mass"])
    _write_grouping_audit(output_dir, grouping["audit"])

    r_script = f"""
# ============================= packages =============================
library(xcms)
library(MSnbase)
library(BiocParallel)

{_XCMS_STATE_R_HELPERS}

{_GROUP_MASS_R_HELPERS}

# ============================= parameters =============================
input_dir <- "{input_dir.replace(os.sep, '/')}"
output_dir <- "{output_dir.replace(os.sep, '/')}"
output_csv <- "{output_csv.replace(os.sep, '/')}"
quality_summary_path <- "{quality_summary_path.replace(os.sep, '/')}"

file_pattern <- {_r_string(r_file_pattern)}
blank_pattern <- {_r_string(blank_pattern)}
n_cores <- {n_cores}

ppm <- {ppm}
peakwidth <- c({peakwidth[0]}, {peakwidth[1]})
snthresh <- {snthresh}
prefilter <- c({prefilter[0]}, {prefilter[1]})

span <- {span}
peakgroupsMinFraction <- {peakgroups_min_fraction}
extraPeaks <- {extra_peaks}
smoothFamily <- "{family}"

bw <- {bw}
minFraction <- {min_fraction}
minSamples <- {min_samples}


# ============================= read data =============================
mzml_files <- list.files(path = input_dir, pattern = file_pattern, full.names = TRUE)

if (length(mzml_files) == 0) {{
    stop("No .mzML files found in input_dir")
}}

{grouping_r_code}

raw_data <- readMSData(mzml_files, msLevel. = 1, mode = "onDisk", verbose = FALSE)


# ============================= peak detection =============================
ms1_data <- filterMsLevel(raw_data, 1)

# Register multicore backend — findChromPeaks uses bpparam() at call time.
register(MulticoreParam(workers = n_cores))
cwp <- CentWaveParam(
    ppm = ppm,
    peakwidth = peakwidth,
    snthresh = snthresh,
    prefilter = prefilter,
    mzCenterFun = "wMean",
    integrate = 1
)
xdata <- findChromPeaks(ms1_data, param = cwp)


# ============================= peak detection QC stats =============================
cp_mat <- chromPeaks(xdata)
qs_lines <- c(
    "XCMS loess peakgroups RT alignment quality summary",
    "===================================================",
    sprintf("Input files: %d", length(mzml_files)),
    sprintf("Total detected peaks: %d", nrow(cp_mat))
)

if (nrow(cp_mat) > 0) {{
    pw <- cp_mat[, "rtmax"] - cp_mat[, "rtmin"]
    pw_q <- quantile(pw, probs = c(0, 0.25, 0.5, 0.75, 1))
    qs_lines <- c(qs_lines, sprintf(
        "Peak width (rtmax-rtmin, s) quantiles: 0%%=%.2f 25%%=%.2f 50%%=%.2f 75%%=%.2f 100%%=%.2f",
        pw_q[1], pw_q[2], pw_q[3], pw_q[4], pw_q[5]))

    # per-file peak count + median width. Iterate files explicitly so that a
    # file with zero detected peaks is reported as peaks=0 instead of being
    # silently dropped by split.data.frame on the (sparse) sample index.
    for (i in seq_along(mzml_files)) {{
        idx <- which(cp_mat[, "sample"] == i)
        if (length(idx) == 0) {{
            qs_lines <- c(qs_lines, sprintf("  %s: peaks=0", basename(mzml_files[i])))
        }} else {{
            w_i <- pw[idx]
            qs_lines <- c(qs_lines, sprintf(
                "  %s: peaks=%d median_width=%.2fs",
                basename(mzml_files[i]), length(idx), median(w_i)))
        }}
    }}

    # warnings: per-file peak count outliers vs median
    file_counts <- vapply(seq_along(mzml_files), function(i) sum(cp_mat[, "sample"] == i), integer(1))
    med_count <- median(file_counts)
    low_files <- which(file_counts < 0.3 * med_count)
    if (length(low_files) > 0) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: unusually low peak count in file(s): %s (median=%d)",
            paste(basename(mzml_files[low_files]), collapse = ", "), med_count))
    }}

    # warnings: median peak width outside the configured peakwidth range
    if (pw_q[3] < peakwidth[1] || pw_q[3] > peakwidth[2]) {{
        qs_lines <- c(qs_lines, sprintf(
            "WARNING: median peak width %.2fs outside configured peakwidth c(%g, %g)s",
            pw_q[3], peakwidth[1], peakwidth[2]))
    }}
}}

# Pre-adjustment (raw) peak RT, captured before adjustRtime rewrites the
# peak "rt" column with aligned values. xcms 4.x has no rawChromPeaks()
# accessor, so this is the only reliable way to quantify the RT correction.
raw_peak_rt <- if (nrow(cp_mat) > 0) cp_mat[, "rt"] else numeric(0)

{group_mass_r_code}


# ============================= initial grouping (hook peaks) =============================
# 官方 PeakGroups 工作流: 必须先做一次初始分组定义 hook peaks 供
# PeakGroupsParam 使用; adjustRtime 会清除 correspondence 结果,
# 因此对齐后需要再做最终分组得到特征。
pdp_hook <- PeakDensityParam(
    sampleGroups = sample_groups,
    bw = bw,
    minFraction = peakgroupsMinFraction,
    minSamples = 1,
    binSize = groupBinSize,
    ppm = groupPpm
)
xdata <- groupChromPeaks(xdata, param = pdp_hook)


# ============================= RT alignment (loess peakgroups) =============================
# xcms 4.4 cannot fit PeakGroupsParam when all samples have exactly the same
# RT coordinate (the internal deviation range is zero). Detect that valid
# no-op case before dispatching to the official fitter.
cp_rt <- chromPeaks(xdata)
sample_rt_medians <- tapply(cp_rt[, "rt"], cp_rt[, "sample"], median, na.rm = TRUE)
finite_sample_rt <- sample_rt_medians[is.finite(sample_rt_medians)]
peakgroups_alignment_applied <- FALSE
if (length(finite_sample_rt) >= 2 && diff(range(finite_sample_rt)) > 1e-8) {{
    xdata <- adjustRtime(
        xdata,
        param = PeakGroupsParam(
            smooth = "loess",
            span = span,
            minFraction = peakgroupsMinFraction,
            extraPeaks = extraPeaks,
            family = smoothFamily
        )
    )
    peakgroups_alignment_applied <- TRUE
}} else {{
    qs_lines <- c(qs_lines, "PeakGroups RT correction skipped: no inter-sample RT variation")
}}


# ============================= hook peak groups used (RT alignment QC) =============================
# 只读 processHistory: 对齐后 PeakGroupsParam@peakGroupsMatrix 为实际用于 RT 校正的
# 参考峰组矩阵, 行数即官方 message "using N peak groups" 的 N —— 纳入质量摘要便于诊断。
pg_groups_n <- NA_integer_
proc_hist <- processHistory(xdata)
if (length(proc_hist) > 0) {{
    for (ph in rev(proc_hist)) {{
        if (is(ph@param, "PeakGroupsParam")) {{
            pg_mat <- ph@param@peakGroupsMatrix
            if (is.matrix(pg_mat) && nrow(pg_mat) > 0) {{
                pg_groups_n <- nrow(pg_mat)
            }}
            break
        }}
    }}
}}
if (!is.na(pg_groups_n)) {{
    qs_lines <- c(qs_lines, sprintf("Peak groups used: %d", pg_groups_n))
}}


# ============================= alignment QC stats =============================
if (length(raw_peak_rt) > 0 && nrow(chromPeaks(xdata)) == length(raw_peak_rt)) {{
    adj_rt <- chromPeaks(xdata)[, "rt"]
    rt_shift <- abs(adj_rt - raw_peak_rt)
    qs_lines <- c(qs_lines, sprintf(
        "RT correction: median abs shift = %.3fs, max = %.3fs (n=%d)",
        median(rt_shift), max(rt_shift), length(rt_shift)))
}}


# ============================= final peak grouping =============================
pdp_final <- PeakDensityParam(
    sampleGroups = sample_groups,
    bw = bw,
    minFraction = minFraction,
    minSamples = minSamples,
    binSize = groupBinSize,
    ppm = groupPpm
)
xdata <- groupChromPeaks(xdata, param = pdp_final)


# ============================= Gap filling =============================
xdata <- fillChromPeaks(xdata, param = ChromPeakAreaParam())

# Final actual correspondence: audit the effective m/z tolerance against the
# actually detected group members (gap-filled cells are excluded).
write_feature_group_mass_audit(xdata, output_dir, groupBinSize, groupPpm)


# ============================= gap-filling QC =============================
cpd <- chromPeakData(xdata)
if (nrow(cpd) > 0) {{
    filled <- sum(cpd$is_filled %in% TRUE)
    qs_lines <- c(qs_lines, sprintf(
        "Gap-filling: %d/%d peaks filled (%.1f%%)",
        filled, nrow(cpd), 100 * filled / nrow(cpd)))
}}


# ============================= Feature matrix and definitions =============================
feature_matrix <- featureValues(xdata, value = "into")
feature_def <- featureDefinitions(xdata)
write_measurement_state(xdata, output_dir, colnames(feature_matrix))

saveRDS(xdata, file.path(output_dir, "xcms_object.rds"))
feature_def_export <- as.data.frame(lapply(feature_def, function(column) {{
    if (is.list(column))
        vapply(column, function(value) paste(value, collapse = ";"), "")
    else column
}}), check.names = FALSE)
write.csv(
    cbind(feature_id = rownames(feature_def), feature_def_export),
    file.path(output_dir, "feature_definitions.csv"),
    row.names = FALSE
)
write.csv(
    data.frame(feature_id = rownames(feature_matrix), feature_matrix,
               check.names = FALSE),
    file.path(output_dir, "feature_values_into.csv"),
    row.names = FALSE
)
writeLines(
    capture.output(processHistory(xdata)),
    file.path(output_dir, "xcms_process_history.txt")
)

qs_lines <- c(qs_lines, sprintf("Features: %d", nrow(feature_def)))


# ============================= final feature table =============================
final_tab <- data.frame(
    feature_id = rownames(feature_matrix),
    mz = feature_def[, "mzmed"],
    rt_med = feature_def[, "rtmed"],
    feature_matrix,
    stringsAsFactors = FALSE,
    check.names = FALSE
)
write.csv(final_tab, file = output_csv, row.names = FALSE)

cat("CSV written:", output_csv, "\\n")
cat(paste("Final CSV rows:", nrow(final_tab)), "\\n")


# ============================= write quality summary =============================
writeLines(qs_lines, quality_summary_path)
for (line in qs_lines) cat(line, "\\n")
cat("Quality summary written:", quality_summary_path, "\\n")
"""

    # 写入临时 R 脚本
    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False) as f:
        f.write(r_script)
        r_file = f.name

    # 运行 R 脚本
    try:
        result = subprocess.run(
            [_get_rscript(), r_file],
            capture_output=True,
            encoding='utf-8',
            env={**os.environ, "MOA_MEASUREMENT_NAMESPACE": f"{namespace}:{os.path.realpath(output_dir)}"},
        )
        if result.returncode != 0:
            print(f"\n[R ERROR] XCMS loess peakgroups alignment failed (exit code {result.returncode}):")
            print(result.stderr)
            print(result.stdout)
            # 把 R 侧 stderr 尾部带入异常消息, 供调用方 (error.txt / MCP) 直接呈现具体报错
            stderr = result.stderr[-3000:] if result.stderr else ""
            raise RuntimeError(
                f"Rscript (XCMS loess peakgroups) 执行失败，退出码 {result.returncode}:\n{stderr}"
            )
    finally:
        os.unlink(r_file)
    _finalize_xcms_provenance(output_dir, namespace)


# ============================= peak_alignment_xcms_loess（跨运行 RT 校正）=============================

def _discover_feature_tables(input_dir: str):
    """发现 input_dir 中的运行级特征表 CSV（多文件对齐的输入约定）。

    约定（按优先级）:
      1. input_dir 根目录下直接放置 ≥2 个 *.csv（Layout A: 多个运行表）
      2. input_dir 下唯一子目录内的所有 *.csv（Layout B: 一个子目录含多个运行表）
      3. input_dir 根目录下仅 1 个 *.csv（合并表，退化为单表直通）

    返回按文件名排序的 CSV 绝对路径列表；未找到抛 FileNotFoundError。
    """
    input_abs = os.path.abspath(input_dir)
    if not os.path.isdir(input_abs):
        raise FileNotFoundError(f"input_dir 不存在: {input_abs}")

    top_csv = sorted(glob.glob(os.path.join(input_abs, "*.csv")))
    if len(top_csv) >= 2:
        return top_csv

    subdirs = [
        os.path.join(input_abs, d)
        for d in sorted(os.listdir(input_abs))
        if os.path.isdir(os.path.join(input_abs, d))
        and d not in {"companions", "_canonical_inputs", "_abc_handoff"}
    ]
    if len(subdirs) == 1:
        sub_csv = sorted(glob.glob(os.path.join(subdirs[0], "*.csv")))
        if sub_csv:
            return sub_csv

    if len(top_csv) == 1:
        return top_csv

    raise FileNotFoundError(
        f"在 {input_abs} 中未找到特征表 CSV。已尝试: 根目录 *.csv、唯一子目录 *.csv。"
    )

def _read_feature_table(path: str):
    """读取并校验单个运行级特征表 CSV。

    期望列格式: feature_id,mz,rt_med,<sample1>,<sample2>,...
    缺少 feature_id/mz/rt_med 或没有样本列时抛 ValueError（附列候选清单）。
    """
    return normalize_feature_table(read_table(path))

def _load_all_tables(table_paths):
    """读取所有特征表，返回 [{path, df, sample_cols}]。"""
    return [
        {"path": p, "df": df, "sample_cols": sc}
        for p in table_paths
        for df, sc in [_read_feature_table(p)]
    ]

def _pick_reference(loaded, reference_file=None):
    """选择参考表：显式指定，否则取特征行数最多者。"""
    if reference_file is not None:
        ref_abs = os.path.abspath(reference_file)
        for item in loaded:
            if os.path.abspath(item["path"]) == ref_abs:
                return item
        raise ValueError(
            f"参考表 {ref_abs} 不在输入文件列表中: {[i['path'] for i in loaded]}"
        )
    return max(loaded, key=lambda it: len(it["df"]))

def _write_degenerate_result(output_abs, tool_name, df, source_path):
    """单表（合并表）退化路径：rt_corrected = rt_med，直通输出。"""
    df = df.copy()
    df["rt_corrected"] = df["rt_med"]
    result_path = os.path.join(output_abs, f"{tool_name}_result.csv")
    df.to_csv(result_path, index=False)
    report_path = os.path.join(output_abs, f"{tool_name}_report.txt")
    with open(report_path, "w") as f:
        f.write(
            f"{tool_name} 对齐报告\n"
            f"==================\n"
            f"输入: 仅一张表（合并表），退化为按原 RT 直通校正。\n"
            f"文件: {source_path}\n"
            f"行数: {len(df)}\n"
        )
    return result_path


def peak_alignment_xcms_loess_impl(
    input_dir: str,
    output_dir: str,
    mz_tol: float = 0.01,
    span: float = 0.6,
    min_matches: int = 10,
    rt_outlier_k: float = 3.0,
    reference_file: str | None = None,
) -> None:
    """
    基于 R stats::loess 的自定义 CSV 级保留时间校正（不等价于
    xcms::adjustRtime(PeakGroupsParam)）。

    对每个非参考运行表，在 m/z 容差内将特征与参考表匹配，
    拟合 m/z 依赖的 RT 偏差 dev = rt_ref - rt_query 的 loess 曲线，
    用该曲线校正所有特征 RT 并合并对齐。匹配对数不足时退化为中位常数偏移。

    需要 R（stats::loess 为基础包，无需新装任何 R 包）；Rscript 由
    src/tools/_shared.py 的 _get_rscript() 定位。

    输入约定见 _discover_feature_tables docstring。

    Parameters
    ----------
    input_dir : str
        输入目录，含多个运行级特征表 CSV（feature_id,mz,rt_med,<sample>...）。
    output_dir : str
        输出目录。核心结果 peak_alignment_xcms_loess_result.csv + 每运行校正表 + 报告 txt。
    mz_tol : float, default=0.01
        跨运行特征匹配的 m/z 容差（Da）。
    span : float, default=0.6
        stats::loess 平滑参数 span（0–1）。
    min_matches : int, default=10
        拟合所需的最小匹配对数；低于此值退化为中位常数偏移校正。
    rt_outlier_k : float, default=3.0
        RT 合理性护栏强度（MAD 倍数）。先拟合 loess, 剔除残差超过
        rt_outlier_k×MAD(residuals) 的异常匹配对（m/z 容差过松产生的跨特征
        伪匹配 / 离群点）后重新拟合, 防止荒谬校正；设 0 关闭护栏。
    reference_file : str, optional
        显式指定参考表文件；默认取特征行数最多者。
    """
    print("\n[xcms-loess] 开始跨运行保留时间校正...")
    os.makedirs(output_dir, exist_ok=True)
    output_abs = os.path.abspath(output_dir)

    table_paths = _discover_feature_tables(input_dir)
    loaded = _load_all_tables(table_paths)
    ref = _pick_reference(loaded, reference_file)

    if len(loaded) == 1:
        result_path = _write_degenerate_result(
            output_abs, "peak_alignment_xcms_loess", ref["df"], ref["path"])
        print(f"  单表退化路径完成: {result_path}")
        return

    # R reads separate canonical views; producer CSVs remain byte-for-byte unchanged.
    canonical_dir = os.path.join(output_abs, "_canonical_inputs")
    os.makedirs(canonical_dir, exist_ok=True)
    canonical_paths = {}
    for item in loaded:
        view_path = os.path.join(canonical_dir, os.path.basename(item["path"]))
        if view_path in canonical_paths.values():
            raise ValueError("不同输入文件具有相同名称，无法唯一标识运行")
        item["df"].to_csv(view_path, index=False)
        canonical_paths[item["path"]] = view_path
    ref_path = canonical_paths[ref["path"]]
    query_paths = [canonical_paths[t["path"]] for t in loaded if t is not ref]

    r_script = _r_libpaths_prefix() + "\n" + r"""# -*- encoding: utf-8 -*-

args <- commandArgs(trailingOnly = TRUE)
ref_file     <- args[1]
query_files  <- unlist(strsplit(args[2], "|", fixed = TRUE))
out_dir      <- args[3]
mz_tol       <- as.numeric(args[4])
span         <- as.numeric(args[5])
min_matches  <- as.integer(args[6])
rt_outlier_k <- as.numeric(args[7])

read_tbl <- function(f) {
  d <- read.csv(f, check.names = FALSE, stringsAsFactors = FALSE, colClasses = c(feature_id = "character"))
  d$mz     <- as.numeric(d$mz)
  d$rt_med <- as.numeric(d$rt_med)
  d
}

ref <- read_tbl(ref_file)
ref <- ref[order(ref$mz), , drop = FALSE]

report <- c(
  "xcms-loess 自定义 CSV 对齐报告（非官方 PeakGroupsParam）",
  "==================",
  sprintf("参考表: %s (特征数 %d)", basename(ref_file), nrow(ref))
)

# 参考表自身按原 RT 直通纳入
ref$rt_corrected <- ref$rt_med
ref$run_id <- basename(ref_file)
write.csv(
  ref,
  file.path(out_dir, paste0(sub("\\.csv$", "", basename(ref_file)), "_rt_corrected.csv")),
  row.names = FALSE
)

for (f in query_files) {
  q <- read_tbl(f)
  # m/z 最近邻匹配（容差内，逐 query 行取最近 ref 行）
  ridx <- rep(NA_integer_, nrow(q))
  ii <- findInterval(q$mz, ref$mz)
  for (i in seq_len(nrow(q))) {
    cand <- integer(0)
    if (ii[i] >= 1 && ii[i] <= nrow(ref)) cand <- c(cand, ii[i])
    if (ii[i] + 1 <= nrow(ref))           cand <- c(cand, ii[i] + 1)
    if (length(cand) == 0) next
    best <- cand[which.min(abs(ref$mz[cand] - q$mz[i]))]
    if (abs(ref$mz[best] - q$mz[i]) <= mz_tol) ridx[i] <- best
  }
  matched <- which(!is.na(ridx))
  matched_dev <- ref$rt_med[ridx[matched]] - q$rt_med[matched]

  fit <- NULL
  n_drop <- 0L
  if (length(matched_dev) >= min_matches) {
    fit_df <- data.frame(mz = q$mz[matched], dev = matched_dev)
    fit <- tryCatch(loess(dev ~ mz, data = fit_df, span = span), error = function(e) NULL)
    # RT 合理性护栏: 剔除残差 > rt_outlier_k × MAD 的异常匹配对 (m/z 容差过松产生的
    # 跨特征伪匹配 / 离群点) 后重新拟合, 防止其扭曲 loess 曲线导致荒谬校正。
    if (!is.null(fit) && rt_outlier_k > 0) {
      resid <- fit$residuals
      keep <- !is.na(resid) & abs(resid) <= rt_outlier_k * stats::mad(resid, na.rm = TRUE)
      n_drop <- sum(!keep)
      if (n_drop > 0 && sum(keep) >= min_matches) {
        fit <- tryCatch(loess(dev ~ mz, data = fit_df[keep, , drop = FALSE], span = span),
                        error = function(e) NULL)
      }
    }
  }
  if (!is.null(fit)) {
    q$rt_corrected <- q$rt_med + predict(fit, newdata = q)
    # 剔除伪匹配后重拟合的 loess 在极端 m/z 处可能无可估邻域 (predict NA) →
    # 回落为中位常数偏移, 保证输出完整 (不产出 NA 校正)。
    na_pred <- is.na(q$rt_corrected)
    if (any(na_pred)) {
      q$rt_corrected[na_pred] <- q$rt_med[na_pred] + median(matched_dev)
    }
  } else if (length(matched_dev) > 0) {
    q$rt_corrected <- q$rt_med + median(matched_dev)
  } else {
    q$rt_corrected <- q$rt_med
  }

  correction <- q$rt_corrected - q$rt_med
  med_raw  <- if (length(matched_dev) > 0) median(abs(matched_dev)) else NA
  med_post <- if (length(matched_dev) > 0) median(abs(matched_dev - correction[matched])) else NA
  report <- c(report,
    sprintf("表 %s: 匹配 %d 对, 校正前中位|RT偏差|=%.4g, 校正后中位|RT偏差|=%.4g%s",
            basename(f), length(matched_dev), med_raw, med_post,
            if (n_drop > 0) sprintf(", 剔除异常对 %d", n_drop) else ""))

  q$run_id <- basename(f)
  write.csv(
    q,
    file.path(out_dir, paste0(sub("\\.csv$", "", basename(f)), "_rt_corrected.csv")),
    row.names = FALSE
  )
}

writeLines(report, file.path(out_dir, "peak_alignment_xcms_loess_report.txt"))
"""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False, encoding='utf-8') as f:
        f.write(r_script)
        r_file = f.name

    try:
        result = subprocess.run(
            [_get_rscript(), r_file, ref_path, "|".join(query_paths), output_abs,
             str(mz_tol), str(span), str(min_matches), str(rt_outlier_k)],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            stderr = result.stderr[-3000:] if result.stderr else ""
            raise RuntimeError(
                f"Rscript (xcms-loess) 执行失败，退出码 {result.returncode}:\n{stderr}"
            )
    finally:
        os.unlink(r_file)

    corrected_files = sorted(glob.glob(os.path.join(output_abs, "*_rt_corrected.csv")))
    if not corrected_files:
        raise RuntimeError("R 未生成 *_rt_corrected.csv，对齐失败")
    frames = [read_table(cf) for cf in corrected_files]
    combined = pd.concat(frames, ignore_index=True, sort=False)
    result_path = os.path.join(output_abs, "peak_alignment_xcms_loess_result.csv")
    combined.to_csv(result_path, index=False)
    print(f"  ✅ xcms-loess 对齐完成: {result_path} ({len(combined)} 行)")
