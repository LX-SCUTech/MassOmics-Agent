"""Regression tests for bounded real-MS1 EIC diagnostics.

These tests build synthetic mzML documents that carry real base64/zlib binary arrays,
so the diagnostic path (decode -> windowed sum -> apex/FWHM) is exercised end to end
instead of mirroring a toy CSV.  Pure CSV-only "shape" tests are intentionally absent.
"""
from __future__ import annotations

import base64
import csv
import gzip
import json
import zlib
from pathlib import Path

import numpy as np
import pytest


def test_thermo_seven_digit_timestamp_and_unknown_timezone():
    from src.tools.lcms_signal_diagnostics import _parse_timestamp

    assert _parse_timestamp("2025-05-26T11:03:39.1460739Z") == _parse_timestamp("2025-05-26T11:03:39.146073Z")
    assert _parse_timestamp("2025-05-26T11:03:39.146073") is None

from src.tools.lcms_signal_diagnostics import (
    MIN_FWHM_POINTS,
    InvalidMeasurementError,
    MzMLDecodeError,
    UnsupportedMzMLEncoding,
    _decode_binary_array,
    _validate_array_pair,
    collect_lcms_signal_diagnostics,
)

FWHM_SIGMA6 = 2.0 * np.sqrt(2.0 * np.log(2.0)) * 6.0  # ~14.13 s


# ---------------------------------------------------------------------------
# synthetic mzML builders
# ---------------------------------------------------------------------------
_CV_NAMES = {
    "MS:1000521": "32-bit float",
    "MS:1000523": "64-bit float",
    "MS:1000520": "16-bit float",
    "MS:1000576": "no compression",
    "MS:1000574": "zlib compression",
}


def _array_element(accession: str, name: str, values, precision_acc: str,
                   compression_acc: str, dtype: str) -> str:
    payload = np.asarray(values, dtype=dtype).tobytes()
    if compression_acc == "MS:1000574":
        payload = zlib.compress(payload)
    b64 = base64.b64encode(payload).decode("ascii")
    params = [
        f'<cvParam cvRef="MS" accession="{accession}" name="{name}" value=""/>',
        f'<cvParam cvRef="MS" accession="{precision_acc}" '
        f'name="{_CV_NAMES.get(precision_acc, "precision")}" value=""/>',
        f'<cvParam cvRef="MS" accession="{compression_acc}" '
        f'name="{_CV_NAMES.get(compression_acc, "compression")}" value=""/>',
    ]
    return f'<binaryDataArray>{"".join(params)}<binary>{b64}</binary></binaryDataArray>'


def _spectrum_element(index: int, rt_value, unit_acc: str, unit_name: str,
                      mz_values, intensity_values, polarity: str | None = "positive",
                      precision_acc: str = "MS:1000523",
                      compression_acc: str = "MS:1000574",
                      dtype: str = "<f8", default_length: int | None = None) -> str:
    if polarity == "positive":
        pol_cv = '<cvParam cvRef="MS" accession="MS:1000130" name="positive scan" value=""/>'
    elif polarity == "negative":
        pol_cv = '<cvParam cvRef="MS" accession="MS:1000129" name="negative scan" value=""/>'
    else:
        pol_cv = ""
    length = len(mz_values) if default_length is None else default_length
    arrays = (_array_element("MS:1000514", "m/z array", mz_values, precision_acc,
                            compression_acc, dtype)
              + _array_element("MS:1000515", "intensity array", intensity_values, precision_acc,
                               compression_acc, dtype))
    return (
        f'<spectrum id="scan={index}" index="{index - 1}" defaultArrayLength="{length}">'
        f'<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>'
        f'{pol_cv}'
        f'<scanList count="1"><scan>'
        f'<cvParam cvRef="MS" accession="MS:1000016" name="scan start time" value="{rt_value}" '
        f'unitCvRef="UO" unitAccession="{unit_acc}" unitName="{unit_name}"/></scan></scanList>'
        f'<binaryDataArrayList count="2">{arrays}</binaryDataArrayList></spectrum>'
    )


