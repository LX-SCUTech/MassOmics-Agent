"""Regression tests for bounded scientific review revisions.

The specialized tool-decision review used to accept only a ``tool_decisions``
reply, so a reviewer that could not accept the current plan had no way to ask
for a change without being forced to rewrite the whole plan or fake approval.
``plan/planner.py`` now accepts either the ordinary ``tool_decisions`` reply or
a structured ``scientific_concerns`` array.  These tests use the real
``Planner`` with an injected ``_completion`` (no external API) to prove:

- an ordinary ``tool_decisions`` reply keeps the legacy single-call behaviour;
- a structured concern reply triggers exactly ONE full-plan revision
  (``_chat_plan`` + ``_build_plan_candidate`` + the existing hard compiler) that
  changes an *effective scientific parameter*, followed by one final review;
- a response carrying both ``tool_decisions`` and ``scientific_concerns`` is
  rejected instead of silently dropping the concern;
- the final review still lets a reviewer express unresolved concerns, which
  terminate the plan as unresolved instead of demanding a fake decision;
- malformed/empty concerns are rejected;
- the initial concern revision binds the program-owned host invariants
  (execution strategy / exploration phase / budget / group policy);
- the diagnostics-replan review revision reuses ``_prepare_replan``, so an
  already-completed scientific parameter cannot change without a specific
  diagnostic reason (metadata/group/scope guards are not bypassed).
"""

import json
from types import SimpleNamespace

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.tool_decisions import refresh_tool_decisions
from plan.validate_tools import PlanConstraintError

XCMS = "ms_preprocessing_xcms"
MZMINE = "ms_preprocessing_mzmine"

CONCERN = {
    "step": 1,
    "reason": "A hard peak-duration lower bound would delete shorter measured peaks",
    "current_evidence": "current profile reports no measured peak widths",
    "requested_action": "Use a legal default, or request bounded raw-signal diagnostics instead",
}

PEAKWIDTH_CONCERN = {
    "step": 1,
    "reason": "peakwidth [5, 20] excludes shorter peaks that the raw signal actually shows",
    "current_evidence": "bounded raw MS1 diagnostics report FWHM near 7 s and durations below 20 s",
    "requested_action": "Widen the XCMS peakwidth range to cover the measured short peaks",
}


def _plan_payload(tool=XCMS, stage="feature_detection", parameters=None, description=None):
    step = {
        "step_number": 1,
        "phase": "prepare",
        "stage": stage,
        "description": description or "Extract measured features",
        "tools": [tool],
        "input_filename": "/mzml",
        "output_filename": "features",
    }
    if parameters is not None:
        step["tool_parameters"] = {tool: {"parameters": parameters}}
    return {
        "goal": "Compare metabolites",
        "tool_selection_version": 1,
        "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "prepare",
        "replanning_budget": 2,
        "steps": [step],
    }


def _decision_rows(payload, reason="A selected a registered method for the current contract"):
    reviewed = json.loads(json.dumps(payload))
    refresh_tool_decisions(reviewed)
    for row in reviewed["method_trace"]["tool_decisions"]:
        row.update(decision_reason=reason, evidence_sufficiency="limited",
                   review_reason="A reviewed the current step contract")
    return reviewed["method_trace"]["tool_decisions"]


def _compiled_revision_rows(planner, original_plan, revised_raw, reason):
    """Derive the exact final-review decisions from the real compiled revision."""
    compiled = planner._prepare_concern_revision_candidate(
        original_plan)(json.loads(json.dumps(revised_raw)))
    payload = json.loads(compiled.to_json())
    refresh_tool_decisions(payload)
    for row in payload["method_trace"]["tool_decisions"]:
        row.update(decision_reason=reason, evidence_sufficiency="limited",
                   review_reason="A reviewed the concern-driven revision")
    return payload["method_trace"]["tool_decisions"]


def _step_parameter(plan, name):
    for configured in plan.steps[0].tool_parameters.values():
        parameters = configured.get("parameters", configured)
        if name in parameters:
            return parameters[name]
    return None


def _planner(monkeypatch, responses):
    responses = list(responses)
    calls = []

    def completion(messages):
        calls.append(messages)
        if not responses:
            raise AssertionError("unexpected extra model call")
        return json.dumps(responses.pop(0))

    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    monkeypatch.setattr(planner, "_tool_catalog_ctx",
                        lambda: "synthetic registered contracts")
    return planner, calls


