import pandas as pd
import pytest

from src.tools.step9_differential_feature_extraction import (
    extract_differential_features_impl,
)


def test_accepts_mixomics_feature_id_column(tmp_path):
    differential_csv = tmp_path / "differential_feature_table.csv"
    pd.DataFrame(
        [{"feature_id": "FT00001", "mz": 100.0, "rt_med": 30.0, "vip": 1.2}]
    ).to_csv(differential_csv, index=False)
    input_mgf = tmp_path / "spectra.mgf"
    input_mgf.write_text(
        "BEGIN IONS\nTITLE=FT00001\nPEPMASS=100\n50 10\nEND IONS\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "out"

    extract_differential_features_impl(
        differential_csv=str(differential_csv),
        input_mgf=str(input_mgf),
        output_dir=str(output_dir),
    )

    assert (output_dir / "differential_feature_table.csv").is_file()
    assert "TITLE=FT00001" in (output_dir / "differential_spectra.mgf").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("headers", ["SCANS=001", "TITLE=001\nSCANS=99", "FEATURE_ID=001\nTITLE=other"])
def test_extraction_uses_the_same_spectrum_identity_as_matching(tmp_path, monkeypatch, headers):
    from src.table_contracts import read_table

    diff = tmp_path / "differential.csv"
    diff.write_text("feature_id,significant\n001,True\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text(f"BEGIN IONS\n{headers}\nPEPMASS=100\n50 10\nEND IONS\n")
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    out = tmp_path / "out"
    extract_differential_features_impl(str(diff), str(mgf), str(out))
    assert (out / "differential_spectra.mgf").read_text() == mgf.read_text()
    assert read_table(out / "differential_feature_table.csv").feature_id.tolist() == ["001"]


def test_no_matching_id_is_a_handoff_error(tmp_path, monkeypatch):
    diff = tmp_path / "differential.csv"
    diff.write_text("feature_id\n001\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("BEGIN IONS\nFEATURE_ID=other\nPEPMASS=100\n50 10\nEND IONS\n")
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    with pytest.raises(ValueError, match="ID"):
        extract_differential_features_impl(str(diff), str(mgf), str(tmp_path / "out"))


def test_differential_output_can_be_consumed_again(tmp_path, monkeypatch):
    from agent_b.artifact_bridge import prepare_tool_args
    from src.table_contracts import read_table

    table = tmp_path / "statistics.csv"
    table.write_text("feature_id,significant\n001,True\n002,False\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("BEGIN IONS\nSCANS=001\nPEPMASS=100\n50 10\nEND IONS\n")
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    first, second = tmp_path / "first", tmp_path / "second"
    extract_differential_features_impl(str(table), str(mgf), str(first))
    args = prepare_tool_args("extract_differential_features", {
        "differential_csv": str(first), "input_mgf": str(first / "differential_spectra.mgf"),
        "output_dir": str(second),
    }, run_output_dir=str(tmp_path / "run"))
    extract_differential_features_impl(**args)
    assert read_table(second / "differential_feature_table.csv").feature_id.tolist() == ["001"]
    assert (second / "differential_spectra.mgf").read_bytes() == (first / "differential_spectra.mgf").read_bytes()
