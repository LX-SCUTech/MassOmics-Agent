import inspect
import subprocess
import xml.etree.ElementTree as ET

import pytest

from src.tools import MZmine


@pytest.mark.parametrize("builder", [
    MZmine._build_gridmass_batch_xml,
    MZmine._build_full_pipeline_batch_xml,
    MZmine._build_official_pipeline_batch_xml,
    MZmine._build_adap_batch_xml,
    MZmine._build_joint_aligner_batch_xml,
])
def test_import_has_explicit_empty_spectral_libraries(builder):
    values = {
        "mzml_files": ["/input/sample.mzML"], "output_dir": "/output",
        "suffix": "test", "mass_detector": "Centroid", "ignore_times": None,
    }
    kwargs = {}
    for name, parameter in inspect.signature(builder).parameters.items():
        if parameter.default is inspect.Parameter.empty:
            kwargs[name] = values.get(name, False if parameter.annotation is bool else 1)
    root = ET.fromstring(builder(**kwargs))
    libraries = root[0].find("parameter[@name='Spectral library files']")
    assert libraries is not None
    assert len(libraries) == 0


@pytest.mark.parametrize("log", [
    "SEVERE BatchModeModule Error while running batch. null\njava.util.concurrent.CancellationException",
    "Requires user login",
])
def test_zero_exit_fatal_log_is_not_success(tmp_path, monkeypatch, log):
    (tmp_path / "feature_table_test_a.csv").write_text("feature_id,mz,rt\n1,100,1\n")
    monkeypatch.setattr(MZmine.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess([], 0, log, ""))
    with pytest.raises(RuntimeError):
        MZmine._run_mzmine_batch("mzmine", "batch.xml", "4", "test", str(tmp_path), "test")
    assert (tmp_path / "error.txt").is_file()


def test_detects_mzmine_430_from_launcher_log(monkeypatch):
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args[0], 0,
            "Starting mzmine 4.3.0\n",
            "mzmine version:4.3.0\n-Djpackage.app-version=4.3.0\n",
        )

    monkeypatch.setattr(MZmine.subprocess, "run", fake_run)
    assert MZmine._detect_mzmine_version("/opt/mzmine/bin/mzmine") == "4"


def test_ms2_export_requires_paired_real_spectra(tmp_path):
    table = tmp_path / "feature_table_adap_sample_quant_full.csv"
    table.write_text("id,mz,rt\n17,123.45,1\n")
    with pytest.raises(RuntimeError, match="MGF"):
        MZmine._validate_ms2_exports([str(table)])
    spectra = tmp_path / "feature_table_adap_sample.mgf"
    spectra.write_text("BEGIN IONS\nFEATURE_ID=99\nPEPMASS=123.45\n55.05 100\nEND IONS\n")
    with pytest.raises(RuntimeError, match="ID"):
        MZmine._validate_ms2_exports([str(table)])
    spectra.write_text("BEGIN IONS\nFEATURE_ID=17\nPEPMASS=123.45\n55.05 100\nEND IONS\n")
    MZmine._validate_ms2_exports([str(table)])


@pytest.mark.parametrize(
    "csv_content",
    [
        "id,mz,rt\n17,,1\n",
        "id,mz,rt\n17,123.45,-1\n",
        "id,mz,rt\n17,NaN,1\n",
    ],
)
def test_ms2_export_rejects_invalid_csv_content(tmp_path, csv_content):
    table = tmp_path / "feature_table_adap_sample_quant_full.csv"
    table.write_text(csv_content)
    spectra = tmp_path / "feature_table_adap_sample.mgf"
    spectra.write_text("BEGIN IONS\nFEATURE_ID=17\nPEPMASS=123.45\n55.05 100\nEND IONS\n")
    with pytest.raises(RuntimeError, match="CSV"):
        MZmine._validate_ms2_exports([str(table)])


def test_ms2_export_rejects_invalid_mgf_content(tmp_path):
    table = tmp_path / "feature_table_adap_sample_quant_full.csv"
    table.write_text("id,mz,rt\n17,123.45,1\n")
    spectra = tmp_path / "feature_table_adap_sample.mgf"
    spectra.write_text("BEGIN IONS\nFEATURE_ID=17\nPEPMASS=NaN\n55.05 100\nEND IONS\n")
    with pytest.raises(RuntimeError, match="MGF"):
        MZmine._validate_ms2_exports([str(table)])


def _write_mzmine_matrix(path, feature_ids, states):
    lines = ["id,mz,rt,datafile:S1.mzML:area,datafile:S1.mzML:feature_state"]
    for index, feature_id in enumerate(feature_ids):
        lines.append(f"{feature_id},{100 + index},{index + 1},"
                     f"{10 * (index + 1)},{states[index % len(states)]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_quality_summary_does_not_sum_full_and_paired_views(tmp_path):
    full = tmp_path / "feature_table_adap_x.csv"
    paired = tmp_path / "feature_table_adap_x_quant_full.csv"
    _write_mzmine_matrix(full, [f"f{i}" for i in range(5)],
                         ["DETECTED", "ESTIMATED", "UNKNOWN"])
    _write_mzmine_matrix(paired, ["f0", "f1"], ["DETECTED"])

    MZmine._write_quality_summary(str(tmp_path), "ADAP", [str(full), str(paired)])

    text = (tmp_path / "ADAP_quality_summary.txt").read_text(encoding="utf-8")
    assert "唯一 MS1 特征数: 5" in text
    assert "配对 MS2 特征数: 2" in text
    assert "唯一 MS1 特征数: 7" not in text


def test_mzmine_producer_writes_measurement_state_and_views(tmp_path):
    full = tmp_path / "feature_table_adap_x.csv"
    paired = tmp_path / "feature_table_adap_x_quant_full.csv"
    _write_mzmine_matrix(full, [f"f{i}" for i in range(5)],
                         ["DETECTED", "ESTIMATED", "UNKNOWN"])
    _write_mzmine_matrix(paired, ["f0", "f1"], ["DETECTED"])

    result = MZmine._write_mzmine_provenance(str(tmp_path), "ADAP", [str(full), str(paired)])

    assert result is not None
    counts = result["counts"]
    assert counts["unique_ms1_features"] == 5
    assert counts["ms2_paired_features"] == 2
    assert counts["sum_forbidden"] is True

    from src.table_contracts import read_table

    states = read_table(tmp_path / "_provenance" / "feature_measurement_state.csv")
    states = states.set_index("feature_id")
    assert states.loc["f0", "S1"] == "detected"
    assert states.loc["f1", "S1"] == "gap_filled"
    assert states.loc["f2", "S1"] == "missing"
    view_kinds = {view["kind"] for view in result["feature_views"]}
    assert view_kinds == {"ms1_full", "ms2_paired"}
