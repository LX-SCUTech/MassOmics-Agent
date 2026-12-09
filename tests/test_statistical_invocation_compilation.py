"""Compilation preserves scientific invocation identities and figure ownership.

Current identities: supervised models are selected by the registered public
tool name (``statistics_supervised_pls_da`` / ``statistics_supervised_opls_da``)
and their scientific parameters live in the nested ``parameters`` object.
``model_type`` is not a switch for these entries.
"""
from copy import deepcopy
import json

import pytest

from plan.schema import PlanDocument
from plan.validate_tools import compile_semantic_plan
from src.plot_contract import visualization_method_identity_errors

PLS = "statistics_supervised_pls_da"
OPLS = "statistics_supervised_opls_da"
PREPROCESSING = "pre_statistics_qc_pipeline"

def _stat(number, parameters, *, tool=PLS, source="normalized", phase="analysis"):
    """One explicit supervised invocation.

    ``parameters`` is the scientific request. Current public entries carry it
    inside ``parameters`` and are keyed by their registered MCP name.
    """
    return {"step_number": number, "stage": "statistical_analysis", "phase": phase,
            "description": "Explicit statistical invocation", "tools": [tool],
            "input_filename": source, "output_filename": f"stats_{number}",
            "tool_parameters": {tool: {"parameters": parameters}}}


def test_two_models_keep_distinct_sources_after_normalization_and_recompile():
    normalized = {"step_number": 1, "stage": "statistical_analysis",
                  "phase": "analysis", "description": "Fixed QC preprocessing pipeline",
                  "input_filename": "matrix", "output_filename": "normalized",
                  "tools": [PREPROCESSING]}
    pls_parameters = {"contrast_id": "A_vs_B", "pred_components": 2}
    opls_parameters = {"contrast_id": "A_vs_B", "ortho_components": 1,
                       "pred_components": 1, "use_fc_threshold": False}
    source = {"steps": [normalized,
                        _stat(2, pls_parameters),
                        _stat(3, opls_parameters, tool=OPLS)],
              "visualizations": [{"name": "PLS-DA scores", "chart_type": "plsda", "source_step": 2},
                                 {"name": "OPLS-DA scores", "chart_type": "oplsda", "source_step": 3}],
              "plot_specs": [{"source_step": 2, "source_artifact": "stats_2"},
                             {"source_step": 3, "source_artifact": "stats_3"}]}
    before = deepcopy(source)
    result = compile_semantic_plan(source)
    assert len(result["steps"]) == 3
    assert result["steps"][0]["tools"] == [PREPROCESSING]
    assert result["steps"][0]["output_filename"] == "normalized"
    assert [s["tools"] for s in result["steps"][1:]] == [[PLS], [OPLS]]
    assert [s["tool_parameters"] for s in result["steps"][1:]] == [
        {PLS: {"parameters": pls_parameters}},
        {OPLS: {"parameters": opls_parameters}},
    ]
    assert [s["input_filename"] for s in result["steps"][1:]] == ["normalized", "normalized"]
    assert [p["source_step"] for p in result["visualizations"]] == [2, 3]
    assert [p["source_artifact"] for p in result["plot_specs"]] == ["stats_2", "stats_3"]
    assert visualization_method_identity_errors(result) == []
    assert compile_semantic_plan(result) == result
    assert source == before


@pytest.mark.parametrize("first,second", [
    ({"scale_method": "pareto"}, {"scale_method": "autoscale"}),
    ({"transform_method": "none"}, {"transform_method": "log10"}),
    ({"test_method": "welch_t"}, {"test_method": "mannwhitney_u"}),
    ({"group_mapping": {"A": "X"}}, {"group_mapping": {"B": "X"}}),
    ({"pvalue_threshold": 0.05}, {"pvalue_threshold": 0.01}),
    ({"pred_components": 1}, {"pred_components": 3}),
])
def test_independent_registered_calls_never_overwrite_each_other(first, second):
    source = {"steps": [_stat(1, first), _stat(2, second)]}
    before = deepcopy(source)
    result = compile_semantic_plan(source)
    assert len(result["steps"]) == 2
    assert [s["tools"] for s in result["steps"]] == [[PLS], [PLS]]
    assert [s["tool_parameters"] for s in result["steps"]] == [
        {PLS: {"parameters": first}}, {PLS: {"parameters": second}}]
    assert [s["output_filename"] for s in result["steps"]] == ["stats_1", "stats_2"]
    assert compile_semantic_plan(result) == result
    # Every explicit call keeps its own parameters; nothing is folded together.
    assert before == source


