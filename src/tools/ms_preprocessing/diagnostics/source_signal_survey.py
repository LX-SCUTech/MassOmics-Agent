"""Source-first MS1 signal survey: bounded raw seeds before any feature table exists.

The existing :func:`src.tools.ms_preprocessing.diagnostics.signal_diagnostics.collect_lcms_signal_diagnostics`
is honest about the *actually acquired* MS1 signal but it needs a feature table, so it
cannot answer what the raw source looks like before peak picking / alignment.  This
module adds one narrow, purely optional capability on top of the same strict decoder:

1. a cheap metadata pass over the seed file's MS1 scans (RT/polarity only, no binary
   decoding) that selects at most ``max_seed_scans`` evenly spaced *observed* ordinals
   across the known RT range;
2. a second pass that decodes the binary arrays of exactly those scans;
3. deterministic ``top-2`` finite, positive-intensity m/z peaks per RT bin, capped at
   ``max_features`` real seeds.

Every seed keeps its real spectrum id, m/z, retention time and intensity in
``source_survey_seeds.csv`` and ``seed_sampling_audit.json``.  The seeds are then handed
to the existing EIC diagnostics through an *internal* seed table which is a diagnostic
input only - it is never an aligned feature x sample abundance matrix and never a
statistics input.

Boundaries (deliberate, not incidental):

- raw source MS1 width / observed polarity only; no MS2, no instrument mass calibration,
  no automated parameter changes or fallback route, no targets/papers/history;
- FWHM is a local EIC half-height width, never a full resolver peak duration;
- metadata roles are explicit; a missing QC/sample role is reported, never guessed from
  file names or metadata Group values;
- decoder failures keep their true status and never leave successful partial seeds.

Public entry point: :func:`collect_lcms_source_signal_survey`.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import numbers
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

import numpy as np

from src.tools.ms_preprocessing.diagnostics.signal_diagnostics import (
    InvalidMeasurementError,
    MzMLDecodeError,
    UnsupportedMzMLEncoding,
    _file_sample_key,
    _iter_spectra,
    _parse_timestamp,
    _read_metadata,
    _read_run_start,
    _select_samples,
    _ordered_samples,
    _validate_array_pair,
    collect_lcms_signal_diagnostics,
)

__all__ = ["collect_lcms_source_signal_survey"]

TOOL_NAME = "lcms_source_signal_survey"
TOOL_VERSION = "1.0"

SEED_COLUMNS = ("feature_id", "source_file", "spectrum_id", "rt_seconds", "mz",
                "intensity", "observed_polarity", "rt_bin")
SEEDS_CSV_NAME = "source_survey_seeds.csv"
SEED_AUDIT_NAME = "seed_sampling_audit.json"
INTERNAL_INPUT_DIRNAME = "_diagnostic_inputs"
INTERNAL_SEED_TABLE_NAME = "seed_feature_table_internal.csv"

_DECODER_STATUS = {
    "UnsupportedMzMLEncoding": "unsupported_binary_encoding",
    "InvalidMeasurementError": "invalid_measurement",
    "MzMLDecodeError": "undecodable_binary_array",
}

_WIDTH_NOTE = "local EIC half-height width, not a full resolver peak duration"


class SourceSurveyInputError(ValueError):
    """The provided file list cannot uniquely identify the current mzML inputs."""


# ---------------------------------------------------------------------------
# parameter guards
# ---------------------------------------------------------------------------
def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise ValueError(f"{label} must be a positive integer (bool is not accepted)")
    value = int(value)
    if value < 1:
        raise ValueError(f"{label} must be >= 1")
    return value


def _positive_real(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{label} must be a finite number > 0 (bool is not accepted)")
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{label} must be a finite number > 0")
    return value


def _normalize_ion_mode(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().casefold()
    if text not in {"positive", "negative"}:
        raise ValueError("ion_mode must be 'positive', 'negative' or None")
    return text


def _is_mzml_file(name: str) -> bool:
    lowered = name.casefold()
    return lowered.endswith(".mzml") or lowered.endswith(".mzml.gz")


# ---------------------------------------------------------------------------
# seed discovery on one real source file
# ---------------------------------------------------------------------------
def _scan_metadata_pass(path: Path) -> tuple[list[dict[str, Any]], dict[str, int],
                                             set[str], dict[str, Any] | None]:
    """Cheap pass: read MS1 RT/scan id/polarity without decoding any binary array."""
    scans: list[dict[str, Any]] = []
    counters = {"spectra": 0, "ms1_scans": 0, "ms1_with_known_rt": 0, "ms1_without_rt": 0}
    polarities: set[str] = set()
    error: dict[str, Any] | None = None
    try:
        for record in _iter_spectra(path, lambda rt: False):
            counters["spectra"] += 1
            if record["ms_level"] != 1:
                continue
            if record["polarity"]:
                polarities.add(record["polarity"])
            counters["ms1_scans"] += 1
            if record["rt_seconds"] is None:
                counters["ms1_without_rt"] += 1
                continue
            counters["ms1_with_known_rt"] += 1
            scans.append({
                "ordinal": len(scans),
                "rt_seconds": float(record["rt_seconds"]),
                "spectrum_id": record["id"],
                "polarity": record["polarity"],
            })
    except (UnsupportedMzMLEncoding, InvalidMeasurementError, MzMLDecodeError) as exc:
        error = {"status": _DECODER_STATUS[type(exc).__name__],
                 "error_type": type(exc).__name__, "reason": str(exc)}
        scans = []
    except (OSError, EOFError, zlib.error, ET.ParseError) as exc:
        error = {"status": "unreadable_source_file", "error_type": type(exc).__name__,
                 "reason": str(exc)}
        scans = []
    return scans, counters, polarities, error


def _select_seed_ordinals(observed_count: int, max_seed_scans: int) -> list[int]:
    """Deterministic, evenly spaced observed ordinals (both endpoints included)."""
    if observed_count <= 0:
        return []
    count = min(observed_count, max_seed_scans)
    if count >= observed_count:
        return list(range(observed_count))
    if count == 1:
        return [0]
    selected: list[int] = []
    seen: set[int] = set()
    for index in range(count):
        position = int(round(index * (observed_count - 1) / (count - 1)))
        if position not in seen:
            seen.add(position)
            selected.append(position)
    return selected


def _decode_selected_scans(path: Path, selected: set[int],
                           ion_mode: str | None
                           ) -> tuple[list[dict[str, Any]], dict[str, Any] | None,
                                      dict[str, int]]:
    """Second pass: decode only the selected observed MS1 ordinals. No partial success."""
    counters = {"decoded_scans": 0, "scans_without_arrays": 0, "scans_wrong_polarity": 0}
    points: list[dict[str, Any]] = []
    error: dict[str, Any] | None = None
    state = {"index": 0}
    yielded_ordinal = 0

    def want_rt(rt: float) -> bool:
        index = state["index"]
        state["index"] += 1
        return index in selected

    try:
        for record in _iter_spectra(path, want_rt):
            if record["ms_level"] != 1 or record["rt_seconds"] is None:
                continue
            this_ordinal = yielded_ordinal
            yielded_ordinal += 1
            if this_ordinal not in selected:
                continue
            mz = record["mz"]
            intensity = record["intensity"]
            if mz is None or intensity is None:
                counters["scans_without_arrays"] += 1
                error = {"status": "undecodable_binary_array", "error_type": "MzMLDecodeError",
                         "reason": f"selected MS1 scan {record['id']} lacks m/z or intensity arrays"}
                points = []
                break
            # Validate before any polarity filter so a corrupt array always fails loudly.
            _validate_array_pair(record, mz, intensity)
            counters["decoded_scans"] += 1
            if ion_mode is not None and record["polarity"] != ion_mode:
                counters["scans_wrong_polarity"] += 1
                continue
            mask = np.isfinite(mz) & np.isfinite(intensity) & (mz > 0) & (intensity > 0)
            candidates = np.flatnonzero(mask)
            top = candidates[np.lexsort((mz[candidates], -intensity[candidates]))[:2]]
            for mz_value, intensity_value in zip(mz[top], intensity[top]):
                points.append({
                    "rt_seconds": float(record["rt_seconds"]),
                    "mz": float(mz_value),
                    "intensity": float(intensity_value),
                    "spectrum_id": record["id"],
                    "polarity": record["polarity"],
                })
    except (UnsupportedMzMLEncoding, InvalidMeasurementError, MzMLDecodeError) as exc:
        error = {"status": _DECODER_STATUS[type(exc).__name__],
                 "error_type": type(exc).__name__, "reason": str(exc)}
        points = []
    except (OSError, EOFError, zlib.error, ET.ParseError) as exc:
        error = {"status": "unreadable_source_file", "error_type": type(exc).__name__,
                 "reason": str(exc)}
        points = []
    return points, error, counters


def _rt_bin_index(rt: float, rt_min: float, rt_max: float, bin_count: int) -> int:
    if rt_max <= rt_min:
        return 0
    index = int((rt - rt_min) / (rt_max - rt_min) * bin_count)
    return min(max(index, 0), bin_count - 1)


def _extract_seed_points(points: list[dict[str, Any]], rt_min: float, rt_max: float,
                         bin_count: int, max_features: int
                         ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Deterministic top-2 real peaks per RT bin, capped at ``max_features``."""
    rt_bins: list[dict[str, Any]] = []
    for index in range(bin_count):
        if rt_max > rt_min:
            low = rt_min + (rt_max - rt_min) * index / bin_count
            high = rt_min + (rt_max - rt_min) * (index + 1) / bin_count
        else:
            low = high = rt_min
        rt_bins.append({"index": index, "rt_start_seconds": low, "rt_end_seconds": high,
                        "point_count": 0, "seed_count": 0})
    grouped: dict[int, list[dict[str, Any]]] = {}
    for point in points:
        bucket = _rt_bin_index(point["rt_seconds"], rt_min, rt_max, bin_count)
        grouped.setdefault(bucket, []).append(point)
    seeds: list[dict[str, Any]] = []
    candidate_count = 0
    for index in range(bin_count):
        members = grouped.get(index, [])
        rt_bins[index]["point_count"] = len(members)
        candidate_count += min(2, len(members))
        if len(seeds) >= max_features:
            continue
        members.sort(key=lambda point: (-point["intensity"], point["mz"], point["spectrum_id"]))
        for point in members[:2]:
            if len(seeds) >= max_features:
                break
            seeds.append({**point, "rt_bin": index})
    counts: dict[int, int] = {}
    for seed in seeds:
        counts[seed["rt_bin"]] = counts.get(seed["rt_bin"], 0) + 1
    for entry in rt_bins:
        entry["seed_count"] = counts.get(entry["index"], 0)
    for position, seed in enumerate(seeds, start=1):
        seed["feature_id"] = f"seed_{position:04d}"
    return seeds, rt_bins, candidate_count


