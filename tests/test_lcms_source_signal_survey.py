"""Regression tests for the optional raw MS1 source signal survey.

These build bounded synthetic mzML documents with real base64/zlib binary arrays so the
two passes (metadata -> selective decode) and the EIC hand-off are exercised end to end.
Pure "shape" tests over fabricated CSVs are intentionally absent.
"""
from __future__ import annotations

import base64
import csv
import json
import zlib
from pathlib import Path

import numpy as np
import pytest

from src.tools.lcms_source_signal_survey import collect_lcms_source_signal_survey

_MZ = "MS:1000514"
_INT = "MS:1000515"
_F32 = "MS:1000521"
_F64 = "MS:1000523"
_F16 = "MS:1000520"
_ZLIB = "MS:1000574"
_NONE = "MS:1000576"
_POS = "MS:1000130"
_NEG = "MS:1000129"
_SECOND = "UO:0000010"

_CV_NAMES = {
    _F32: "32-bit float", _F64: "64-bit float", _F16: "16-bit float",
    _ZLIB: "zlib compression", _NONE: "no compression",
}

DEFAULT_RT = np.arange(0.0, 121.0, 2.0)


def _gaussian(apex: float, sigma: float, amplitude: float):
    return lambda rt: amplitude * np.exp(-0.5 * ((rt - apex) / sigma) ** 2)


DEFAULT_CHANNELS = [
    (100.0, _gaussian(60.0, 10.0, 1000.0)),
    (200.0, _gaussian(30.0, 8.0, 500.0)),
]


# ---------------------------------------------------------------------------
# synthetic mzML builders
# ---------------------------------------------------------------------------
def _encode(values, dtype: str = "<f8", compression_acc: str = _ZLIB) -> str:
    payload = np.asarray(values, dtype=dtype).tobytes()
    if compression_acc == _ZLIB:
        payload = zlib.compress(payload)
    return base64.b64encode(payload).decode("ascii")


def _array_element(accession: str, name: str, payload_b64: str,
                   precision_acc: str, compression_acc: str) -> str:
    return (
        "<binaryDataArray>"
        f'<cvParam cvRef="MS" accession="{accession}" name="{name}" value=""/>'
        f'<cvParam cvRef="MS" accession="{precision_acc}" '
        f'name="{_CV_NAMES.get(precision_acc, "precision")}" value=""/>'
        f'<cvParam cvRef="MS" accession="{compression_acc}" '
        f'name="{_CV_NAMES.get(compression_acc, "compression")}" value=""/>'
        f"<binary>{payload_b64}</binary></binaryDataArray>"
    )


def _spectrum_element(index: int, rt_value: float, mz_values, intensity_values, *,
                      unit_acc: str = _SECOND, unit_name: str = "second",
                      polarity: str | None = "positive", precision_acc: str = _F64,
                      compression_acc: str = _ZLIB, dtype: str = "<f8",
                      default_length: int | None = None,
                      arrays_xml: str | None = None) -> str:
    if arrays_xml is None:
        length = len(mz_values) if default_length is None else default_length
        arrays_xml = (
            _array_element(_MZ, "m/z array", _encode(mz_values, dtype, compression_acc),
                           precision_acc, compression_acc)
            + _array_element(_INT, "intensity array",
                             _encode(intensity_values, dtype, compression_acc),
                             precision_acc, compression_acc))
    else:
        length = len(mz_values) if default_length is None else default_length
    if polarity == "positive":
        pol_cv = f'<cvParam cvRef="MS" accession="{_POS}" name="positive scan" value=""/>'
    elif polarity == "negative":
        pol_cv = f'<cvParam cvRef="MS" accession="{_NEG}" name="negative scan" value=""/>'
    else:
        pol_cv = ""
    return (
        f'<spectrum id="scan={index}" index="{index - 1}" defaultArrayLength="{length}">'
        '<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>'
        f"{pol_cv}"
        '<scanList count="1"><scan>'
        f'<cvParam cvRef="MS" accession="MS:1000016" name="scan start time" '
        f'value="{rt_value}" unitCvRef="UO" unitAccession="{unit_acc}" '
        f'unitName="{unit_name}"/></scan></scanList>'
        f'<binaryDataArrayList count="2">{arrays_xml}</binaryDataArrayList></spectrum>'
    )


