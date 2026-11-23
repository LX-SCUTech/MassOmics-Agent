"""Compilation preserves scientific invocation identities and figure ownership."""
from copy import deepcopy
import json

import pytest

from plan.schema import PlanDocument
from plan.validate_tools import compile_semantic_plan
from src.plot_contract import visualization_method_identity_errors


def _stat(number, parameters, *, tool="SIMCA", source="normalized", phase="analysis"):
    return {"step_number": number, "stage": "statistical_analysis", "phase": phase,
            "description": "Explicit statistical invocation", "tools": [tool],
            "input_filename": source, "output_filename": f"stats_{number}",
            "tool_parameters": {tool: parameters}}


def test_two_models_keep_distinct_sources_after_normalization_and_recompile():
    source = {"steps": [{"step_number": 1, "stage": "matrix_normalization",
                         "tools": ["Internal-standard ratio"], "input_filename": "matrix",
                         "output_filename": "normalized", "phase": "analysis"},
                        _stat(2, {"model_type": "plsda", "ortho_components": 0, "pred_components": 2}),
                        _stat(3, {"model_type": "oplsda", "ortho_components": 1, "pred_components": 1})],
              "visualizations": [{"name": "PLS-DA scores", "chart_type": "plsda", "source_step": 2},
                                 {"name": "OPLS-DA scores", "chart_type": "oplsda", "source_step": 3}],
              "plot_specs": [{"source_step": 2, "source_artifact": "stats_2"},
                             {"source_step": 3, "source_artifact": "stats_3"}]}
    before = deepcopy(source)
    result = compile_semantic_plan(source)
    assert len(result["steps"]) == 3
    assert [s["tool_parameters"]["SIMCA"]["model_type"] for s in result["steps"][1:]] == ["plsda", "oplsda"]
    assert [p["source_step"] for p in result["visualizations"]] == [2, 3]
    assert [p["source_artifact"] for p in result["plot_specs"]] == ["stats_2", "stats_3"]
    assert visualization_method_identity_errors(result) == []
    assert compile_semantic_plan(result) == result
    assert source == before


@pytest.mark.parametrize("first,second", [
    ({"scale_method": "pareto"}, {"scale_method": "auto"}),
    ({"transform_method": "none"}, {"transform_method": "log10"}),
    ({"test_method": "welch_t"}, {"test_method": "mannwhitney_u"}),
    ({"group_mapping": {"A": "X"}}, {"group_mapping": {"B": "X"}}),
    ({"pvalue_threshold": 0.05}, {"pvalue_threshold": 0.01}),
    ({"model_type": "plsda"}, {"model_type": "plsda"}),
])
def test_independent_registered_calls_never_overwrite_each_other(first, second):
    source = {"steps": [_stat(1, first), _stat(2, second, tool="statistical_analysis_simca")]}
    result = compile_semantic_plan(source)
    assert len(result["steps"]) == 2
    for step, expected in zip(result["steps"], (first, second)):
        assert step["tools"] == ["SIMCA"]
        assert step["tool_parameters"]["SIMCA"] == expected
    assert compile_semantic_plan(result) == result


def test_distinct_real_inputs_and_phases_remain_distinct():
    source = {"steps": [_stat(1, {}, source="cohort_a"), _stat(2, {}, source="cohort_b"),
                        _stat(3, {}, source="cohort_b", phase="validation")]}
    result = compile_semantic_plan(source)
    assert [s["input_filename"] for s in result["steps"]] == ["cohort_a", "cohort_b", "cohort_b"]
    assert [s["phase"] for s in result["steps"]] == ["analysis", "analysis", "validation"]


def test_compatible_method_descriptors_still_fuse_with_one_backend():
    source = {"steps": [_stat(1, {"model_type": "plsda", "ortho_components": 0}),
                        {"step_number": 2, "stage": "univariate_statistics", "phase": "analysis",
                         "tools": ["t_test", "benjamini_hochberg_fdr"], "description": "Welch t-test and FDR",
                         "input_filename": "stats_1", "output_filename": "results"}]}
    result = compile_semantic_plan(source)
    assert len(result["steps"]) == 1
    assert result["steps"][0]["tool_parameters"]["SIMCA"] == {
        "model_type": "plsda", "ortho_components": 0, "test_method": "welch_t", "use_fdr": True}
    assert compile_semantic_plan(result) == result


def test_comparison_parameters_are_scoped_to_their_backend():
    source = {"steps": [{**_stat(1, {"model_type": "plsda", "pred_components": 2}),
                         "tools": ["SIMCA", "scikit-learn"],
                         "tool_parameters": {"SIMCA": {"model_type": "plsda", "pred_components": 2},
                                             "scikit-learn": {"model_type": "rf", "n_estimators": 19}}}]}
    step = compile_semantic_plan(source)["steps"][0]
    assert step["tool_parameters"] == source["steps"][0]["tool_parameters"]
    assert step["mode"] == "comparison"


@pytest.mark.parametrize("tool,parameters", [
    ("SIMCA", {"model_type": "plsda", "ghost": 10}),
    ("SIMCA", {"ncomp_plsda": 2, "pred_components": 1}),
    ("SIMCA", {"ratio_pairs": ["A/B"]}),
    ("mixOmics", {"test_method": "explicitly_unsupported"}),
])
def test_explicit_invalid_parameters_survive_for_fail_closed_validation(tool, parameters):
    from plan.validate_tools import UnsupportedToolParameterError, to_mcp_plan
    compiled = compile_semantic_plan({"steps": [_stat(1, parameters, tool=tool)]})
    assert compiled["steps"][0]["tool_parameters"][tool] == parameters
    with pytest.raises(UnsupportedToolParameterError, match="未注册参数"):
        to_mcp_plan(compiled)


