from copy import deepcopy

import pytest

from plan.tool_decisions import accept_model_reviews, decision_errors, mark_changed_decisions, refresh_tool_decisions, step_fingerprint
from plan.validate_tools import compile_semantic_plan


def _plan(tool="scikit-learn", *, version=1):
    return {
        "goal": "tool choice",
        "tool_selection_version": version,
        "steps": [{
            "step_number": 1,
            "stage": "statistical_analysis",
            "description": "select a backend from observed facts",
            "tools": [tool],
            "tool_parameters": {tool: {}},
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
    assert row["selected_tool"] == "scikit-learn"
    assert row["data_facts"] == ["unavailable"]
    assert row["decision_reason"] == ""
    assert row["evidence_sufficiency"] == "unresolved"
    assert decision_errors(plan, {"statistical_analysis_sklearn": {}})


def test_reason_final_tool_mismatch_is_rejected():
    plan = _plan()
    refresh_tool_decisions(plan)
    plan["method_trace"]["tool_decisions"][0]["reason_selected_tool"] = "mixOmics"
    registry = {"statistical_analysis_sklearn": {}}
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
    errors = decision_errors(plan, {"statistical_analysis_sklearn": {}})
    note = next(item["note"] for item in errors if "knowledge reference" in item["note"])
    assert "missing='other-step-chunk'" in note
    assert "allowed_chunk_ids=['current-step-chunk']" in note
    assert plan == snapshot
    row["knowledge_refs"] = ["current-step-chunk"]
    assert decision_errors(plan, {"statistical_analysis_sklearn": {}}) == []


def test_compilation_refreshes_decision_after_tool_alias_normalization():
    plan = _plan("sklearn")
    compiled = compile_semantic_plan(plan)
    row = compiled["method_trace"]["tool_decisions"][0]
    assert row["selected_tool"] == "scikit-learn"
    assert row["step_fingerprint"]


def test_legacy_plan_is_not_upgraded():
    plan = _plan(version=0)
    refresh_tool_decisions(plan)
    assert "method_trace" not in plan


def test_simca_requires_complete_local_replacement_declaration():
    plan = _plan("SIMCA")
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selects local ropls given model requirements",
               evidence_sufficiency="limited")
    registry = {"statistical_analysis_simca": {}}
    assert any("SIMCA" in item["note"] for item in decision_errors(plan, registry))
    row["replacement"] = {"commercial_software": False, "backend": "R/ropls",
                          "method_correspondence": "Open-source PLS/OPLS method correspondence",
                          "parameters": {}, "validation": "Inspect model and permutation diagnostics",
                          "differences": "VIP and outputs are not commercial SIMCA identity"}
    assert decision_errors(plan, registry) == []


def test_review_binds_omitted_replacement_identity_without_scientific_changes():
    from plan.tool_decisions import bind_review_contracts

    plan = _plan("SIMCA")
    plan['steps'][0]['tool_parameters']['SIMCA'] = {'pred_components': 3}
    refresh_tool_decisions(plan)
    row = plan['method_trace']['tool_decisions'][0]
    row.update(decision_reason='A explicitly accepts the local ropls method',
               evidence_sufficiency='limited', review_reason='Reviewed current parameters',
               replacement={'method_correspondence': 'PLS-DA correspondence',
                            'validation': 'Real permutation evidence',
                            'differences': 'Not commercial SIMCA'})
    before = deepcopy(plan['steps'])
    bind_review_contracts(plan)
    assert row['replacement']['backend'] == 'R/ropls'
    assert row['replacement']['commercial_software'] is False
    assert row['replacement']['parameters'] == {'pred_components': 3}
    assert plan['steps'] == before
    assert decision_errors(plan, {'statistical_analysis_simca': {}}) == []


def test_explicit_replacement_identity_conflict_stays_rejected_with_useful_feedback():
    from plan.tool_decisions import bind_review_contracts

    plan = _plan('SIMCA')
    refresh_tool_decisions(plan)
    row = plan['method_trace']['tool_decisions'][0]
    row.update(decision_reason='reviewed', evidence_sufficiency='limited',
               replacement={'commercial_software': False, 'backend': 'R/ropls (explanation)',
                            'method_correspondence': 'PLS', 'validation': 'permutations',
                            'differences': 'not commercial'})
    bind_review_contracts(plan)
    assert row['replacement']['backend'] == 'R/ropls (explanation)'
    error = next(e for e in decision_errors(plan, {'statistical_analysis_simca': {}})
                 if 'replacement identity' in e['note'])
    assert "expected backend='R/ropls'" in error['note']
    assert "actual backend='R/ropls (explanation)'" in error['note']


@pytest.mark.parametrize("duplicate", [{"pred_components": 2}, {}, None])
def test_equivalent_duplicate_parameters_are_completed_without_scientific_changes(duplicate):
    from plan.tool_decisions import complete_equivalent_replacement_parameters

    plan = _plan("SIMCA")
    values = {"pred_components": 2, "vip_threshold": 1.2, "use_fdr": True}
    plan["steps"][0]["tool_parameters"]["SIMCA"] = deepcopy(values)
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row["replacement"] = {"backend": "R/ropls"}
    if duplicate is not None:
        row["replacement"]["parameters"] = duplicate
    assert complete_equivalent_replacement_parameters(plan)[0]["omitted_duplicate_keys"] == sorted(set(values) - set(duplicate or {}))
    assert row["parameters"] == row["replacement"]["parameters"] == values
    assert plan["steps"][0]["tool_parameters"]["SIMCA"] == values


@pytest.mark.parametrize("duplicate", [{"pred_components": 3}, {"unknown_parameter": 2}])
def test_conflicting_duplicate_parameters_remain_rejected(duplicate):
    from plan.tool_decisions import complete_equivalent_replacement_parameters

    plan = _plan("SIMCA")
    plan["steps"][0]["tool_parameters"]["SIMCA"] = {"pred_components": 2, "vip_threshold": 1}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="Declared model", evidence_sufficiency="limited")
    row["replacement"] = {"commercial_software": False, "backend": "R/ropls",
                          "method_correspondence": "Local model", "parameters": deepcopy(duplicate),
                          "validation": "Read current validation", "differences": "Open source backend"}
    assert complete_equivalent_replacement_parameters(plan) == []
    assert row["replacement"]["parameters"] == duplicate
    assert any("parameters mismatch" in item["note"] for item in decision_errors(
        plan, {"statistical_analysis_simca": {}}))


def test_actual_planner_review_completes_consistent_replacement_subset(monkeypatch):
    import json
    from types import SimpleNamespace
    from plan.planner import Planner
    from plan.schema import PlanDocument

    plan = _plan("SIMCA")
    plan["steps"][0]["tool_parameters"]["SIMCA"] = {"pred_components": 2, "vip_threshold": 1.2}
    refresh_tool_decisions(plan)
    row = deepcopy(plan["method_trace"]["tool_decisions"][0])
    row.update(decision_reason="A selected current model", evidence_sufficiency="limited",
               review_reason="Reviewed the declared parameters")
    row["replacement"] = {"commercial_software": False, "backend": "R/ropls",
                          "method_correspondence": "Local model", "parameters": {"pred_components": 2},
                          "validation": "Read actual validation", "differences": "Open source backend"}
    calls = []
    def completion(messages):
        calls.append(messages)
        return json.dumps({"tool_decisions": [row]})
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "actual contract")
    result = planner.review_tool_decisions(PlanDocument(**plan))
    assert len(calls) == 1
    assert result.method_trace.tool_decisions[0]["replacement"]["parameters"] == {
        "pred_components": 2, "vip_threshold": 1.2}
    assert result.steps[0].tool_parameters == plan["steps"][0]["tool_parameters"]
    assert any("duplicate" in transformation.summary for transformation in result.method_trace.execution_transformations)