def _mzml_text(spectra: list[str], start: str = "2026-01-01T00:00:00Z") -> str:
    body = "\n".join(spectra)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">\n'
        f' <run id="run1" startTimeStamp="{start}">\n'
        f'  <spectrumList count="{len(spectra)}">\n{body}\n  </spectrumList>\n'
        " </run>\n</mzML>\n"
    )


def _write_mzml(path: Path, spectra: list[str]) -> None:
    path.write_text(_mzml_text(spectra), encoding="utf-8")


def _gradient_spectra(rt_values, channels=DEFAULT_CHANNELS,
                      polarity: str = "positive") -> list[str]:
    spectra = []
    for index, rt in enumerate(rt_values, start=1):
        mz_values = [channel[0] for channel in channels]
        intensity_values = [float(channel[1](rt)) for channel in channels]
        spectra.append(_spectrum_element(index, float(rt), mz_values, intensity_values,
                                         polarity=polarity))
    return spectra


def _write_run_file(mzml_dir: Path, stem: str, rt_values=DEFAULT_RT,
                    channels=DEFAULT_CHANNELS, polarity: str = "positive") -> Path:
    mzml_dir.mkdir(parents=True, exist_ok=True)
    path = mzml_dir / f"{stem}.mzML"
    _write_mzml(path, _gradient_spectra(rt_values, channels, polarity))
    return path


def _write_metadata(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def _write_feature_table(path: Path, samples: list[str], features: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["feature_id", "mz", "rt_seconds", *samples])
        for feature in features:
            writer.writerow([feature["feature_id"], feature["mz"], feature["rt_seconds"],
                             *[feature["intensity"].get(sample, 0.0) for sample in samples]])


def _read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _survey(tmp_path: Path, **kwargs) -> dict:
    result = collect_lcms_source_signal_survey(
        input_dir=kwargs.pop("input_dir", tmp_path / "mzml"),
        output_dir=kwargs.pop("output_dir", tmp_path / "out"), **kwargs)
    if result["seed_audit_path"]:
        result["audit"] = json.loads(Path(result["seed_audit_path"]).read_text(encoding="utf-8"))
    return result


# ---------------------------------------------------------------------------
# whole-gradient seed discovery without a feature table
# ---------------------------------------------------------------------------
def test_survey_without_feature_table_emits_raw_seeds_and_eic(tmp_path: Path):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    result = _survey(tmp_path)

    assert result["seed_status"] == "available"
    assert 1 <= result["seed_count"] <= 40
    seeds = _read_csv(Path(result["seed_csv_path"]))
    assert len(seeds) == result["seed_count"]
    # Actual source identity is retained, never inferred from the feature table.
    assert all(seed["spectrum_id"].startswith("scan=") for seed in seeds)
    assert all(float(seed["mz"]) > 0 for seed in seeds)
    assert all(float(seed["intensity"]) > 0 for seed in seeds)
    assert all(seed["source_file"] == "sample_a.mzML" for seed in seeds)
    rts = [float(seed["rt_seconds"]) for seed in seeds]
    assert max(rts) - min(rts) > 60

    sampling = result["raw_seed_sampling"]
    assert sampling["observed_ms1_scans_with_known_rt"] == len(DEFAULT_RT) == 61
    assert sampling["selected_count"] == 61  # default max_seed_scans keeps every scan
    assert sampling["selected_ordinals"][0] == 0
    assert sampling["full_rt_end_seconds"] - sampling["full_rt_start_seconds"] > 100
    assert sampling["rt_bin_count"] == 20

    # Bounded EIC producer ran on the real seeds and kept the real source scan ids.
    assert result["eic_status"] == "available"
    assert Path(result["eic_path"]).is_file()
    assert Path(result["diagnostics_path"]).is_file()
    assert Path(result["audit_path"]).is_file()
    points = _read_csv(Path(result["eic_path"]))
    assert points and all(point["spectrum_id"].startswith("scan=") for point in points)
    diagnostics = _read_csv(Path(result["diagnostics_path"]))
    assert {row["feature_id"] for row in diagnostics} == {seed["feature_id"] for seed in seeds}
    assert result["sample_count"] == 1

    # The seed table is an internal diagnostic input only, never an aligned matrix.
    internal = result["seed_artifacts"]["internal_seed_table"]
    assert "_diagnostic_inputs" in internal["path"]
    assert internal["status"] == "internal_diagnostic_input_only"
    assert result["audit"]["internal_diagnostic_inputs"]["not_an_aligned_matrix"] is True
    assert result["audit"]["internal_diagnostic_inputs"]["not_a_statistics_input"] is True


def test_seed_ordinals_are_evenly_spaced_and_budget_bounded(tmp_path: Path):
    _write_run_file(tmp_path / "mzml", "sample_a")
    result = _survey(tmp_path, max_seed_scans=7)
    selected = result["raw_seed_sampling"]["selected_ordinals"]
    assert len(selected) == 7
    assert selected[0] == 0
    assert selected[-1] == 60
    gaps = np.diff(selected)
    assert max(gaps) - min(gaps) <= 1


# ---------------------------------------------------------------------------
# explicit roles / explicit seed_sample / honesty about missing roles
# ---------------------------------------------------------------------------
def _three_role_run(tmp_path: Path):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "blank1")
    _write_run_file(mzml, "qc1")
    _write_run_file(mzml, "sample1")
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, ["sample", "sample_type", "group"], [
        {"sample": "qc1", "sample_type": "QC", "group": "QC"},
        {"sample": "blank1", "sample_type": "Blank", "group": "Blank"},
        {"sample": "sample1", "sample_type": "Sample", "group": "GroupA"},
    ])
    return mzml, metadata