@pytest.mark.parametrize("failure", [
    {"type": "visualization_method_identity"},
    {"type": "figure_input_contract", "tool": "scientific_figure_dependencies"},
    {"type": "figure_applicability_conflict", "tool": "scientific_figure_dependencies"},
    {"tool": "plot_specs", "note": "source_step does not exist"},
])
def test_figure_contracts_use_full_plan_revision(monkeypatch, failure):
    from plan import validate_tools as module
    document = PlanDocument(goal="Compare", steps=[_stat(1, {"model_type": "plsda"})])
    payload = json.loads(document.to_json())
    calls = []

    class Planner:
        def generate(self, *a, **kw): return document
        def repair_compiled_contracts(self, *a, **kw):
            pytest.fail("steps-only repair cannot repair figure source or identity")
        def revise(self, plan, feedback, **kw):
            calls.append(("revise", feedback))
            return plan
        def reground(self, plan, *a, **kw): return plan

    outcomes = iter([(payload, None, [failure]), (payload, payload, [])])
    monkeypatch.setattr(module, "validate_catalog_runtime", lambda: {})
    monkeypatch.setattr(module, "_prepare_candidate", lambda *a: next(outcomes))
    monkeypatch.setattr(module, "validate_plan", lambda *a, **kw: [])
    module.plan_with_tool_check(Planner(), None, "goal", "matrix", "desc", max_rounds=1)
    assert len(calls) == 1
    assert failure.get("type", "plot_specs") in calls[0][1]


def test_explicit_wrong_figure_identity_is_still_rejected():
    plan = {"steps": [_stat(1, {"model_type": "oplsda"})],
            "visualizations": [{"name": "PLS-DA", "chart_type": "plsda", "source_step": 1}]}
    assert visualization_method_identity_errors(compile_semantic_plan(plan))[0]["type"] == "visualization_method_identity"


def test_description_inferred_capacity_cannot_conflict_with_explicit_capacity():
    step = _stat(1, {"model_type": "plsda", "pred_components": 1})
    step["description"] = "PLS-DA scores and VIP"
    result = compile_semantic_plan({"steps": [step]})
    assert result["steps"][0]["tool_parameters"]["SIMCA"] == {"model_type": "plsda", "pred_components": 1}


def test_registered_backend_cannot_acquire_another_backend_from_method_prose():
    step = _stat(1, {"model_type": "plsda"})
    step["description"] = "Explicit SIMCA fit; random forest is outside this invocation"
    result = compile_semantic_plan({"steps": [step]})["steps"][0]
    assert result["tools"] == ["SIMCA"]
    assert result["tool_parameters"] == {"SIMCA": {"model_type": "plsda"}}


def test_generate_binds_inspected_profile_to_exact_original_source_before_prompt(tmp_path):
    from types import SimpleNamespace
    from plan.planner import Planner

    class Captured(Exception):
        pass

    def capture(*args, **kwargs):
        raise Captured

    planner = object.__new__(Planner)
    planner.kb = SimpleNamespace(as_prompt_context=capture)
    source = tmp_path / "matrix.tsv"
    mapping = {"status": "declared", "matrix_schema": {"orientation": "feature_by_sample"},
               "source": str(tmp_path / "quantitative_matrix.schema.json")}
    with pytest.raises(Captured):
        planner.generate(str(source), "Actual matrix", "Compare groups", data_profile={
            "stage": "table", "kinds": ["table_quantitative_matrix"], "matrix_mapping": mapping})
    assert planner._source_bindings == {str(source.resolve()): {
        "artifact_types": ["quantitative_matrix"], "matrix_schema": mapping["source"]}}


def test_narrow_prompt_shows_selected_rejected_configuration_and_proposed_parameters(monkeypatch):
    from plan.planner import Planner
    from plan import type_repair

    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "kinds": ["table_quantitative_matrix"],
                             "biological_groups": ["A", "B"]}
    planner._source_bindings = {"/original/matrix": {"artifact_types": ["quantitative_matrix"]}}
    configured = {"model_type": "oplsda", "input_type": "feature_table", "pred_components": 2}
    proposed = {"model_type": "oplsda", "input_type": "quantitative_matrix", "pred_components": 2}
    plan = PlanDocument(goal="Real OPLS", steps=[_stat(1, configured, source="/original/matrix")])
    prompts = []
    entry = type_repair.find_entry("statistical_analysis", "SIMCA")

    def choose(steps, position, candidates, **kwargs):
        assert kwargs["source_bindings"] == planner._source_bindings
        return {"candidates": [{"tool": "SIMCA", "entry": entry, "params": proposed,
                                "requires_parameter_repair": True}], "rejected_reasons": []}

    class Captured(Exception):
        pass

    def capture(prompt, **kwargs):
        prompts.append(prompt)
        raise Captured

    monkeypatch.setattr(type_repair, "choose_tool", choose)
    monkeypatch.setattr(planner, "_chat_json", capture)
    with pytest.raises(Captured):
        planner.repair_compiled_contracts(plan, [{"type": "input_contract"}])
    row = json.loads(prompts[0].split("硬约束候选：", 1)[1].split("\n当前步骤：", 1)[0])["1"]
    assert row["feasible"][0]["proposed_parameters"] == proposed
    assert row["feasible"][0]["requires_parameter_repair"] is True
    assert row["feasible"][0]["capability_facts"]["explicit_parameters"] == proposed
    assert row["selected"][0]["parameters"] == configured
    assert row["selected"][0]["capability_facts"]["explicit_parameters"] == configured
    assert plan.steps[0].tool_parameters["SIMCA"] == configured