def _mzml_text(spectra: list[str], start: str) -> str:
    body = "\n".join(spectra)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">\n'
        f' <run id="run1" startTimeStamp="{start}">\n'
        f'  <spectrumList count="{len(spectra)}">\n{body}\n  </spectrumList>\n'
        ' </run>\n</mzML>\n'
    )


def _write_mzml(path: Path, spectra: list[str], start: str = "2026-01-01T00:00:00Z") -> None:
    path.write_text(_mzml_text(spectra, start), encoding="utf-8")


def _write_mzml_gz(path: Path, spectra: list[str], start: str = "2026-01-01T00:00:00Z") -> None:
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        stream.write(_mzml_text(spectra, start))


def _write_feature_table(path: Path, samples: list[str], features: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["feature_id", "mz", "rt_seconds", *samples])
        for feature in features:
            writer.writerow([feature["feature_id"], feature["mz"], feature["rt_seconds"],
                             *[feature["intensity"].get(sample, 0.0) for sample in samples]])


def _write_metadata(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def _gaussian(rt_values, apex: float, sigma: float, amplitude: float) -> np.ndarray:
    rt = np.asarray(rt_values, dtype=float)
    return amplitude * np.exp(-0.5 * ((rt - apex) / sigma) ** 2)


def _standard_run(tmp_path: Path, sample: str = "sample_a", file_stem: str | None = None,
                  feature_id: str = "F1", mz: float = 100.0, scan_mz: float | None = None,
                  apex: float = 60.0, sigma: float = 6.0, amplitude: float = 1000.0,
                  rt_step: float = 2.0, rt_max: float = 120.0, unit: str = "minute",
                  polarity: str = "positive", precision_acc: str = "MS:1000523",
                  compression_acc: str = "MS:1000574", dtype: str = "<f8",
                  unit_name: str | None = None):
    file_stem = file_stem or sample
    scan_mz = mz if scan_mz is None else scan_mz
    rt_values = np.arange(0.0, rt_max + rt_step / 2.0, rt_step)
    intensities = _gaussian(rt_values, apex, sigma, amplitude)
    spectra = []
    for index, (rt_s, intensity) in enumerate(zip(rt_values, intensities), start=1):
        if unit == "minute":
            rt_value, unit_acc, default_name = rt_s / 60.0, "UO:0000031", "minute"
        elif unit == "second":
            rt_value, unit_acc, default_name = rt_s, "UO:0000010", "second"
        else:
            rt_value, unit_acc, default_name = rt_s, "", unit
        spectra.append(_spectrum_element(
            index, rt_value, unit_acc, unit_name or default_name, [scan_mz], [intensity],
            polarity=polarity, precision_acc=precision_acc, compression_acc=compression_acc,
            dtype=dtype))
    mzml_dir = tmp_path / "mzml"
    mzml_dir.mkdir(parents=True, exist_ok=True)
    _write_mzml(mzml_dir / f"{file_stem}.mzML", spectra)
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, [sample], [{
        "feature_id": feature_id, "mz": mz, "rt_seconds": apex, "intensity": {sample: 100.0},
    }])
    return mzml_dir, table, tmp_path / "out"


def _read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _as_float(value: str) -> float | None:
    return None if value in ("", None) else float(value)


def _run_diagnostics(tmp_path: Path, **kwargs) -> dict:
    metadata = kwargs.pop("metadata_csv", None)
    mz_tol_ppm = kwargs.pop("mz_tol_ppm", 10.0)
    rt_half_window_seconds = kwargs.pop("rt_half_window_seconds", 30.0)
    ion_mode = kwargs.pop("ion_mode", None)
    mzml_dir, table, out = _standard_run(tmp_path, **kwargs)
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=out, feature_table=table, metadata_csv=metadata,
        mz_tol_ppm=mz_tol_ppm, rt_half_window_seconds=rt_half_window_seconds, ion_mode=ion_mode)
    result["rows"] = _read_csv(Path(result["diagnostics_path"]))
    result["points"] = _read_csv(Path(result["eic_points_path"]))
    result["audit"] = json.loads(Path(result["audit_path"]).read_text(encoding="utf-8"))
    return result