def _survey_source_file(path: Path, *, max_seed_scans: int, max_features: int,
                        ion_mode: str | None) -> dict[str, Any]:
    """Run both passes and return real seeds plus a machine-readable audit record."""
    info: dict[str, Any] = {
        "file": path.name, "status": "unavailable", "reason": "", "error_type": None,
        "spectra": 0, "ms1_scans": 0, "ms1_with_known_rt": 0, "ms1_without_rt": 0,
        "observed_polarity": None, "polarity_status": "unobserved",
        "full_rt_start_seconds": None, "full_rt_end_seconds": None,
        "selected_ordinals": [], "selected_count": 0,
        "selected_rt_start_seconds": None, "selected_rt_end_seconds": None,
        "decoded_scans": 0, "scans_without_arrays": 0, "scans_wrong_polarity": 0,
        "rt_bin_count": 0, "rt_bins": [], "seed_candidate_count": 0, "seeds": [],
    }
    scans, counters, polarities, error = _scan_metadata_pass(path)
    info.update(counters)
    if polarities:
        info["observed_polarity"] = sorted(polarities)
        info["polarity_status"] = "mixed" if len(polarities) > 1 else "observed"
    if error is not None:
        info.update(status=error["status"], reason=error["reason"], error_type=error["error_type"])
        return info
    if not scans:
        info["status"] = "no_ms1_scans_with_known_rt"
        info["reason"] = "no MS1 scan with a known scan-start-time unit"
        return info

    rt_values = [scan["rt_seconds"] for scan in scans]
    info["full_rt_start_seconds"] = min(rt_values)
    info["full_rt_end_seconds"] = max(rt_values)
    selected = _select_seed_ordinals(len(scans), max_seed_scans)
    info["selected_ordinals"] = selected
    info["selected_count"] = len(selected)
    selected_rt = [scans[index]["rt_seconds"] for index in selected]
    info["selected_rt_start_seconds"] = min(selected_rt)
    info["selected_rt_end_seconds"] = max(selected_rt)

    if ion_mode is not None and not polarities:
        info["status"] = "ion_polarity_unknown"
        info["reason"] = "no scan polarity CV observed; ion_mode filter cannot be confirmed"
        return info
    if ion_mode is not None and ion_mode not in polarities:
        info["status"] = "ion_mode_polarity_mismatch"
        info["reason"] = f"requested ion_mode={ion_mode}, scan polarity={sorted(polarities)}"
        return info

    points, decode_error, decode_counters = _decode_selected_scans(
        path, set(selected), ion_mode)
    info.update(decode_counters)
    if decode_error is not None:
        info.update(status=decode_error["status"], reason=decode_error["reason"],
                    error_type=decode_error["error_type"])
        return info

    bin_count = max(1, math.ceil(max_features / 2))
    seeds, rt_bins, candidate_count = _extract_seed_points(
        points, info["full_rt_start_seconds"], info["full_rt_end_seconds"],
        bin_count, max_features)
    info.update(rt_bin_count=bin_count, rt_bins=rt_bins, seeds=seeds,
                seed_candidate_count=candidate_count)
    if not seeds:
        info["status"] = "no_seed_features"
        info["reason"] = "no finite positive-intensity MS1 peak in the selected scans"
        return info
    info["status"] = "available"
    info["reason"] = ""
    return info


