import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.validate_tools import PlanConstraintError, compile_semantic_plan


def _step(number, phase):
    return {"step_number": number, "phase": phase, "stage": "statistical_analysis",
            "description": "PCA and OPLS-DA for the measured matrix", "tools": ["SIMCA"],
            "input_filename": "features", "output_filename": f"statistics_{number}",
            "tool_parameters": {"SIMCA": {"model_type": "oplsda", "transform_method": "none",
                                           "scale_method": "pareto"}}}


def _plan():
    return {"goal": "Explore observed matrix without a log transform", "steps": [_step(1, "phase_1"), _step(2, "phase_2")],
            "execution_strategy": "staged_autonomous_replanning", "exploration_phase": "phase_1",
            "replanning_budget": 2}


def test_semantic_compilation_preserves_distinct_phase_boundaries():
    original = _plan()
    PlanDocument(**original)
    compiled = compile_semantic_plan(original)
    assert [(s["step_number"], s["phase"]) for s in compiled["steps"]] == [(1, "phase_1"), (2, "phase_2")]
    PlanDocument(**compiled)
    assert compile_semantic_plan(compiled)["steps"] == compiled["steps"]
    assert original == _plan()


def test_contract_repair_rebinds_removed_empty_exploration_phase():
    original = _plan()
    original["steps"][0].update(stage="feature_detection", tools=["MZMine-ADAP"],
        description="Unnecessary feature detection on an existing feature matrix", tool_parameters={},
        input_filename="features", output_filename="peaks")
    candidate = deepcopy(original["steps"][1])
    # The retained scientific choice is unchanged; the first phase disappears
    # because its only invalid preprocessing step was removed by A.
    requests = []
    def completion(messages):
        requests.append(messages)
        return json.dumps({"steps": [candidate]})
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    planner._data_profile = {"stage": "table", "kinds": ["feature_table"]}
    result = planner.repair_compiled_contracts(PlanDocument(**original), [{
        "step": 1, "tool": "MZMine-ADAP", "type": "input_contract", "status": "error",
        "note": "input requires converted mzML; observed input is an existing feature matrix"}])
    assert result.exploration_phase == "phase_2"
    assert result.steps[0].phase == "phase_2"
    assert result.steps[0].tool_parameters["SIMCA"]["transform_method"] == "none"
    assert result.steps[0].tool_parameters["SIMCA"]["model_type"] == "oplsda"
    assert result.steps[0].tool_parameters["SIMCA"]["scale_method"] == "pareto"
    assert any(item.kind == "execution_adjustment" and "exploration_phase" in item.summary
               for item in result.method_trace.execution_transformations)
    assert len(requests) == 1


def test_contract_repair_receives_trusted_original_constraints():
    original = _plan()
    original["steps"] = original["steps"][:1]
    requests = []
    def completion(messages):
        requests.append(messages[-1]["content"])
        return json.dumps({"steps": original["steps"]})
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    planner._input_constraints = "USER-SOURCE-ONLY: already log transformed; no additional log"
    planner._provenance = [{"kind": "user_input", "source": "user", "text": "TRUE-USER-REQUIREMENT: use measured matrix"}]
    planner._data_profile = {"stage": "table", "kinds": ["feature_table"]}
    result = planner.repair_compiled_contracts(PlanDocument(**original), [{
        "step": 1, "type": "input_contract", "status": "error", "note": "Confirm matrix input"}])
    assert planner._input_constraints in requests[0]
    assert "TRUE-USER-REQUIREMENT: use measured matrix" in requests[0]
    assert "无关" in requests[0] and "科学参数" in requests[0]
    assert result.steps[0].tool_parameters["SIMCA"]["transform_method"] == "none"


def test_same_phase_registered_statistical_calls_remain_distinct():
    original = _plan()
    original["steps"][1]["phase"] = "phase_1"
    compiled = compile_semantic_plan(original)
    assert len(compiled["steps"]) == 2
    assert [step["phase"] for step in compiled["steps"]] == ["phase_1", "phase_1"]
    assert [step["output_filename"] for step in compiled["steps"]] == ["statistics_1", "statistics_2"]
    PlanDocument(**compiled)


def test_unphased_registered_calls_keep_invocations_and_model_identity():
    original = _plan()
    original.pop("execution_strategy")
    original.pop("exploration_phase")
    for step in original["steps"]:
        step.pop("phase")
    compiled = compile_semantic_plan(original)
    assert len(compiled["steps"]) == 2
    assert all(step["tool_parameters"]["SIMCA"]["model_type"] == "oplsda" for step in compiled["steps"])
    assert not any("PLS-DA" in text for text in compiled["steps"][0]["assumptions"])
    PlanDocument(**compiled)


def test_existing_but_reordered_exploration_anchor_remains_invalid():
    original = _plan()
    original["steps"] = list(reversed(original["steps"]))
    with pytest.raises(ValidationError, match="exploration_phase must be the first"):
        PlanDocument(**original)


def test_contract_repair_does_not_rebind_a_retained_reordered_anchor():
    original = _plan()
    requests = []

    def completion(messages):
        requests.append(messages)
        return json.dumps({"steps": list(reversed(original["steps"]))})

    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    with pytest.raises(PlanConstraintError, match="exploration_phase must be the first") as caught:
        planner.repair_compiled_contracts(PlanDocument(**original), [{
            "step": 1, "type": "input_contract", "status": "error", "note": "Confirm matrix input"}])
    assert len(requests) == 3
    assert caught.value.candidate["exploration_phase"] == "phase_1"