def _run_spectra(tmp_path: Path, spectra: list[str], sample: str = "sample_a",
                 feature_mz: float = 100.0, feature_rt: float = 60.0,
                 file_name: str | None = None, **kwargs) -> dict:
    mzml_dir = tmp_path / "mzml"
    mzml_dir.mkdir(parents=True, exist_ok=True)
    _write_mzml(mzml_dir / (file_name or f"{sample}.mzML"), spectra)
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, [sample], [{
        "feature_id": "F1", "mz": feature_mz, "rt_seconds": feature_rt,
        "intensity": {sample: 100.0},
    }])
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=tmp_path / "out", feature_table=table, **kwargs)
    result["rows"] = _read_csv(Path(result["diagnostics_path"]))
    result["points"] = _read_csv(Path(result["eic_points_path"]))
    result["audit"] = json.loads(Path(result["audit_path"]).read_text(encoding="utf-8"))
    return result


# ---------------------------------------------------------------------------
# decoder primitives
# ---------------------------------------------------------------------------
def test_decode_binary_array_supports_64_and_32_bit_zlib_and_plain():
    values = np.array([1.0, 2.5, 3.25])
    for precision_acc, dtype in (("MS:1000523", "<f8"), ("MS:1000521", "<f4")):
        for compression_acc in ("MS:1000574", "MS:1000576"):
            payload = np.asarray(values, dtype=dtype).tobytes()
            if compression_acc == "MS:1000574":
                payload = zlib.compress(payload)
            decoded = _decode_binary_array(base64.b64encode(payload).decode("ascii"),
                                           precision_acc, compression_acc)
            assert np.allclose(decoded, values, atol=1e-3)


def test_decode_binary_array_rejects_unknown_encoding_explicitly():
    payload = base64.b64encode(np.array([1.0], dtype="<f8").tobytes()).decode("ascii")
    with pytest.raises(UnsupportedMzMLEncoding):
        _decode_binary_array(payload, "MS:1000520", "MS:1000574")
    with pytest.raises(UnsupportedMzMLEncoding):
        _decode_binary_array(payload, "MS:1000523", "MS:1000188")


# ---------------------------------------------------------------------------
# AC-1: real decode, ppm window, canonical RT seconds, source scan id, polarity
# ---------------------------------------------------------------------------
def test_fwhm_and_apex_from_real_binary_arrays(tmp_path: Path):
    result = _run_diagnostics(tmp_path)
    row = result["rows"][0]
    assert int(row["point_count"]) == 31
    assert abs(float(row["apex_rt_seconds"]) - 60.0) < 0.5
    assert abs(float(row["fwhm_seconds"]) - FWHM_SIGMA6) < 0.7
    assert row["fwhm_status"] == "available"
    assert row["evaluable"] == "True"
    assert row["baseline_method"] == "minimum_of_rt_window_trace"
    assert abs(float(row["rt_window_start_seconds"]) - 30.0) < 1e-9
    assert abs(float(row["rt_window_end_seconds"]) - 90.0) < 1e-9
    # Every point keeps its source spectrum id and canonical seconds.
    assert len(result["points"]) == 31
    assert all(point["spectrum_id"].startswith("scan=") for point in result["points"])
    assert all(_as_float(point["rt_seconds"]) is not None for point in result["points"])
    # Real peak maximum is preserved, not inferred from the feature table.
    assert abs(float(row["apex_summed_intensity"]) - 1000.0) < 1.0