def test_metadata_qc_role_is_preferred_as_seed_source(tmp_path: Path):
    mzml, metadata = _three_role_run(tmp_path)
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata)
    assert result["audit"]["seed_file_selection"]["mode"] == "metadata_qc"
    assert result["raw_seed_sampling"]["source_file"] == "qc1.mzML"
    assert result["seed_status"] == "available"
    # EIC samples carry their real explicit roles; widths are audited per role.
    assert set(result["audit"]["widths_by_role"]) == {"qc", "blank", "sample"}
    for bucket in result["audit"]["widths_by_role"].values():
        assert bucket["note"] == "local EIC half-height width, not a full resolver peak duration"


def test_source_survey_small_budget_keeps_roles_with_multiple_ordered_qcs(tmp_path):
    mzml, metadata = _three_role_run(tmp_path)
    _write_run_file(mzml, "qc2")
    _write_run_file(mzml, "qc3")
    _write_metadata(metadata, ["sample", "sample_type", "group", "injection_order"], [
        {"sample": "qc1", "sample_type": "QC", "group": "QC", "injection_order": 1},
        {"sample": "qc2", "sample_type": "QC", "group": "QC", "injection_order": 5},
        {"sample": "qc3", "sample_type": "QC", "group": "QC", "injection_order": 9},
        {"sample": "blank1", "sample_type": "Blank", "group": "Blank", "injection_order": 2},
        {"sample": "sample1", "sample_type": "Sample", "group": "A", "injection_order": 3},
    ])
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata, max_samples=3)
    assert set(result["audit"]["widths_by_role"]) == {"qc", "sample", "blank"}
    assert len(result["selected_sample_ids"]) == 3