def test_legacy_semantic_name_compiles_to_current_identity_without_backend_switch():
    pls = _stat(1, {"contrast_id": "A_vs_B", "pred_components": 2}, tool="PLS-DA")
    opls = _stat(2, {"contrast_id": "A_vs_B", "ortho_components": 1, "use_fc_threshold": False},
                 tool="OPLS-DA")
    result = compile_semantic_plan({"steps": [pls, opls]})
    assert [s["tools"] for s in result["steps"]] == [[PLS], [OPLS]]
    assert result["steps"][0]["tool_parameters"] == {
        PLS: {"parameters": {"contrast_id": "A_vs_B", "pred_components": 2}}}
    assert result["steps"][1]["tool_parameters"] == {
        OPLS: {"parameters": {"contrast_id": "A_vs_B", "ortho_components": 1,
                              "use_fc_threshold": False}}}
    assert all("model_type" not in s["tool_parameters"][s["tools"][0]]
               for s in result["steps"])
    assert compile_semantic_plan(result) == result


def test_distinct_real_inputs_and_phases_remain_distinct():
    source = {"steps": [_stat(1, {"contrast_id": "A_vs_B"}, source="cohort_a"),
                        _stat(2, {"contrast_id": "A_vs_B"}, source="cohort_b"),
                        _stat(3, {"contrast_id": "A_vs_B"}, source="cohort_b",
                              phase="validation")]}
    result = compile_semantic_plan(source)
    assert [s["input_filename"] for s in result["steps"]] == ["cohort_a", "cohort_b", "cohort_b"]
    assert [s["phase"] for s in result["steps"]] == ["analysis", "analysis", "validation"]
    assert [s["output_filename"] for s in result["steps"]] == ["stats_1", "stats_2", "stats_3"]
    assert compile_semantic_plan(result) == result


def test_compatible_method_descriptors_still_fuse_with_one_backend():
    step = _stat(1, {"contrast_id": "A_vs_B", "pred_components": 2})
    step["description"] = "PLS-DA scores; Welch t-test and Benjamini-Hochberg FDR"
    result = compile_semantic_plan({"steps": [step]})
    assert len(result["steps"]) == 1
    assert result["steps"][0]["tools"] == [PLS]
    # The univariate descriptor is folded into the same registered invocation;
    # no second backend or model identity is invented.
    assert result["steps"][0]["tool_parameters"] == {
        PLS: {"parameters": {"contrast_id": "A_vs_B", "pred_components": 2,
                             "test_method": "welch_t", "use_fdr": True}}}
    assert compile_semantic_plan(result) == result


def test_comparison_parameters_are_scoped_to_their_backend():
    # Both backends share the same parameter *names* (pvalue_threshold), so the
    # check is that each keeps its own *value* and neither block absorbs the
    # other backend's keys. pred_components is deliberately not used as an
    # "OPLS-only" marker: it is accepted by both current entries.
    pls = {"parameters": {"contrast_id": "A_vs_B", "pred_components": 2,
                          "pvalue_threshold": 0.05}}
    opls = {"parameters": {"contrast_id": "A_vs_B", "ortho_components": 1,
                           "pvalue_threshold": 0.01, "use_fc_threshold": False}}
    # The comparison lives between two supervised model identities, so the
    # backend-scoping is about the current PLS-DA and OPLS-DA entries.
    step = {**_stat(1, {}, tool=PLS),
            "tools": [PLS, OPLS], "mode": "comparison",
            "selected_output_tool": PLS,
            "tool_parameters": {PLS: deepcopy(pls), OPLS: deepcopy(opls)}}
    source = {"steps": [step]}
    before = deepcopy(source)
    result = compile_semantic_plan(source)["steps"][0]
    assert result["mode"] == "comparison"
    assert result["tools"] == [PLS, OPLS]
    # Each backend keeps exactly its own parameters: nothing is relocated into
    # or merged out of the other block, even for same-named parameters.
    assert result["tool_parameters"] == {PLS: deepcopy(pls), OPLS: deepcopy(opls)}
    assert source == before
    # Explicit values are preserved per backend, not collapsed to one value.
    pls_nested = result["tool_parameters"][PLS]["parameters"]
    opls_nested = result["tool_parameters"][OPLS]["parameters"]
    assert pls_nested["pvalue_threshold"] == 0.05
    assert opls_nested["pvalue_threshold"] == 0.01
    assert pls_nested["pred_components"] == 2
    # Backend-specific keys stay on their own backend.
    assert "ortho_components" not in pls_nested
    assert "use_fc_threshold" not in pls_nested
    assert "pred_components" not in opls_nested
    assert compile_semantic_plan({"steps": [result]})["steps"][0] == result


