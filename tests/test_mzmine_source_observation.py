"""Raw MS1 source-signal observation accompanying ``data_preprocessing_mzmine``.

The mzML input in these tests is real synthetic binary data (base64 + zlib arrays), so the
source fact is produced by the actual public survey helper.  Only the MZmine CLI is faked:
these tests must not require a licensed MZmine install or pay the Java startup cost.

What the tests deliberately pin:

- the fact is collected *before* the MZmine binary is resolved, persists even when the
  MZmine CLI fails, and never changes requested MZmine time parameters (minutes) although
  the observed local FWHM is reported separately in seconds;
- missing metadata roles stay ``unavailable`` (never guessed), native non-mzML inputs are
  reported ``limited`` while the original MZmine run continues, and a decoder failure is
  recorded as ``unavailable`` without aborting the run;
- the raw seeds/intermediates never become an extra exported MS1 matrix, and the compact
  audit is the only new root artifact.
"""
from __future__ import annotations

import base64
import csv
import inspect
import json
import os
import subprocess
import zlib
from pathlib import Path

import numpy as np
import pytest

from src.tools import MZmine
from src.tools.lcms_signal_diagnostics import MzMLDecodeError

# ---------------------------------------------------------------------------
# minimal real mzML builders (self-contained; the tests/ directory is not a package)
# ---------------------------------------------------------------------------
_MZ = "MS:1000514"
_INT = "MS:1000515"
_F64 = "MS:1000523"
_ZLIB = "MS:1000574"
_NONE = "MS:1000576"
_POS = "MS:1000130"
_SECOND = "UO:0000010"

_CV_NAMES = {_F64: "64-bit float", _ZLIB: "zlib compression", _NONE: "no compression"}

_RT = np.arange(0.0, 121.0, 2.0)
# Two broad real peaks; the first has FWHM = 2.355 * 6 ~= 14.1 s (seconds, not minutes).
_CHANNELS = [
    (100.0, lambda rt: 1000.0 * np.exp(-0.5 * ((rt - 60.0) / 6.0) ** 2)),
    (200.0, lambda rt: 500.0 * np.exp(-0.5 * ((rt - 30.0) / 8.0) ** 2)),
]


def _encode(values, dtype: str = "<f8", compression: str = _ZLIB) -> str:
    payload = np.asarray(values, dtype=dtype).tobytes()
    if compression == _ZLIB:
        payload = zlib.compress(payload)
    return base64.b64encode(payload).decode("ascii")


def _array_element(accession: str, name: str, payload_b64: str,
                   precision: str, compression: str) -> str:
    return (
        "<binaryDataArray>"
        f'<cvParam cvRef="MS" accession="{accession}" name="{name}" value=""/>'
        f'<cvParam cvRef="MS" accession="{precision}" '
        f'name="{_CV_NAMES.get(precision, "precision")}" value=""/>'
        f'<cvParam cvRef="MS" accession="{compression}" '
        f'name="{_CV_NAMES.get(compression, "compression")}" value=""/>'
        f"<binary>{payload_b64}</binary></binaryDataArray>"
    )


def _spectrum_element(index: int, rt_value: float, mz_values, intensity_values, *,
                      polarity: str = "positive", precision: str = _F64,
                      compression: str = _ZLIB, dtype: str = "<f8",
                      arrays_xml: str | None = None,
                      default_length: int | None = None) -> str:
    length = len(mz_values) if default_length is None else default_length
    if arrays_xml is None:
        arrays_xml = (
            _array_element(_MZ, "m/z array", _encode(mz_values, dtype, compression),
                           precision, compression)
            + _array_element(_INT, "intensity array",
                             _encode(intensity_values, dtype, compression),
                             precision, compression))
    pol_cv = (f'<cvParam cvRef="MS" accession="{_POS}" name="positive scan" value=""/>'
              if polarity == "positive" else "")
    return (
        f'<spectrum id="scan={index}" index="{index - 1}" defaultArrayLength="{length}">'
        '<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>'
        f"{pol_cv}"
        '<scanList count="1"><scan>'
        f'<cvParam cvRef="MS" accession="MS:1000016" name="scan start time" '
        f'value="{rt_value}" unitCvRef="UO" unitAccession="{_SECOND}" unitName="second"/>'
        "</scan></scanList>"
        f'<binaryDataArrayList count="2">{arrays_xml}</binaryDataArrayList></spectrum>'
    )


def _write_mzml(path: Path, spectra: list[str]) -> None:
    body = "\n".join(spectra)
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<mzML xmlns="http://psi.hupo.org/ms/mzml" version="1.1.0">\n'
        ' <run id="run1" startTimeStamp="2026-01-01T00:00:00Z">\n'
        f'  <spectrumList count="{len(spectra)}">\n{body}\n  </spectrumList>\n'
        " </run>\n</mzML>\n", encoding="utf-8")


