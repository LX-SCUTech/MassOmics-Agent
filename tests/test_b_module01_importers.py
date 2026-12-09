import json
import sys

import pandas as pd
import pytest

from src.tools.ms_preprocessing.compound_discoverer import import_compound_discoverer_results_impl
from src.tools.ms_preprocessing.metaboscape import import_metaboscape_results_impl
from src.tools.ms_preprocessing.msdial import import_msdial_results_impl, run_msdial_console_impl
from src.tools.ms_preprocessing.progenesis_qi import import_progenesis_qi_results_impl


@pytest.mark.parametrize(
    "importer,tool",
    [
        (import_compound_discoverer_results_impl, "Compound Discoverer"),
        (import_progenesis_qi_results_impl, "Progenesis QI"),
        (import_metaboscape_results_impl, "MetaboScape"),
        (import_msdial_results_impl, "MS-DIAL"),
    ],
)
def test_vendor_result_import_uses_explicit_mapping_and_rt_units(tmp_path, importer, tool):
    source = tmp_path / "vendor.csv"
    output = tmp_path / "out"
    output.mkdir()
    pd.DataFrame(
        {
            "Row ID": ["0007", "0008"],
            "MZ": [100.25, 200.5],
            "RT min": [1.5, 2.0],
            "Sample A area": [10, 0],
            "Sample B area": [20, 30],
            "Annotation": ["kept only in the source", "also retained in the source"],
        }
    ).to_csv(source, index=False)

    result = importer(
        str(source), str(output), "Row ID", "MZ", "RT min",
        {"S1": "Sample A area", "S2": "Sample B area"}, "minutes",
    )

    table = pd.read_csv(result["feature_table"], dtype={"feature_id": str})
    manifest = json.loads((output / "feature_table.import.json").read_text())
    assert result["status"] == "imported"
    assert table.columns.tolist() == ["feature_id", "mz", "rt_med", "S1", "S2"]
    assert table.feature_id.tolist() == ["0007", "0008"]
    assert table.rt_med.tolist() == [90.0, 120.0]
    assert table[["S1", "S2"]].values.tolist() == [[10, 20], [0, 30]]
    assert manifest["source_tool"] == tool
    assert manifest["execution_claim"] == "imported_existing_vendor_export; vendor software was not run by this adapter"
    assert manifest["source_sha256"]
    assert "Annotation" in pd.read_csv(source).columns


def test_vendor_import_requires_retention_time_units_and_does_not_overwrite(tmp_path):
    source = tmp_path / "export.csv"
    output = tmp_path / "out"
    output.mkdir()
    pd.DataFrame({"id": ["1"], "mz": [100], "rt": [20], "S": [4]}).to_csv(source, index=False)
    args = (str(source), str(output), "id", "mz", "rt", {"sample": "S"})
    with pytest.raises(ValueError, match="rt_unit"):
        import_progenesis_qi_results_impl(*args, "unknown")
    import_progenesis_qi_results_impl(*args, "seconds")
    with pytest.raises(FileExistsError):
        import_progenesis_qi_results_impl(*args, "seconds")


def test_vendor_import_rejects_bad_measurements_and_coordinates(tmp_path):
    source = tmp_path / "export.csv"
    output = tmp_path / "out"
    output.mkdir()
    pd.DataFrame({"id": ["1"], "mz": [100], "rt": [20], "S": ["not an intensity"]}).to_csv(source, index=False)
    with pytest.raises(ValueError, match="non-numeric"):
        import_metaboscape_results_impl(str(source), str(output), "id", "mz", "rt", {"sample": "S"}, "seconds")

    pd.DataFrame({"id": ["1"], "mz": [0], "rt": [20], "S": [4]}).to_csv(source, index=False)
    with pytest.raises(ValueError, match="m/z must be positive"):
        import_metaboscape_results_impl(str(source), str(output), "id", "mz", "rt", {"sample": "S"}, "seconds")


def test_msdial_console_passes_explicit_inputs_and_reports_native_results(tmp_path):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    parameter_file = tmp_path / "parameters.txt"
    parameter_file.write_text("test parameters", encoding="utf-8")
    fake_console = tmp_path / "MsdialConsoleApp"
    fake_console.write_text(
        "#!" + sys.executable + "\n"
        "import pathlib, sys\n"
        "args = sys.argv[1:]\n"
        "out = pathlib.Path(args[args.index('-o') + 1])\n"
        "(out / 'result.msdial').write_text('native result')\n",
        encoding="utf-8",
    )
    fake_console.chmod(0o755)

    result = run_msdial_console_impl(
        str(input_dir), str(output_dir), str(parameter_file), console_app=str(fake_console)
    )

    assert result["status"] == "executed"
    assert result["analysis_type"] == "lcmsdda"
    assert result["result_files"] == [str(output_dir / "result.msdial")]
    assert result["normalized_feature_table"] is None


def test_msdial_console_fails_clearly_when_unavailable(tmp_path, monkeypatch):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    parameter_file = tmp_path / "parameters.txt"
    parameter_file.write_text("test parameters", encoding="utf-8")
    monkeypatch.delenv("MSDIAL_CONSOLE", raising=False)
    monkeypatch.setattr("src.tools.ms_preprocessing.msdial.shutil.which", lambda _name: None)
    with pytest.raises(FileNotFoundError, match="MS-DIAL console was not found"):
        run_msdial_console_impl(str(input_dir), str(tmp_path / "out"), str(parameter_file))
