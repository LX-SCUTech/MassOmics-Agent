from copy import deepcopy

import pytest

from plan.tool_decisions import accept_model_reviews, decision_errors, mark_changed_decisions, refresh_tool_decisions, step_fingerprint
from plan.validate_tools import compile_semantic_plan


def _plan(tool="statistics_unsupervised_pca", *, version=1):
    return {
        "goal": "tool choice",
        "tool_selection_version": version,
        "steps": [{
            "step_number": 1,
            "stage": "statistical_analysis",
            "description": "select a backend from observed facts",
            "tools": [tool],
            "tool_parameters": {tool: ({"table": {"columns": ["f1", "f2"],
                                                      "rows": [[1.0, 2.0], [2.0, 1.0], [3.0, 4.0]]},
                                         "feature_ids": ["f1", "f2"], "view": "linear",
                                         "feature_namespace": "test:unit"}
                                        if tool in {"statistics_unsupervised_pca", "PCA", "pca"} else {})},
            "input_filename": "features",
            "output_filename": "stats",
        }],
    }


def test_new_plan_gets_complete_decision_record_without_default_scientific_reason():
    plan = _plan()
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    assert {"step_number", "stage", "candidates", "selected_tool", "mcp_tool",
            "backend", "data_facts", "knowledge_refs", "rejected_reasons",
            "decision_reason", "evidence_sufficiency", "trial_evidence"} <= row.keys()
    assert row["selected_tool"] == "statistics_unsupervised_pca"
    assert row["data_facts"] == ["unavailable"]
    assert row["decision_reason"] == ""
    assert row["evidence_sufficiency"] == "unresolved"
    assert decision_errors(plan, {"statistics_unsupervised_pca": {}})


def test_reason_final_tool_mismatch_is_rejected():
    plan = _plan()
    refresh_tool_decisions(plan)
    plan["method_trace"]["tool_decisions"][0]["reason_selected_tool"] = "statistics_supervised_pls_da"
    registry = {"statistics_unsupervised_pca": {}}
    assert any("reason" in error["note"] for error in decision_errors(plan, registry))


@pytest.mark.parametrize("reference", ["other-step-chunk", {"chunk_id": "other-step-chunk"}])
def test_ungrounded_reference_feedback_lists_current_step_allowed_evidence(reference):
    plan = _plan()
    plan["steps"][0]["evidence_refs"] = [{"chunk_id": "current-step-chunk"}]
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="Selected using available step evidence", evidence_sufficiency="limited",
               knowledge_refs=[reference])
    snapshot = deepcopy(plan)
    errors = decision_errors(plan, {"statistics_unsupervised_pca": {}})
    note = next(item["note"] for item in errors if "knowledge reference" in item["note"])
    assert "missing='other-step-chunk'" in note
    assert "allowed_chunk_ids=['current-step-chunk']" in note
    assert plan == snapshot
    row["knowledge_refs"] = ["current-step-chunk"]
    assert decision_errors(plan, {"statistics_unsupervised_pca": {}}) == []


def test_compilation_refreshes_decision_after_tool_alias_normalization():
    plan = _plan("PCA")
    compiled = compile_semantic_plan(plan)
    row = compiled["method_trace"]["tool_decisions"][0]
    assert row["selected_tool"] == "statistics_unsupervised_pca"
    assert row["step_fingerprint"]


def test_legacy_plan_is_not_upgraded():
    plan = _plan(version=0)
    refresh_tool_decisions(plan)
    assert "method_trace" not in plan


@pytest.mark.parametrize("mcp_name,model", [
    ("statistics_supervised_pls_da", "plsda"),
    ("statistics_supervised_opls_da", "oplsda"),
])
def test_current_supervised_decision_keeps_model_identity_in_the_mcp_name(mcp_name, model):
    from plan.planner import Planner

    plan = _plan(mcp_name)
    plan["steps"][0]["tool_parameters"][mcp_name] = {"parameters": {
        "pred_components": 1, "use_fc_threshold": False}}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A chose the registered supervised model for the observed groups",
               evidence_sufficiency="limited")
    assert row["selected_tool"] == mcp_name
    assert row["mcp_tool"] == mcp_name
    assert row["parameters"] == plan["steps"][0]["tool_parameters"][mcp_name]
    planner = object.__new__(Planner)
    valid_facts = planner._tool_capability_facts(mcp_name,
        plan["steps"][0]["tool_parameters"][mcp_name])
    assert not any(issue.get("parameter") == "model_type" for issue in valid_facts["issues"])
    plan["steps"][0]["tool_parameters"][mcp_name]["parameters"]["model_type"] = model
    issue_facts = planner._tool_capability_facts(mcp_name,
        plan["steps"][0]["tool_parameters"][mcp_name])
    assert any(issue.get("parameter") == "model_type" for issue in issue_facts["issues"])


