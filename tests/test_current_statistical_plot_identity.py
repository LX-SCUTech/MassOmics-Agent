"""Current public model names preserve C method and companion PCA cohort contracts.

Plan/physical-producer fixtures exercise representation only; no R model runs.
"""
from copy import deepcopy

import pytest

from agent_c.plan_parser import parse_plan
from src.plot_contract import (
    normalize_visualization_method_identities,
    pca_sample_scope_errors,
    visualization_method_identity_errors,
)

TOOLS = {"plsda": "statistics_supervised_pls_da", "oplsda": "statistics_supervised_opls_da"}


def _plan(model, *, scope="sample", view="permutation"):
    tool = TOOLS[model]
    return {
        "goal": "Inspect the explicitly selected model",
        "steps": [{
            "step_number": 1, "stage": "statistical_analysis", "tools": [tool],
            "input_filename": "features", "output_filename": "statistics",
            "tool_parameters": {tool: {"parameters": {"pca_sample_scope": scope}}},
        }],
        "visualizations": [{
            "source_step": 1, "chart_type": "scatter",
            "name": "置换检验图" if view == "permutation" else "监督模型得分图",
        }],
    }


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
@pytest.mark.parametrize("view", ["score", "permutation"])
def test_current_model_identity_survives_normalizer_and_c_parser(model, view):
    plan = _plan(model, view=view)
    before = deepcopy(plan)
    expected = model + ("_permutation" if view == "permutation" else "")
    normalized = normalize_visualization_method_identities(plan)
    assert normalized["visualizations"][0]["chart_type"] == expected
    assert [item["plot_type"] for item in parse_plan(plan)["required_visualization"]] == [expected]
    assert plan == before


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_current_fixed_model_rejects_contradictory_figure_identity(model):
    plan = _plan(model)
    other = "OPLS-DA" if model == "plsda" else "PLS-DA"
    plan["visualizations"][0].update(name=other, chart_type=other)
    assert visualization_method_identity_errors(plan)
    with pytest.raises(ValueError, match="身份矛盾"):
        normalize_visualization_method_identities(plan)


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_selected_current_producer_is_the_method_source(model):
    plan = _plan(model)
    step = plan["steps"][0]
    step.update(tools=list(TOOLS.values()), mode="comparison", selected_output_tool=TOOLS[model])
    assert normalize_visualization_method_identities(plan)["visualizations"][0]["chart_type"] == model + "_permutation"


def test_multiple_unselected_models_do_not_manufacture_one_identity():
    plan = _plan("plsda")
    plan["steps"][0].update(tools=list(TOOLS.values()), mode="comparison")
    assert normalize_visualization_method_identities(plan)["visualizations"][0]["chart_type"] == "scatter"


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_current_declared_identity_cannot_be_overridden_by_physical_audit(model):
    plan = _plan(model, view="score")
    actual = "oplsda" if model == "plsda" else "plsda"
    facts = [{"producer_dir": "/synthetic-producer", "status": "observed", "methods": [actual],
              "manifest_authoritative": True, "bindings": [{"source_step": 1}]}]
    assert visualization_method_identity_errors(plan, producer_facts=facts)
    with pytest.raises(ValueError, match="身份矛盾"):
        normalize_visualization_method_identities(plan, producer_facts=facts)


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_current_companion_pca_scope_uses_nested_real_parameter(model):
    plan = _plan(model)
    plan["visualizations"] = [{"source_step": 1, "name": "PCA", "chart_type": "pca",
                               "description": "PCA including QC"}]
    assert pca_sample_scope_errors(plan)
    with pytest.raises(ValueError, match="sample scope"):
        normalize_visualization_method_identities(plan)
    plan["steps"][0]["tool_parameters"][TOOLS[model]]["parameters"]["pca_sample_scope"] = "sample_qc"
    assert not pca_sample_scope_errors(plan)
    assert parse_plan(plan)["required_visualization"][0]["plot_config_hint"]["pca_sample_scope"] == "sample_qc"
    plan["visualizations"][0]["description"] = "QC-only PCA"
    assert pca_sample_scope_errors(plan)


def _permutation_dependency_plan(tool, params, *, selected=None, tools=None, source_step=3, step_numbers=(3,)):
    tools = list(tools or [tool])
    steps = []
    for index, number in enumerate(step_numbers):
        step = {
            "step_number": number, "stage": "statistical_analysis", "tools": tools,
            "input_filename": f"features_{number}", "output_filename": f"statistics_{number}",
            "tool_parameters": {name: {"input_dir": f"/synthetic/in_{number}",
                                       "output_dir": f"/synthetic/out_{number}",
                                       "parameters": dict(params)} for name in tools},
        }
        if index == 0 and selected:
            step.update(mode="comparison", selected_output_tool=selected)
        steps.append(step)
    model = "oplsda" if "opls" in tool else "plsda"
    return {
        "goal": "Real supervised permutation view",
        "steps": steps,
        "figure_requirements": [{
            "source_step": source_step, "chart_type": f"{model}_permutation",
            "name": "Model permutation test", "applicability": "applicable",
        }],
    }


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_current_nested_permutation_count_satisfies_dependency(model):
    from plan.figure_requirements import _permutation_dependency_errors

    tool = TOOLS[model]
    plan = _permutation_dependency_plan(tool, {"pred_components": 3, "n_permutations": 200})
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]) == []


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
@pytest.mark.parametrize("value", [0, -5, 2.5, "200", True, None])
def test_current_nested_permutation_count_rejects_non_positive_integer(model, value):
    from plan.figure_requirements import _permutation_dependency_errors

    tool = TOOLS[model]
    plan = _permutation_dependency_plan(tool, {"pred_components": 3, "n_permutations": value})
    errors = _permutation_dependency_errors(plan, plan["figure_requirements"])
    assert [error["step"] for error in errors] == [3]
    assert errors[0]["type"] == "figure_input_contract"


