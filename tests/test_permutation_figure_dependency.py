"""A promised permutation view requires an enabled statistical producer."""

import pytest

from agent_c.plan_adapter import normalize_massomics_plan
from plan.figure_requirements import validate_figure_dependencies


def _plan(count=None, tool="statistics_supervised_pls_da", kind="plsda"):
    params = {} if count is None else {"n_permutations": count}
    canonical = {"PLS-DA": "statistics_supervised_pls_da",
                 "OPLS-DA": "statistics_supervised_opls_da"}.get(tool, tool)
    return {"goal": "group differences", "steps": [{"step_number": 4, "stage": "statistical_analysis",
             "tools": [tool], "description": "statistics", "tool_parameters": {canonical: {"parameters": params}}}],
            "visualizations": [{"name": "OPLS-DA model" if kind.startswith("oplsda") else "PLS-DA model", "chart_type": kind, "source_step": 4,
                                "description": "需结合置换检验结果评估模型可靠性。"}]}


@pytest.mark.parametrize("count", [None, 0, -1, "invalid"])
def test_combined_request_requires_actual_permutation_computation(count):
    plan = _plan(count)
    errors = validate_figure_dependencies(plan)
    assert len(errors) == 1 and "n_permutations" in errors[0]["note"]
    figures = normalize_massomics_plan(plan)["required_visualization"]
    assert {f["plot_type"] for f in figures} == {"plsda", "plsda_permutation"}


@pytest.mark.parametrize("tool", ["statistics_supervised_pls_da", "PLS-DA",
                                 "statistics_supervised_opls_da", "OPLS-DA"])
def test_enabled_source_and_aliases_satisfy_contract(tool):
    kind = "oplsda" if tool in {"statistics_supervised_opls_da", "OPLS-DA"} else "plsda"
    plan = _plan(20, tool, kind=kind)
    plan["steps"][0]["selected_output_tool"] = tool
    assert validate_figure_dependencies(plan) == []
    params = next(iter(plan["steps"][0]["tool_parameters"].values()))
    params["parameters"]["n_permutations"] = 0
    assert any(error["type"] == "figure_input_contract" for error in validate_figure_dependencies(plan))


def test_current_model_requires_explicit_permutation_count():
    assert validate_figure_dependencies(_plan(tool="statistics_supervised_opls_da", kind="oplsda"))


def test_plain_scores_do_not_require_permutations():
    plan = _plan()
    plan["visualizations"][0]["description"] = "Sample separation"
    assert validate_figure_dependencies(plan) == []


def test_other_statistics_source_cannot_satisfy_requested_view():
    plan = _plan(20)
    plan["visualizations"][0]["source_step"] = 8
    assert validate_figure_dependencies(plan)


def test_explicit_permutation_kind_requires_enabled_source():
    plan = _plan(0, kind="plsda_permutation")
    plan["visualizations"][0]["description"] = ""
    assert validate_figure_dependencies(plan)
