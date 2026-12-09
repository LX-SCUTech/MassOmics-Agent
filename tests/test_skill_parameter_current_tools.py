"""Skill parameter injection follows the current B frontdoor schemas."""
from web_frontend.backend.agent_b.skill_param_inject import apply_skill_parameters
from src.tool_catalog import load_tool_catalog
from copy import deepcopy
import pytest


def test_current_supervised_and_xcms_use_nested_parameters():
    plan = {"goal": "VIP>1.5; UV-scaling; n_permutations=300; ppm=8", "steps": [
        {"step_number": 1, "tools": ["ms_preprocessing_xcms"],
         "tool_parameters": {"ms_preprocessing_xcms": {"parameters": {"ppm": 12}}}},
        {"step_number": 2, "tools": ["statistics_supervised_pls_da"]},
        {"step_number": 3, "tools": ["statistics_supervised_opls_da"]},
    ]}
    apply_skill_parameters(plan, load_tool_catalog())
    xcms = plan["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]
    assert xcms == {"parameters": {"ppm": 12}}
    for step in plan["steps"][1:]:
        assert step["tool_parameters"][step["tools"][0]] == {"parameters": {
            "vip_threshold": 1.5, "scale_method": "autoscale", "n_permutations": 300}}
    assert [item["step"] for item in plan["_injected_skill_parameters"]["applied"]] == [2, 3]


def test_current_pls_preserves_explicit_user_capacity_and_vip_operator():
    from plan.validate_tools import _explicit_statistical_request_errors

    tool = "statistics_supervised_pls_da"
    plan = {"method_trace": {"input_provenance": [{"kind": "user_input",
        "text": "固定4个预测成分，200次置换，VIP>1.2"}]}, "steps": [{
        "step_number": 1, "stage": "statistical_analysis", "tools": [tool],
        "tool_parameters": {tool: {"parameters": {"pred_components": 2,
            "n_permutations": 100, "vip_threshold": 1.0, "vip_strict": False}}},
    }]}
    original = deepcopy(plan)
    assert {row["parameter"] for row in _explicit_statistical_request_errors(plan)} == {
        "pred_components", "n_permutations", "vip_threshold", "vip_strict"}
    assert plan == original
    parameters = plan["steps"][0]["tool_parameters"][tool]["parameters"]
    parameters.update(pred_components=4, n_permutations=200, vip_threshold=1.2, vip_strict=True)
    assert _explicit_statistical_request_errors(plan) == []
    parameters["vip_strict"] = False
    assert [row["parameter"] for row in _explicit_statistical_request_errors(plan)] == ["vip_strict"]


@pytest.mark.parametrize("tool", ["statistics_supervised_pls_da", "statistics_supervised_opls_da"])
def test_current_supervised_vip_prose_matches_executable_operator(tool):
    from plan.validate_tools import _scientific_operation_errors

    parameters = {"vip_threshold": 1.7, "vip_strict": False, "use_fc_threshold": False}
    step = {"step_number": 1, "stage": "statistical_analysis", "tools": [tool],
            "description": "采用VIP>1.7筛选特征",
            "tool_parameters": {tool: {"parameters": parameters}}}
    plan = {"steps": [step]}
    original = deepcopy(plan)
    assert [row["parameter"] for row in _scientific_operation_errors(plan)] == ["vip_strict"]
    assert plan == original
    parameters["vip_strict"] = True
    assert _scientific_operation_errors(plan) == []