def test_review_concern_revises_effective_scientific_parameter(monkeypatch):
    base = _plan_payload(parameters={"peakwidth": [5, 20]})
    plan = PlanDocument(**base)
    revised = _plan_payload(parameters={"peakwidth": [3, 30]})
    revised.pop("replanning_budget")  # omitted -> program restores the original

    planner = Planner(SimpleNamespace(generic_only=True), completion=lambda messages: "")
    monkeypatch.setattr(planner, "_tool_catalog_ctx",
                        lambda: "synthetic registered contracts")
    final_rows = _compiled_revision_rows(
        planner, plan, revised, reason="A widened XCMS peakwidth after the raw-signal concern")
    responses = [
        {"scientific_concerns": [PEAKWIDTH_CONCERN]},
        revised,
        {"tool_decisions": final_rows},
    ]
    calls = []

    def completion(messages):
        calls.append(messages)
        return json.dumps(responses.pop(0))

    planner._completion = completion

    result = planner.review_tool_decisions(plan)

    # One review + one bounded revision + one final review = exactly three calls.
    assert len(calls) == 3
    # The concern changes an actual executed scientific parameter, not wording.
    assert _step_parameter(result, "peakwidth") == [3, 30]
    decision = result.method_trace.tool_decisions[0]
    assert decision["selected_tool"] == XCMS
    producer_parameters = result.steps[0].tool_parameters[XCMS]
    assert producer_parameters["parameters"]["peakwidth"] == [3, 30]
    assert decision["parameters"] == producer_parameters
    assert decision["parameters"]["parameters"]["peakwidth"] == [3, 30]
    assert result.method_trace.tool_decisions[0]["decision_reason"] == final_rows[0]["decision_reason"]
    assert any(t.summary == "依据专项科学审阅的结构化科学关切修订了完整计划"
               for t in result.method_trace.execution_transformations)
    # Omitting/supplying host fields never changes the program-owned invariants.
    assert result.execution_strategy == "staged_autonomous_replanning"
    assert result.exploration_phase == "prepare"
    assert result.replanning_budget == 2
    assert result.group_design_policy == "preserve_input"


def test_initial_concern_revision_rejects_host_phase_budget_group_policy_changes(monkeypatch):
    base = _plan_payload()
    plan = PlanDocument(**base)
    changed = _plan_payload()
    changed["execution_strategy"] = ""
    changed["exploration_phase"] = "analyze"
    changed["replanning_budget"] = 10
    changed["group_design_policy"] = "explicit_user_defined"
    planner, calls = _planner(monkeypatch, [
        {"scientific_concerns": [CONCERN]},
        changed,
        changed,
        changed,
    ])

    with pytest.raises(PlanConstraintError) as caught:
        planner.review_tool_decisions(plan)

    assert len(calls) == 1 + Planner._JSON_PARSE_ATTEMPTS
    message = str(caught.value)
    assert "replanning_budget" in message
    assert "group_design_policy" in message
    assert "execution_strategy" in message


def test_review_rejects_response_with_both_decisions_and_concerns(monkeypatch):
    base = _plan_payload()
    rows = _decision_rows(base)
    planner, calls = _planner(monkeypatch, [
        {"tool_decisions": rows, "scientific_concerns": [CONCERN]},
    ] * Planner._JSON_PARSE_ATTEMPTS)

    with pytest.raises(PlanConstraintError) as caught:
        planner.review_tool_decisions(PlanDocument(**base))

    assert len(calls) == Planner._JSON_PARSE_ATTEMPTS
    assert "不能同时" in str(caught.value)


def test_final_review_exposes_concerns_as_unresolved_termination(monkeypatch):
    base = _plan_payload()
    revised = _plan_payload(parameters={"peakwidth": [3, 30]})
    planner, calls = _planner(monkeypatch, [
        {"scientific_concerns": [CONCERN]},
        revised,
        {"scientific_concerns": [CONCERN]},
    ])

    with pytest.raises(PlanConstraintError) as caught:
        planner.review_tool_decisions(PlanDocument(**base))

    assert len(calls) == 3
    final_system = calls[2][0]["content"]
    final_prompt = calls[2][-1]["content"]
    assert "scientific_concerns" in final_system
    assert "不再修订" in final_system
    assert "scientific_concerns" in final_prompt
    assert "不会再修订" in final_prompt
    assert "未解决" in str(caught.value)