# ---------------------------------------------------------------------------
# selection helpers
# ---------------------------------------------------------------------------
def _choose_seed_sample(records: list[dict[str, Any]], explicit: str | None
                        ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Explicit seed_sample, else metadata QC, else metadata sample, else first file."""
    if explicit is not None:
        key = _file_sample_key(str(explicit))
        for record in records:
            if record["sample_id"] == key:
                return record, {
                    "mode": "explicit_seed_sample",
                    "requested": str(explicit),
                    "reason": f"explicit seed_sample matched current file {record['file']}",
                }
        return None, {
            "mode": "unavailable",
            "requested": str(explicit),
            "reason": f"explicit seed_sample={explicit!r} has no current mzML file",
        }
    qc = [record for record in records if record.get("role") == "qc"]
    if qc:
        chosen = _ordered_samples(qc)[0][0]
        return chosen, {"mode": "metadata_qc",
                        "reason": "first QC role (explicit metadata) used as seed source"}
    samples = [record for record in records if record.get("role") == "sample"]
    if samples:
        chosen = _ordered_samples(samples)[0][0]
        return chosen, {"mode": "metadata_sample",
                        "reason": "first explicit sample role used as seed source"}
    if records:
        chosen = min(records, key=lambda record: record["sample_id"])
        return chosen, {"mode": "first_current_file_role_unavailable",
                        "reason": "no explicit QC/sample role; role left unavailable, not guessed"}
    return None, {"mode": "unavailable", "reason": "no current mzML file in input_dir"}


def _write_seeds_csv(path: Path, seeds: list[dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(SEED_COLUMNS)
        for seed in seeds:
            writer.writerow([
                seed["feature_id"], seed["source_file"], seed["spectrum_id"],
                seed["rt_seconds"], seed["mz"], seed["intensity"],
                seed["polarity"] or "", seed["rt_bin"],
            ])


def _write_internal_seed_table(path: Path, seeds: list[dict[str, Any]],
                               samples: list[str]) -> None:
    """Internal EIC diagnostic input only; sample cells stay empty (not measurements)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["feature_id", "mz", "rt_seconds", *samples])
        for seed in seeds:
            writer.writerow([seed["feature_id"], seed["mz"], seed["rt_seconds"],
                             *["" for _ in samples]])


