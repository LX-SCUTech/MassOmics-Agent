"""Bounded recovery exercises real compilation and injected A responses."""
from copy import deepcopy
import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.tool_decisions import step_fingerprint
from plan import validate_tools as vt

GROUPS = ["A", "B", "C"]


def _planner(monkeypatch, profile=None):
    class KB:
        generic_only = True
    planner = Planner(KB(), completion=lambda messages: "{}")
    planner._data_profile = profile or {
        "stage": "converted", "platform": "lcms", "kinds": ["converted_mzml"]}
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "synthetic capabilities")
    return planner


def _write_metadata(tmp_path, groups=None):
    """Real sample metadata file bound to the planner data profile.

    Groups are per-sample labels; the QC role lets the 02 recipe find QCs.
    """
    import csv

    groups = groups or ["A", "B"]
    path = tmp_path / "metadata.csv"
    rows = [(f"S{index}", group, "sample") for index, group in enumerate(groups, 1)]
    rows += [("QC1", "QC", "qc"), ("QC2", "QC", "qc"), ("QC3", "QC", "qc")]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample_name", "Group", "SampleType"])
        writer.writerows(rows)
    return str(path)


def _current_b_steps(metadata_csv, groups=None):
    """Valid 01 -> 02 chain plus the one global PLS-DA the multi-group policy needs.

    ``metadata_csv`` is bound through the step's ``input_filename`` array only:
    the MCP executor resolves metadata/inputs itself, so it must never appear
    in ``tool_parameters``.
    """
    groups = groups or GROUPS
    return [
        {"step_number": 1, "stage": "feature_detection",
         "description": "mzmine feature extraction and alignment",
         "tools": ["ms_preprocessing_mzmine"], "input_filename": "converted",
         "output_filename": "features"},
        {"step_number": 2, "stage": "statistical_analysis",
         "description": "QC-RLSC six-step pre-statistics preprocessing recipe",
         "tools": ["pre_statistics_qc_pipeline"],
         "input_filename": ["features", metadata_csv], "output_filename": "prepared",
         "tool_parameters": {"pre_statistics_qc_pipeline": {
             "contrast_id": "all_groups", "recipe": "qc_rlsc_v1"}}},
        {"step_number": 3, "stage": "statistical_analysis",
         "description": "global PLS-DA across all groups",
         "tools": ["statistics_supervised_pls_da"],
         "input_filename": ["prepared", metadata_csv], "output_filename": "plsda_all",
         "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {
             "contrast_id": "all_groups"}}}},
    ]


def _proposal():
    """Initial A proposal with the old, deliberately invalid tool names.

    Consumed only by negative paths (feedback, budget exhaustion, transport)
    that must fail before artifact checks; the recovery success cases below
    use ``_current_b_steps`` instead.
    """
    return {"goal": "compare features", "tool_selection_version": 1, "steps": [
        {"step_number": 1, "stage": "feature_detection", "description": "extract features",
         "tools": ["MZMine-ADAP"], "input_filename": "converted", "output_filename": "peaks"},
        {"step_number": 2, "stage": "statistical_analysis", "description": "PCA overview",
         "tools": ["scikit-learn"], "input_filename": "peaks", "output_filename": "stats"}]}


def _decision_for(row, step):
    """Expand a compiled decision into a complete, self-consistent review row.

    ``reason_selected_tool`` already defaults to the selected keyword and is
    validated as a tool identity, so it is not a free-form reason field.
    """
    return {**row,
            "decision_reason": "A selects actual matrix-capable method",
            "review_reason": "A reviewed final snapshot",
            "evidence_sufficiency": "limited",
            "step_fingerprint": step_fingerprint(step)}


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


def test_last_narrow_revision_is_reviewed_without_extra_full_revision(monkeypatch, tmp_path):
    metadata_csv = _write_metadata(tmp_path, GROUPS)
    planner = _planner(monkeypatch, {
        "stage": "converted", "platform": "lcms", "kinds": ["converted_mzml"],
        "biological_groups": GROUPS,
        "sample_roles": {"status": "observed", "source": metadata_csv}})
    proposal = _proposal()
    # The narrow repair returns the current B chain with fresh step numbers;
    # it is the legal successor of the deliberately invalid initial proposal.
    revised = {"goal": proposal["goal"], "tool_selection_version": 1,
               "steps": _current_b_steps(metadata_csv, GROUPS)}
    compiled = vt.compile_semantic_plan(deepcopy(revised))
    decisions = [_decision_for(row, step)
                 for row, step in zip(compiled["method_trace"]["tool_decisions"],
                                      compiled["steps"])]
    outputs = [json.dumps(revised), json.dumps({"tool_decisions": decisions})]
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
    assert [step.step_number for step in final.steps] == list(range(1, len(compiled["steps"]) + 1))
    assert [row["step_number"] for row in final.method_trace.tool_decisions] == [
        step.step_number for step in final.steps]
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


def test_full_contract_revision_rejects_placeholder_pair_before_acceptance(monkeypatch, tmp_path):
    metadata_csv = _write_metadata(tmp_path, GROUPS)
    planner = _planner(monkeypatch, {
        "stage": "converted", "platform": "lcms", "kinds": ["converted_mzml"],
        "biological_groups": GROUPS,
        "sample_roles": {"status": "observed", "source": metadata_csv}})
    planner._provenance = [{"kind": "user_input", "text": "比较各组"}]
    # First reply covers 01 -> 02 -> global PLS-DA but still lacks the pairwise
    # models, so it is rejected; the second adds the three explicit OPLS-DA pairs
    # on the same prepared matrix (6 steps = 01 / 02 / PLS / 3 x OPLS).
    proposal = _proposal()
    current = _current_b_steps(metadata_csv, GROUPS)
    incomplete = deepcopy(current)
    complete = deepcopy(current)
    for i, pair in enumerate([["A", "B"], ["A", "C"], ["B", "C"]], 4):
        complete.append({"step_number": i, "stage": "statistical_analysis",
            "description": "one explicit pair", "tools": ["statistics_supervised_opls_da"],
            "input_filename": ["prepared", metadata_csv], "output_filename": f"pair_{i}",
            "tool_parameters": {"statistics_supervised_opls_da": {"parameters": {
                "comparison_groups": pair, "use_fc_threshold": False,
                "contrast_id": f"{pair[0]}_vs_{pair[1]}"}}}})
    replies = [json.dumps({**proposal, "steps": incomplete}),
               json.dumps({**proposal, "steps": complete})]
    prompts = []
    def completion(messages):
        prompts.append(messages[-1]["content"])
        assert replies, json.dumps(planner.planning_attempts[-1]["violations"], ensure_ascii=False)
        return replies.pop(0)
    planner._completion = completion
    revised = planner.revise(PlanDocument(**proposal), "修复统计覆盖", origin="validation")
    assert len(prompts) == 2
    assert all(f"组对 {pair}" in prompts[1] for pair in (["A", "B"], ["A", "C"], ["B", "C"]))
    assert "必须修改的是返回JSON的steps数组本身" in prompts[1]
    assert "执行器没有自动展开组对的能力" in prompts[1]
    assert "不必在响应里逐字复制参考资料全文" in prompts[1]
    assert len(revised.steps) == 6
    assert planner.planning_attempts[0]["status"] == "rejected"
    assert planner.planning_attempts[1]["status"] == "validated"