def test_review_prompt_has_generic_guidance_and_bounded_concerns(monkeypatch):
    base = _plan_payload()
    rows = _decision_rows(base)
    planner, calls = _planner(monkeypatch, [{"tool_decisions": rows}])

    planner.review_tool_decisions(PlanDocument(**base))

    system = calls[0][0]["content"]
    user = calls[0][-1]["content"]
    # Generic principles are present, and no fixed route/threshold is forced.
    assert "不强制固定软件路线" in system
    assert "两条坐标轴不是限制模型容量的理由" in system
    assert "合法默认值" in system
    assert "有出处的文献值" in system
    assert "不得以尚无实测为由无解释覆盖已知文献参数" in system
    assert "原始数据诊断" in system
    assert "scientific_concerns" in system
    assert "scientific_concerns" in user


def test_review_tool_decisions_only_keeps_legacy_single_call(monkeypatch):
    base = _plan_payload()
    rows = _decision_rows(base)
    planner, calls = _planner(monkeypatch, [{"tool_decisions": rows}])

    result = planner.review_tool_decisions(PlanDocument(**base))

    assert len(calls) == 1
    assert result.method_trace.tool_decisions[0]["decision_reason"] == rows[0]["decision_reason"]
    assert not result.method_trace.execution_transformations


def test_review_concern_revision_is_not_silently_approved_when_unresolved(monkeypatch):
    base = _plan_payload()
    revised = _plan_payload(description="Still has an unresolved concern", parameters=None)
    planner, calls = _planner(monkeypatch, [
        {"scientific_concerns": [CONCERN]},
        revised,
        {"scientific_concerns": [CONCERN]},
    ])

    with pytest.raises(PlanConstraintError) as caught:
        planner.review_tool_decisions(PlanDocument(**base))

    assert len(calls) == 3
    assert "未解决" in str(caught.value)


@pytest.mark.parametrize("response", [
    {},
    {"scientific_concerns": []},
    {"scientific_concerns": [{"step": 1, "reason": "", "current_evidence": "x",
                              "requested_action": "y"}]},
    {"scientific_concerns": [{"step": 1, "reason": "r", "current_evidence": "",
                              "requested_action": "a"}]},
    {"scientific_concerns": [{"step": 1, "reason": "r", "current_evidence": "e",
                              "requested_action": " "}]},
    {"scientific_concerns": [{"step": 9, "reason": "r", "current_evidence": "e",
                              "requested_action": "a"}]},
])
def test_review_rejects_missing_or_invalid_concerns(monkeypatch, response):
    base = _plan_payload()
    planner, calls = _planner(monkeypatch, [response] * Planner._JSON_PARSE_ATTEMPTS)

    with pytest.raises(PlanConstraintError):
        planner.review_tool_decisions(PlanDocument(**base))

    assert len(calls) == Planner._JSON_PARSE_ATTEMPTS


def test_replan_review_revision_reuses_prepare_replan_completed_step_guard(monkeypatch):
    """A review-driven revision cannot change a completed parameter without a reason."""
    base = _plan_payload(
        tool=MZMINE,
        parameters={"workflow": "official", "group_mz_ppm_tol": 10},
        description="Extract measured features",
    )
    changed = json.loads(json.dumps(base))
    changed["steps"][0]["tool_parameters"][MZMINE]["parameters"]["group_mz_ppm_tol"] = 5
    changed["replan_records"] = [{
        "version": 2,
        "trigger_phase": "prepare",
        "diagnostic_facts": ["Observed calibrated centroid m/z precision"],
        "reasons": ["Adjust the grouping tolerance for the new diagnostic phase"],
    }]
    planner, calls = _planner(monkeypatch, [
        base,
        {"scientific_concerns": [CONCERN]},
        changed,
        changed,
        changed,
    ])

    with pytest.raises(PlanConstraintError) as caught:
        planner.replan_from_diagnostics(
            PlanDocument(**base), {"phase_id": "prepare"},
            data_profile={"stage": "converted", "platform": "lcms"},
            executed=[{"phase": "prepare", "steps": [{"step_number": 1}]}])

    # replan response + concern review + three bounded revision attempts.
    assert len(calls) == 5
    assert "未逐一解释" in str(caught.value)
    assert "group_mz_ppm_tol" in str(caught.value)
