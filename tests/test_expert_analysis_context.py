"""Task-held context and expert choice boundaries, without external model calls."""
import pytest

from plan.planner import Planner
from plan.schema import PlanDocument, resolve_analysis_context
from plan.trial import TrialController


def test_empty_references_do_not_define_a_blind_task():
    assert resolve_analysis_context(None, user_text="比较样本组成") == "expert"
    assert resolve_analysis_context(None, user_text="本次按盲测分析") == "benchmark_blind"
    assert resolve_analysis_context("expert", user_text="本次盲测") == "expert"
    with pytest.raises(ValueError, match="analysis_context"):
        resolve_analysis_context("invented")


def test_model_cannot_self_assign_reference_permission():
    raw = {"goal": "question", "steps": [], "analysis_context": "expert",
           "method_trace": {"input_provenance": [{"kind": "user_reference"}]}}
    sanitized = Planner._sanitize_plan_dict(raw)
    assert "analysis_context" not in sanitized
    assert sanitized["method_trace"]["input_provenance"] == []


def test_expert_reference_reads_the_actual_task_document(tmp_path):
    paper = tmp_path / "reference.md"
    paper.write_text("# Method\nApplicable evidence, not observed experiment results.")
    context = Planner._reference_context(str(paper))
    assert str(paper) in context
    assert "Applicable evidence" in context


def test_blind_reference_rejected_before_any_read_or_model_call(tmp_path):
    planner = Planner(object(), completion=lambda messages: pytest.fail("no model call"),
                      analysis_context="benchmark_blind")
    missing = tmp_path / "unread.md"
    with pytest.raises(RuntimeError, match="盲测规划"):
        planner.generate(str(tmp_path), "data", "goal", references=str(missing))


def test_context_field_survives_plan_serialization():
    plan = PlanDocument(goal="question", analysis_context="benchmark_blind")
    restored = PlanDocument.model_validate_json(plan.to_json())
    assert restored.analysis_context == "benchmark_blind"


def test_task_trial_limit_can_exceed_the_legacy_two_candidate_default():
    trial = TrialController(["a", "b", "c"], budget_seconds=1800, max_candidates=3)
    assert trial.candidates == ["a", "b", "c"]
    legacy = TrialController(["a", "b", "c"])
    assert legacy.candidates == ["a", "b"]


def test_ropls_fold_feasibility_is_a_contract_not_a_method_choice():
    from plan.validate_tools import _statistical_sample_capacity_errors

    profile = {"replicates": {"status": "observed", "value": {"A": 3, "B": 3, "C": 3}}}
    step = {"step_number": 1, "stage": "statistical_analysis", "tools": ["SIMCA"],
            "tool_parameters": {"SIMCA": {"model_type": "plsda", "cv_folds": 7}}}
    errors = _statistical_sample_capacity_errors(step, profile)
    assert errors[0]["type"] == "statistical_sample_capacity"
    assert step["tool_parameters"]["SIMCA"]["cv_folds"] == 7
    step["tool_parameters"]["SIMCA"]["cv_folds"] = 3
    assert _statistical_sample_capacity_errors(step, profile) == []
    assert _statistical_sample_capacity_errors(step, {}) == []


def test_fold_capacity_declarations_are_checked_without_selecting_a_model():
    from copy import deepcopy
    from plan.validate_tools import _statistical_parameter_errors

    parameters = {"validation_scope": "fold_preprocessing", "component_selection": "fixed",
                  "pred_components": 2, "max_components": 4}
    step = {"step_number": 1, "tools": ["SIMCA"], "tool_parameters": {"SIMCA": parameters}}
    original = deepcopy(step)
    assert _statistical_parameter_errors(step)[0]["type"] == "statistical_parameter_contract"
    assert step == original
    parameters["component_selection"] = "cv"
    assert _statistical_parameter_errors(step) == []
    parameters["component_selection"] = "fixed"
    parameters.pop("max_components")
    assert _statistical_parameter_errors(step) == []


def test_proteowizard_conversion_publishes_measured_acquisition_evidence(tmp_path):
    import json
    from src.mcp_server.server import _format_tool_result

    (tmp_path / "S1.mzML").write_text('<mzML><run startTimeStamp="2025-05-26T11:03:39.1460739Z"/></mzML>')
    result = json.loads(_format_tool_result("data_transformation_proteowizard", [str(tmp_path)]))
    fact = result["metrics"]["acquisition_samples"]
    assert fact["status"] == "observed"
    assert fact["samples"][0]["sample_id"] == "S1"
    assert (tmp_path / "_provenance" / "acquisition_samples.csv").is_file()


def test_optional_metadata_grouping_is_in_actual_three_xcms_tool_contracts():
    from src.tool_registry import get_tool_registry, reset_cache

    reset_cache()
    registry = get_tool_registry()
    for name in ["data_preprocessing_xcms", "peak_alignment_xcms_obiwarp",
                 "peak_alignment_xcms_loess_peakgroups"]:
        assert "metadata_csv" in registry[name]["params"]
        assert registry[name]["params"]["grouping_scope"]["default"] == "pooled"


def test_mzmine_peak_duration_units_are_in_registered_parameter_schema():
    from src.tool_registry import get_tool_registry, reset_cache

    reset_cache()
    params = get_tool_registry()["data_preprocessing_mzmine"]["params"]
    assert "MINUTES" in params["peak_duration_min"]["description"]
    assert "MINUTES" in params["peak_duration_max"]["description"]
    assert params["peak_duration_min"]["default"] == 0.0


def test_completed_auto_role_binding_alias_preserves_actual_science():
    from copy import deepcopy

    plan = PlanDocument(goal="Compare", steps=[{"step_number": 1, "phase": "prepare",
        "stage": "missing_value_imputation", "description": "Handle measured missingness",
        "tools": ["kNN"], "output_filename": "finite"}])
    raw = {"steps": [{"step_number": 1, "phase": "prepare", "stage": "missing_value_imputation",
        "tools": ["kNN"], "tool_parameters": {"kNN": {"role_column": "SampleType"}}}]}
    diagnostic = {"data_inventory": {"sample_design": {"status": "observed", "value": [
        {"Sample": "S1", "Group": "G1", "SampleType": "sample", "OtherRole": "qc"},
        {"Sample": "S2", "Group": "G2", "SampleType": "sample", "OtherRole": "blank"}]}}}
    executed = [{"phase": "prepare", "steps": [{"step_number": 1}]}]
    changed = deepcopy(raw)
    records = Planner._preserve_equivalent_metadata_bindings(changed, plan, diagnostic, executed)
    assert records[0]["resolved_role_column"] == "SampleType"
    assert "role_column" not in changed["steps"][0]["tool_parameters"]["kNN"]
    changed = deepcopy(raw)
    changed["steps"][0]["tool_parameters"]["kNN"]["role_column"] = "OtherRole"
    assert Planner._preserve_equivalent_metadata_bindings(changed, plan, diagnostic, executed) == []
    assert changed["steps"][0]["tool_parameters"]["kNN"]["role_column"] == "OtherRole"