def test_legacy_schema_roundtrip_keeps_plan_readable():
    from plan.schema import PlanDocument
    original = PlanDocument(**_plan(version=0))
    restored = PlanDocument.model_validate_json(original.to_json())
    assert restored.steps[0].tools == original.steps[0].tools
    assert restored.method_trace.tool_decisions == []


@pytest.mark.parametrize("field,conflict", [
    ("selected_tool", "mixOmics"),
    ("reason_selected_tool", "mixOmics"),
    ("mcp_tool", "statistical_analysis_mixomics"),
    ("backend", "statistical_analysis_mixomics"),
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
    assert decision_errors(compiled, {"statistical_analysis_sklearn": {}})


def test_replacement_stays_stale_until_a_reviews_it():
    original = _plan()
    refresh_tool_decisions(original)
    original["method_trace"]["tool_decisions"][0].update(
        decision_reason="A selected sklearn", evidence_sufficiency="limited")
    changed = deepcopy(original)
    changed["steps"][0]["tools"] = ["mixOmics"]
    changed["steps"][0]["tool_parameters"] = {"mixOmics": {}}
    mark_changed_decisions(original, changed)
    compiled = compile_semantic_plan(changed)
    assert compiled["method_trace"]["tool_decisions"][0]["status"] == "stale"
    assert compiled["method_trace"]["tool_decisions"][0]["selected_tool"] == "scikit-learn"
    assert any("stale" in error["note"] for error in decision_errors(
        compiled, {"statistical_analysis_sklearn": {}, "statistical_analysis_mixomics": {}}))


def test_retrieval_presence_does_not_assert_scientific_sufficiency():
    plan = _plan()
    plan["steps"][0]["evidence_refs"] = [{"chunk_id": "retrieved-candidate"}]
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    assert row["knowledge_refs"] == []
    assert row["evidence_sufficiency"] == "unresolved"


def test_case_variant_is_same_tool_but_different_backend_is_not_rewritten():
    plan = _plan("MZMine-Pipeline")
    plan["steps"][0]["stage"] = "feature_detection"
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(reason_selected_tool="MZmine-Pipeline", decision_reason="A reviewed the complete workflow",
               evidence_sufficiency="limited")
    registry = {"data_preprocessing_mzmine": {}}
    assert decision_errors(plan, registry) == []
    row["backend"] = "MZmine launcher"
    refresh_tool_decisions(plan)
    assert row["backend"] == "MZmine launcher"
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
    accept_model_reviews(changed)
    compiled = compile_semantic_plan(changed)
    assert decision_errors(compiled, {"statistical_analysis_sklearn": {}}) == []
    assert decision_errors(compile_semantic_plan(compiled), {"statistical_analysis_sklearn": {}}) == []


def test_old_review_token_does_not_accept_new_parameters_or_conflicting_conclusion():
    original = _plan()
    refresh_tool_decisions(original)
    row = original["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected sklearn", evidence_sufficiency="limited",
               reviewed_step_fingerprint=step_fingerprint(original["steps"][0]), review_reason="old review")
    changed = deepcopy(original)
    changed["steps"][0]["tool_parameters"]["scikit-learn"] = {"n_components": 2}
    mark_changed_decisions(original, changed)
    accept_model_reviews(changed)
    assert changed["method_trace"]["tool_decisions"][0]["status"] == "stale"
    row = changed["method_trace"]["tool_decisions"][0]
    row.update(reviewed_step_fingerprint=step_fingerprint(changed["steps"][0]),
               reason_selected_tool="mixOmics", review_reason="A returned a conflicting conclusion")
    accept_model_reviews(changed)
    assert any("reason" in error["note"] for error in decision_errors(changed, {"statistical_analysis_sklearn": {}}))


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
    assert final.steps[0].tools == ["statistical_analysis_sklearn"]
    assert final.method_trace.tool_decisions[0]["decision_reason"] == reviewed["decision_reason"]
    assert all(item["status"] == "ok" for item in report)
    assert decision_errors(json.loads(final.to_json()), {"statistical_analysis_sklearn": {}}) == []


def test_a_repairs_peak_table_matrix_contract_then_reviews_decisions(monkeypatch):
    import json
    from plan.planner import Planner
    from plan.schema import PlanDocument
    from plan.validate_tools import compile_semantic_plan, plan_with_tool_check

    proposal = _plan()
    proposal["steps"][0].update(step_number=2, input_filename="peaks")
    proposal["steps"].insert(0, {"step_number": 1, "stage": "feature_detection",
        "description": "extract features", "tools": ["MZMine-ADAP"], "tool_parameters": {},
        "input_filename": "converted", "output_filename": "peaks"})
    repaired = deepcopy(proposal)
    repaired["steps"][0]["tools"] = ["MZMine-Pipeline"]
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
    monkeypatch.setattr(planner, "generate", lambda *args, **kwargs: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered synthetic capabilities")
    final, report = plan_with_tool_check(planner, "", "matrix analysis", "converted", "LC-MS",
                                         data_profile=planner._data_profile)
    assert len(requests) == 2
    assert final.steps[0].tools == ["data_preprocessing_mzmine"]
    assert all(item["status"] == "ok" for item in report)


def test_mcp_binding_conversion_refreshes_only_consistent_mechanical_fields():
    from plan.validate_tools import to_mcp_plan
    plan = _plan()
    plan["steps"][0]["tool_parameters"]["scikit-learn"] = {
        "input_dir": "features", "output_dir": "stats", "metadata_csv": "metadata.csv", "ncomp_pca": 2}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected PCA for observed matrix", evidence_sufficiency="limited")
    converted = to_mcp_plan(plan)
    decision = converted["method_trace"]["tool_decisions"][0]
    assert decision["parameters"] == {"ncomp_pca": 2}
    assert decision["binding_transformations"][0]["removed_from_parameters"]["metadata_csv"] == "metadata.csv"
    assert decision_errors(converted, {"statistical_analysis_sklearn": {}}) == []
    conflicted = deepcopy(plan)
    conflicted["method_trace"]["tool_decisions"][0]["parameters"]["ncomp_pca"] = 3
    assert decision_errors(to_mcp_plan(conflicted), {"statistical_analysis_sklearn": {}})


def test_registered_numeric_strings_keep_values_before_a_review():
    from plan.type_repair import sanitize_tool_parameters
    plan = _plan("FBMN")
    step = plan["steps"][0]
    step["stage"] = "network_analysis"
    step["tool_parameters"] = {"FBMN": {"min_matched_peaks": "5", "min_correlation": "0.8"}}
    changes = sanitize_tool_parameters(plan["steps"])
    assert step["tool_parameters"]["FBMN"] == {"min_matched_peaks": 5, "min_correlation": 0.8}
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
    plan = {"steps": [{"step_number": 3, "stage": "missing_value_imputation", "tools": ["kNN"],
                      "tool_parameters": {"kNN": {"role_column": "is_qc"}}}]}
    profile = {"sample_roles": {"source": str(meta)}}
    assert _metadata_role_errors(plan, profile)[0]["type"] == "metadata_role_contract"
    plan["steps"][0]["tool_parameters"]["kNN"]["role_column"] = "SampleType"
    assert not _metadata_role_errors(plan, profile)
