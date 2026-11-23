from pathlib import Path

from agent_b.artifact_bridge import prepare_tool_args
from src.tools.step9_differential_feature_extraction import extract_differential_features_impl


def test_differential_extraction_matches_feature_id_mgf(tmp_path):
    diff = tmp_path / "differential.csv"
    diff.write_text("feature_id,mz\n123,100\n", encoding="utf-8")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text(
        "BEGIN IONS\nFEATURE_ID=123\nTITLE=other-title\nPEPMASS=100\n50 10\nEND IONS\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"

    extract_differential_features_impl(str(diff), str(mgf), str(out))

    assert "BEGIN IONS" in (out / "differential_spectra.mgf").read_text()


def test_library_mgf_file_input_is_scoped_to_its_parent(tmp_path):
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("BEGIN IONS\nPEPMASS=100\n50 10\nEND IONS\n", encoding="utf-8")
    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt\n123,100,1\n", encoding="utf-8")

    args = prepare_tool_args(
        "library_match_cosine",
        {"input_dir": str(mgf)},
        run_output_dir=str(tmp_path / "run"),
    )

    assert Path(args["input_dir"]).name == "id"
    assert (Path(args["input_dir"]) / "differential_spectra.mgf").is_file()
