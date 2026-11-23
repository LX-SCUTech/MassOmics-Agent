import pytest

from plan.validate_tools import validate_plan


@pytest.mark.parametrize("content", ["Sample,Group\nS1,A\n", "not an mgf"])
def test_metadata_cannot_satisfy_mgf_endpoint(tmp_path, content):
    source = tmp_path / "metadata.csv"
    source.write_text(content)
    plan = {"goal": "table statistics", "steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["mixOmics"],
         "input_filename": "features", "output_filename": "statistics"},
        {"step_number": 2, "stage": "differential_feature_extraction", "tools": ["extract_differential_features"],
         "input_filename": ["statistics", str(source)], "output_filename": "differential"},
    ]}
    failures = [item for item in validate_plan(plan) if item["status"] == "error"]
    assert any("input_mgf" in item["note"] for item in failures)


def test_mgf_extension_alone_does_not_prove_spectra(tmp_path):
    from plan.validate_tools import _external_mgf_input_error
    source = tmp_path / "fake.mgf"
    source.write_text("Sample,Group\nS1,A\n")
    assert _external_mgf_input_error(str(source))
    source.write_text("BEGIN IONS\nFEATURE_ID=1\nPEPMASS=123.45\n55.05 100\nEND IONS\n")
    assert _external_mgf_input_error(str(source)) is None


def test_agent_b_rejects_metadata_as_spectra_before_execution(tmp_path):
    from agent_b.preflight import prepare_execution_plan
    source = tmp_path / "metadata.csv"
    source.write_text("Sample,Group\nS1,A\n")
    plan = {"goal": "extract", "steps": [
        {"step_number": 1, "stage": "differential_feature_extraction", "tools": ["extract_differential_features"],
         "input_filename": ["statistics", str(source)], "output_filename": "differential"},
    ]}
    with pytest.raises(ValueError, match="input_mgf"):
        prepare_execution_plan(plan)
def test_declared_mgf_input_is_content_validated(tmp_path):
    invalid = tmp_path / "declared.mgf"
    invalid.write_text("feature_id,mz,rt\nf1,100,1\n", encoding="utf-8")
    plan = {"goal": "extract", "steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["mixOmics"],
         "input_filename": "features", "output_filename": str(invalid)},
        {"step_number": 2, "stage": "differential_feature_extraction", "tools": ["extract_differential_features"],
         "input_filename": [str(invalid), str(invalid)], "output_filename": "differential"},
    ]}

    failures = [item for item in validate_plan(plan) if item["status"] == "error"]
    assert any("input_mgf" in item["note"] for item in failures)


def test_mgf_directory_requires_a_valid_mgf_file(tmp_path):
    from plan.validate_tools import _external_mgf_input_error

    (tmp_path / "spectra.mgf").write_text("feature_id,mz,rt\nf1,100,1\n", encoding="utf-8")

    assert _external_mgf_input_error(str(tmp_path)) == "目录没有可读取的 MS/MS MGF"