def test_valid_seed_does_not_hide_corrupt_selected_sample(tmp_path: Path):
    mzml, metadata = _three_role_run(tmp_path)
    corrupt = _spectrum_element(
        1, 15.0, [100.0], [1000.0],
        arrays_xml=(_array_element(_MZ, "m/z array", "YQ==", _F64, _NONE)
                    + _array_element(_INT, "intensity array", _encode([1000.0]), _F64, _ZLIB)),
    )
    _write_mzml(mzml / "sample1.mzML", [corrupt])
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata)
    assert result["seed_status"] == "available"
    assert result["eic_status"] == "unavailable"
    assert "sample1.mzML" in result["eic_reason"]
    assert Path(result["audit_path"]).is_file()


def test_duplicate_current_source_identity_is_rejected(tmp_path: Path):
    mzml, metadata = _three_role_run(tmp_path)
    (mzml / "qc1.mzML.gz").write_bytes(b"not a second unique sample")
    with pytest.raises(ValueError, match="Duplicate normalized"):
        _survey(tmp_path, input_dir=mzml, metadata_csv=metadata)


def test_even_role_width_median_is_arithmetic_middle():
    from src.tools.lcms_source_signal_survey import _summarize_widths_by_role

    rows = [{"sample_id": "S", "fwhm_seconds": "2"},
            {"sample_id": "S", "fwhm_seconds": "8"}]
    assert _summarize_widths_by_role(rows, {"S": "sample"})["sample"]["fwhm_seconds_median"] == 5


def test_actual_mcp_wrapper_keeps_seed_matrix_internal(tmp_path: Path):
    import asyncio
    from src.mcp_server.server import lcms_source_signal_survey_tool

    mzml, metadata = _three_role_run(tmp_path)
    result = json.loads(asyncio.run(lcms_source_signal_survey_tool(
        str(mzml), str(tmp_path / "mcp_output"), str(metadata))))
    assert result["diagnostic_status"] == "observed"
    assert result["metrics"]["peak_width"]["status"] == "observed"
    assert all("_diagnostic_inputs" not in record["path"] for record in result["files_created"])
    assert all("_diagnostic_inputs" not in name for name in result["csv_summaries"])
    assert result["total_files"] == len(result["files_created"])


def test_diagnostic_does_not_treat_source_seeds_as_sample_matrix(tmp_path: Path):
    from plan.diagnostic import build_scientific_diagnostic

    mzml, metadata = _three_role_run(tmp_path)
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata)
    diagnostic = build_scientific_diagnostic(
        run_id="raw_survey", phase_id="raw_evidence", metadata_csv=str(metadata),
        artifacts=[result["seed_csv_path"], result["eic_path"], result["diagnostics_path"],
                   result["seed_artifacts"]["internal_seed_table"]["path"]],
    )
    assert diagnostic["preprocessing_facts"]["feature_tables"] == []
    assert len(diagnostic["preprocessing_facts"]["decision_audits"]) == 4


def test_explicit_seed_sample_controls_the_source_file(tmp_path: Path):
    mzml, metadata = _three_role_run(tmp_path)
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata, seed_sample="sample1")
    assert result["audit"]["seed_file_selection"]["mode"] == "explicit_seed_sample"
    assert result["raw_seed_sampling"]["source_file"] == "sample1.mzML"
    seeds = _read_csv(Path(result["seed_csv_path"]))
    assert seeds and all(seed["source_file"] == "sample1.mzML" for seed in seeds)
    # Tolerates a file-style suffix on the explicit identity.
    suffixed = _survey(tmp_path / "suffix", input_dir=mzml, metadata_csv=metadata,
                       seed_sample="sample1.mzML")
    assert suffixed["raw_seed_sampling"]["source_file"] == "sample1.mzML"


def test_unknown_explicit_seed_sample_is_unavailable_not_guessed(tmp_path: Path):
    mzml, metadata = _three_role_run(tmp_path)
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata, seed_sample="does-not-exist")
    assert result["seed_count"] == 0
    assert result["seed_status"] == "unavailable"
    assert result["eic_status"] == "unavailable"
    assert result["eic_path"] is None
    assert "no current mzML file" in result["raw_seed_sampling"]["selection_reason"]