def _read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _summarize_widths_by_role(rows: list[dict[str, str]],
                              role_by_sample: dict[str, str | None]
                              ) -> dict[str, dict[str, Any]]:
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        role = role_by_sample.get(row.get("sample_id", "")) or "unavailable"
        bucket = summary.setdefault(role, {
            "diagnostic_rows": 0, "width_available": 0,
            "fwhm_seconds": [], "unavailable_reasons": {}, "note": _WIDTH_NOTE,
        })
        bucket["diagnostic_rows"] += 1
        raw = row.get("fwhm_seconds", "")
        reason = row.get("reason") or "width_unavailable"
        if raw not in ("", None):
            try:
                width = float(raw)
            except ValueError:
                width = None
            if width is not None and math.isfinite(width) and width > 0:
                bucket["fwhm_seconds"].append(width)
                bucket["width_available"] += 1
                continue
            reason = "invalid_fwhm_width"
        bucket["unavailable_reasons"][reason] = bucket["unavailable_reasons"].get(reason, 0) + 1
    for bucket in summary.values():
        values = sorted(bucket.pop("fwhm_seconds"))
        if values:
            bucket["fwhm_seconds_min"] = values[0]
            bucket["fwhm_seconds_median"] = float(np.median(values))
            bucket["fwhm_seconds_max"] = values[-1]
        else:
            bucket["fwhm_seconds_min"] = None
            bucket["fwhm_seconds_median"] = None
            bucket["fwhm_seconds_max"] = None
    return summary


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def collect_lcms_source_signal_survey(
    input_dir: str | Path,
    output_dir: str | Path,
    metadata_csv: str | Path | None = None,
    max_features: int = 40,
    max_samples: int = 3,
    max_seed_scans: int = 500,
    mz_tol_ppm: float = 10.0,
    rt_half_window_seconds: float = 60.0,
    ion_mode: str | None = None,
    seed_sample: str | None = None,
    input_files: list[str | Path] | None = None,
) -> dict[str, Any]:
    """Survey real raw MS1 signal before any feature table is available.

    Parameters
    ----------
    input_dir:
        Directory holding the current run's top-level ``*.mzML``/``*.mzML.gz`` files.
    output_dir:
        Directory receiving ``source_survey_seeds.csv``, ``seed_sampling_audit.json``,
        the bounded EIC outputs of :func:`collect_lcms_signal_diagnostics` and the
        internal ``_diagnostic_inputs/`` seed table.  Nothing is written elsewhere.
    metadata_csv:
        Optional explicit metadata table.  Explicit roles drive QC/sample/blank
        reporting; a missing role is reported as ``unavailable`` and never guessed.
    max_features, max_samples, max_seed_scans:
        Per-call budgets.  ``max_seed_scans`` bounds the decoded MS1 scans,
        ``max_features`` bounds the emitted seeds (top-2 per RT bin) and
        ``max_samples`` bounds the EIC sample columns.
    mz_tol_ppm, rt_half_window_seconds:
        Forwarded to the EIC diagnostics unchanged.
    ion_mode:
        ``"positive"``/``"negative"`` to restrict to that observed polarity, or
        ``None`` to use every selected scan.
    seed_sample:
        Optional explicit sample identity whose current mzML file provides the seeds.
        When absent, an explicit metadata QC role is preferred, then an explicit sample
        role, else the first current file with the role left unavailable.
    input_files:
        Optional explicit list of current-run mzML files.  When supplied, only these
        files are surveyed and passed to the downstream EIC diagnostic.

    Returns
    -------
    dict[str, Any]
        EIC-compatible summary keys (``diagnostics_path``, ``eic_path``,
        ``audit_path``, ``output_dir``) plus ``raw_seed_sampling`` and seed artifacts.
        Paths are ``None``/``unavailable`` with an explicit reason whenever the raw
        source cannot support seeds.
    """
    max_features = _positive_int(max_features, "max_features")
    max_samples = _positive_int(max_samples, "max_samples")
    max_seed_scans = _positive_int(max_seed_scans, "max_seed_scans")
    mz_tol_ppm = _positive_real(mz_tol_ppm, "mz_tol_ppm")
    rt_half_window_seconds = _positive_real(rt_half_window_seconds, "rt_half_window_seconds")
    ion_mode = _normalize_ion_mode(ion_mode)
    if seed_sample is not None:
        seed_sample = str(seed_sample)

    input_path = Path(input_dir).absolute()
    output_path = Path(output_dir)
    metadata_path = Path(metadata_csv) if metadata_csv else None
    output_path.mkdir(parents=True, exist_ok=True)
    seeds_path = output_path / SEEDS_CSV_NAME
    seed_audit_path = output_path / SEED_AUDIT_NAME
    internal_seed_table_path = (output_path / INTERNAL_INPUT_DIRNAME
                                / INTERNAL_SEED_TABLE_NAME)

    if input_files is None:
        selected_mzml_files = sorted(
            path for path in input_path.iterdir()
            if path.is_file() and _is_mzml_file(path.name)
        ) if input_path.is_dir() else []
    else:
        selected_mzml_files = []
        for value in input_files:
            path = Path(value)
            if not path.is_absolute():
                path = input_path / path
            if not path.is_file() or not _is_mzml_file(path.name):
                raise SourceSurveyInputError(f"input_files contains a non-existent or non-mzML file: {value}")
            selected_mzml_files.append(path)
        selected_mzml_files = sorted(selected_mzml_files)
    mzml_files = selected_mzml_files

    file_by_sample: dict[str, Path] = {}
    duplicate_file_samples: list[str] = []
    for path in mzml_files:
        key = _file_sample_key(path.name)
        if key in file_by_sample:
            duplicate_file_samples.append(key)
            continue
        file_by_sample[key] = path

    if duplicate_file_samples:
        raise SourceSurveyInputError(
            f"Duplicate normalized mzML sample identities: {duplicate_file_samples}")
    metadata, metadata_error = _read_metadata(metadata_path)
    records: list[dict[str, Any]] = []
    for key in sorted(file_by_sample):
        path = file_by_sample[key]
        info = metadata.get(key, {})
        order = info.get("order")
        basis = info.get("order_basis", "unavailable")
        if order is None:
            run_start = _parse_timestamp(_read_run_start(path))
            if run_start is not None:
                order, basis = run_start, "mzml_run_startTimeStamp"
        records.append({"sample_id": key, "role": info.get("role"), "group": info.get("group"),
                        "order": order, "order_basis": basis, "file": path.name})

    seed_record, seed_choice = _choose_seed_sample(records, seed_sample)
    file_survey = None
    if seed_record is not None:
        file_survey = _survey_source_file(
            file_by_sample[seed_record["sample_id"]],
            max_seed_scans=max_seed_scans, max_features=max_features, ion_mode=ion_mode)
    seeds: list[dict[str, Any]] = list(file_survey["seeds"]) if file_survey else []
    seed_file_name = seed_record["file"] if seed_record else None
    for seed in seeds:
        seed["source_file"] = seed_file_name

    _write_seeds_csv(seeds_path, seeds)

    sample_selection, sample_audit = _select_samples(records, max_samples, prefer_roles=True)
    sample_audit["source_survey_role_coverage"] = sorted({
        entry["role"] for entry in sample_selection if entry.get("role") in {"qc", "sample", "blank"}
    })
    selected_samples = [entry["sample_id"] for entry in sample_selection]
    role_by_sample = {entry["sample_id"]: entry.get("role") for entry in sample_selection}

    eic_result: dict[str, Any] | None = None
    eic_error: dict[str, Any] | None = None
    seed_table_written = False
    if seeds and selected_samples:
        _write_internal_seed_table(internal_seed_table_path, seeds, selected_samples)
        seed_table_written = True
        try:
            eic_result = collect_lcms_signal_diagnostics(
                input_dir=input_path, output_dir=output_path,
                feature_table=internal_seed_table_path, metadata_csv=metadata_path,
                mzml_files=[file_by_sample[sample] for sample in selected_samples],
                sample_ids=selected_samples,
                feature_ids=[seed["feature_id"] for seed in seeds],
                max_features=max_features, max_samples=len(selected_samples),
                mz_tol_ppm=mz_tol_ppm, rt_half_window_seconds=rt_half_window_seconds,
                ion_mode=ion_mode)
        except (MzMLDecodeError, OSError, EOFError, zlib.error, ET.ParseError) as exc:
            eic_error = {"error_type": type(exc).__name__, "reason": str(exc)}

    widths_by_role: dict[str, dict[str, Any]] = {}
    if eic_result is not None:
        widths_by_role = _summarize_widths_by_role(
            _read_csv(Path(eic_result["diagnostics_path"])), role_by_sample)

    eic_counts = {"processed_files": 0, "eic_points": 0, "evaluable_rows": 0}
    if eic_result is not None:
        eic_counts.update({key: eic_result["counts"][key] for key in eic_counts})
        eic_audit = json.loads(Path(eic_result["audit_path"]).read_text(encoding="utf-8"))
        failures = [f"{item['file']}: {item['status']}: {item['reason']}"
                    for item in eic_audit["files"] if item["status"] != "processed"]
        failures.extend(f"{sample}: {status}" for sample, status in
                        eic_result["sample_file_status"].items()
                        if status in ("missing_file", "duplicate_file_identity"))
        if failures:
            eic_status, eic_reason = "unavailable", "; ".join(failures)
        elif not eic_counts["processed_files"]:
            eic_status, eic_reason = "unavailable", "no source file processed"
        elif not eic_counts["eic_points"]:
            eic_status, eic_reason = "unavailable", "no MS1 points in the selected windows"
        else:
            eic_status, eic_reason = "available", ""
    elif eic_error is not None:
        eic_status = "eic_failed"
        eic_reason = f"{eic_error['error_type']}: {eic_error['reason']}"
    elif not seeds:
        eic_status, eic_reason = "unavailable", "no seed features to diagnose"
    else:
        eic_status, eic_reason = "unavailable", "no current source file for the EIC samples"

    # Measured points can be valid even when they cannot establish a peak width.
    fwhm_status = "available" if eic_counts["evaluable_rows"] else "unavailable"
    fwhm_reason = "" if eic_counts["evaluable_rows"] else (eic_reason or "no evaluable local FWHM")
    seed_status = file_survey["status"] if file_survey else "unavailable"
    seed_reason = (file_survey["reason"] if file_survey else seed_choice.get("reason", ""))

    raw_seed_sampling: dict[str, Any] = {
        "source_file": seed_file_name,
        "selection_mode": seed_choice.get("mode"),
        "selection_reason": seed_choice.get("reason"),
        "ion_mode": ion_mode,
        "status": seed_status,
        "reason": seed_reason,
        "max_seed_scans": max_seed_scans,
        "max_features": max_features,
        "observed_ms1_scans": file_survey["ms1_scans"] if file_survey else 0,
        "observed_ms1_scans_with_known_rt": file_survey["ms1_with_known_rt"] if file_survey else 0,
        "observed_ms1_scans_without_rt": file_survey["ms1_without_rt"] if file_survey else 0,
        "observed_polarity": file_survey["observed_polarity"] if file_survey else None,
        "polarity_status": file_survey["polarity_status"] if file_survey else "unobserved",
        "full_rt_start_seconds": file_survey["full_rt_start_seconds"] if file_survey else None,
        "full_rt_end_seconds": file_survey["full_rt_end_seconds"] if file_survey else None,
        "selected_ordinals": file_survey["selected_ordinals"] if file_survey else [],
        "selected_count": file_survey["selected_count"] if file_survey else 0,
        "selected_ordinal_basis": "evenly_spaced_inclusive_across_observed_ms1_with_known_rt",
        "selected_rt_start_seconds": file_survey["selected_rt_start_seconds"] if file_survey else None,
        "selected_rt_end_seconds": file_survey["selected_rt_end_seconds"] if file_survey else None,
        "decoded_selected_scans": file_survey["decoded_scans"] if file_survey else 0,
        "scans_without_arrays": file_survey["scans_without_arrays"] if file_survey else 0,
        "scans_wrong_polarity": file_survey["scans_wrong_polarity"] if file_survey else 0,
        "rt_bin_count": file_survey["rt_bin_count"] if file_survey else 0,
        "rt_bins": file_survey["rt_bins"] if file_survey else [],
        "seed_candidate_count": file_survey["seed_candidate_count"] if file_survey else 0,
        "seed_count": len(seeds),
        "truncated": bool(file_survey and file_survey["seed_candidate_count"] > len(seeds)),
    }

    audit = {
        "tool": TOOL_NAME, "version": TOOL_VERSION,
        "parameters": {
            "max_features": max_features, "max_samples": max_samples,
            "max_seed_scans": max_seed_scans, "mz_tol_ppm": mz_tol_ppm,
            "mz_tol_unit": "ppm (two-sided)",
            "rt_half_window_seconds": rt_half_window_seconds, "rt_unit": "seconds",
            "ion_mode": ion_mode, "seed_sample": seed_sample,
        },
        "inputs": {
            "input_dir": str(input_path),
            "metadata_csv": str(metadata_path) if metadata_path else None,
        },
        "current_source_files": [path.name for path in mzml_files],
        "duplicate_file_samples": duplicate_file_samples,
        "metadata": {"status": "observed" if metadata else "unavailable",
                     "reason": metadata_error, "sample_count": len(metadata)},
        "seed_file_selection": seed_choice,
        "seed_sampling": raw_seed_sampling,
        "seeds": seeds,
        "eic_sample_selection": sample_audit,
        "eic": {
            "status": eic_status, "reason": eic_reason, "counts": eic_counts,
            "fwhm_status": fwhm_status, "fwhm_reason": fwhm_reason,
            "diagnostics_path": str(eic_result["diagnostics_path"]) if eic_result else None,
            "eic_points_path": str(eic_result["eic_points_path"]) if eic_result else None,
            "audit_path": str(eic_result["audit_path"]) if eic_result else None,
        },
        "widths_by_role": widths_by_role,
        "internal_diagnostic_inputs": {
            "seed_table": str(internal_seed_table_path) if seed_table_written else None,
            "status": "internal_diagnostic_input_only" if seed_table_written else "not_written",
            "not_an_aligned_matrix": True,
            "not_a_statistics_input": True,
            "note": ("seed feature table is consumed only for explicit seed-id EIC "
                     "lookup; its empty sample cells are not measurements"),
        },
        "limitations": [
            "Seeds are bounded real MS1 peaks (top-2 per RT bin), not a complete peak list.",
            "FWHM is a local EIC half-height width of the sampled trace, never a full "
            "resolver peak duration; it is unavailable (not zero) when unsupported.",
            "No MS2, no instrument mass calibration, no automated parameter change or "
            "fallback route, and no target/paper/history knowledge is used.",
            "Metadata roles are explicit; a missing QC/sample role is reported as "
            "unavailable, never guessed from file names or Group values.",
            "The survey is optional and adds no mandatory pipeline/QC step.",
        ],
    }
    with open(seed_audit_path, "w", encoding="utf-8", newline="") as stream:
        json.dump(audit, stream, ensure_ascii=False, indent=2)

    return {
        "tool": TOOL_NAME, "version": TOOL_VERSION,
        "output_dir": str(output_path),
        "diagnostics_path": str(eic_result["diagnostics_path"]) if eic_result else None,
        "eic_path": str(eic_result["eic_points_path"]) if eic_result else None,
        "eic_points_path": str(eic_result["eic_points_path"]) if eic_result else None,
        "audit_path": str(eic_result["audit_path"]) if eic_result else None,
        "seed_csv_path": str(seeds_path),
        "seed_audit_path": str(seed_audit_path),
        "seed_sampling_audit_path": str(seed_audit_path),
        "seed_status": seed_status,
        "seed_reason": seed_reason,
        "seed_count": len(seeds),
        "sample_count": len(selected_samples),
        "raw_seed_sampling": raw_seed_sampling,
        "seed_artifacts": {
            "seeds_csv": {"path": str(seeds_path), "status": "written",
                          "seed_count": len(seeds)},
            "seed_sampling_audit": {"path": str(seed_audit_path), "status": "written"},
            "internal_seed_table": {
                "path": str(internal_seed_table_path) if seed_table_written else None,
                "status": "internal_diagnostic_input_only" if seed_table_written else "not_written",
            },
        },
        "eic_status": eic_status,
        "eic_reason": eic_reason,
        "eic_counts": eic_counts,
        "fwhm_status": fwhm_status,
        "fwhm_reason": fwhm_reason,
        "selected_sample_ids": selected_samples,
        "eic_summary": eic_result,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bounded raw MS1 source signal survey (no feature table required)")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--metadata-csv", default=None)
    parser.add_argument("--max-features", type=int, default=40)
    parser.add_argument("--max-samples", type=int, default=3)
    parser.add_argument("--max-seed-scans", type=int, default=500)
    parser.add_argument("--mz-tol-ppm", type=float, default=10.0)
    parser.add_argument("--rt-half-window-seconds", type=float, default=60.0)
    parser.add_argument("--ion-mode", default=None, choices=["positive", "negative"])
    parser.add_argument("--seed-sample", default=None)
    args = parser.parse_args(argv)
    result = collect_lcms_source_signal_survey(
        input_dir=args.input_dir, output_dir=args.output_dir,
        metadata_csv=args.metadata_csv, max_features=args.max_features,
        max_samples=args.max_samples, max_seed_scans=args.max_seed_scans,
        mz_tol_ppm=args.mz_tol_ppm, rt_half_window_seconds=args.rt_half_window_seconds,
        ion_mode=args.ion_mode, seed_sample=args.seed_sample)
    print(json.dumps({
        "eic_path": result["eic_path"], "diagnostics_path": result["diagnostics_path"],
        "audit_path": result["audit_path"], "seed_csv_path": result["seed_csv_path"],
        "seed_count": result["seed_count"], "seed_status": result["seed_status"],
        "eic_status": result["eic_status"], "eic_counts": result["eic_counts"],
        "fwhm_status": result["fwhm_status"], "fwhm_reason": result["fwhm_reason"],
    }, ensure_ascii=False))
    return 0 if result["seed_status"] == "available" and result["eic_status"] == "available" else 1


if __name__ == "__main__":
    raise SystemExit(main())
