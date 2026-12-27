"""Bounded, source-traceable MS1 EIC diagnostics read from real mzML scans.

This module answers one narrow question: for a bounded set of features and samples,
what does the *actually acquired* MS1 signal look like inside an explicit m/z (ppm)
and RT (seconds) window?  It reads the mzML binary arrays instead of inferring a
peak width from an abundance matrix, keeps the source spectrum id for every point,
and reports ``unavailable`` (with a reason) whenever the sampled trace cannot
support a FWHM estimate.

Hard facts this tool preserves:

- RT is returned in seconds.  mzML ``scan start time`` is converted from its explicit
  unit (``UO:0000031`` minute / ``UO:0000010`` second); an unknown unit is reported,
  never assumed.
- Polarity comes from the actual scan CV terms.  When ``ion_mode`` is given only that
  polarity is used; an unknown polarity is never guessed.
- Binary arrays are decoded from ``32-bit float``/``64-bit float`` with ``no
  compression``/``zlib``, including ``.mzML.gz`` files.  Any other encoding, a corrupt
  base64/zlib payload, mismatched array lengths, a mismatched ``defaultArrayLength``, or
  non-finite / non-positive m/z / negative intensity makes the whole file fail with an
  explicit status; the tool never substitutes a fabricated or truncated zero.
- ``ion_mode`` comes from the actual scan CV terms.  A file's observed polarity is
  recorded as-is (``observed``/``mixed``/``unobserved``); an unknown or mixed polarity is
  never silently relabelled as positive or negative.
- Feature and sample selection uses explicit metadata roles/groups plus real
  acquisition order.  A missing QC/blank/group role is reported, not invented.
- ``max_features``/``max_samples`` are a configurable resource budget for this call,
  not a permanent capability limit.

Public entry point: :func:`collect_lcms_signal_diagnostics`.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import csv
import gzip
import json
import re
import math
import numbers
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np

from src.table_contracts import normalize_feature_table, read_table, sample_name

__all__ = ["collect_lcms_signal_diagnostics", "UnsupportedMzMLEncoding", "MzMLDecodeError",
           "InvalidMeasurementError"]

TOOL_NAME = "lcms_signal_diagnostics"
TOOL_VERSION = "1.0"

# mzML controlled vocabulary accessions used by this reader.
_MZ_ARRAY = "MS:1000514"
_INTENSITY_ARRAY = "MS:1000515"
_MS_LEVEL = "MS:1000511"
_POSITIVE = "MS:1000130"
_NEGATIVE = "MS:1000129"
_SCAN_START_TIME = "MS:1000016"
_FLOAT32 = "MS:1000521"
_FLOAT64 = "MS:1000523"
_ZLIB = "MS:1000574"
_NO_COMPRESSION = "MS:1000576"
_UO_SECOND = "UO:0000010"
_UO_MINUTE = "UO:0000031"

_PRECISION_DTYPE = {_FLOAT32: "<f4", _FLOAT64: "<f8"}

# A local FWHM is only reported when the sampled trace has at least this many points.
MIN_FWHM_POINTS = 5
BASELINE_METHOD = "minimum_of_rt_window_trace"

_ROLE_COLUMNS = ("sample_type", "sampletype", "sample_role", "role", "type")
_GROUP_COLUMNS = ("group", "group_id", "condition", "class")
_SAMPLE_COLUMNS = ("sample", "sample_id", "sampleid", "sample_name", "name")
_TIME_COLUMNS = ("acquisition_time", "acquisitiontime", "acq_time", "timestamp",
                 "run_start_time", "run_time", "date")


_QC_TOKENS = frozenset({
    "qc", "quality control", "quality_control", "quality-control", "pool",
    "pooled", "pooled qc", "qc sample", "quality control sample",
})
_BLANK_TOKENS = frozenset({
    "blank", "solvent", "solvent blank", "method blank", "double blank", "process blank",
})

_EIC_POINT_COLUMNS = ("feature_id", "sample_id", "spectrum_id", "rt_seconds", "summed_intensity")
_DIAGNOSTIC_COLUMNS = (
    "feature_id", "sample_id", "source_file", "ion_mode", "point_count",
    "rt_window_start_seconds", "rt_window_end_seconds",
    "trace_rt_start_seconds", "trace_rt_end_seconds",
    "apex_rt_seconds", "apex_summed_intensity", "local_baseline_intensity",
    "baseline_method", "fwhm_seconds", "fwhm_status", "evaluable", "reason",
)


class MzMLDecodeError(RuntimeError):
    """A binary array could not be decoded for a reason that is not "unsupported"."""


class UnsupportedMzMLEncoding(MzMLDecodeError):
    """The binary array precision/compression is not supported by this reader."""


class InvalidMeasurementError(MzMLDecodeError):
    """A decoded spectrum carried inconsistent lengths or non-finite/illegal values."""


def _file_sample_key(name: str) -> str:
    """Sample identity from an mzML file name, tolerating a trailing ``.gz``."""
    text = name[:-3] if name.casefold().endswith(".gz") else name
    return sample_name(text)


# ---------------------------------------------------------------------------
# mzML decoding
# ---------------------------------------------------------------------------
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _decode_binary_array(text: str, precision: str | None, compression: str | None) -> np.ndarray:
    """Decode one mzML ``binary`` payload; unsupported encodings are explicit errors."""
    if precision not in _PRECISION_DTYPE:
        raise UnsupportedMzMLEncoding(f"unsupported binary precision accession: {precision!r}")
    if compression in (None, "", _NO_COMPRESSION):
        pass
    elif compression == _ZLIB:
        pass
    else:
        raise UnsupportedMzMLEncoding(f"unsupported binary compression accession: {compression!r}")
    try:
        # XML permits whitespace in base64Binary text. Ignore only that formatting
        # whitespace, then reject every other non-alphabet character.
        normalized = re.sub(r"[ \t\r\n]+", "", text)
        raw = base64.b64decode(normalized, validate=True)
        if compression == _ZLIB:
            raw = zlib.decompress(raw)
    except (binascii.Error, zlib.error, ValueError, TypeError) as exc:
        raise MzMLDecodeError(
            f"undecodable binary payload: {type(exc).__name__}: {exc}") from exc
    dtype = np.dtype(_PRECISION_DTYPE[precision])
    if raw and len(raw) % dtype.itemsize != 0:
        raise MzMLDecodeError(
            f"binary payload of {len(raw)} bytes is not a multiple of {dtype.itemsize}")
    return np.frombuffer(raw, dtype=dtype).astype(np.float64)


def _decode_spectrum_array(elem: ET.Element) -> tuple[str, np.ndarray] | None:
    role: str | None = None
    precision: str | None = None
    compression: str | None = None
    text: str | None = None
    other: list[str] = []
    for node in elem.iter():
        tag = _local(node.tag)
        if tag == "cvParam":
            accession = node.get("accession")
            name = (node.get("name") or "").casefold()
            if accession in (_MZ_ARRAY, _INTENSITY_ARRAY):
                if role is not None:
                    raise InvalidMeasurementError("multiple array roles in one binaryDataArray")
                role = "mz" if accession == _MZ_ARRAY else "intensity"
            elif accession in _PRECISION_DTYPE or "float" in name or "integer" in name:
                precision = accession
            elif accession in (_ZLIB, _NO_COMPRESSION) or "compression" in name:
                compression = accession
            elif accession:
                other.append(accession)
        elif tag == "binary":
            text = node.text or ""
    if role is None:
        return None
    if text is None:
        raise InvalidMeasurementError(f"missing binary element for {role} array")
    # Preserve an unrecognized precision/compression accession so the unsupported
    # encoding is named explicitly instead of decaying into a silent None.
    if precision is None and other:
        precision = other[0]
    if compression is None and len(other) > 1:
        compression = other[1]
    return role, _decode_binary_array(text, precision, compression)


def _rt_seconds(value: str | None, unit_accession: str | None,
                unit_name: str | None) -> tuple[float | None, bool]:
    """Convert a scan start time to seconds; ``(None, False)`` for an unknown unit."""
    if value in (None, ""):
        return None, True
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None, False
    accession = (unit_accession or "").strip()
    name = (unit_name or "").strip().casefold()
    if not math.isfinite(numeric) or numeric < 0:
        return None, False
    if accession == _UO_SECOND or name in {"second", "seconds", "sec", "s"}:
        return numeric, True
    if accession == _UO_MINUTE or name in {"minute", "minutes", "min", "m"}:
        seconds = numeric * 60.0
        return (seconds, True) if math.isfinite(seconds) else (None, False)
    return None, False


def _iter_spectra(path: Path, want_rt: Callable[[float], bool]) -> Iterable[dict[str, Any]]:
    """Yield spectra, decoding binary arrays only for MS1 scans inside a wanted RT window."""
    opener = gzip.open if str(path).casefold().endswith(".gz") else open
    with opener(path, "rb") as stream:
        for _, elem in ET.iterparse(stream, events=("end",)):
            if _local(elem.tag) != "spectrum":
                continue
            ms_level: int | None = None
            polarity: str | None = None
            start_value: str | None = None
            start_unit: str | None = None
            start_unit_name: str | None = None
            for node in elem.iter():
                if _local(node.tag) != "cvParam":
                    continue
                accession = node.get("accession")
                if accession == _MS_LEVEL:
                    try:
                        ms_level = int(node.get("value", ""))
                    except (TypeError, ValueError):
                        ms_level = None
                elif accession == _POSITIVE:
                    polarity = "positive"
                elif accession == _NEGATIVE:
                    polarity = "negative"
                elif accession == _SCAN_START_TIME:
                    start_value = node.get("value")
                    start_unit = node.get("unitAccession")
                    start_unit_name = node.get("unitName")
            rt, unit_known = _rt_seconds(start_value, start_unit, start_unit_name)
            raw_default = elem.get("defaultArrayLength")
            try:
                default_length = int(raw_default) if raw_default not in (None, "") else None
            except (TypeError, ValueError):
                default_length = None
            record: dict[str, Any] = {
                "id": elem.get("id") or "", "ms_level": ms_level, "polarity": polarity,
                "rt_seconds": rt, "rt_unit_known": unit_known, "mz": None, "intensity": None,
                "default_array_length": default_length,
            }
            if ms_level == 1 and rt is not None and want_rt(rt):
                arrays: dict[str, np.ndarray] = {}
                for node in elem.iter():
                    if _local(node.tag) == "binaryDataArray":
                        decoded = _decode_spectrum_array(node)
                        if decoded is not None:
                            role, values = decoded
                            if role in arrays:
                                raise InvalidMeasurementError(
                                    f"spectrum {record['id']!r} has duplicate {role} arrays")
                            arrays[role] = values
                record["mz"] = arrays.get("mz")
                record["intensity"] = arrays.get("intensity")
            elem.clear()
            yield record


def _read_run_start(path: Path) -> str | None:
    opener = gzip.open if str(path).casefold().endswith(".gz") else open
    try:
        with opener(path, "rb") as stream:
            for _, elem in ET.iterparse(stream, events=("start",)):
                if _local(elem.tag) == "run":
                    return elem.get("startTimeStamp")
    except (OSError, EOFError, zlib.error, ET.ParseError):
        return None
    return None


# ---------------------------------------------------------------------------
# metadata / acquisition order / selection
# ---------------------------------------------------------------------------
def _pick_column(columns: Iterable[str], candidates: tuple[str, ...]) -> str | None:
    lookup = {str(c).strip().casefold(): c for c in columns}
    for candidate in candidates:
        if candidate in lookup:
            return lookup[candidate]
    return None


def _parse_timestamp(value: str | None) -> float | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    # Thermo mzML commonly exports seven fractional digits; Python 3.10's
    # ISO parser accepts microseconds. Truncate precision, never invent time.
    text = re.sub(r"(\.\d{6})\d+(?=[+-]\d{2}:\d{2}$)", r"\1", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.timestamp()


def _classify_role(text: str) -> str:
    value = (text or "").strip().casefold()
    if value in _QC_TOKENS or "qc" in value:
        return "qc"
    if value in _BLANK_TOKENS or "blank" in value or value == "solvent":
        return "blank"
    if not value:
        return "unknown"
    return "sample"


def _read_metadata(path: Path | None) -> tuple[dict[str, dict[str, Any]], str]:
    """Return ``normalized sample -> {role, group, order, order_basis}`` from explicit columns."""
    if path is None:
        return {}, "metadata_csv not provided"
    if not path.is_file():
        return {}, "metadata file not found"
    try:
        with open(path, encoding="utf-8-sig", newline="") as stream:
            rows = [{str(k).strip(): str(v).strip() for k, v in row.items()}
                    for row in csv.DictReader(stream)]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return {}, f"metadata unreadable: {type(exc).__name__}: {exc}"
    if not rows:
        return {}, "metadata has no rows"
    columns = list(rows[0])
    sample_col = _pick_column(columns, _SAMPLE_COLUMNS)
    if sample_col is None:
        return {}, "metadata has no explicit sample column"
    role_col = _pick_column(columns, _ROLE_COLUMNS)
    group_col = _pick_column(columns, _GROUP_COLUMNS)
    time_col = _pick_column(columns, _TIME_COLUMNS)
    from src.tools.shared.acquisition import metadata_series
    import pandas as pd
    frame = pd.DataFrame(rows)
    frame.index = frame[sample_col].map(sample_name)
    try:
        participants = [name for name, row in frame.iterrows()
                        if not role_col or _classify_role(row[role_col]) != "blank"]
        order_col, _ = metadata_series(frame, participants, "order")
    except ValueError as exc:
        return {}, str(exc)
    index: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = sample_name(row.get(sample_col, ""))
        if not key:
            continue
        order: float | None = None
        basis = "unavailable"
        if time_col and not order_col:
            order = _parse_timestamp(row.get(time_col))
            if order is not None:
                basis = "metadata_acquisition_time"
        if order is None and order_col:
            try:
                order = float(row.get(order_col, ""))
                if math.isfinite(order):
                    basis = "metadata_injection_order"
                else:
                    order = None
            except (TypeError, ValueError):
                order = None
        if key in index:
            return {}, f"metadata has duplicate normalized sample identity: {key}"
        index[key] = {
            "role": _classify_role(row.get(role_col, "")) if role_col else None,
            "group": (row.get(group_col) or None) if group_col else None,
            "order": order,
            "order_basis": basis,
        }
    return index, ""


def _ordered_samples(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Only rank samples in time when all observations share a comparable scale."""
    orders = [r.get("order") for r in records]
    scales = {"timestamp" if r.get("order_basis") in
              ("metadata_acquisition_time", "mzml_run_startTimeStamp")
              else r.get("order_basis") for r in records}
    reliable = (scales in ({"timestamp"}, {"metadata_injection_order"})
                and all(x is not None and math.isfinite(x) for x in orders)
                and len(set(orders)) == len(records))
    key = "order" if reliable else "sample_id"
    return sorted(records, key=lambda r: r[key]), reliable