def test_32bit_uncompressed_arrays_reproduce_the_same_facts(tmp_path: Path):
    result = _run_diagnostics(tmp_path, precision_acc="MS:1000521",
                              compression_acc="MS:1000576", dtype="<f4")
    row = result["rows"][0]
    assert int(row["point_count"]) == 31
    assert abs(float(row["apex_rt_seconds"]) - 60.0) < 0.5
    assert abs(float(row["fwhm_seconds"]) - FWHM_SIGMA6) < 0.7


def test_minute_and_second_rt_units_agree(tmp_path: Path):
    minute = _run_diagnostics(tmp_path / "minute", unit="minute")
    second = _run_diagnostics(tmp_path / "second", unit="second")
    assert abs(float(minute["rows"][0]["apex_rt_seconds"])
               - float(second["rows"][0]["apex_rt_seconds"])) < 1e-6
    assert abs(float(minute["rows"][0]["fwhm_seconds"])
               - float(second["rows"][0]["fwhm_seconds"])) < 1e-6
    assert len(minute["points"]) == len(second["points"])


def test_unknown_rt_unit_is_reported_not_guessed(tmp_path: Path):
    result = _run_diagnostics(tmp_path, unit="furlong", unit_name="furlong")
    assert result["points"] == []
    assert result["rows"][0]["reason"] == "no_ms1_points_in_rt_window"
    file_record = result["audit"]["files"][0]
    assert file_record["scans_without_rt"] == file_record["ms1_scans"] > 0


def test_negative_polarity_and_ion_mode_filtering(tmp_path: Path):
    processed = _run_diagnostics(tmp_path / "negative", polarity="negative")
    assert processed["audit"]["files"][0]["observed_polarity"] == ["negative"]
    assert processed["rows"][0]["fwhm_status"] == "available"

    requested_negative = _run_diagnostics(tmp_path / "neg-ok", polarity="negative",
                                          ion_mode="negative")
    assert requested_negative["rows"][0]["fwhm_status"] == "available"

    mismatch = _run_diagnostics(tmp_path / "neg-mismatch", polarity="negative",
                                ion_mode="positive")
    assert mismatch["points"] == []
    assert mismatch["rows"][0]["reason"] == "ion_mode_polarity_mismatch"
    assert mismatch["audit"]["files"][0]["status"] == "ion_mode_polarity_mismatch"


# ---------------------------------------------------------------------------
# AC-3: insufficient points / zero signal / unsupported encoding status
# ---------------------------------------------------------------------------
def test_insufficient_points_gives_unavailable_fwhm_not_zero(tmp_path: Path):
    mzml_dir = tmp_path / "mzml"
    mzml_dir.mkdir()
    spectra = [
        _spectrum_element(1, 58.0 / 60.0, "UO:0000031", "minute", [100.0], [500.0]),
        _spectrum_element(2, 60.0 / 60.0, "UO:0000031", "minute", [100.0], [900.0]),
    ]
    _write_mzml(mzml_dir / "sample_a.mzML", spectra)
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, ["sample_a"], [{
        "feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0, "intensity": {"sample_a": 100.0},
    }])
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=tmp_path / "out", feature_table=table,
        rt_half_window_seconds=30.0)
    row = _read_csv(Path(result["diagnostics_path"]))[0]
    assert int(row["point_count"]) == 2 < MIN_FWHM_POINTS
    assert _as_float(row["fwhm_seconds"]) is None
    assert row["fwhm_status"] == "unavailable"
    assert "insufficient_points_for_fwhm" in row["reason"]
    assert row["evaluable"] == "False"


def test_zero_eic_signal_records_no_visible_peak_without_fabrication(tmp_path: Path):
    result = _run_diagnostics(tmp_path, mz=200.0, scan_mz=100.0)  # scans only contain m/z 100
    row = result["rows"][0]
    assert int(row["point_count"]) == 31
    assert float(row["apex_summed_intensity"]) == 0.0
    assert _as_float(row["fwhm_seconds"]) is None
    assert row["reason"] == "no_visible_peak"
    assert row["evaluable"] == "False"
    # Legal zero-intensity trace is still recorded point by point.
    assert len(result["points"]) == 31
    assert all(float(point["summed_intensity"]) == 0.0 for point in result["points"])


