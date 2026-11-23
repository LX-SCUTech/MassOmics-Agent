import json
from copy import deepcopy
from pathlib import Path

import pytest

from plan.diagnostic import build_scientific_diagnostic, finite_input_issues
from plan.validate_tools import _statistical_parameter_errors
from src.table_contracts import matrix_numeric_facts, bound_statistical_numeric_facts
from src.tool_capabilities import statistical_data_precondition_issues

BASE = Path(__file__).resolve().parents[1] / "temporary_script/ms_data_contract_repair_20261014/v9_boundary_followup"


def lupus():
    root = BASE / "lupus_08"
    diagnostic = json.loads((root / "scientific_diagnostic.json").read_text())
    plan = json.loads((root / "revised_plan.json").read_text())
    matrix = str(root / "producer" / "feature_table.csv")
    metadata = diagnostic["data_inventory"]["sample_design"]["source"]
    for step in plan["steps"][1:]:
        step["input_filename"] = [matrix, metadata]
    return plan, diagnostic, matrix, metadata


def test_real_lupus_matrix_plus_observed_metadata_is_finite():
    plan, diagnostic, matrix, metadata = lupus()
    assert not finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})


def test_unknown_extra_primary_is_not_ignored():
    plan, diagnostic, matrix, metadata = lupus()
    plan["steps"][1]["input_filename"].append("unknown_other.csv")
    issues = finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})
    assert {item["step"] for item in issues} == {2}


def test_metadata_name_is_irrelevant_but_identity_must_be_observed(tmp_path):
    plan, diagnostic, matrix, metadata = lupus()
    arbitrary = str(tmp_path / "anything.csv")
    Path(arbitrary).write_bytes(Path(metadata).read_bytes())
    diagnostic["data_inventory"]["sample_design"]["source"] = arbitrary
    for step in plan["steps"][1:]:
        step["input_filename"] = [matrix, arbitrary]
    assert not finite_input_issues(plan["steps"], diagnostic, completed_keys={("phase_1", 1)})
    diagnostic["data_inventory"]["sample_design"]["status"] = "unavailable"
    assert {item["step"] for item in finite_input_issues(plan["steps"], diagnostic)} == {2, 3}


def test_real_quantitative_matrix_is_not_a_knn_peak_table():
    plan, diagnostic, matrix, metadata = lupus()
    plan["steps"] = [
        {"phase": "p", "step_number": 1, "stage": "missing_value_imputation", "tools": ["kNN"],
         "input_filename": [matrix, metadata], "output_filename": "future_imputed"},
        {"phase": "p", "step_number": 2, "stage": "statistical_analysis", "tools": ["statistical_analysis_simca"],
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
        {"phase": "p", "step_number": 1, "stage": "missing_value_imputation", "tools": ["kNN"],
         "input_filename": [str(matrix), str(metadata)], "output_filename": "future_imputed"},
        {"phase": "p", "step_number": 2, "stage": "statistical_analysis", "tools": ["statistical_analysis_simca"],
         "input_filename": ["future_imputed", str(metadata)], "output_filename": "future_stats"}]
    original = deepcopy(diagnostic)
    assert not finite_input_issues(steps, diagnostic)
    assert diagnostic == original  # no observed finite output is fabricated for pending kNN
    steps[0]["input_filename"].append("unknown.csv")
    assert finite_input_issues(steps, diagnostic)


def heart():
    plan = json.loads((BASE / "heart_failure_06" / "plan.json").read_text())
    step = plan["steps"][0]
    params = step["tool_parameters"]["statistical_analysis_simca"]
    source = step["input_filename"]
    good_schema = str(Path(source).parent / "quantitative_matrix.schema.json")
    valid = matrix_numeric_facts(source, input_type="quantitative_matrix", matrix_schema=good_schema)
    assert valid["status"] == "verified"
    return step, params, source, good_schema, {"matrix_numeric_facts": valid, "biological_groups": ["HF", "CTRL"]}


def test_real_heart_file_child_schema_is_hard_error_before_b():
    step, params, source, _, profile = heart()
    facts = bound_statistical_numeric_facts(step, params, profile)
    assert facts["status"] == "invalid_matrix_contract", facts
    assert any(item["parameter"] == "matrix_schema" for item in statistical_data_precondition_issues(params, numeric_facts=facts))
    assert any(item["parameter"] == "matrix_schema" for item in _statistical_parameter_errors(step, profile))


def test_valid_heart_source_mapping_passes_and_future_deferred():
    step, params, source, good_schema, profile = heart()
    step = deepcopy(step)
    step["tool_parameters"]["statistical_analysis_simca"]["matrix_schema"] = good_schema
    assert not _statistical_parameter_errors(step, profile)
    facts = bound_statistical_numeric_facts({"input_filename": "future_output"}, params, profile, prior_outputs=["future_output"])
    assert facts["status"] == "unavailable" and facts["reason"] == "producer input not materialized"
    assert not statistical_data_precondition_issues(params, numeric_facts=facts)


@pytest.mark.parametrize("value", ["{broken json", {"schema_version": 999}, "missing_schema.json"])
def test_explicit_invalid_schema_on_real_source_is_never_unknown(value):
    step, params, source, _, profile = heart()
    bad = {**params, "matrix_schema": value}
    facts = bound_statistical_numeric_facts(step, bad, profile)
    assert facts["status"] == "invalid_matrix_contract", facts
    assert statistical_data_precondition_issues(bad, numeric_facts=facts)
