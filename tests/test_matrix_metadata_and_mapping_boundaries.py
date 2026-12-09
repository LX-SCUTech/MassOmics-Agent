import json
from copy import deepcopy
from pathlib import Path

import pytest

from plan.diagnostic import build_scientific_diagnostic, finite_input_issues
from plan.validate_tools import _statistical_parameter_errors
from src.table_contracts import matrix_numeric_facts, bound_statistical_numeric_facts
from src.tool_capabilities import statistical_data_precondition_issues

def _schema():
    return {"schema_version": 1, "orientation": "feature_by_sample",
            "feature_id_column": "ID", "sample_columns": ["S1", "S2", "S3", "S4"],
            "feature_roles": {"synthetic_f1": "measurement", "synthetic_f2": "measurement"},
            "metadata_columns": [], "coordinates": None}


def lupus(tmp_path):
    """Synthetic quantitative matrix with explicit mapping and observed metadata."""
    matrix = tmp_path / "measurements.csv"
    matrix.write_text("ID,S1,S2,S3,S4\nsynthetic_f1,1,2,3,4\nsynthetic_f2,2,3,4,5\n")
    (tmp_path / "quantitative_matrix.schema.json").write_text(json.dumps(_schema()))
    metadata = tmp_path / "sample_design.csv"
    metadata.write_text("Sample,Group,Role\nS1,A,sample\nS2,A,sample\nS3,B,sample\nS4,B,sample\n")
    diagnostic = build_scientific_diagnostic(
        run_id="synthetic_matrix_boundary", phase_id="phase_1", artifacts=[str(matrix)],
        data_path=str(matrix), metadata_csv=str(metadata))
    plan = {"steps": [
        {"phase": "phase_1", "step_number": 1, "stage": "feature_detection",
         "tools": ["ms_preprocessing_xcms"], "input_filename": "raw", "output_filename": str(matrix)},
        *[{"phase": "phase_2", "step_number": number, "stage": "statistical_analysis",
           "tools": ["statistics_supervised_pls_da"], "input_filename": [str(matrix), str(metadata)],
           "output_filename": f"future_stats_{number}"} for number in (2, 3)]]}
    return plan, diagnostic, str(matrix), str(metadata)


def test_synthetic_quantitative_matrix_plus_observed_metadata_is_finite(tmp_path):
    plan, diagnostic, matrix, metadata = lupus(tmp_path)
    assert not finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})


def test_unknown_extra_primary_is_not_ignored(tmp_path):
    plan, diagnostic, matrix, metadata = lupus(tmp_path)
    plan["steps"][1]["input_filename"].append("unknown_other.csv")
    issues = finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})
    assert {item["step"] for item in issues} == {2}


def test_metadata_name_is_irrelevant_but_identity_must_be_observed(tmp_path):
    plan, diagnostic, matrix, metadata = lupus(tmp_path)
    arbitrary = str(tmp_path / "anything.csv")
    Path(arbitrary).write_bytes(Path(metadata).read_bytes())
    diagnostic["data_inventory"]["sample_design"]["source"] = arbitrary
    for step in plan["steps"][1:]:
        step["input_filename"] = [matrix, arbitrary]
    assert not finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})
    diagnostic["data_inventory"]["sample_design"]["status"] = "unavailable"
    assert {item["step"] for item in finite_input_issues(plan["steps"], diagnostic)} == {2, 3}


def test_quantitative_matrix_cannot_enter_peak_table_qc_pipeline(tmp_path):
    plan, diagnostic, matrix, metadata = lupus(tmp_path)
    plan["steps"] = [
        {"phase": "p", "step_number": 1, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
         "input_filename": [matrix, metadata], "output_filename": "future_imputed"},
        {"phase": "p", "step_number": 2, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
         "input_filename": ["future_imputed", metadata], "output_filename": "future_stats"}]
    assert finite_input_issues(plan["steps"], diagnostic)