def test_unsupported_binary_encoding_is_reported_not_zero(tmp_path: Path):
    result = _run_diagnostics(tmp_path, precision_acc="MS:1000520")
    assert result["points"] == []
    row = result["rows"][0]
    assert row["reason"] == "source_file_unsupported_binary_encoding"
    assert row["evaluable"] == "False"
    file_record = result["audit"]["files"][0]
    assert file_record["status"] == "unsupported_binary_encoding"
    assert "MS:1000520" in file_record["reason"]


def test_decode_binary_array_rejects_corrupt_payload():
    with pytest.raises(MzMLDecodeError):
        _decode_binary_array("@@@not-valid@@@", "MS:1000523", "MS:1000574")
    with pytest.raises(MzMLDecodeError):
        _decode_binary_array("YQ==", "MS:1000523", "MS:1000576")  # 1 byte, not 8-byte aligned


def test_validate_array_pair_rejects_inconsistent_and_non_finite():
    record = {"id": "scan=1", "default_array_length": 2}
    with pytest.raises(InvalidMeasurementError):
        _validate_array_pair(record, np.array([100.0, 101.0]), np.array([1.0]))
    record_bad_default = {"id": "scan=2", "default_array_length": 5}
    with pytest.raises(InvalidMeasurementError):
        _validate_array_pair(record_bad_default, np.array([100.0]), np.array([1.0]))
    with pytest.raises(InvalidMeasurementError):
        _validate_array_pair({"id": "s", "default_array_length": 1},
                             np.array([100.0]), np.array([np.nan]))
    with pytest.raises(InvalidMeasurementError):
        _validate_array_pair({"id": "s", "default_array_length": 1},
                             np.array([-100.0]), np.array([1.0]))
    with pytest.raises(InvalidMeasurementError):
        _validate_array_pair({"id": "s", "default_array_length": 1},
                             np.array([100.0]), np.array([-1.0]))
    _validate_array_pair({"id": "s", "default_array_length": 1},
                         np.array([100.0]), np.array([1.0]))


@pytest.mark.parametrize("mz_values,intensity_values", [
    ([100.0], [float("nan")]),
    ([100.0], [float("inf")]),
    ([100.0], [-1.0]),
    ([0.0], [500.0]),
    ([float("nan")], [500.0]),
])
def test_invalid_measurement_values_fail_file(tmp_path, mz_values, intensity_values):
    spectra = [_spectrum_element(1, 1.0, "UO:0000031", "minute", mz_values, intensity_values)]
    result = _run_spectra(tmp_path, spectra)
    assert result["points"] == []
    assert result["rows"][0]["reason"] == "source_file_invalid_measurement"
    assert result["audit"]["files"][0]["status"] == "invalid_measurement"


def test_array_length_mismatch_fails_file_without_partial_points(tmp_path: Path):
    spectra = [_spectrum_element(1, 1.0, "UO:0000031", "minute", [100.0, 101.0], [500.0])]
    result = _run_spectra(tmp_path, spectra)
    assert result["points"] == []
    assert result["rows"][0]["reason"] == "source_file_invalid_measurement"
    assert result["audit"]["files"][0]["status"] == "invalid_measurement"


def test_default_array_length_mismatch_fails_file(tmp_path: Path):
    spectra = [_spectrum_element(1, 1.0, "UO:0000031", "minute", [100.0], [500.0],
                                 default_length=5)]
    result = _run_spectra(tmp_path, spectra)
    assert result["points"] == []
    assert result["rows"][0]["reason"] == "source_file_invalid_measurement"
    assert result["audit"]["files"][0]["status"] == "invalid_measurement"
    assert "defaultArrayLength" in result["audit"]["files"][0]["reason"]