def test_current_nested_permutation_must_not_be_assumed_when_absent():
    from plan.figure_requirements import _permutation_dependency_errors

    tool = TOOLS["plsda"]
    plan = _permutation_dependency_plan(tool, {"pred_components": 3})
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]), "Absent count cannot be assumed."
    # A flat top-level value is not the current public nested parameter.
    flat = _permutation_dependency_plan(tool, {"pred_components": 3})
    flat["steps"][0]["tool_parameters"][tool]["n_permutations"] = 200
    assert _permutation_dependency_errors(flat, flat["figure_requirements"])


def test_current_dependency_keeps_source_step_selection():
    from plan.figure_requirements import _permutation_dependency_errors

    tool = TOOLS["plsda"]
    plan = _permutation_dependency_plan(tool, {"n_permutations": 200}, step_numbers=(3, 4))
    plan["steps"][1]["tool_parameters"][tool]["parameters"]["n_permutations"] = 0
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]) == []
    plan["figure_requirements"][0]["source_step"] = 4
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]), "Different source still rejected."
    plan["figure_requirements"][0]["source_step"] = 0
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]), "Ambiguous sources still rejected."


def test_current_dependency_honours_selected_output_tool_and_rejects_ambiguity():
    from plan.figure_requirements import _permutation_dependency_errors

    pls, opls = TOOLS["plsda"], TOOLS["oplsda"]
    plan = _permutation_dependency_plan(pls, {"n_permutations": 0}, tools=[pls, opls], selected=pls)
    plan["steps"][0]["tool_parameters"][opls]["parameters"]["n_permutations"] = 200
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]), "Unselected model is not the source."
    plan["steps"][0]["tool_parameters"][pls]["parameters"]["n_permutations"] = 200
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]) == []
    plan["steps"][0].pop("selected_output_tool")
    assert _permutation_dependency_errors(plan, plan["figure_requirements"]), "Two producers are ambiguous."


@pytest.mark.parametrize("value,enabled", [(200, True), (True, True), (2.0, True), (0, False), (2.5, False)])
def test_retired_entry_keeps_original_float_semantics(value, enabled):
    from plan.figure_requirements import _permutation_dependency_errors

    tool = "statistical_analysis_mixomics"
    plan = _permutation_dependency_plan(tool, {"n_permutations": value})
    plan["steps"][0]["tool_parameters"][tool] = {"n_permutations": value}
    plan["figure_requirements"][0]["chart_type"] = "plsda_permutation"
    errors = _permutation_dependency_errors(plan, plan["figure_requirements"])
    assert (errors == []) is enabled, "Legacy float(True)=1 acceptance must be unchanged."


def test_standalone_matrix_pca_has_no_invented_companion_scope():
    plan = _plan("plsda")
    plan["steps"][0].update(tools=["statistics_unsupervised_pca"],
                            tool_parameters={"statistics_unsupervised_pca": {"view": "scaled", "scale": "none"}})
    plan["visualizations"] = [{"source_step": 1, "name": "PCA", "chart_type": "pca",
                               "description": "PCA including QC"}]
    assert not pca_sample_scope_errors(plan), "Matrix-only PCA cohort needs actual row/role evidence."


@pytest.mark.parametrize('model', ['plsda', 'oplsda'])
@pytest.mark.parametrize('selection,source_file', [
    ('joint', 'heatmap_differential_matrix.csv'),
    ('vip', 'heatmap_top_vip_matrix.csv'),
])
def test_current_supervised_heatmap_request_has_real_source_and_complete_roles(model, selection, source_file):
    from src.plot_contract import compile_registered_plot_specs
    plan = _plan(model)
    plan['visualizations'] = [{'source_step': 1, 'name': 'Heatmap', 'chart_type': 'heatmap',
        'plot_config_hint': {'selection': selection}}]
    before = deepcopy(plan)
    specs = compile_registered_plot_specs(plan)['plot_specs']
    assert len(specs) == 1
    assert specs[0]['chart_type'] == 'heatmap'
    assert specs[0]['source_file'] == source_file
    assert specs[0]['field_mapping'] == {'row': 'feature_id', 'column': 'sample', 'value': 'intensity'}
    assert specs[0]['source_step'] == 1 and specs[0]['source_artifact'] == 'statistics'
    assert plan == before


@pytest.mark.parametrize('model', ['plsda', 'oplsda'])
def test_current_supervised_templates_do_not_invent_unrequested_legacy_plots(model):
    from src.plot_contract import compile_registered_plot_specs
    plan = _plan(model)
    plan['visualizations'] = []
    assert compile_registered_plot_specs(plan)['plot_specs'] == []