def test_roles_are_not_guessed_from_group_values(tmp_path: Path):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "alpha")
    _write_run_file(mzml, "beta")
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, ["sample", "group"],
                    [{"sample": "alpha", "group": "QC"}, {"sample": "beta", "group": "Sample"}])
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata)
    assert result["audit"]["seed_file_selection"]["mode"] == "first_current_file_role_unavailable"
    for entry in result["audit"]["eic_sample_selection"]["selected"]:
        assert entry["role"] is None


# ---------------------------------------------------------------------------
# polarity and strict decoder outcomes
# ---------------------------------------------------------------------------
def test_negative_polarity_respects_ion_mode(tmp_path: Path):
    negative = tmp_path / "negative"
    _write_run_file(negative, "sample_a", polarity="negative")
    ok = _survey(tmp_path / "neg", input_dir=negative, ion_mode="negative")
    assert ok["seed_status"] == "available"
    assert ok["seed_count"] > 0
    mismatch = _survey(tmp_path / "pos", input_dir=negative, ion_mode="positive")
    assert mismatch["seed_status"] == "ion_mode_polarity_mismatch"
    assert mismatch["seed_count"] == 0
    assert mismatch["eic_path"] is None


def test_unknown_polarity_with_ion_mode_is_not_claimed(tmp_path: Path):
    spectra = [_spectrum_element(1, 0.0, [100.0], [500.0], polarity=None),
               _spectrum_element(2, 60.0, [100.0], [900.0], polarity=None)]
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    _write_mzml(mzml / "sample_a.mzML", spectra)
    result = _survey(tmp_path, input_dir=mzml, ion_mode="positive")
    assert result["seed_status"] == "ion_polarity_unknown"
    assert result["seed_count"] == 0


def test_corrupt_selected_array_is_decoder_failure_without_partial_seeds(tmp_path: Path):
    good = _spectrum_element(1, 0.0, [100.0], [500.0])
    corrupt = _spectrum_element(
        2, 60.0, [100.0], [900.0],
        arrays_xml=(_array_element(_MZ, "m/z array", "YQ==", _F64, _NONE)
                    + _array_element(_INT, "intensity array", _encode([900.0]), _F64, _ZLIB)))
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    _write_mzml(mzml / "sample_a.mzML", [good, corrupt])
    result = _survey(tmp_path, input_dir=mzml)
    assert result["seed_status"] == "undecodable_binary_array"
    assert result["seed_count"] == 0
    assert _read_csv(Path(result["seed_csv_path"])) == []
    assert result["eic_path"] is None


def test_unsupported_binary_encoding_keeps_true_status(tmp_path: Path):
    bad = _spectrum_element(
        1, 60.0, [100.0], [900.0],
        arrays_xml=(_array_element(_MZ, "m/z array", _encode([100.0]), _F16, _ZLIB)
                    + _array_element(_INT, "intensity array", _encode([900.0]), _F16, _ZLIB)))
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    _write_mzml(mzml / "sample_a.mzML", [bad])
    result = _survey(tmp_path, input_dir=mzml)
    assert result["seed_status"] == "unsupported_binary_encoding"
    assert result["seed_count"] == 0


def test_invalid_array_length_is_invalid_measurement_without_partial_seeds(tmp_path: Path):
    bad = _spectrum_element(1, 60.0, [100.0, 101.0], [900.0])
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    _write_mzml(mzml / "sample_a.mzML", [bad])
    result = _survey(tmp_path, input_dir=mzml)
    assert result["seed_status"] == "invalid_measurement"
    assert result["seed_count"] == 0
    assert result["raw_seed_sampling"]["decoded_selected_scans"] == 0