def test_window_limit_and_bool_parameters_are_rejected(tmp_path: Path):
    mzml_dir, table, out = _standard_run(tmp_path)
    for kwargs in (
        {"mz_tol_ppm": float("inf")}, {"mz_tol_ppm": float("nan")},
        {"mz_tol_ppm": True}, {"rt_half_window_seconds": float("inf")},
        {"rt_half_window_seconds": float("nan")}, {"rt_half_window_seconds": True},
        {"max_features": 1.5}, {"max_samples": 2.0},
        {"max_features": True}, {"max_samples": False},
    ):
        with pytest.raises(ValueError):
            collect_lcms_signal_diagnostics(
                input_dir=mzml_dir, output_dir=out, feature_table=table, **kwargs)


def test_gzip_mzml_is_discovered_and_decoded(tmp_path: Path):
    rt_values = np.arange(0.0, 121.0, 2.0)
    intensities = _gaussian(rt_values, 60.0, 6.0, 1000.0)
    spectra = [_spectrum_element(index, rt / 60.0, "UO:0000031", "minute", [100.0], [value])
               for index, (rt, value) in enumerate(zip(rt_values, intensities), start=1)]
    mzml_dir = tmp_path / "mzml"
    mzml_dir.mkdir()
    _write_mzml_gz(mzml_dir / "sample_a.mzML.gz", spectra)
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, ["sample_a"], [{
        "feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0, "intensity": {"sample_a": 100.0},
    }])
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=tmp_path / "out", feature_table=table)
    row = _read_csv(Path(result["diagnostics_path"]))[0]
    assert row["source_file"] == "sample_a.mzML.gz"
    assert int(row["point_count"]) == 31
    assert row["fwhm_status"] == "available"
    assert abs(float(row["apex_rt_seconds"]) - 60.0) < 0.5


def test_mixed_polarity_is_recorded_not_collapsed(tmp_path: Path):
    spectra = [
        _spectrum_element(1, 1.0, "UO:0000031", "minute", [100.0], [500.0], polarity="positive"),
        _spectrum_element(2, 1.0, "UO:0000031", "minute", [100.0], [700.0], polarity="negative"),
    ]
    both = _run_spectra(tmp_path / "both", spectra)
    assert len(both["points"]) == 2
    assert both["audit"]["files"][0]["observed_polarity"] == ["negative", "positive"]
    assert both["audit"]["files"][0]["polarity_status"] == "mixed"

    positives = _run_spectra(tmp_path / "positive-only", spectra, ion_mode="positive")
    assert len(positives["points"]) == 1
    assert float(positives["points"][0]["summed_intensity"]) == 500.0


def test_unknown_polarity_is_not_claimed(tmp_path: Path):
    spectra = [_spectrum_element(1, 1.0, "UO:0000031", "minute", [100.0], [500.0], polarity=None)]
    unconstrained = _run_spectra(tmp_path / "none", spectra)
    assert len(unconstrained["points"]) == 1
    assert unconstrained["audit"]["files"][0]["observed_polarity"] is None
    assert unconstrained["audit"]["files"][0]["polarity_status"] == "unobserved"

    constrained = _run_spectra(tmp_path / "positive", spectra, ion_mode="positive")
    assert constrained["points"] == []
    assert constrained["rows"][0]["reason"] == "ion_mode_polarity_unknown"
    assert constrained["audit"]["files"][0]["status"] == "ion_polarity_unknown"