def test_recursive_producer_also_resolves_one_matrix_port(tmp_path):
    # Explicit synthetic peak coordinates; these do not belong to the author LN matrix.
    matrix = tmp_path / "feature_table.csv"
    matrix.write_text("feature_id,mz,rt_med,S1,S2,S3,S4\n"
                      "synthetic_f1,100.1,20,1,,3,4\n"
                      "synthetic_f2,200.2,40,2,3,4,5\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,G1,sample\nS2,G1,sample\n"
                        "S3,G2,sample\nS4,G2,sample\n")
    diagnostic = build_scientific_diagnostic(
        run_id="synthetic_peak_fixture", phase_id="prepare", artifacts=[str(matrix)],
        data_path=str(matrix), metadata_csv=str(metadata))
    record = diagnostic["preprocessing_facts"]["feature_tables"][0]
    assert record["role"] == "feature_table" and record["status"] == "observed"
    assert record["facts"]["missing_count"]["value"] == 1
    steps = [
        {"phase": "p", "step_number": 1, "stage": "statistical_analysis", "tools": ["pre_statistics_qc_pipeline"],
         "input_filename": [str(matrix), str(metadata)], "output_filename": "future_imputed"},
        {"phase": "p", "step_number": 2, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
         "input_filename": ["future_imputed", str(metadata)], "output_filename": "future_stats"}]
    original = deepcopy(diagnostic)
    assert not finite_input_issues(steps, diagnostic)
    assert diagnostic == original  # no observed finite output is fabricated for pending preprocessing
    steps[0]["input_filename"].append("unknown.csv")
    assert finite_input_issues(steps, diagnostic)


def heart(tmp_path):
    """Valid inspected matrix, with an explicitly invalid file-child schema path."""
    _, _, source, _ = lupus(tmp_path)
    good_schema = str(tmp_path / "quantitative_matrix.schema.json")
    params = {"input_type": "quantitative_matrix", "matrix_schema": str(Path(source) / "quantitative_matrix.schema.json"),
              "use_fc_threshold": False}
    step = {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
            "input_filename": source, "output_filename": "future_stats",
            "tool_parameters": {"statistics_supervised_pls_da": {"parameters": params}}}
    valid = matrix_numeric_facts(source, input_type="quantitative_matrix", matrix_schema=good_schema)
    assert valid["status"] == "verified"
    return step, params, source, good_schema, {"matrix_numeric_facts": valid, "biological_groups": ["A", "B"]}


def test_file_child_schema_is_hard_error_before_b(tmp_path):
    step, params, source, _, profile = heart(tmp_path)
    facts = bound_statistical_numeric_facts(step, params, profile)
    assert facts["status"] == "invalid_matrix_contract", facts
    assert any(item["parameter"] == "matrix_schema" for item in statistical_data_precondition_issues(params, numeric_facts=facts))
    assert any(item["parameter"] == "matrix_schema" for item in _statistical_parameter_errors(step, profile))


def test_valid_source_mapping_passes_and_future_deferred(tmp_path):
    step, params, source, good_schema, profile = heart(tmp_path)
    step = deepcopy(step)
    step["tool_parameters"]["statistics_supervised_pls_da"]["parameters"]["matrix_schema"] = good_schema
    assert not _statistical_parameter_errors(step, profile)
    facts = bound_statistical_numeric_facts({"input_filename": "future_output"}, params, profile, prior_outputs=["future_output"])
    assert facts["status"] == "unavailable" and facts["reason"] == "producer input not materialized"
    assert not statistical_data_precondition_issues(params, numeric_facts=facts)


@pytest.mark.parametrize("value", ["{broken json", {"schema_version": 999}, "missing_schema.json"])
def test_explicit_invalid_schema_on_synthetic_source_is_never_unknown(value, tmp_path):
    step, params, source, _, profile = heart(tmp_path)
    bad = {**params, "matrix_schema": value}
    facts = bound_statistical_numeric_facts(step, bad, profile)
    assert facts["status"] == "invalid_matrix_contract", facts
    assert statistical_data_precondition_issues(bad, numeric_facts=facts)