def test_current_supervised_decision_rejects_parameter_copy_conflicts():
    mcp_name = "statistics_supervised_pls_da"
    plan = _plan(mcp_name)
    plan["steps"][0]["tool_parameters"][mcp_name] = {"parameters": {"pred_components": 2}}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected current PLS-DA", evidence_sufficiency="limited")
    row["parameters"]["parameters"]["pred_components"] = 3
    assert any("Decision parameters contradict" in item["note"] for item in
               decision_errors(plan, {mcp_name: {}}))


def test_current_review_binds_only_mechanical_supervised_identity():
    from plan.tool_decisions import bind_review_contracts

    mcp_name = "statistics_supervised_pls_da"
    plan = _plan(mcp_name)
    plan["steps"][0]["tool_parameters"][mcp_name] = {"parameters": {"pred_components": 2}}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected current PLS-DA", review_reason="Reviewed current parameters",
               evidence_sufficiency="limited")
    steps_before = deepcopy(plan["steps"])
    bind_review_contracts(plan)
    from plan.type_repair import find_entry
    assert row["backend"] == find_entry("statistical_analysis", mcp_name)["backend"]
    assert row["mcp_tool"] == mcp_name
    assert plan["steps"] == steps_before
    assert decision_errors(plan, {mcp_name: {}}) == []


def test_legacy_schema_roundtrip_keeps_plan_readable():
    from plan.schema import PlanDocument
    original = PlanDocument(**_plan(version=0))
    restored = PlanDocument.model_validate_json(original.to_json())
    assert restored.steps[0].tools == original.steps[0].tools
    assert restored.method_trace.tool_decisions == []


@pytest.mark.parametrize("field,conflict", [
    ("selected_tool", "statistics_supervised_pls_da"),
    ("reason_selected_tool", "statistics_supervised_pls_da"),
    ("mcp_tool", "statistics_supervised_pls_da"),
    ("backend", "statistics_supervised_pls_da"),
])
def test_compilation_preserves_conflicting_conclusions(field, conflict):
    plan = _plan()
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected sklearn for the required model",
               evidence_sufficiency="limited")
    row[field] = conflict
    compiled = compile_semantic_plan(plan)
    assert compiled["method_trace"]["tool_decisions"][0][field] == conflict
    assert decision_errors(compiled, {"statistics_unsupervised_pca": {}})


def test_replacement_stays_stale_until_a_reviews_it():
    original = _plan()
    refresh_tool_decisions(original)
    original["method_trace"]["tool_decisions"][0].update(
        decision_reason="A selected sklearn", evidence_sufficiency="limited")
    changed = deepcopy(original)
    changed["steps"][0]["tools"] = ["statistics_supervised_pls_da"]
    changed["steps"][0]["tool_parameters"] = {"statistics_supervised_pls_da": {}}
    mark_changed_decisions(original, changed)
    compiled = compile_semantic_plan(changed)
    assert compiled["method_trace"]["tool_decisions"][0]["status"] == "stale"
    assert compiled["method_trace"]["tool_decisions"][0]["selected_tool"] == "statistics_unsupervised_pca"
    assert any("stale" in error["note"] for error in decision_errors(
        compiled, {"statistics_unsupervised_pca": {}, "statistics_supervised_pls_da": {}}))


def test_retrieval_presence_does_not_assert_scientific_sufficiency():
    plan = _plan()
    plan["steps"][0]["evidence_refs"] = [{"chunk_id": "retrieved-candidate"}]
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    assert row["knowledge_refs"] == []
    assert row["evidence_sufficiency"] == "unresolved"


def test_case_variant_is_same_tool_but_different_backend_is_not_rewritten():
    plan = _plan("pca")
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(reason_selected_tool="pca", decision_reason="A reviewed the current PCA method",
               evidence_sufficiency="limited")
    registry = {"statistics_unsupervised_pca": {}}
    assert decision_errors(plan, registry) == []
    row["backend"] = "Python/other PCA implementation"
    refresh_tool_decisions(plan)
    assert row["backend"] == "Python/other PCA implementation"
    assert any("Backend" in error["note"] for error in decision_errors(plan, registry))


def test_a_can_review_exact_changed_step_and_repeat_compilation_stays_valid():
    original = _plan()
    refresh_tool_decisions(original)
    original["method_trace"]["tool_decisions"][0].update(
        decision_reason="A selected sklearn", evidence_sufficiency="limited")
    changed = deepcopy(original)
    changed["steps"][0]["input_filename"] = "new_observed_matrix"
    mark_changed_decisions(original, changed)
    refresh_tool_decisions(changed)
    assert changed["method_trace"]["tool_decisions"][0]["status"] == "stale"
    row = changed["method_trace"]["tool_decisions"][0]
    row.update(reviewed_step_fingerprint=step_fingerprint(changed["steps"][0]),
               review_reason="A reviewed the new matrix binding and keeps the method")
    row["parameters"] = deepcopy(changed["steps"][0]["tool_parameters"]["statistics_unsupervised_pca"])
    accept_model_reviews(changed)
    compiled = compile_semantic_plan(changed)
    assert decision_errors(compiled, {"statistics_unsupervised_pca": {}}) == []
    assert decision_errors(compile_semantic_plan(compiled), {"statistics_unsupervised_pca": {}}) == []