# ---------------------------------------------------------------------------
# AC-2: bounded selection is identity-independent and metadata-grounded
# ---------------------------------------------------------------------------
def test_renamed_sample_file_and_feature_do_not_change_facts(tmp_path: Path):
    baseline = _run_diagnostics(tmp_path / "base", sample="alpha", file_stem="alpha",
                                feature_id="PEAK1")
    renamed = _run_diagnostics(tmp_path / "renamed", sample="omega", file_stem="omega",
                               feature_id="PEAK99")
    first, second = baseline["rows"][0], renamed["rows"][0]
    for column in ("point_count", "apex_rt_seconds", "apex_summed_intensity",
                   "local_baseline_intensity", "fwhm_seconds", "fwhm_status", "evaluable"):
        assert first[column] == second[column], column
    assert baseline["points"][10]["rt_seconds"] == renamed["points"][10]["rt_seconds"]
    assert baseline["points"][10]["summed_intensity"] == renamed["points"][10]["summed_intensity"]


def test_feature_selection_is_bounded_deterministic_and_stratified(tmp_path: Path):
    samples = ["s1"]
    features = [{"feature_id": f"F{i}", "mz": 100.0 + i * 0.1, "rt_seconds": float(i),
                 "intensity": {"s1": float(i + 1)}} for i in range(60)]
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, samples, features)
    mzml_dir = tmp_path / "empty_mzml"
    mzml_dir.mkdir()
    outputs = []
    for run in range(2):
        result = collect_lcms_signal_diagnostics(
            input_dir=mzml_dir, output_dir=tmp_path / f"out{run}", feature_table=table,
            max_features=10)
        outputs.append(result["selected_feature_ids"])
    assert len(outputs[0]) == 10
    assert outputs[0] == outputs[1]
    assert len(set(outputs[0])) == 10
    rt_by_id = {f["feature_id"]: f["rt_seconds"] for f in features}
    assert max(rt_by_id[f] for f in outputs[0]) - min(rt_by_id[f] for f in outputs[0]) > 20


def test_explicit_feature_ids_and_unmatched_are_recorded(tmp_path: Path):
    features = [{"feature_id": f"F{i}", "mz": 100.0 + i, "rt_seconds": 60.0,
                 "intensity": {"s1": 1.0}} for i in range(5)]
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, ["s1"], features)
    mzml_dir = tmp_path / "empty_mzml"
    mzml_dir.mkdir()
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=tmp_path / "out", feature_table=table,
        feature_ids=["F3", "F1", "does-not-exist"], max_features=200)
    assert result["selected_feature_ids"] == ["F3", "F1"]
    assert result["feature_selection"]["unmatched_ids"] == ["does-not-exist"]


def test_metadata_roles_and_groups_drive_selection(tmp_path: Path):
    samples = ["qc1", "qc2", "qc3", "blank1", "g1s1", "g1s2", "g2s1"]
    features = [{"feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0,
                 "intensity": {sample: 10.0 for sample in samples}}]
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, samples, features)
    metadata = tmp_path / "metadata.csv"
    rows = [
        {"sample": "qc1", "sample_type": "QC", "group": "QC", "acquisition_time": "2026-01-01T00:01:00Z"},
        {"sample": "qc2", "sample_type": "QC", "group": "QC", "acquisition_time": "2026-01-01T00:02:00Z"},
        {"sample": "qc3", "sample_type": "QC", "group": "QC", "acquisition_time": "2026-01-01T00:03:00Z"},
        {"sample": "blank1", "sample_type": "Blank", "group": "Blank",
         "acquisition_time": "2026-01-01T00:04:00Z"},
        {"sample": "g1s1", "sample_type": "Sample", "group": "GroupA",
         "acquisition_time": "2026-01-01T00:05:00Z"},
        {"sample": "g1s2", "sample_type": "Sample", "group": "GroupA",
         "acquisition_time": "2026-01-01T00:06:00Z"},
        {"sample": "g2s1", "sample_type": "Sample", "group": "GroupB",
         "acquisition_time": "2026-01-01T00:07:00Z"},
    ]
    _write_metadata(metadata, ["sample", "sample_type", "group", "acquisition_time"], rows)
    result = collect_lcms_signal_diagnostics(
        input_dir=tmp_path, output_dir=tmp_path / "out", feature_table=table,
        metadata_csv=metadata, max_samples=12)
    labels = {entry["label"] for entry in result["sample_selection"]["selected"]}
    assert {"qc_early", "qc_mid", "qc_late", "blank", "group:GroupA", "group:GroupB"} <= labels
    selected_ids = {entry["sample_id"] for entry in result["sample_selection"]["selected"]}
    assert selected_ids == {"qc1", "qc2", "qc3", "blank1", "g1s1", "g2s1"}


