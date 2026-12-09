from copy import deepcopy
from types import SimpleNamespace

import pytest

from plan.planner_extension import inject_skill_parameters
from plan.schema import PlanDocument
from plan.validate_tools import _apply_skill_postprocess
from plan.validate_tools import PlanConstraintError


def _payload():
    return {"goal": "task", "steps": [{"step_number": 1, "stage": "statistics",
        "description": "analyze", "tools": ["test_tool"], "tool_parameters": {}}]}


def _texts():
    return {"workflow": "```yaml\ntest_tool:\n  threshold: 2\n```",
            "parameters": "```yaml\ntest_tool:\n  threshold: 3\n  count: 5\n```"}


def test_multiple_skills_keep_primary_priority_and_visible_conflicts(monkeypatch):
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold", "count"})
    monkeypatch.setattr("plan.skill_loader.load_skill_text", lambda skill: _texts()[skill])
    payload = inject_skill_parameters(_payload(), ["workflow", "parameters", "workflow"])
    assert payload["method_trace"]["applied_skill"] == "workflow"
    assert payload["method_trace"]["applied_skills"] == ["workflow", "parameters"]
    assert payload["steps"][0]["tool_parameters"]["test_tool"] == {"threshold": 2, "count": 5}
    conflicts = [row for row in payload["method_trace"]["method_requirements"] if row["status"] == "deviation"]
    assert len(conflicts) == 1
    assert conflicts[0]["source"] == "parameters"
    assert conflicts[0]["requested_value"] == 3 and conflicts[0]["actual_value"] == 2
    assert inject_skill_parameters(deepcopy(payload), ["workflow", "parameters"]) == payload


def test_combined_postprocess_marks_changes_once_after_all_skill_parameters(monkeypatch):
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold", "count"})
    monkeypatch.setattr("plan.skill_loader.load_skill_text", lambda skill: _texts()[skill])
    monkeypatch.setattr("plan.planner_postprocess.declared_tools", lambda skill: {})
    seen = []
    def record_changes(before, after):
        seen.append((deepcopy(before), deepcopy(after)))
    monkeypatch.setattr("plan.validate_tools.mark_changed_decisions", record_changes)
    monkeypatch.setattr("plan.planner_postprocess.mark_changed_decisions", record_changes)
    result = _apply_skill_postprocess(PlanDocument(**_payload()), ["workflow", "parameters", "workflow"])
    assert len(seen) == 1
    assert seen[0][0]["steps"][0]["tool_parameters"] == {}
    assert seen[0][1]["steps"][0]["tool_parameters"]["test_tool"]["count"] == 5
    assert result.method_trace.applied_skills == ["workflow", "parameters"]


def test_supporting_skill_does_not_reassign_primary_parameter_evidence(monkeypatch):
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold"})
    monkeypatch.setattr("plan.skill_loader.load_skill_text", lambda skill:
                        "```yaml\ntest_tool:\n  threshold: 2\n```")
    payload = inject_skill_parameters(_payload(), ["workflow", "supporting"])
    evidence = payload["steps"][0]["parameter_evidence"]
    assert len(evidence) == 1
    assert evidence[0]["source"] == "workflow"
    assert all(row["status"] == "planned" for row in payload["method_trace"]["method_requirements"])


def test_tool_correction_combines_all_skill_candidates_before_one_selection(monkeypatch):
    from plan.planner_postprocess import apply_tool_correction
    from types import SimpleNamespace
    monkeypatch.setattr("plan.planner_postprocess.declared_tools", lambda skill: {
        "first_tool" if skill == "workflow" else "second_tool": {}})
    monkeypatch.setattr("plan.planner_postprocess.tool_stage", lambda tool: "feature_detection")
    monkeypatch.setattr("plan.planner_postprocess.inspect_tool", lambda tool: SimpleNamespace(to_dict=lambda: {}))
    selections = []
    monkeypatch.setattr("plan.planner_postprocess.choose_tool", lambda steps, position, candidates, **kwargs:
        selections.append(candidates) or {"changed": False, "tool": "original"})
    payload = _payload()
    payload["steps"][0].update(stage="feature_detection", tools=["original"])
    apply_tool_correction(payload, ["workflow", "parameters", "workflow"])
    assert selections == [["original", "first_tool", "second_tool"]]


def test_gated_postprocess_only_uses_host_admitted_text(monkeypatch):
    reads = []
    def load(name, *, knowledge_policy, source_review_manifest):
        reads.append((name, knowledge_policy, source_review_manifest))
        return _texts()[name]
    monkeypatch.setattr("plan.skill_loader.load_skill_text", load)
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold", "count"})
    monkeypatch.setattr("plan.planner_postprocess.declared_tools", lambda *args, **kwargs:
                        pytest.fail("admitted text must not be re-read through legacy declared_tools"))
    kb = SimpleNamespace(available_skills=lambda: ["workflow", "parameters"],
        knowledge_policy=lambda: "generic_only", source_review_manifest="review.json")
    result = _apply_skill_postprocess(PlanDocument(**_payload()), ["workflow", "parameters"], kb=kb)
    assert reads == [("workflow", "generic_only", "review.json"),
                     ("parameters", "generic_only", "review.json")]
    assert result.steps[0].tool_parameters["test_tool"] == {"threshold": 2, "count": 5}