def test_old_review_token_does_not_accept_new_parameters_or_conflicting_conclusion():
    original = _plan()
    refresh_tool_decisions(original)
    row = original["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected sklearn", evidence_sufficiency="limited",
               reviewed_step_fingerprint=step_fingerprint(original["steps"][0]), review_reason="old review")
    changed = deepcopy(original)
    changed["steps"][0]["tool_parameters"]["statistics_unsupervised_pca"] = {"n_components": 2}
    mark_changed_decisions(original, changed)
    accept_model_reviews(changed)
    assert changed["method_trace"]["tool_decisions"][0]["status"] == "stale"
    row = changed["method_trace"]["tool_decisions"][0]
    row.update(reviewed_step_fingerprint=step_fingerprint(changed["steps"][0]),
               reason_selected_tool="statistics_supervised_pls_da", review_reason="A returned a conflicting conclusion")
    accept_model_reviews(changed)
    assert any("reason" in error["note"] for error in decision_errors(changed, {"statistics_unsupervised_pca": {}}))


def test_compiled_decision_review_uses_real_a_response_and_reaches_mcp_plan(monkeypatch):
    import json
    from plan.planner import Planner
    from plan.schema import PlanDocument
    from plan.validate_tools import plan_with_tool_check

    class KB:
        generic_only = True

    proposal = _plan()
    refresh_tool_decisions(proposal)
    reviewed = deepcopy(proposal["method_trace"]["tool_decisions"][0])
    reviewed.update(decision_reason="A selects this PCA implementation for observed finite matrix",
                    review_reason="A reviewed compiled input and parameter contract", evidence_sufficiency="limited")
    requests = []

    def completion(messages):
        requests.append(messages)
        return json.dumps({"tool_decisions": [reviewed]})

    planner = Planner(KB(), completion=completion)
    monkeypatch.setattr(planner, "generate", lambda *args, **kwargs: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "synthetic registered capabilities")
    final, report = plan_with_tool_check(planner, "", "tool choice", "features", "matrix")
    assert len(requests) == 1
    assert final.steps[0].tools == ["statistics_unsupervised_pca"]
    assert final.method_trace.tool_decisions[0]["decision_reason"] == reviewed["decision_reason"]
    assert all(item["status"] == "ok" for item in report)
    assert decision_errors(json.loads(final.to_json()), {"statistics_unsupervised_pca": {}}) == []