def _ordered_triple(ordered: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    if not ordered:
        return []
    picks = [(0, "qc_early")]
    if len(ordered) > 2:
        picks.append((len(ordered) // 2, "qc_mid"))
    picks.append((len(ordered) - 1, "qc_late"))
    seen: set[int] = set()
    result: list[tuple[str, dict[str, Any]]] = []
    for index, label in picks:
        if index in seen:
            continue
        seen.add(index)
        result.append((label, ordered[index]))
    return result


def _select_samples(records: list[dict[str, Any]],
                    max_samples: int, *, prefer_roles: bool = False
                    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pick bounded representative samples without inventing any role."""
    selected: list[dict[str, Any]] = []
    notes: list[str] = []

    def add(record: dict[str, Any], label: str, reason: str) -> None:
        if any(existing["sample_id"] == record["sample_id"] for existing in selected):
            return
        selected.append({"sample_id": record["sample_id"], "label": label,
                         "role": record.get("role"), "group": record.get("group"),
                         "order_basis": record.get("order_basis"), "selection_reason": reason})

    qc, ordered_qc = _ordered_samples([r for r in records if r.get("role") == "qc"])
    if qc:
        if ordered_qc and len(qc) > 1:
            for label, record in _ordered_triple(qc):
                add(record, label, "role=qc ordered by real acquisition order")
        else:
            add(qc[0], "qc", "role=qc, timing not established")
            notes.append("qc_early_mid_late_unavailable: insufficient comparable acquisition order evidence")
    elif any(r.get("role") is not None for r in records):
        notes.append("no QC role observed in metadata; QC not fabricated")

    blanks, _ = _ordered_samples([r for r in records if r.get("role") == "blank"])
    if blanks:
        add(blanks[0], "blank", "sequence blank observed in metadata")

    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        if record.get("group") and record.get("role") not in ("qc", "blank"):
            groups.setdefault(record["group"], []).append(record)
    for group_name in sorted(groups):
        ordered, _ = _ordered_samples(groups[group_name])
        add(ordered[0], f"group:{group_name}", "one representative per metadata Group")

    ungrouped, _ = _ordered_samples([r for r in records if r.get("role") == "sample"
                                     and not r.get("group")])
    for record in ungrouped:
        add(record, "sample", "explicit sample role without a group")

    if not selected:
        for record in _ordered_samples(records)[0]:
            add(record, "unassigned", "no role/group metadata; sample selected without role claim")
        notes.append("no_role_or_group_metadata")

    if prefer_roles:
        # Give each observed role a slot before spending the budget on extra QCs.
        first = [next((item for item in selected if item["role"] == role), None)
                 for role in ("qc", "sample", "blank")]
        selected = [item for item in first if item] + [item for item in selected if item not in first]
    truncated = len(selected) > max_samples
    selection = selected[:max_samples]
    audit = {
        "selected": selection,
        "selected_count": len(selection),
        "max_samples": max_samples,
        "truncated": truncated,
        "dropped_count": max(0, len(selected) - max_samples),
        "dropped": [{"sample_id": entry["sample_id"], "reason": "max_samples"}
                    for entry in selected[max_samples:]],
        "notes": notes,
        "roles_present": sorted({r["role"] for r in records if r.get("role")}),
        "groups_present": sorted(groups),
    }
    return selection, audit


def _select_features(frame: Any, samples: list[str],
                     feature_ids: Iterable[str] | None,
                     max_features: int) -> tuple[list[str], dict[str, Any]]:
    """Stratified, deterministic, bounded feature selection (or explicit feature ids)."""
    ids = [str(v) for v in frame["feature_id"]]
    if feature_ids is not None:
        requested = [str(v) for v in feature_ids]
        available = set(ids)
        matched = [f for f in requested if f in available]
        unmatched = [f for f in requested if f not in available]
        selected = matched[:max_features]
        return selected, {
            "mode": "explicit_feature_ids", "requested_count": len(requested),
            "matched_count": len(matched), "unmatched_ids": unmatched,
            "selected_count": len(selected), "truncated": len(matched) > max_features,
            "max_features": max_features,
        }

    values = frame[samples].to_numpy(dtype=float) if samples else np.empty((len(frame), 0))
    if values.size:
        positive = np.where(np.isfinite(values) & (values > 0), values, np.nan)
        with np.errstate(invalid="ignore"):
            mean_intensity = np.nanmean(positive, axis=1)
        missing_fraction = np.mean(~(np.isfinite(values) & (values > 0)), axis=1)
    else:
        mean_intensity = np.full(len(frame), np.nan)
        missing_fraction = np.ones(len(frame))
    rt = frame["rt_med"].to_numpy(dtype=float)

    order = np.argsort(rt, kind="stable")
    rt_bin = np.empty(len(rt), dtype=int)
    rt_bin[order] = np.floor(np.arange(len(rt)) * 4 / max(len(rt), 1)).astype(int)
    high_missing = (missing_fraction >= 0.5).astype(int)

    strata: dict[tuple[int, int], list[int]] = {}
    for index in range(len(ids)):
        strata.setdefault((int(rt_bin[index]), int(high_missing[index])), []).append(index)

    def feature_key(index: int) -> tuple[Any, ...]:
        mean = mean_intensity[index]
        mean = -math.inf if not np.isfinite(mean) else float(mean)
        return (-mean, ids[index])

    for members in strata.values():
        members.sort(key=feature_key)

    keys = sorted(strata)
    cursor = {key: 0 for key in keys}
    chosen: list[str] = []
    while len(chosen) < max_features:
        progressed = False
        for key in keys:
            if cursor[key] < len(strata[key]):
                chosen.append(ids[strata[key][cursor[key]]])
                cursor[key] += 1
                progressed = True
                if len(chosen) >= max_features:
                    break
        if not progressed:
            break
    audit = {
        "mode": "stratified_intensity_missing_rt",
        "selected_count": len(chosen),
        "max_features": max_features,
        "truncated": len(ids) > len(chosen),
        "strata_count": len(keys),
        "strata_sizes": {f"rt_bin={k[0]},high_missing={k[1]}": len(v) for k, v in sorted(strata.items())},
    }
    return chosen, audit


# ---------------------------------------------------------------------------
# EIC collection and peak shape
# ---------------------------------------------------------------------------
def _validate_array_pair(record: dict[str, Any], mz: np.ndarray,
                         intensity: np.ndarray) -> None:
    """Reject silently-truncated or physically impossible spectra with an explicit error.

    ``m/z`` and ``intensity`` must describe the same real points, ``defaultArrayLength``
    (when declared) must agree, every value must be finite, ``m/z`` must be positive and
    intensity must be non-negative.  Nothing is trimmed or clipped into a fake trace.
    """
    spectrum_id = record.get("id")
    if mz.size != intensity.size:
        raise InvalidMeasurementError(
            f"spectrum {spectrum_id!r} m/z length {mz.size} != intensity length {intensity.size}")
    default_length = record.get("default_array_length")
    if default_length is not None and default_length != mz.size:
        raise InvalidMeasurementError(
            f"spectrum {spectrum_id!r} defaultArrayLength {default_length} != binary length {mz.size}")
    if not np.isfinite(mz).all():
        raise InvalidMeasurementError(f"spectrum {spectrum_id!r} m/z array has non-finite values")
    if not np.isfinite(intensity).all():
        raise InvalidMeasurementError(
            f"spectrum {spectrum_id!r} intensity array has non-finite values")
    if mz.size and not (mz > 0).all():
        raise InvalidMeasurementError(f"spectrum {spectrum_id!r} m/z array has non-positive values")
    if intensity.size and (intensity < 0).any():
        raise InvalidMeasurementError(
            f"spectrum {spectrum_id!r} intensity array has negative values")


def _collect_file(path: Path, features: list[dict[str, Any]], samples: list[str],
                  ion_mode: str | None) -> tuple[dict[tuple[str, str], list[dict[str, Any]]],
                                                 dict[str, int], set[str], dict[str, Any] | None]:
    """Read one mzML file; stage traces so a mid-file decode error never leaves partial zeros."""
    windows = sorted({(f["rt_lo"], f["rt_hi"]) for f in features})

    def want_rt(rt: float) -> bool:
        return any(lo <= rt <= hi for lo, hi in windows)

    staged: dict[tuple[str, str], list[dict[str, Any]]] = {}
    counters = {"spectra": 0, "ms1_scans": 0, "ms1_in_window": 0,
                "scans_without_rt": 0, "scans_without_arrays": 0, "scans_wrong_polarity": 0}
    polarities: set[str] = set()
    error: dict[str, Any] | None = None
    try:
        for record in _iter_spectra(path, want_rt):
            counters["spectra"] += 1
            if record["polarity"]:
                polarities.add(record["polarity"])
            if record["ms_level"] != 1:
                continue
            counters["ms1_scans"] += 1
            if record["rt_seconds"] is None:
                counters["scans_without_rt"] += 1
                continue
            rt = record["rt_seconds"]
            active = [f for f in features if f["rt_lo"] <= rt <= f["rt_hi"]]
            if not active:
                continue
            counters["ms1_in_window"] += 1
            mz = record["mz"]
            intensity = record["intensity"]
            if mz is None or intensity is None:
                counters["scans_without_arrays"] += 1
                raise InvalidMeasurementError(
                    f"spectrum {record['id']!r} lacks m/z or intensity arrays")
            # Validate the decoded measurement before any polarity filter so a corrupt
            # spectrum fails the whole file instead of being silently dropped or clipped.
            _validate_array_pair(record, mz, intensity)
            if ion_mode is not None and record["polarity"] != ion_mode:
                counters["scans_wrong_polarity"] += 1
                continue
            for feature in active:
                delta = feature["mz"] * feature["mz_tol_ppm"] * 1e-6
                mask = np.abs(mz - feature["mz"]) <= delta
                summed = float(intensity[mask].sum()) if mask.any() else 0.0
                for sample in samples:
                    staged.setdefault((feature["feature_id"], sample), []).append({
                        "spectrum_id": record["id"], "rt_seconds": rt, "summed_intensity": summed,
                    })
    except UnsupportedMzMLEncoding as exc:
        error = {"status": "unsupported_binary_encoding", "error_type": type(exc).__name__,
                 "reason": str(exc)}
    except InvalidMeasurementError as exc:
        error = {"status": "invalid_measurement", "error_type": type(exc).__name__,
                 "reason": str(exc)}
    except MzMLDecodeError as exc:
        error = {"status": "undecodable_binary_array", "error_type": type(exc).__name__,
                 "reason": str(exc)}
    except (OSError, EOFError, zlib.error, ET.ParseError) as exc:
        error = {"status": "unreadable_source_file", "error_type": type(exc).__name__,
                 "reason": str(exc)}
    return staged if error is None else {}, counters, polarities, error


def _crossing(rt: np.ndarray, intensity: np.ndarray, apex: int,
              half: float, direction: int) -> float | None:
    index = apex
    while 0 <= index + direction < len(rt):
        nxt = index + direction
        above = intensity[index] - half
        below = intensity[nxt] - half
        if (above >= 0) != (below >= 0):
            span = above - below
            if span == 0:
                return float(rt[nxt])
            return float(rt[index] + (above / span) * (rt[nxt] - rt[index]))
        index = nxt
    return None


def _diagnose(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute apex/bounds/FWHM from a real EIC trace; FWHM is None when unsupported."""
    ordered = sorted(trace, key=lambda point: point["rt_seconds"])
    rt = np.asarray([point["rt_seconds"] for point in ordered], dtype=float)
    intensity = np.asarray([point["summed_intensity"] for point in ordered], dtype=float)
    point_count = int(rt.size)
    result: dict[str, Any] = {
        "point_count": point_count,
        "trace_rt_start_seconds": float(rt[0]) if point_count else None,
        "trace_rt_end_seconds": float(rt[-1]) if point_count else None,
        "apex_rt_seconds": None, "apex_summed_intensity": None,
        "local_baseline_intensity": None, "baseline_method": BASELINE_METHOD,
        "fwhm_seconds": None, "fwhm_status": "unavailable", "evaluable": False,
        "reason": "no_ms1_points_in_rt_window",
    }
    if point_count == 0:
        return result
    apex = int(np.argmax(intensity))
    baseline = float(np.min(intensity))
    apex_intensity = float(intensity[apex])
    apex_height = apex_intensity - baseline
    result.update({
        "apex_rt_seconds": float(rt[apex]),
        "apex_summed_intensity": apex_intensity,
        "local_baseline_intensity": baseline,
    })
    if point_count < MIN_FWHM_POINTS:
        result["reason"] = f"insufficient_points_for_fwhm (point_count={point_count} < {MIN_FWHM_POINTS})"
        return result
    if apex_height <= 0:
        result["reason"] = "no_visible_peak"
        return result
    half = baseline + apex_height / 2.0
    left = _crossing(rt, intensity, apex, half, -1)
    right = _crossing(rt, intensity, apex, half, +1)
    if left is None or right is None:
        result["reason"] = "half_maximum_crossing_not_found"
        return result
    width = right - left
    if not math.isfinite(width) or width <= 0:
        result["reason"] = "invalid_fwhm_width"
        return result
    result["fwhm_seconds"] = width
    result["fwhm_status"] = "available"
    result["evaluable"] = True
    result["reason"] = "ok"
    return result


def _fmt(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return ""
        return value
    return value


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def collect_lcms_signal_diagnostics(
    input_dir: str | Path,
    output_dir: str | Path,
    feature_table: str | Path,
    metadata_csv: str | Path | None = None,
    feature_ids: Iterable[str] | None = None,
    max_features: int = 200,
    max_samples: int = 12,
    mz_tol_ppm: float = 10.0,
    rt_half_window_seconds: float = 30.0,
    ion_mode: str | None = None,
    mzml_files: Iterable[str | Path] | None = None,
    *, sample_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Read bounded real MS1 EIC evidence for a feature x sample subset.

    Parameters
    ----------
    input_dir:
        Directory holding the current run's mzML files (top level ``*.mzML`` or
        ``*.mzML.gz``).
    output_dir:
        Directory for ``eic_points.csv``, ``lcms_signal_diagnostics.csv`` and
        ``signal_diagnostic_audit.json``.  Created if missing.
    feature_table:
        The explicit canonical/native feature table for this run.  It is read through
        :func:`src.table_contracts.normalize_feature_table`, so RT is canonical seconds.
    metadata_csv:
        Optional explicit metadata table providing Sample/Group/Role and acquisition
        order.  Missing roles are reported, never guessed.
    feature_ids:
        Optional explicit feature ids.  When omitted, features are chosen by a stable
        intensity/missing/RT stratified rule.
    max_features, max_samples:
        Per-call resource budget.  They bound this call only; they are not a permanent
        capability limit.
    mz_tol_ppm:
        Two-sided m/z window in ppm around each feature m/z.
    rt_half_window_seconds:
        Half-width of the RT window (seconds) around each feature's canonical RT.
    ion_mode:
        ``"positive"``/``"negative"`` to restrict to scans with that actual polarity, or
        ``None`` to use every scan (with the observed polarity recorded).
    mzml_files:
        Optional explicit list of current-run mzML files.  When supplied, only these
        files are inspected.  This prevents a diagnostic call from silently widening
        its input to unrelated files in input_dir.
    sample_ids:
        Explicit normalized sample IDs in the caller's order. Skip automatic selection.

    Returns
    -------
    dict[str, Any]
        Summary with output paths, counts, per-file status and the selection actually used.
    """
    if isinstance(max_features, bool) or not isinstance(max_features, numbers.Integral):
        raise ValueError("max_features must be a positive integer (bool is not accepted)")
    if isinstance(max_samples, bool) or not isinstance(max_samples, numbers.Integral):
        raise ValueError("max_samples must be a positive integer (bool is not accepted)")
    if isinstance(mz_tol_ppm, bool) or not isinstance(mz_tol_ppm, numbers.Real):
        raise ValueError("mz_tol_ppm must be a finite number > 0 (bool is not accepted)")
    if isinstance(rt_half_window_seconds, bool) or not isinstance(rt_half_window_seconds, numbers.Real):
        raise ValueError("rt_half_window_seconds must be a finite number > 0 (bool is not accepted)")
    max_features = int(max_features)
    max_samples = int(max_samples)
    mz_tol_ppm = float(mz_tol_ppm)
    rt_half_window_seconds = float(rt_half_window_seconds)
    if max_features < 1:
        raise ValueError("max_features must be >= 1")
    if max_samples < 1:
        raise ValueError("max_samples must be >= 1")
    if not math.isfinite(mz_tol_ppm) or mz_tol_ppm <= 0:
        raise ValueError("mz_tol_ppm must be a finite number > 0")
    if not math.isfinite(rt_half_window_seconds) or rt_half_window_seconds <= 0:
        raise ValueError("rt_half_window_seconds must be a finite number > 0")
    if ion_mode is not None:
        ion_mode = str(ion_mode).strip().casefold()
        if ion_mode not in {"positive", "negative"}:
            raise ValueError("ion_mode must be 'positive', 'negative' or None")
    if feature_ids is not None:
        feature_ids = [str(value) for value in feature_ids]

    input_path = Path(input_dir)
    output_path = Path(output_dir)
    feature_path = Path(feature_table)
    metadata_path = Path(metadata_csv) if metadata_csv else None

    frame, samples = normalize_feature_table(read_table(feature_path))
    samples = list(samples)

    def _is_mzml_file(name: str) -> bool:
        lowered = name.casefold()
        return lowered.endswith(".mzml") or lowered.endswith(".mzml.gz")

    if mzml_files is None:
        selected_mzml_files = sorted(
            p for p in input_path.iterdir()
            if p.is_file() and _is_mzml_file(p.name)
        ) if input_path.is_dir() else []
    else:
        selected_mzml_files = []
        for value in mzml_files:
            path = Path(value)
            if not path.is_absolute():
                path = input_path / path
            if not path.is_file() or not _is_mzml_file(path.name):
                raise ValueError(f"mzml_files contains a non-existent or non-mzML file: {value}")
            selected_mzml_files.append(path)
        selected_mzml_files = sorted(selected_mzml_files)
    mzml_files = selected_mzml_files

    candidates: dict[str, list[Path]] = {}
    for path in mzml_files:
        candidates.setdefault(_file_sample_key(path.name), []).append(path)
    file_by_sample = {key: paths[0] for key, paths in candidates.items() if len(paths) == 1}
    conflicts = {key: [str(path) for path in paths]
                 for key, paths in candidates.items() if len(paths) > 1}
    run_start_by_sample = {key: _read_run_start(path) for key, path in file_by_sample.items()}

    metadata, metadata_error = _read_metadata(metadata_path)
    records: list[dict[str, Any]] = []
    for column in samples:
        key = sample_name(column)
        info = metadata.get(key, {})
        order = info.get("order")
        basis = info.get("order_basis", "unavailable")
        if order is None:
            run_start = _parse_timestamp(run_start_by_sample.get(key))
            if run_start is not None:
                order, basis = run_start, "mzml_run_startTimeStamp"
        records.append({"sample_id": key, "role": info.get("role"), "group": info.get("group"),
                        "order": order, "order_basis": basis})

    explicit = {r["sample_id"]: r["order"] for r in records if r["order_basis"] == "metadata_injection_order"}
    stamps = {s: _parse_timestamp(run_start_by_sample.get(s)) for s in explicit}
    if explicit and all(v is not None for v in stamps.values()) and (
            len(set(stamps.values())) != len(stamps) or sorted(explicit, key=explicit.get) != sorted(stamps, key=stamps.get)):
        metadata_error = "metadata 进样序与采集时间顺序冲突"
    if metadata_error and ("进样序" in metadata_error or "候选列" in metadata_error):
        for record in records:
            record.update(order=None, order_basis="conflict")
    if sample_ids is None:
        sample_selection, sample_audit = _select_samples(records, max_samples)
    else:
        by_id = {r["sample_id"]: r for r in records}
        if (not sample_ids or len(sample_ids) > max_samples or len(set(sample_ids)) != len(sample_ids)
                or not set(sample_ids).issubset(by_id)):
            raise ValueError("sample_ids must be unique feature-table samples within max_samples")
        sample_selection = [{**by_id[key], "label": "explicit", "selection_reason": "caller selection"}
                            for key in sample_ids]
        sample_audit = {"selected": sample_selection, "selected_count": len(sample_ids),
                        "max_samples": max_samples, "truncated": False, "dropped_count": 0,
                        "dropped": [], "notes": ["explicit_sample_ids"]}
    selected_samples = [entry["sample_id"] for entry in sample_selection]

    selected_feature_ids, feature_audit = _select_features(frame, samples, feature_ids, max_features)
    selected_set = set(selected_feature_ids)
    features: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        feature_id = str(row["feature_id"])
        if feature_id not in selected_set:
            continue
        mz = float(row["mz"])
        rt = float(row["rt_med"])
        features.append({
            "feature_id": feature_id, "mz": mz, "rt_med": rt,
            "rt_lo": rt - float(rt_half_window_seconds),
            "rt_hi": rt + float(rt_half_window_seconds),
            "mz_tol_ppm": float(mz_tol_ppm),
        })

    traces: dict[tuple[str, str], list[dict[str, Any]]] = {}
    file_records: list[dict[str, Any]] = []
    sample_file_status = {sample: "duplicate_file_identity" if sample in conflicts else "missing_file"
                          for sample in selected_samples}
    for path in mzml_files:
        file_sample = _file_sample_key(path.name)
        samples_here = [s for s in selected_samples if file_by_sample.get(s) == path]
        if not samples_here:
            continue
        staged, counters, polarities, error = _collect_file(path, features, samples_here, ion_mode)
        status = "processed"
        reason = ""
        if error is not None:
            status, reason = error["status"], error["reason"]
        elif ion_mode is not None and counters["ms1_in_window"] > 0 and not polarities:
            status = "ion_polarity_unknown"
            reason = "no scan polarity CV observed; ion_mode filter cannot be confirmed"
        elif ion_mode is not None and polarities and ion_mode not in polarities:
            status = "ion_mode_polarity_mismatch"
            reason = f"requested ion_mode={ion_mode}, scan polarity={sorted(polarities)}"
        elif counters["ms1_scans"] == 0:
            status = "no_ms1_scans"
            reason = "no MS1 spectrum observed in this file"
        if status == "processed":
            for key, points in staged.items():
                traces.setdefault(key, []).extend(points)
        for sample in samples_here:
            sample_file_status[sample] = status
        file_records.append({
            "file": path.name, "status": status, "reason": reason,
            "observed_polarity": sorted(polarities) if polarities else None,
            "polarity_status": ("mixed" if len(polarities) > 1 else "observed")
            if polarities else "unobserved",
            "run_start_timestamp": run_start_by_sample.get(file_sample),
            "spectra": counters["spectra"], "ms1_scans": counters["ms1_scans"],
            "ms1_scans_in_rt_window": counters["ms1_in_window"],
            "scans_without_rt": counters["scans_without_rt"],
            "scans_without_arrays": counters["scans_without_arrays"],
            "scans_wrong_polarity": counters["scans_wrong_polarity"],
        })

    point_rows: list[list[Any]] = []
    diagnostic_rows: list[list[Any]] = []
    for feature in features:
        for sample in selected_samples:
            key = (feature["feature_id"], sample)
            trace = traces.get(key, [])
            if trace:
                for point in sorted(trace, key=lambda p: p["rt_seconds"]):
                    point_rows.append([feature["feature_id"], sample, point["spectrum_id"],
                                       point["rt_seconds"], point["summed_intensity"]])
            diagnosis = _diagnose(trace)
            reason = diagnosis["reason"]
            if not trace:
                status = sample_file_status[sample]
                reason = {
                    "ion_mode_polarity_mismatch": "ion_mode_polarity_mismatch",
                    "ion_polarity_unknown": "ion_mode_polarity_unknown",
                    "unsupported_binary_encoding": "source_file_unsupported_binary_encoding",
                    "invalid_measurement": "source_file_invalid_measurement",
                    "undecodable_binary_array": "source_file_undecodable_binary_array",
                    "no_ms1_scans": "no_ms1_scans_in_source_file",
                    "missing_file": "source_file_not_found",
                    "duplicate_file_identity": "duplicate_source_file_identity",
                    "unreadable_source_file": "source_file_unreadable",
                }.get(status, "no_ms1_points_in_rt_window")
            source = file_by_sample.get(sample)
            diagnostic_rows.append([
                feature["feature_id"], sample, source.name if source else "",
                ion_mode or "", diagnosis["point_count"],
                feature["rt_lo"], feature["rt_hi"],
                diagnosis["trace_rt_start_seconds"], diagnosis["trace_rt_end_seconds"],
                _fmt(diagnosis["apex_rt_seconds"]), _fmt(diagnosis["apex_summed_intensity"]),
                _fmt(diagnosis["local_baseline_intensity"]), diagnosis["baseline_method"],
                _fmt(diagnosis["fwhm_seconds"]), diagnosis["fwhm_status"],
                diagnosis["evaluable"], reason,
            ])

    output_path.mkdir(parents=True, exist_ok=True)
    eic_points_path = output_path / "eic_points.csv"
    diagnostics_path = output_path / "lcms_signal_diagnostics.csv"
    audit_path = output_path / "signal_diagnostic_audit.json"

    with open(eic_points_path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(_EIC_POINT_COLUMNS)
        writer.writerows(point_rows)
    with open(diagnostics_path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(_DIAGNOSTIC_COLUMNS)
        writer.writerows(diagnostic_rows)

    evaluable_count = sum(1 for row in diagnostic_rows if row[_DIAGNOSTIC_COLUMNS.index("evaluable")])
    audit = {
        "tool": TOOL_NAME, "version": TOOL_VERSION,
        "parameters": {
            "max_features": max_features, "max_samples": max_samples,
            "mz_tol_ppm": float(mz_tol_ppm), "mz_tol_unit": "ppm (two-sided)",
            "rt_half_window_seconds": float(rt_half_window_seconds),
            "rt_unit": "seconds", "ion_mode": ion_mode,
            "feature_ids": list(feature_ids) if feature_ids is not None else None,
        },
        "inputs": {
            "input_dir": str(input_path), "feature_table": str(feature_path),
            "metadata_csv": str(metadata_path) if metadata_path else None,
        },
        "decode_support": {
            "precision": ["MS:1000521 32-bit float", "MS:1000523 64-bit float"],
            "compression": ["MS:1000576 no compression", "MS:1000574 zlib"],
            "byte_order": "little-endian (mzML 1.1.0)",
            "container": ["plain .mzML", "gzip .mzML.gz"],
            "measurement_guards": (
                "equal m/z and intensity lengths, declared defaultArrayLength agreement, "
                "finite values, m/z > 0, intensity >= 0; violations fail the file"),
        },
        "files": file_records,
        "duplicate_file_samples": sorted(conflicts),
        "conflicting_files": conflicts,
        "sample_file_status": sample_file_status,
        "metadata": {"status": "observed" if metadata else "unavailable",
                     "reason": metadata_error, "sample_count": len(metadata)},
        "sample_selection": sample_audit,
        "feature_selection": feature_audit,
        "selected_feature_ids": selected_feature_ids,
        "selected_sample_ids": selected_samples,
        "counts": {
            "selected_features": len(selected_feature_ids),
            "selected_samples": len(selected_samples),
            "processed_files": sum(r["status"] == "processed" for r in file_records),
            "eic_points": len(point_rows),
            "diagnostic_rows": len(diagnostic_rows),
            "evaluable_rows": evaluable_count,
        },
        "outputs": {
            "eic_points_csv": str(eic_points_path),
            "diagnostics_csv": str(diagnostics_path),
            "audit_json": str(audit_path),
        },
        "units": {
            "rt_seconds": "seconds", "summed_intensity": "raw summed detector intensity",
            "mz_tol_ppm": "ppm", "fwhm_seconds": "seconds",
            "baseline_method": BASELINE_METHOD,
        },
        "limitations": [
            "FWHM is only a local half-height width of the sampled EIC, not a full resolver "
            "peak duration; it is unavailable (not zero) when points or crossings are missing.",
            "Zero summed intensity is a legal 'no visible peak' record, not a fabricated peak.",
            "The tool never adjusts peak picking or feature integration parameters.",
        ],
    }
    with open(audit_path, "w", encoding="utf-8", newline="") as stream:
        json.dump(audit, stream, ensure_ascii=False, indent=2)

    return {
        "tool": TOOL_NAME, "version": TOOL_VERSION,
        "output_dir": str(output_path),
        "eic_points_path": str(eic_points_path),
        "diagnostics_path": str(diagnostics_path),
        "audit_path": str(audit_path),
        "feature_count": len(selected_feature_ids),
        "sample_count": len(selected_samples),
        "point_count": len(point_rows),
        "counts": audit["counts"],
        "sample_file_status": sample_file_status,
        "evaluable_count": evaluable_count,
        "selected_feature_ids": selected_feature_ids,
        "selected_sample_ids": selected_samples,
        "sample_selection": sample_audit,
        "feature_selection": feature_audit,
        "file_status": {record["file"]: record["status"] for record in file_records},
        "parameters": audit["parameters"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bounded MS1 EIC signal diagnostics from real mzML")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--feature-table", required=True)
    parser.add_argument("--metadata-csv", default=None)
    parser.add_argument("--feature-ids", default=None,
                        help="comma-separated explicit feature ids")
    parser.add_argument("--max-features", type=int, default=200)
    parser.add_argument("--max-samples", type=int, default=12)
    parser.add_argument("--mz-tol-ppm", type=float, default=10.0)
    parser.add_argument("--rt-half-window-seconds", type=float, default=30.0)
    parser.add_argument("--ion-mode", default=None, choices=["positive", "negative"])
    args = parser.parse_args(argv)
    feature_ids = args.feature_ids.split(",") if args.feature_ids else None
    result = collect_lcms_signal_diagnostics(
        input_dir=args.input_dir, output_dir=args.output_dir, feature_table=args.feature_table,
        metadata_csv=args.metadata_csv, feature_ids=feature_ids,
        max_features=args.max_features, max_samples=args.max_samples,
        mz_tol_ppm=args.mz_tol_ppm, rt_half_window_seconds=args.rt_half_window_seconds,
        ion_mode=args.ion_mode,
    )
    print(json.dumps({key: result[key] for key in (
        "eic_points_path", "diagnostics_path", "audit_path",
        "feature_count", "sample_count", "point_count", "evaluable_count")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