def test_legacy_model_type_cannot_switch_current_tool_identity():
    # A legacy flat "model_type" is not an identity switch for the current
    # entries: whatever the compiler does with the key, the selected tool must
    # stay the one the caller named.
    step = _stat(1, {}, tool=OPLS)
    step["tool_parameters"][OPLS] = {"contrast_id": "A_vs_B",
                                     "ortho_components": 1, "model_type": "plsda"}
    before = deepcopy(step)
    result = compile_semantic_plan({"steps": [step]})["steps"][0]
    assert step == before
    # Identity follows the tool name, not the stray value.
    assert result["tools"] == [OPLS]
    assert set(result["tool_parameters"]) == {OPLS}
    # The contradictory request is not deleted: it is still present for
    # fail-closed validation, wherever the compiler placed it. No position is
    # asserted here because the compiler relocates registered stat keys.
    dumped = json.dumps(result["tool_parameters"], sort_keys=True)
    assert '"model_type": "plsda"' in dumped
    # The graph following the real tool name rejects a PLS-DA figure.
    assert visualization_method_identity_errors(
        {"steps": [result],
         "visualizations": [{"name": "PLS-DA", "chart_type": "plsda", "source_step": 1}]}
    )[0]["type"] == "visualization_method_identity"


@pytest.mark.parametrize("tool", [PLS, OPLS])
def test_model_type_is_rejected_for_current_entries(tool):
    # The shared validator reports model_type as a forbidden scientific
    # parameter for the current public entries (identity is the tool name).
    from plan.validate_tools import validate_mcp_plan
    nested = {"contrast_id": "A_vs_B", "model_type": "plsda",
              "ortho_components": 1, "use_fc_threshold": False}
    compiled = compile_semantic_plan({"steps": [_stat(1, nested, tool=tool)]})
    assert compiled["steps"][0]["tools"] == [tool]
    report = validate_mcp_plan(compiled)
    assert any(row.get("type") == "statistical_parameter_contract"
               and "model_type" in str(row.get("note", "")) for row in report), report


@pytest.mark.parametrize("tool", [PLS, OPLS])
def test_explicit_invalid_parameters_survive_for_fail_closed_validation(tool):
    from plan.validate_tools import to_mcp_plan, validate_mcp_plan
    parameters = {"contrast_id": "A_vs_B", "ghost": 10}
    source = {"steps": [_stat(1, parameters, tool=tool)]}
    before = deepcopy(source)
    compiled = compile_semantic_plan(source)
    # The real compiler keeps the illegal nested name: no deletion, rename or
    # relocation while compiling.
    assert compiled["steps"][0]["tools"] == [tool]
    assert compiled["steps"][0]["tool_parameters"] == {tool: {"parameters": parameters}}
    assert source == before
    assert compile_semantic_plan(compiled) == compiled

    # to_mcp_plan only validates the top-level shape (tools, the executor-bound
    # input_dir/output_dir/metadata_csv keys and their domains); the scientific
    # ``parameters`` object is passed through unchanged. It must therefore keep
    # the illegal nested name verbatim rather than reject or sanitize it.
    converted = to_mcp_plan(compiled)
    assert converted["steps"][0]["tools"] == [tool]
    assert converted["steps"][0]["tool_parameters"] == {tool: {"parameters": parameters}}

    # The adapters accept **parameters, then enforce FORWARDED_PARAMETERS.
    # Planning must apply that actual finite contract before execution.
    report = validate_mcp_plan(compiled)
    issues = [row for row in report
              if row.get("tool") == tool
              and "unaccepted nested producer parameters" in str(row.get("note", ""))]
    assert issues, report
    rejections = [row for row in issues if "ghost" in str(row["note"])]
    assert rejections, issues
    row = rejections[0]
    # Assert the real shape of the row rather than invented values: the error
    # belongs to step 1 and this tool, is a fail-closed error row, and carries
    # the exact field list plus the contract's accepted parameters.
    assert row["step"] == 1
    assert row["status"] == "error"
    assert row.get("type"), row
    assert "'ghost'" in str(row["note"])
    assert "allowed=" in str(row["note"])