@pytest.mark.parametrize("support_available", [True, False])
def test_gated_postprocess_rejects_unadmitted_supporting_skill(monkeypatch, support_available):
    reads = []
    def load(name, *, knowledge_policy, source_review_manifest):
        reads.append((name, knowledge_policy))
        return _texts()[name] if name == "workflow" else ""
    monkeypatch.setattr("plan.skill_loader.load_skill_text", load)
    kb = SimpleNamespace(available_skills=lambda: ["workflow", "parameters"] if support_available else ["workflow"],
        knowledge_policy=lambda: "generic_only", source_review_manifest="review.json")
    plan = PlanDocument(**_payload())
    original = plan.model_dump()
    with pytest.raises(PlanConstraintError) as raised:
        _apply_skill_postprocess(plan, ["workflow", "parameters"], kb=kb)
    assert raised.value.violations[0]["type"] == "skill_gate"
    assert raised.value.violations[0]["skill"] == "parameters"
    assert all(policy == "generic_only" for _, policy in reads)
    assert len(reads) == (2 if support_available else 1)
    assert plan.model_dump() == original


def test_current_nested_skills_merge_fields_and_keep_primary_evidence():
    tool = "ms_preprocessing_xcms"
    payload = {"goal": "task", "steps": [{"step_number": 1, "stage": "feature_detection",
        "description": "extract", "tools": [tool], "tool_parameters": {}}]}
    texts = {"primary": "```yaml\nms_preprocessing_xcms:\n  parameters: {ppm: 12}\n```",
             "support": "```yaml\nms_preprocessing_xcms:\n  parameters: {ppm: 8, peakwidth: [5, 20]}\n```"}
    result = inject_skill_parameters(payload, ["primary", "support"], skill_texts=texts)
    assert result["steps"][0]["tool_parameters"][tool] == {
        "parameters": {"ppm": 12, "peakwidth": [5, 20]}}
    evidence = result["steps"][0]["parameter_evidence"]
    assert any(row["parameter"] == "parameters.ppm" and row["source"] == "primary" for row in evidence)
    assert any(row["parameter"] == "parameters.peakwidth" and row["source"] == "support" for row in evidence)
    conflicts = [row for row in result["method_trace"]["method_requirements"] if row["status"] == "deviation"]
    assert len(conflicts) == 1
    assert conflicts[0]["parameter"] == "parameters.ppm"
    assert conflicts[0]["requested_value"] == 8 and conflicts[0]["actual_value"] == 12
    assert inject_skill_parameters(deepcopy(result), ["primary", "support"], skill_texts=texts) == result


def test_nested_skill_replaces_only_cited_defaults_and_preserves_other_values():
    from plan.planner_extension import parse_skill_param_blocks

    tool = "ms_preprocessing_xcms"
    text = "```yaml\nms_preprocessing_xcms:\n  parameters: {ppm: 12}\n```"
    payload = {"goal": "task", "steps": [{"step_number": 1, "stage": "feature_detection",
        "tools": [tool], "tool_parameters": {tool: {"parameters": {"ppm": 8, "n_cores": 2}}},
        "parameter_evidence": [{"tool": tool, "parameter": "parameters",
            "value": {"ppm": 8, "n_cores": 2}, "source_kind": "tool_default", "source": "catalog"}]}]}
    result = inject_skill_parameters(payload, "primary", text)
    assert result["steps"][0]["tool_parameters"][tool]["parameters"] == {"ppm": 12, "n_cores": 2}
    assert any(row["parameter"] == "parameters.n_cores" and row["source_kind"] == "tool_default"
               for row in result["steps"][0]["parameter_evidence"])
    assert parse_skill_param_blocks(text) == {tool: {"parameters": {"ppm": 12}}}


def test_changed_actual_parameter_invalidates_prior_conflict_decision(monkeypatch):
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold"})
    payload = _payload()
    payload["steps"][0]["tool_parameters"] = {"test_tool": {"threshold": 4}}
    payload["method_trace"] = {"method_requirements": [{"tool": "test_tool", "parameter": "threshold",
        "requested_value": 2, "actual_value": 3, "source": "workflow", "status": "deviation",
        "decision": "retain", "decision_reason": "Reason applies to threshold 3 only."}]}
    result = inject_skill_parameters(payload, "workflow", "```yaml\ntest_tool:\n  threshold: 2\n```")
    conflict = result["method_trace"]["method_requirements"][0]
    assert conflict["actual_value"] == 4
    assert "decision" not in conflict and "decision_reason" not in conflict


def test_conflict_decision_is_not_copied_between_steps(monkeypatch):
    monkeypatch.setattr("plan.planner_extension._registry_param_names", lambda tool: {"threshold"})
    payload = _payload()
    payload["steps"][0]["tool_parameters"] = {"test_tool": {"threshold": 4}}
    payload["steps"].append({**deepcopy(payload["steps"][0]), "step_number": 2})
    payload["method_trace"] = {"method_requirements": [{"step_number": 1,
        "tool": "test_tool", "parameter": "threshold", "requested_value": 2, "actual_value": 4,
        "source": "workflow", "status": "deviation", "decision": "retain",
        "decision_reason": "Only step 1 uses this sample preparation."}]}
    result = inject_skill_parameters(payload, "workflow", "```yaml\ntest_tool:\n  threshold: 2\n```")
    first, second = result["method_trace"]["method_requirements"]
    assert first["decision_reason"] == "Only step 1 uses this sample preparation."
    assert "decision" not in second and "decision_reason" not in second