def test_missing_qc_and_group_roles_are_not_fabricated(tmp_path: Path):
    samples = ["s1", "s2"]
    features = [{"feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0,
                 "intensity": {sample: 10.0 for sample in samples}}]
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, samples, features)
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, ["sample", "group"],
                    [{"sample": "s1", "group": "A"}, {"sample": "s2", "group": "A"}])
    result = collect_lcms_signal_diagnostics(
        input_dir=tmp_path, output_dir=tmp_path / "out", feature_table=table,
        metadata_csv=metadata)
    labels = [entry["label"] for entry in result["sample_selection"]["selected"]]
    assert not any(label.startswith("qc") for label in labels)
    assert not any(label == "blank" for label in labels)
    assert any(label == "group:A" for label in labels)


def test_max_samples_budget_is_enforced(tmp_path: Path):
    samples = [f"s{i}" for i in range(5)]
    features = [{"feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0,
                 "intensity": {sample: 10.0 for sample in samples}}]
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, samples, features)
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, ["sample", "group"],
                    [{"sample": f"s{i}", "group": f"G{i}"} for i in range(5)])
    result = collect_lcms_signal_diagnostics(
        input_dir=tmp_path, output_dir=tmp_path / "out", feature_table=table,
        metadata_csv=metadata, max_samples=2)
    assert result["sample_count"] == 2
    assert result["sample_selection"]["truncated"] is True
    assert result["sample_selection"]["dropped_count"] == 3


def test_missing_source_file_is_reported(tmp_path: Path):
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, ["s_missing"], [{
        "feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0, "intensity": {"s_missing": 10.0},
    }])
    mzml_dir = tmp_path / "mzml"
    mzml_dir.mkdir()
    _write_mzml(mzml_dir / "other.mzML", [])
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml_dir, output_dir=tmp_path / "out", feature_table=table)
    row = _read_csv(Path(result["diagnostics_path"]))[0]
    assert row["reason"] == "source_file_not_found"
    assert row["evaluable"] == "False"
    assert row["source_file"] == ""


def test_inputs_are_never_modified(tmp_path: Path):
    mzml_dir, table, out = _standard_run(tmp_path)
    mzml_path = next(mzml_dir.glob("*.mzML"))
    table_bytes = table.read_bytes()
    mzml_bytes = mzml_path.read_bytes()
    collect_lcms_signal_diagnostics(input_dir=mzml_dir, output_dir=out, feature_table=table)
    assert table.read_bytes() == table_bytes
    assert mzml_path.read_bytes() == mzml_bytes
    assert (out / "eic_points.csv").is_file()
    assert (out / "lcms_signal_diagnostics.csv").is_file()
    assert (out / "signal_diagnostic_audit.json").is_file()


def test_invalid_parameters_are_rejected(tmp_path: Path):
    mzml_dir, table, out = _standard_run(tmp_path)
    with pytest.raises(ValueError):
        collect_lcms_signal_diagnostics(input_dir=mzml_dir, output_dir=out,
                                        feature_table=table, max_features=0)
    with pytest.raises(ValueError):
        collect_lcms_signal_diagnostics(input_dir=mzml_dir, output_dir=out,
                                        feature_table=table, mz_tol_ppm=0.0)
    with pytest.raises(ValueError):
        collect_lcms_signal_diagnostics(input_dir=mzml_dir, output_dir=out,
                                        feature_table=table, ion_mode="both")