@pytest.mark.parametrize("tool,parameters", [
    (PLS, {"contrast_id": "A_vs_B", "test_method": "explicitly_unsupported"}),
    (OPLS, {"contrast_id": "A_vs_B", "use_fc_threshold": False,
            "test_method": "explicitly_unsupported"}),
])
def test_registered_enum_values_fail_closed_without_rewriting(tool, parameters):
    from plan.validate_tools import to_mcp_plan, validate_mcp_plan
    source = {"steps": [_stat(1, parameters, tool=tool)]}
    before = deepcopy(source)
    compiled = compile_semantic_plan(source)
    # Neither the illegal value nor its nested location is rewritten.
    assert compiled["steps"][0]["tool_parameters"] == {tool: {"parameters": parameters}}
    assert source == before
    # The model identity stays bound to the tool name.
    assert visualization_method_identity_errors(compiled) == []
    # Only the top-level keys are checked here; the nested enum value survives.
    converted = to_mcp_plan(compiled)
    assert converted["steps"][0]["tool_parameters"] == {tool: {"parameters": parameters}}

    # validate_mcp_plan routes scientific enums through statistical_capability_issues
    # (_SIMCA["test_methods"]), so this is the entry that must fail closed while
    # naming the field and the concrete rejected value.
    report = validate_mcp_plan(compiled)
    issues = [row for row in report
              if row.get("type") == "statistical_parameter_contract"
              and row.get("parameter") == "test_method" and row.get("tool") == tool]
    assert issues, report
    assert any("test_method='explicitly_unsupported'" in str(row.get("note", ""))
               and "welch_t" in str(row.get("note", "")) for row in issues), issues


@pytest.mark.parametrize("failure", [
    {"type": "visualization_method_identity"},
    {"type": "figure_input_contract", "tool": "scientific_figure_dependencies"},
    {"type": "figure_applicability_conflict", "tool": "scientific_figure_dependencies"},
    {"tool": "plot_specs", "note": "source_step does not exist"},
])
def test_figure_contracts_use_full_plan_revision(monkeypatch, failure):
    from plan import validate_tools as module
    document = PlanDocument(goal="Compare", steps=[_stat(1, {"contrast_id": "A_vs_B"})])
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
    plan = {"steps": [_stat(1, {"contrast_id": "A_vs_B", "ortho_components": 1,
                                "use_fc_threshold": False}, tool=OPLS)],
            "visualizations": [{"name": "PLS-DA", "chart_type": "plsda", "source_step": 1}]}
    assert visualization_method_identity_errors(compile_semantic_plan(plan))[0]["type"] == "visualization_method_identity"


def test_description_inferred_capacity_cannot_conflict_with_explicit_capacity():
    step = _stat(1, {"contrast_id": "A_vs_B", "pred_components": 1})
    step["description"] = "PLS-DA scores and VIP"
    result = compile_semantic_plan({"steps": [step]})
    assert result["steps"][0]["tool_parameters"] == {
        PLS: {"parameters": {"contrast_id": "A_vs_B", "pred_components": 1}}}


def test_registered_backend_cannot_acquire_another_backend_from_method_prose():
    step = _stat(1, {"contrast_id": "A_vs_B"})
    step["description"] = "Explicit PLS-DA fit; random forest is outside this invocation"
    result = compile_semantic_plan({"steps": [step]})["steps"][0]
    assert result["tools"] == [PLS]
    assert result["tool_parameters"] == {PLS: {"parameters": {"contrast_id": "A_vs_B"}}}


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
    configured = {"parameters": {"contrast_id": "A_vs_B", "input_type": "feature_table",
                                 "pred_components": 2}}
    proposed = {"parameters": {"contrast_id": "A_vs_B", "input_type": "quantitative_matrix",
                               "pred_components": 2}}
    plan = PlanDocument(goal="Real PLS", steps=[_stat(1, {}, tool=PLS, source="/original/matrix")])
    plan.steps[0].tool_parameters = {PLS: deepcopy(configured)}
    prompts = []
    entry = type_repair.find_entry("statistical_analysis", PLS)

    def choose(steps, position, candidates, **kwargs):
        assert kwargs["source_bindings"] == planner._source_bindings
        return {"candidates": [{"tool": PLS, "entry": entry, "params": proposed,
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
    # ``proposed_parameters`` is the full MCP request (parameters wrapper).
    # ``capability_facts.explicit_parameters`` is the *unwrapped* scientific
    # parameter object used by Planner._tool_capability_facts, so it must match
    # the nested block, not the wrapped dict.
    assert row["feasible"][0]["capability_facts"]["explicit_parameters"] == proposed["parameters"]
    assert row["selected"][0]["parameters"] == configured
    assert row["selected"][0]["capability_facts"]["explicit_parameters"] == configured["parameters"]
    # The configured state keeps the complete wrapper in the plan itself.
    assert plan.steps[0].tool_parameters[PLS] == configured
    assert {"parameters"} == set(plan.steps[0].tool_parameters[PLS])
