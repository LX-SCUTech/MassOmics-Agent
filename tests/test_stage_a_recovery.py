"""Bounded recovery exercises real compilation and injected A responses."""
from copy import deepcopy
import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan import validate_tools as vt


def _planner(monkeypatch):
    class KB:
        generic_only = True
    planner = Planner(KB(), completion=lambda messages: "{}")
    planner._data_profile = {"stage": "converted", "platform": "lcms", "kinds": ["converted_mzml"]}
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "synthetic capabilities")
    return planner


def _proposal():
    return {"goal": "compare features", "tool_selection_version": 1, "steps": [
        {"step_number": 1, "stage": "feature_detection", "description": "extract features",
         "tools": ["MZMine-ADAP"], "input_filename": "converted", "output_filename": "peaks"},
        {"step_number": 2, "stage": "statistical_analysis", "description": "PCA overview",
         "tools": ["scikit-learn"], "input_filename": "peaks", "output_filename": "stats"}]}


def test_reopened_phase_feedback_identifies_actual_order_without_reordering():
    from pydantic import ValidationError

    proposal = _proposal()
    proposal.update(execution_strategy="staged_autonomous_replanning", exploration_phase="phase_1")
    proposal["steps"][0]["phase"] = "phase_1"
    proposal["steps"][1]["phase"] = "phase_2"
    extra = deepcopy(proposal["steps"][1])
    extra.update(step_number=3, phase="phase_3")
    reopened = deepcopy(extra)
    reopened.update(step_number=4, phase="phase_2")
    proposal["steps"].extend([extra, reopened])
    before = deepcopy(proposal)
    with pytest.raises(ValidationError) as caught:
        PlanDocument(**proposal)
    violations = Planner._schema_violations(caught.value, proposal)
    error = vt.PlanConstraintError(violations, candidate=proposal, phase="contract_revision")
    feedback = Planner._format_plan_feedback(error, proposal)
    assert "step 4 reopens phase 'phase_2' after 'phase_3'" in feedback
    assert "(3, 'phase_3'), (4, 'phase_2')" in feedback
    assert "source_step" in feedback and "will not reorder" in feedback
    assert proposal == before
    proposal["steps"] = [proposal["steps"][i] for i in (0, 1, 3, 2)]
    assert PlanDocument(**proposal).ordered_phases() == ["phase_1", "phase_2", "phase_3"]


def test_narrow_retry_contains_latest_steps_and_retains_json_failure_candidate(monkeypatch):
    planner = _planner(monkeypatch)
    proposal = _proposal()
    latest = deepcopy(proposal["steps"])
    latest[0]["output_filename"] = "latest_peak_output"
    latest[1]["input_filename"] = "latest_peak_output"
    outputs = [json.dumps({"steps": latest}), "invalid json", "invalid json"]
    requests = []
    def completion(messages):
        requests.append(messages[-1]["content"])
        return outputs.pop(0)
    planner._completion = completion
    with pytest.raises(vt.PlanConstraintError) as caught:
        planner.repair_compiled_contracts(PlanDocument(**proposal), [{"type": "input_contract"}])
    assert len(requests) == 3
    assert '最近失败候选 steps：' in requests[1]
    assert '最近失败候选 steps：' in requests[2]
    assert '"output_filename": "latest_peak_output"' in requests[1].split('最近失败候选 steps：', 1)[1]
    assert caught.value.attempts == 3
    assert caught.value.candidate["steps"][0]["output_filename"] == "latest_peak_output"
    assert len(planner.planning_attempts) == 3


def test_last_narrow_revision_is_reviewed_without_extra_full_revision(monkeypatch):
    planner = _planner(monkeypatch)
    proposal = _proposal()
    repaired = deepcopy(proposal)
    repaired["steps"][0]["tools"] = ["MZMine-Pipeline"]
    repaired["steps"][0]["step_number"] = 3
    repaired["steps"][1]["step_number"] = 4
    compiled = vt.compile_semantic_plan(repaired)
    decisions = compiled["method_trace"]["tool_decisions"]
    for row in decisions:
        row.update(decision_reason="A selects actual matrix-capable method", review_reason="A reviewed final snapshot",
                   evidence_sufficiency="limited")
    outputs = [json.dumps({"steps": repaired["steps"]}), json.dumps({"tool_decisions": decisions})]
    requests = []
    def completion(messages):
        requests.append(messages)
        return outputs.pop(0)
    planner._completion = completion
    monkeypatch.setattr(planner, "generate", lambda *a, **k: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "revise", lambda *a, **k: pytest.fail("extra full revision"))
    final, report = vt.plan_with_tool_check(planner, "", "compare features", "converted", "LC-MS",
                                           max_rounds=1, data_profile=planner._data_profile)
    assert len(requests) == 2
    assert [row["step_number"] for row in final.method_trace.tool_decisions] == [step.step_number for step in final.steps]
    assert all(item["status"] == "ok" for item in report)
    assert all(row["review_reason"] == "A reviewed final snapshot" for row in final.method_trace.tool_decisions)


