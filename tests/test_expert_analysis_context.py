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

    # Current public supervised entry: capacity lives in the nested ``parameters``
    # object; the tool name itself fixes the model (no SIMCA-style model_type).
    profile = {"replicates": {"status": "observed", "value": {"A": 3, "B": 3, "C": 3}}}
    step = {"step_number": 1, "stage": "statistical_analysis",
            "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {
                "parameters": {"validation_scope": "fold_preprocessing",
                               "component_selection": "cv", "cv_folds": 7}}}}
    errors = _statistical_sample_capacity_errors(step, profile)
    assert errors[0]["type"] == "statistical_sample_capacity"
    assert errors[0]["tool"] == "statistics_supervised_pls_da"
    assert step["tool_parameters"]["statistics_supervised_pls_da"]["parameters"]["cv_folds"] == 7
    step["tool_parameters"]["statistics_supervised_pls_da"]["parameters"]["cv_folds"] = 3
    assert _statistical_sample_capacity_errors(step, profile) == []
    assert _statistical_sample_capacity_errors(step, {}) == []


def test_fold_capacity_declarations_are_checked_without_selecting_a_model():
    from copy import deepcopy
    from plan.validate_tools import _statistical_parameter_errors

    # pred_components with max_components is only meaningful for cv selection;
    # fixed selection consumes pred_components and must not declare max_components.
    parameters = {"validation_scope": "fold_preprocessing", "component_selection": "fixed",
                  "pred_components": 2, "max_components": 4}
    step = {"step_number": 1, "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {"parameters": parameters}}}
    original = deepcopy(step)
    errors = _statistical_parameter_errors(step)
    assert errors[0]["type"] == "statistical_parameter_contract"
    assert errors[0]["parameter"] == "max_components"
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
    from src.tool_catalog import CATALOG_ENTRIES, producer_parameter_contracts
    from src.tool_registry import get_tool_registry, reset_cache

    # Current public entry is ms_preprocessing_xcms (producer
    # src.tools.ms_preprocessing.xcms.data_preprocessing_xcms_impl). The retired
    # name data_preprocessing_xcms survives only as dispatch.route.legacy_tool so the
    # result formatter can read old outputs; it is not a registerable entry.
    reset_cache()
    registry = get_tool_registry()
    entry = next(item for item in CATALOG_ENTRIES
                 if item.get("keyword") == "ms_preprocessing_xcms"
                 and item.get("support_status") == "supported")
    assert entry["mcp_tools"] == ["ms_preprocessing_xcms"]
    assert "data_preprocessing_xcms" not in registry
    assert "ms_preprocessing_xcms" in registry
    # metadata/grouping options live in the nested ``parameters`` producer object,
    # never as top-level MCP fields; the executor keeps metadata_csv as its resource.
    assert "grouping_scope" not in registry["ms_preprocessing_xcms"]["params"]
    route = entry["dispatch"]["routes"][0]
    assert route["resource_parameters"] == ["metadata_csv"]
    contracts = producer_parameter_contracts(entry)
    assert len(contracts) == 1
    contract = contracts[0]
    assert contract["when"] == {}
    assert "metadata_csv" in contract["parameters"]
    assert "grouping_scope" in contract["parameters"]
    assert contract["parameters"]["grouping_scope"]["required"] is False


def test_mzmine_peak_duration_units_are_in_registered_parameter_schema(tmp_path):
    from src.tool_catalog import CATALOG_ENTRIES, producer_parameter_contracts

    entry = next(item for item in CATALOG_ENTRIES
                 if item.get("keyword") == "ms_preprocessing_mzmine"
                 and item.get("support_status") == "supported")
    assert entry["mcp_tools"] == ["ms_preprocessing_mzmine"]
    route = entry["dispatch"]["routes"][0]
    assert route["resource_parameters"] == ["mzmine_path", "metadata_csv"]
    contract = producer_parameter_contracts(entry)[0]
    # Both peak-duration bounds are producer parameters inside ``parameters`` and are
    # recorded in MINUTES (unit asserted by the producer descriptions, see
    # ms_preprocessing.py) with registered defaults 0.0 / 10.0, not XCMS seconds.
    assert {"peak_duration_min", "peak_duration_max"} <= set(contract["parameters"])
    assert contract["parameters"]["peak_duration_min"]["default"] == 0.0
    assert contract["parameters"]["peak_duration_max"]["default"] == 10.0
    from src.tools.ms_preprocessing.mzmine import _observe_mz_source_signals
    audit = _observe_mz_source_signals(
        str(tmp_path), str(tmp_path), [], metadata_csv=None,
        inspect_source_signals=False, workflow="adap",
        peak_duration_min=0.0, peak_duration_max=10.0,
        min_peak_width=0.05, max_peak_width=0.5,
    )
    assert audit["requested_mzmine_time_parameters"]["peak_duration_unit"] == "MINUTES"
    assert audit["requested_mzmine_time_parameters"]["peak_duration_max"] == 10.0


@pytest.mark.parametrize("tool", ["pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline"])
def test_completed_auto_role_binding_alias_preserves_actual_science(tool):
    from copy import deepcopy

    # 02's only two public entries are the fixed six-step recipes; there is no kNN
    # tool in the current catalog/registry. pre_statistics_qc_pipeline declares
    # role_column as a top-level field in
    # (registrations/pre_statistics.py), which is the location the binding helper reads.
    original = {"contrast_id": "study"}
    plan = PlanDocument(goal="Compare", steps=[{"step_number": 1, "phase": "prepare",
        "stage": "statistical_analysis", "description": "QC-RLSC six-step pipeline",
        "tools": [tool], "tool_parameters": {tool: dict(original)},
        "output_filename": "qc_view"}])
    raw = {"steps": [{"step_number": 1, "phase": "prepare", "stage": "statistical_analysis",
        "tools": [tool], "tool_parameters": {tool: {**original, "role_column": "SampleType"}}}],
        "method_trace": {"tool_decisions": [{"step_number": 1, "tool": tool,
            "parameters": {**original, "role_column": "SampleType"}}]}}
    diagnostic = {"data_inventory": {"sample_design": {"status": "observed", "value": [
        {"Sample": "S1", "Group": "G1", "SampleType": "sample", "OtherRole": "qc"},
        {"Sample": "S2", "Group": "G2", "SampleType": "sample", "OtherRole": "blank"}]}}}
    executed = [{"phase": "prepare", "steps": [{"step_number": 1}]}]
    changed = deepcopy(raw)
    records = Planner._preserve_equivalent_metadata_bindings(changed, plan, diagnostic, executed)
    # auto resolution already assigns the equivalent column: explicit spelling is only an alias
    assert records[0]["parameter"] == "role_column"
    assert records[0]["explicit_value"] == "SampleType"
    assert records[0]["resolved_role_column"] == "SampleType"
    assert "role_column" not in changed["steps"][0]["tool_parameters"][tool]
    assert changed["steps"][0]["tool_parameters"][tool]["contrast_id"] == "study"
    assert changed["method_trace"]["tool_decisions"][0]["parameters"] == original
    assert raw["steps"][0]["tool_parameters"][tool]["role_column"] == "SampleType"
    changed = deepcopy(raw)
    changed["steps"][0]["tool_parameters"][tool]["role_column"] = "OtherRole"
    # a different role column is different science and must never be rewritten
    assert Planner._preserve_equivalent_metadata_bindings(changed, plan, diagnostic, executed) == []
    assert changed["steps"][0]["tool_parameters"][tool]["role_column"] == "OtherRole"