def test_unknown_rt_unit_makes_source_unavailable(tmp_path: Path):
    spectra = [_spectrum_element(1, 1.0, [100.0], [500.0], unit_acc="", unit_name="furlong")]
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    _write_mzml(mzml / "sample_a.mzML", spectra)
    result = _survey(tmp_path, input_dir=mzml)
    assert result["seed_status"] == "no_ms1_scans_with_known_rt"
    assert result["raw_seed_sampling"]["observed_ms1_scans_without_rt"] == 1


# ---------------------------------------------------------------------------
# budgets, scope and parameter guards
# ---------------------------------------------------------------------------
def test_max_features_and_max_samples_budgets_are_enforced(tmp_path: Path):
    mzml = tmp_path / "mzml"
    samples = [f"s{i}" for i in range(4)]
    for sample in samples:
        _write_run_file(mzml, sample)
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, ["sample", "group"],
                    [{"sample": sample, "group": f"G{i}"} for i, sample in enumerate(samples)])
    result = _survey(tmp_path, input_dir=mzml, metadata_csv=metadata,
                     max_features=6, max_samples=2)
    assert result["seed_count"] <= 6
    assert result["raw_seed_sampling"]["rt_bin_count"] == 3
    assert result["sample_count"] <= 2
    assert result["audit"]["eic_sample_selection"]["truncated"] is True


def test_only_top_level_current_files_are_read(tmp_path: Path):
    nested = tmp_path / "mzml" / "nested"
    _write_run_file(nested, "sample_a")
    result = _survey(tmp_path, input_dir=tmp_path / "mzml")
    assert result["seed_count"] == 0
    assert result["seed_status"] == "unavailable"


def test_inputs_are_never_modified_and_outputs_stay_in_output_dir(tmp_path: Path):
    mzml = tmp_path / "mzml"
    source = _write_run_file(mzml, "sample_a")
    original = source.read_bytes()
    output_dir = tmp_path / "out"
    before = {str(path) for path in tmp_path.rglob("*")}

    collect_lcms_source_signal_survey(input_dir=mzml, output_dir=output_dir)

    after = {str(path) for path in tmp_path.rglob("*")}
    added = after - before
    assert added, "survey must produce outputs"
    assert all(path.startswith(str(output_dir)) for path in added)
    assert source.read_bytes() == original


@pytest.mark.parametrize("kwargs", [
    {"max_features": True}, {"max_features": 0}, {"max_features": 1.5},
    {"max_samples": False}, {"max_samples": 0},
    {"max_seed_scans": True}, {"max_seed_scans": 0},
    {"mz_tol_ppm": float("inf")}, {"mz_tol_ppm": float("nan")},
    {"mz_tol_ppm": True}, {"mz_tol_ppm": 0.0},
    {"rt_half_window_seconds": float("inf")}, {"rt_half_window_seconds": True},
    {"ion_mode": "both"},
])
def test_invalid_parameters_are_rejected(tmp_path: Path, kwargs):
    with pytest.raises(ValueError):
        collect_lcms_source_signal_survey(
            input_dir=tmp_path, output_dir=tmp_path / "out", **kwargs)


# ---------------------------------------------------------------------------
# legacy EIC diagnostics stay unchanged
# ---------------------------------------------------------------------------
def test_legacy_eic_diagnostics_still_works(tmp_path: Path):
    from src.tools.lcms_signal_diagnostics import collect_lcms_signal_diagnostics

    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    table = tmp_path / "feature_table.csv"
    _write_feature_table(table, ["sample_a"], [{
        "feature_id": "F1", "mz": 100.0, "rt_seconds": 60.0,
        "intensity": {"sample_a": 100.0},
    }])
    result = collect_lcms_signal_diagnostics(
        input_dir=mzml, output_dir=tmp_path / "out", feature_table=table,
        rt_half_window_seconds=60.0)
    row = _read_csv(Path(result["diagnostics_path"]))[0]
    assert row["fwhm_status"] == "available"
    assert float(row["apex_rt_seconds"]) == pytest.approx(60.0, abs=1.0)