def test_plan_level_statistical_gap_routes_full_revision_once_per_round(monkeypatch):
    planner = _planner(monkeypatch)
    proposal = _proposal()
    # Real compiler supplies a local artifact error alongside the statistical coverage gap.
    proposal["method_trace"] = {"input_provenance": [{"kind": "user_input", "text": "比较各组差异"}]}
    profile = {**planner._data_profile, "biological_groups": ["A", "B", "C"]}
    monkeypatch.setattr(planner, "generate", lambda *a, **k: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "repair_compiled_contracts", lambda *a, **k: pytest.fail("wrong narrow route"))
    calls = []
    def revise(plan, feedback, origin):
        calls.append((feedback, origin))
        return plan
    monkeypatch.setattr(planner, "revise", revise)
    monkeypatch.setattr(planner, "reground", lambda plan, *a: plan)
    with pytest.raises(vt.PlanConstraintError):
        vt.plan_with_tool_check(planner, "", "compare", "converted", "LC-MS", max_rounds=2, data_profile=profile)
    assert len(calls) == 2
    assert all(origin == "validation" and "default_statistical_workflow" in feedback for feedback, origin in calls)


def test_narrow_budget_exhaustion_does_not_fall_through_to_full_revision(monkeypatch):
    planner = _planner(monkeypatch)
    proposal = _proposal()
    calls = []
    def completion(messages):
        calls.append(messages)
        return json.dumps({"steps": proposal["steps"]})
    planner._completion = completion
    monkeypatch.setattr(planner, "generate", lambda *a, **k: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "revise", lambda *a, **k: pytest.fail("unbudgeted fallback revision"))
    with pytest.raises(vt.PlanConstraintError) as caught:
        vt.plan_with_tool_check(planner, "", "compare", "converted", "LC-MS", data_profile=planner._data_profile)
    assert caught.value.phase == "compiled_contract_repair"
    assert caught.value.attempts == 3
    assert len(calls) == 3
    assert len(planner.planning_attempts) == 4  # one compile plus three real candidate attempts


def test_transport_error_is_not_retried_as_candidate_failure(monkeypatch):
    planner = _planner(monkeypatch)
    requests = []
    def completion(messages):
        requests.append(messages)
        raise TimeoutError("transport unavailable")
    planner._completion = completion
    with pytest.raises(TimeoutError, match="transport unavailable"):
        planner.repair_compiled_contracts(PlanDocument(**_proposal()), [{"type": "input_contract"}])
    assert len(requests) == 1
    assert planner.planning_attempts[-1]["status"] == "request_failed"


def test_figure_failures_are_visible_with_pending_decisions_and_statistics(monkeypatch):
    planner = _planner(monkeypatch)
    proposal = _proposal()
    proposal["method_trace"] = {"input_provenance": [{"kind": "user_input", "text": "比较各组差异"}]}
    proposal["visualizations"] = [{
        "name": "Candidate classes", "chart_type": "chemical_class_bar",
        "source_step": 2, "description": "classify annotated features",
        "plot_config_hint": {"classification_method": "existing"},
    }]
    profile = {**planner._data_profile, "biological_groups": ["A", "B", "C"]}
    _, mcp_plan, failures = vt._prepare_candidate(PlanDocument(**proposal), profile)
    assert mcp_plan is None
    kinds = {row.get("type") for row in failures}
    assert {"tool_decision", "default_statistical_workflow", "figure_input_contract"} <= kinds

    monkeypatch.setattr(planner, "generate", lambda *a, **k: PlanDocument(**proposal))
    monkeypatch.setattr(planner, "repair_compiled_contracts", lambda *a, **k: pytest.fail("wrong narrow route"))
    feedbacks = []
    def revise(plan, feedback, origin):
        feedbacks.append(feedback)
        return plan
    monkeypatch.setattr(planner, "revise", revise)
    monkeypatch.setattr(planner, "reground", lambda plan, *a: plan)
    with pytest.raises(vt.PlanConstraintError):
        vt.plan_with_tool_check(planner, "", "compare", "converted", "LC-MS",
                                max_rounds=1, data_profile=profile)
    assert len(feedbacks) == 1
    assert "figure_input_contract" in feedbacks[0]
    assert "default_statistical_workflow" in feedbacks[0]


def test_full_contract_revision_rejects_placeholder_pair_before_acceptance(monkeypatch):
    planner = _planner(monkeypatch)
    planner._data_profile["biological_groups"] = ["A", "B", "C"]
    planner._provenance = [{"kind": "user_input", "text": "比较各组"}]
    proposal = _proposal()
    proposal["steps"][1].update(tools=["SIMCA"], tool_parameters={"SIMCA": {
        "model_type": "plsda", "ortho_components": 0}})
    incomplete = deepcopy(proposal)
    complete = deepcopy(proposal)
    for i, pair in enumerate([["A", "B"], ["A", "C"], ["B", "C"]], 3):
        complete["steps"].append({"step_number": i, "stage": "statistical_analysis",
            "description": "one explicit pair", "tools": ["SIMCA"],
            "input_filename": "peaks", "output_filename": f"pair_{i}",
            "tool_parameters": {"SIMCA": {"model_type": "oplsda", "comparison_groups": pair}}})
    replies = [json.dumps(incomplete), json.dumps(complete)]
    prompts = []
    def completion(messages):
        prompts.append(messages[-1]["content"])
        return replies.pop(0)
    planner._completion = completion
    revised = planner.revise(PlanDocument(**proposal), "修复统计覆盖", origin="validation")
    assert len(prompts) == 2
    assert all(f"组对 {pair}" in prompts[1] for pair in (["A", "B"], ["A", "C"], ["B", "C"]))
    assert "必须修改的是返回JSON的steps数组本身" in prompts[1]
    assert "执行器没有自动展开组对的能力" in prompts[1]
    assert "不必在响应里逐字复制参考资料全文" in prompts[1]
    assert len(revised.steps) == 5
    assert planner.planning_attempts[0]["status"] == "rejected"
    assert planner.planning_attempts[1]["status"] == "validated"