def test_a_repairs_peak_table_matrix_contract_then_reviews_decisions(monkeypatch, tmp_path):
    import json
    from plan.planner import Planner
    from plan.schema import PlanDocument
    from plan.validate_tools import compile_semantic_plan, plan_with_tool_check

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType,InjectionOrder\n"
                        "Q1,QC,qc,1\nS1,A,sample,2\nS2,A,sample,3\nQ2,QC,qc,4\n"
                        "S3,B,sample,5\nS4,B,sample,6\nQ3,QC,qc,7\n")
    proposal = _plan()
    proposal["steps"][0].update(step_number=2, input_filename="peaks")
    proposal["steps"].insert(0, {"step_number": 1, "stage": "feature_detection",
        "description": "extract features", "tools": ["ms_preprocessing_xcms"], "tool_parameters": {},
        "input_filename": "converted", "output_filename": "peaks"})
    repaired = deepcopy(proposal)
    repaired["steps"].insert(1, {"step_number": 2, "stage": "statistical_analysis",
        "module": "02_pre_statistics", "description": "prepare matrix", "tools": ["pre_statistics_qc_pipeline"],
        "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "A_vs_B"}},
        "input_filename": ["peaks", str(metadata)], "output_filename": "prepared"})
    repaired["steps"][2].update(step_number=3, input_filename="prepared")
    compiled = compile_semantic_plan(repaired)
    for row in compiled["method_trace"]["tool_decisions"]:
        row.update(decision_reason="A reviewed required matrix output and available method",
                   review_reason="A accepts current input and output contract", evidence_sufficiency="limited")
    outputs = [json.dumps({"steps": repaired["steps"]}),
               json.dumps({"tool_decisions": compiled["method_trace"]["tool_decisions"]})]
    requests = []

    def completion(messages):
        requests.append(messages)
        return outputs.pop(0)

    class KB:
        generic_only = True

    planner = Planner(KB(), completion=completion)
    planner._data_profile = {"stage": "converted", "platform": "lcms", "kinds": ["converted_mzml"]}
    # The proposal sends an unprocessed feature table directly to PCA. The
    # repair inserts the registered 02 matrix recipe, whose published view is
    # the first valid input for the PCA matrix contract.
    from plan.validate_tools import _prepare_candidate
    _, _, proposal_errors = _prepare_candidate(PlanDocument(**proposal), planner._data_profile)
    assert any(error.get("type") == "input_contract" for error in proposal_errors), proposal_errors
    _, _, fixture_errors = _prepare_candidate(PlanDocument(**repaired), planner._data_profile)
    assert not [error for error in fixture_errors if error.get("type") != "tool_decision"], fixture_errors
    monkeypatch.setattr(planner, "generate", lambda *args, **kwargs: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered synthetic capabilities")
    final, report = plan_with_tool_check(planner, "", "matrix analysis", "converted", "LC-MS",
                                         data_profile=planner._data_profile)
    assert len(requests) == 2
    assert final.steps[1].tools == ["pre_statistics_qc_pipeline"]
    assert len(final.method_trace.tool_decisions) == 3
    assert all(row["review_reason"] for row in final.method_trace.tool_decisions)
    assert all(item["status"] == "ok" for item in report)


def test_mcp_binding_conversion_refreshes_only_consistent_mechanical_fields():
    from plan.validate_tools import to_mcp_plan
    plan = _plan()
    plan["steps"][0]["tool_parameters"]["statistics_unsupervised_pca"] = {
        "table": {"columns": ["f1"], "rows": [[1.0]]}, "feature_ids": ["f1"],
        "view": "linear", "feature_namespace": "test:unit", "n_components": 2}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected PCA for observed matrix", evidence_sufficiency="limited")
    converted = to_mcp_plan(plan)
    decision = converted["method_trace"]["tool_decisions"][0]
    assert decision["parameters"] == {"feature_ids": ["f1"], "view": "linear",
                                       "feature_namespace": "test:unit", "n_components": 2}
    assert decision["binding_transformations"][0]["removed_from_parameters"]["table"] == {
        "columns": ["f1"], "rows": [[1.0]]}
    assert decision_errors(converted, {"statistics_unsupervised_pca": {}}) == []
    conflicted = deepcopy(plan)
    conflicted["method_trace"]["tool_decisions"][0]["parameters"]["n_components"] = 3
    assert decision_errors(to_mcp_plan(conflicted), {"statistics_unsupervised_pca": {}})


def test_registered_numeric_strings_keep_values_before_a_review():
    from plan.type_repair import sanitize_tool_parameters
    plan = _plan()
    step = plan["steps"][0]
    step["tool_parameters"] = {"statistics_unsupervised_pca": {"n_components": "2"}}
    changes = sanitize_tool_parameters(plan["steps"])
    assert step["tool_parameters"]["statistics_unsupervised_pca"] == {"n_components": 2}
    assert any(item["type"] == "normalize_parameter_values" for item in changes)


def test_comparison_requires_output_choice_before_b():
    from plan.validate_tools import validate_mcp_plan
    plan = {"goal": "compare candidates", "steps": [
        {"step_number": 1, "stage": "data_conversion", "mode": "comparison",
         "tools": ["convert_raw_to_mzml_msconvert", "convert_raw_to_mzml_ThermoRawFileParser"],
         "tool_parameters": {}, "input_filename": "raw", "output_filename": "converted"},
        {"step_number": 2, "stage": "feature_detection", "tools": ["data_preprocessing_xcms"],
         "tool_parameters": {}, "input_filename": "converted", "output_filename": "features"}]}
    errors = validate_mcp_plan(plan)
    assert any("comparison有下游" in error["note"] for error in errors)
    plan["steps"][0]["selected_output_tool"] = "convert_raw_to_mzml_msconvert"
    assert not any("comparison有下游" in error["note"] for error in validate_mcp_plan(plan))


def test_knn_boolean_qc_flag_is_not_semantic_roles(tmp_path):
    from plan.validate_tools import _metadata_role_errors
    meta = tmp_path / "metadata.csv"
    meta.write_text("Sample,SampleType,is_qc\nS1,sample,false\nQ1,qc,true\nB1,blank,false\n")
    plan = {"steps": [{"step_number": 3, "stage": "statistical_analysis",
                      "tools": ["pre_statistics_qc_pipeline"],
                      "tool_parameters": {"pre_statistics_qc_pipeline": {"role_column": "is_qc"}}}]}
    profile = {"sample_roles": {"source": str(meta)}}
    assert _metadata_role_errors(plan, profile)[0]["type"] == "metadata_role_contract"
    plan["steps"][0]["tool_parameters"]["pre_statistics_qc_pipeline"]["role_column"] = "SampleType"
    assert not _metadata_role_errors(plan, profile)