def _write_run_file(directory: Path, stem: str, rt_values=_RT, channels=_CHANNELS) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    spectra = [
        _spectrum_element(index, float(rt), [channel[0] for channel in channels],
                          [float(channel[1](rt)) for channel in channels])
        for index, rt in enumerate(rt_values, start=1)
    ]
    path = directory / f"{stem}.mzML"
    _write_mzml(path, spectra)
    return path


# A native MZmine-like export that the existing provenance/normalization contract accepts.
_FEATURE_TABLE = (
    "id,mz,rt,datafile:S1.mzML:area,datafile:S1.mzML:feature_state\n"
    "1,100.0,60.0,1000.0,DETECTED\n"
    "2,200.0,30.0,500.0,ESTIMATED\n"
)


def _fake_mzmine_run(csv_name: str = "feature_table_mzmine_official.csv", *,
                     returncode: int = 0, stdout: str = "", stderr: str = "",
                     write_csv: bool = True):
    """Fake MZmine CLI: materialize the requested native export, no Java/license cost."""

    def fake_run(cmd, *args, **kwargs):
        if "-batch" in cmd:
            batch_file = cmd[cmd.index("-batch") + 1]
            if write_csv:
                Path(batch_file).parent.joinpath(csv_name).write_text(
                    _FEATURE_TABLE, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    return fake_run


def _read_audit(output_dir: Path) -> dict:
    path = output_dir / MZmine.MZ_SOURCE_SIGNAL_AUDIT_NAME
    assert path.is_file(), "compact source-signal audit must exist at the output root"
    return json.loads(path.read_text(encoding="utf-8"))


def _write_metadata(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["sample", "sample_type", "group"])
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# API surface / preserved MZmine defaults
# ---------------------------------------------------------------------------
def test_api_appends_observation_parameters_and_preserves_mzmine_defaults():
    params = inspect.signature(MZmine.data_preprocessing_mzmine_impl).parameters
    names = list(params)
    assert names[-2:] == ["metadata_csv", "inspect_source_signals"]
    assert params["metadata_csv"].default is None
    assert params["inspect_source_signals"].default is True
    # Existing MZmine scientific defaults are untouched by the appended observation API.
    assert params["peak_duration_min"].default == 0.0
    assert params["peak_duration_max"].default == 10.0
    assert params["min_peak_width"].default == 0.05
    assert params["max_peak_width"].default == 2.0
    assert params["mz_tolerance"].default == MZmine.GRIDMASS_MZ_TOLERANCE
    assert params["workflow"].default == "legacy"
    assert params["export_ms1_full"].default is True
    assert params["gap_filling"].default is True


# ---------------------------------------------------------------------------
# real raw source fact on the current input, collected before the MZ resolver
# ---------------------------------------------------------------------------
def test_pipeline_collects_raw_source_fact_before_mzmine_and_keeps_requested_minutes(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"

    observed = {}

    def fake_resolve(path):
        observed["audit_present"] = (out / MZmine.MZ_SOURCE_SIGNAL_AUDIT_NAME).is_file()
        return "mzmine"

    monkeypatch.setattr(MZmine, "_resolve_mzmine_binary", fake_resolve)
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official",
        peak_duration_min=0.5, peak_duration_max=2.0, mzmine_version="4")

    # The raw fact already exists when the MZmine binary resolution is reached.
    assert observed["audit_present"] is True
    audit = _read_audit(out)
    assert audit["status"] == "available"
    assert audit["source_input_dir"] == os.path.abspath(str(mzml))
    assert audit["source_files"] == ["sample_a.mzML"]
    assert audit["source_parameters"]["max_features"] == 40
    assert audit["source_parameters"]["max_samples"] == 3
    assert audit["source_parameters"]["max_seed_scans"] == 500
    assert audit["survey_path"] == str(
        out / "_provenance" / "source_signal_diagnostics")

    requested = audit["requested_mzmine_time_parameters"]
    assert requested["peak_duration_min"] == pytest.approx(0.5)
    assert requested["peak_duration_max"] == pytest.approx(2.0)
    assert requested["peak_duration_unit"] == "MINUTES"
    assert requested["unchanged"] is True

    sampling = audit["seed_sampling"]
    assert sampling["seed_count"] >= 1
    assert sampling["observed_polarity"] == ["positive"]
    assert sampling["polarity_status"] == "observed"
    assert sampling["observed_ms1_scans"] == len(_RT) == 61
    assert sampling["full_rt_start_seconds"] == pytest.approx(0.0)
    assert sampling["full_rt_end_seconds"] == pytest.approx(120.0)
    assert sampling["selected_count"] >= 1

    # Observed widths are a separate quantity in seconds, from real current-input traces.
    widths = audit["widths_by_role"]
    assert widths, "width facts must be reported even without metadata"
    assert "unavailable" in widths  # role not guessed
    available = [bucket for bucket in widths.values() if bucket["width_available"] > 0]
    assert available, "a wide real peak must yield at least one local FWHM"
    for bucket in available:
        # A sigma=6 s peak has an FWHM of ~14 s: tens of seconds, never the 0.5 minute
        # (30 s) requested bound and never a fabricated zero.
        assert 1.0 < bucket["fwhm_seconds_min"] <= bucket["fwhm_seconds_max"] < 120.0
        assert 1.0 < bucket["fwhm_seconds_median"] < 120.0
    assert audit["observed_source_width_unit"] == "seconds"
    assert "not the requested resolver peak duration" in audit["limitation"]

    # Requested MZmine time parameters remain exactly as asked in the serialized batch.
    batch = (out / "DataPreprocessingOfficial_batch.mzbatch").read_text(encoding="utf-8")
    assert "<min>0.5</min>" in batch
    assert "<max>2.0</max>" in batch


def test_legacy_workflow_records_requested_width_minutes_and_source_fact(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run",
                        _fake_mzmine_run("feature_table_mzmine_full.csv"))

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="legacy",
        min_peak_width=0.5, max_peak_width=3.0, mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "available"
    requested = audit["requested_mzmine_time_parameters"]
    assert requested["workflow"] == "legacy"
    assert requested["min_peak_width"] == pytest.approx(0.5)
    assert requested["max_peak_width"] == pytest.approx(3.0)
    assert requested["peak_width_unit"] == "MINUTES"
    batch = (out / "DataPreprocessing_batch.mzbatch").read_text(encoding="utf-8")
    assert "<min>0.5</min>" in batch


def test_source_fact_survives_mzmine_cli_failure(tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run",
                        _fake_mzmine_run(write_csv=False, returncode=1, stderr="boom"))

    with pytest.raises(RuntimeError):
        MZmine.data_preprocessing_mzmine_impl(
            input_dir=str(mzml), output_dir=str(out), workflow="official",
            mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "available"
    assert audit["seed_sampling"]["seed_count"] >= 1


# ---------------------------------------------------------------------------
# explicit roles, missing roles, disabled inspection, native formats, failures
# ---------------------------------------------------------------------------
def test_declared_metadata_roles_drive_widths_by_role(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "qc1")
    _write_run_file(mzml, "sample1")
    metadata = tmp_path / "metadata.csv"
    _write_metadata(metadata, [
        {"sample": "qc1", "sample_type": "QC", "group": "QC"},
        {"sample": "sample1", "sample_type": "Sample", "group": "GroupA"},
    ])
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official",
        metadata_csv=str(metadata), mzmine_version="4")

    audit = _read_audit(out)
    assert audit["seed_sampling"]["selection_mode"] == "metadata_qc"
    assert audit["seed_sampling"]["source_file"] == "qc1.mzML"
    assert set(audit["widths_by_role"]) == {"qc", "sample"}
    for bucket in audit["widths_by_role"].values():
        assert bucket["note"] == (
            "local EIC half-height width, not a full resolver peak duration")


def test_actual_source_fact_reaches_mcp_and_planning_diagnostic(tmp_path, monkeypatch):
    from src.mcp_server.server import _format_tool_result
    from plan.diagnostic import build_scientific_diagnostic

    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample1")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())
    MZmine.data_preprocessing_mzmine_impl(str(mzml), str(out), workflow="official",
                                        peak_duration_min=.5, mzmine_version="4")
    payload = json.loads(_format_tool_result("data_preprocessing_mzmine", [str(out)]))
    source = payload["metrics"]["source_signal_observation"]
    assert source["status"] == "observed"
    assert source["value"]["requested_mzmine_time_parameters"]["peak_duration_min"] == .5
    assert source["value"]["widths_by_role"]["unavailable"]["width_available"] > 0
    assert all("_diagnostic_inputs" not in item["path"] for item in payload["files_created"])
    diagnostic = build_scientific_diagnostic(
        run_id="current_source", phase_id="extract",
        execution_summary={"tool_usage": [{"metrics": {"source_signal_observation": source}}]},
    )
    assert diagnostic["quality_facts"]["source_signal_observation"] == source


def test_source_audit_write_failure_is_visible(tmp_path):
    with pytest.raises(OSError):
        MZmine._write_mz_source_signal_audit(str(tmp_path / "absent" / "audit.json"), {"status": "available"})


def test_no_metadata_leaves_roles_unknown(tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official", mzmine_version="4")

    audit = _read_audit(out)
    assert audit["seed_sampling"]["selection_mode"] == "first_current_file_role_unavailable"
    assert set(audit["widths_by_role"]) == {"unavailable"}


def test_inspect_source_signals_false_records_disabled_without_running_survey(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"

    def boom(*args, **kwargs):
        raise AssertionError("survey must not run when inspection is disabled")

    monkeypatch.setattr(
        "src.tools.lcms_source_signal_survey.collect_lcms_source_signal_survey", boom)
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official",
        inspect_source_signals=False, mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "disabled"
    assert audit["reason"]
    assert not (out / "_provenance" / "source_signal_diagnostics").exists()
    assert (out / "feature_table_mzmine_official.csv").is_file()


def test_native_non_mzml_input_is_limited_and_mzmine_continues(
        tmp_path: Path, monkeypatch):
    native = tmp_path / "native"
    native.mkdir()
    (native / "sample.raw").write_bytes(b"vendor native binary")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(native), output_dir=str(out), file_pattern="*.raw",
        workflow="official", mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "limited"
    assert "native formats" in audit["reason"]
    assert audit["widths_by_role"] is None
    assert (out / "feature_table_mzmine_official.csv").is_file()


def test_decoder_failure_is_recorded_unavailable_and_mzmine_continues(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    mzml.mkdir()
    corrupt = _spectrum_element(
        1, 60.0, [100.0], [900.0],
        arrays_xml=(_array_element(_MZ, "m/z array", "YQ==", _F64, _NONE)
                    + _array_element(_INT, "intensity array", _encode([900.0]),
                                     _F64, _ZLIB)))
    _write_mzml(mzml / "sample_a.mzML", [corrupt])
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official", mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "unavailable"
    assert audit["seed_sampling"]["status"] == "undecodable_binary_array"
    assert audit["seed_sampling"]["seed_count"] == 0
    assert not audit["widths_by_role"]
    assert (out / "feature_table_mzmine_official.csv").is_file()


def test_expected_survey_failure_is_recorded_and_does_not_block_mzmine(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"

    def fail(*args, **kwargs):
        raise MzMLDecodeError("synthetic decoder failure")

    monkeypatch.setattr(
        "src.tools.lcms_source_signal_survey.collect_lcms_source_signal_survey", fail)
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official", mzmine_version="4")

    audit = _read_audit(out)
    assert audit["status"] == "unavailable"
    assert audit["error_type"] == "MzMLDecodeError"
    assert "synthetic decoder failure" in audit["reason"]
    assert (out / "feature_table_mzmine_official.csv").is_file()


def test_unexpected_survey_bug_is_not_swallowed(tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"

    def bug(*args, **kwargs):
        raise RuntimeError("programming bug")

    monkeypatch.setattr(
        "src.tools.lcms_source_signal_survey.collect_lcms_source_signal_survey", bug)
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    with pytest.raises(RuntimeError, match="programming bug"):
        MZmine.data_preprocessing_mzmine_impl(
            input_dir=str(mzml), output_dir=str(out), workflow="official",
            mzmine_version="4")


# ---------------------------------------------------------------------------
# output containment: no extra exported MS1 matrix
# ---------------------------------------------------------------------------
def test_source_intermediates_are_not_exported_as_a_new_ms1_matrix(
        tmp_path: Path, monkeypatch):
    mzml = tmp_path / "mzml"
    _write_run_file(mzml, "sample_a")
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine.subprocess, "run", _fake_mzmine_run())

    MZmine.data_preprocessing_mzmine_impl(
        input_dir=str(mzml), output_dir=str(out), workflow="official", mzmine_version="4")

    root_names = {path.name for path in out.iterdir()}
    assert MZmine.MZ_SOURCE_SIGNAL_AUDIT_NAME in root_names
    assert "source_survey_seeds.csv" not in root_names
    assert "seed_feature_table_internal.csv" not in root_names
    # The only root-level matrix remains the native MZmine export this call already made.
    matrices = sorted(path.name for path in out.glob("feature_table_*.csv"))
    assert matrices == ["feature_table_mzmine_official.csv"]

    survey_dir = out / "_provenance" / "source_signal_diagnostics"
    assert (survey_dir / "source_survey_seeds.csv").is_file()
    assert (survey_dir / "seed_sampling_audit.json").is_file()
    assert (survey_dir / "_diagnostic_inputs" / "seed_feature_table_internal.csv").is_file()
