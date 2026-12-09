"""A generic permutation request must never manufacture a supervised method."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from agent_c.plan_parser import parse_plan
from agent_c.figure_pipeline import match_figures, supervised_producer_facts
from agent_c.results_inventory import inventory_results
from src.plot_contract import normalize_visualization_method_identities


# The explicit models are the current catalog tools; the retired shared
# statistical_analysis_simca name is no longer a current auto producer.
_CURRENT_TOOLS = {
    "oplsda": "statistics_supervised_opls_da",
    "plsda": "statistics_supervised_pls_da",
}
_AUTO_TOOL = "statistical_analysis_simca"


def _plan(model):
    """Explicit models use their own current tool; auto keeps the legacy/method-unknown boundary.

    The legacy statistical_analysis_simca tool is only kept for the unresolved
    ``auto`` case: that request must stay method-unknown instead of inventing a
    current public auto capability.
    """
    if model in _CURRENT_TOOLS:
        tool = _CURRENT_TOOLS[model]
        return {"goal": "Inspect the declared supervised model", "steps": [{
            "step_number": 2, "stage": "statistical_analysis",
            "tools": [tool], "output_filename": "statistics",
            "tool_parameters": {tool: {"parameters": {"n_permutations": 100}}}}],
            "visualizations": [{"name": "置换检验图", "chart_type": "scatter", "source_step": 2,
                                "description": "展示实际模型的置换结果。"}]}
    assert model == "auto"
    return {"goal": "Inspect the declared supervised model", "steps": [{
        "step_number": 2, "stage": "statistical_analysis",
        "tools": [_AUTO_TOOL], "output_filename": "statistics",
        "tool_parameters": {_AUTO_TOOL: {
            "model_type": model, "n_permutations": 100}}}],
        "visualizations": [{"name": "置换检验图", "chart_type": "scatter", "source_step": 2,
                            "description": "展示实际模型的置换结果。"}]}


@pytest.mark.parametrize("model", ["oplsda", "plsda"])
def test_pure_generic_permutation_uses_unique_declared_source_before_legacy_alias(model):
    plan = _plan(model)
    before = deepcopy(plan)
    resolved = normalize_visualization_method_identities(plan)
    assert resolved["visualizations"][0]["chart_type"] == f"{model}_permutation"
    parsed = parse_plan(plan)
    assert [f["plot_type"] for f in parsed["required_visualization"]] == [f"{model}_permutation"]
    assert plan == before


def test_unresolved_auto_without_group_or_producer_evidence_cannot_default_to_pls():
    plan = _plan("auto")
    parsed = parse_plan(plan)
    assert not any(f["plot_type"] in {"plsda", "plsda_permutation", "oplsda", "oplsda_permutation"}
                   for f in parsed["required_visualization"]), "No method has been established for auto"


def test_unrelated_scatter_does_not_borrow_a_supervised_identity():
    plan = _plan("oplsda")
    plan["visualizations"][0].update(name="Dose response", description="Measured dose versus response")
    assert normalize_visualization_method_identities(plan)["visualizations"][0]["chart_type"] == "scatter"


def _inventory(root, models, *, audit=True, audit_model=None):
    records = []
    for index, model in enumerate(models, start=1):
        directory = root / f"producer_{index}"
        directory.mkdir()
        if model == "oplsda":
            (directory / "oplsda_scores.csv").write_text("sample,t1,to1\nS1,1,2\nS2,2,3\n")
            (directory / "statistical_analysis_simca_permutation.csv").write_text(
                "sim,R2Y(cum),Q2(cum)\n1,.8,.6\n.5,.2,-.1\n")
        else:
            (directory / "plsda_scores.csv").write_text("Sample,PLS1,PLS2\nS1,1,2\nS2,2,3\n")
            (directory / "plsda_permutation.csv").write_text("permutation,R2Y,Q2\n0,.8,.6\n1,.2,-.1\n")
        if audit:
            actual = audit_model or model
            (directory / "method_audit.json").write_text(json.dumps({
                "backend": "R/ropls", "orthogonal_components_used": 1 if actual == "oplsda" else 0,
                "model": "ropls::opls(predI=1,orthoI>=1)" if actual == "oplsda" else "ropls::opls(orthoI=0)"}))
        records.append({"logical_name": f"stats_{index}", "producer_stage": "statistical_analysis:2:SIMCA",
                        "output_dir": str(directory)})
    (root / "artifact_manifest.json").write_text(json.dumps({"artifacts": records}))
    return inventory_results(root)


@pytest.mark.parametrize("actual", ["oplsda", "plsda"])
def test_runtime_auto_binds_unique_real_audit_and_native_files_without_parameter_rewrite(tmp_path, actual):
    inventory = _inventory(tmp_path, [actual])
    facts = supervised_producer_facts(inventory)
    assert facts[0]["methods"] == [actual]
    assert facts[0]["evidence_sha256"]
    original = _plan("auto")
    before = deepcopy(original)
    parsed = parse_plan(original, producer_facts=facts)
    assert [f["plot_type"] for f in parsed["required_visualization"]] == [f"{actual}_permutation"]
    job = match_figures(parsed, inventory, producer_facts=facts)[0]
    assert job["status"] == "ready"
    assert Path(job["data_dir"]) == tmp_path / "producer_1"
    assert original == before
    # The unresolved auto request keeps its legacy parameter dict verbatim;
    # no current public auto model is fabricated.
    assert original["steps"][0]["tools"] == [_AUTO_TOOL]
    assert original["steps"][0]["tool_parameters"][_AUTO_TOOL] == {
        "model_type": "auto", "n_permutations": 100}


@pytest.mark.parametrize("artifact,expected", [("stats_1", "oplsda"), ("stats_2", "plsda")])
def test_same_step_two_producers_require_the_named_artifact(tmp_path, artifact, expected):
    inventory = _inventory(tmp_path, ["oplsda", "plsda"])
    plan = _plan("auto")
    plan["visualizations"][0]["plot_config_hint"] = {"source_artifact": artifact}
    parsed = parse_plan(plan, producer_facts=supervised_producer_facts(inventory))
    jobs = match_figures(parsed, inventory)
    assert [(j["plot_type"], j["status"]) for j in jobs] == [(f"{expected}_permutation", "ready")]


@pytest.mark.parametrize("source_step", [0, 2])
def test_two_real_producers_without_unique_binding_do_not_first_match(tmp_path, source_step):
    inventory = _inventory(tmp_path, ["oplsda", "plsda"])
    plan = _plan("auto")
    plan["visualizations"][0]["source_step"] = source_step
    parsed = parse_plan(plan, producer_facts=supervised_producer_facts(inventory))
    assert not parsed["required_visualization"][0]["plot_type"]
    jobs = match_figures(parsed, inventory)
    assert len(jobs) == 1 and jobs[0]["status"] == "missing_data"
    assert "one current producer" in jobs[0]["missing_reason"]


def test_crossed_step_and_artifact_never_falls_back_to_another_producer(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"])
    plan = _plan("auto")
    plan["visualizations"][0].update(source_step=3, plot_config_hint={"source_artifact": "stats_1"})
    parsed = parse_plan(plan, producer_facts=supervised_producer_facts(inventory))
    assert match_figures(parsed, inventory)[0]["status"] == "missing_data"


@pytest.mark.parametrize("actual,requested", [("oplsda", "PLS-DA"), ("plsda", "OPLS-DA")])
def test_explicit_reverse_method_still_rejects_instead_of_relabelling(tmp_path, actual, requested):
    inventory = _inventory(tmp_path, [actual])
    plan = _plan("auto")
    plan["visualizations"][0]["name"] = requested + " permutation test"
    with pytest.raises(ValueError, match="身份矛盾"):
        parse_plan(plan, producer_facts=supervised_producer_facts(inventory))


def test_explicit_statistical_method_cannot_be_overridden_by_runtime_audit(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"])
    # The explicit declaration is the current PLS-DA tool, not a retired
    # model_type switch that C no longer reads from a current producer.
    plan = _plan("plsda")
    before = deepcopy(plan)
    with pytest.raises(ValueError, match="身份矛盾"):
        parse_plan(plan, producer_facts=supervised_producer_facts(inventory))
    assert plan == before


def test_same_directory_two_native_models_without_audit_is_ambiguous(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"], audit=False)
    directory = tmp_path / "producer_1"
    (directory / "plsda_scores.csv").write_text("Sample,PLS1\nS1,1\n")
    (directory / "plsda_permutation.csv").write_text("permutation,R2Y,Q2\n0,.8,.6\n")
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert facts[0]["status"] == "ambiguous"
    assert match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)[0]["status"] == "missing_data"


def test_native_file_and_actual_orthogonal_audit_conflict_is_not_guessed(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"], audit_model="plsda")
    facts = supervised_producer_facts(inventory)
    assert facts[0]["status"] == "conflict"
    assert match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)[0]["status"] == "missing_data"


def test_real_pls_generic_permutation_alias_is_not_false_opls_evidence(tmp_path):
    _inventory(tmp_path, ["plsda"])
    directory = tmp_path / "producer_1"
    (directory / "method_audit.json").write_text(json.dumps({
        "model": "ropls::opls(orthoI=0) => multi-response PLS2 on one-hot numeric Y"}))
    (directory / "statistical_analysis_simca_permutation.csv").write_text(
        "permutation,R2Y_last_component,Q2_last_component\n0,.8,.6\n1,.2,-.1\n")
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert facts[0]["status"] == "observed"
    assert facts[0]["methods"] == ["plsda"]
    jobs = match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)
    assert [(j["plot_type"], j["status"]) for j in jobs] == [("plsda_permutation", "ready")]
    available = match_figures({}, inventory, figure_mode="available", producer_facts=facts)
    assert {j["plot_type"] for j in available} == {"plsda", "plsda_permutation"}
    assert not any(p["plot_type"] == "oplsda_permutation" for p in inventory["plottable"])
    assert inventory["standard_files"]["oplsda_permutation.csv"] is None


def test_pls_compatibility_report_counts_one_model_and_real_permutations(tmp_path):
    import pandas as pd
    from agent_c.report_insights import _opls_permutation_hint, _scan_quantitative_hints
    from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec

    columns = ["permutation", "R2Y_last_component", "Q2_last_component"]
    native = pd.DataFrame([[1, .2, -.1], [2, .1, -.2]], columns=columns)
    alias = pd.concat([pd.DataFrame([[0, .8, .6]], columns=columns), native], ignore_index=True)
    native.to_csv(tmp_path / "plsda_permutation.csv", index=False)
    alias.to_csv(tmp_path / "statistical_analysis_simca_permutation.csv", index=False)
    hint = _opls_permutation_hint(alias)
    assert "PLS-DA" in hint and "实际置换 2 次" in hint and "横轴置换索引" in hint
    hints = _scan_quantitative_hints(tmp_path)
    assert len(hints) == 1 and "PLS-DA 实际置换 2 次" in hints[0]
    with pytest.raises(ValueError, match="real ropls"):
        build_vegalite_spec(plot_type="oplsda_permutation", data_dir=tmp_path,
                           metadata_csv=None, plot_config={})
    alias.loc[1, "R2Y_last_component"] = .9
    alias.to_csv(tmp_path / "statistical_analysis_simca_permutation.csv", index=False)
    assert any("不一致" in h for h in _scan_quantitative_hints(tmp_path))


@pytest.mark.parametrize("header", ["sim,R2Y(cum),Q2(cum)", "unknown,a,b"])
def test_generic_permutation_alias_cannot_hide_conflicting_or_unknown_schema(tmp_path, header):
    _inventory(tmp_path, ["plsda"])
    (tmp_path / "producer_1/statistical_analysis_simca_permutation.csv").write_text(
        header + "\n1,.8,.6\n")
    facts = supervised_producer_facts(inventory_results(tmp_path))
    assert facts[0]["status"] == "conflict"
    assert "permutation" in facts[0]["reason"]


def test_missing_audit_can_use_only_one_model_specific_file_contract(tmp_path):
    facts = supervised_producer_facts(_inventory(tmp_path, ["oplsda"], audit=False))
    assert facts[0]["methods"] == ["oplsda"]
    assert facts[0]["evidence_kind"] == "native_files_only"


def test_canonical_second_parse_preserves_runtime_binding(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"])
    facts = supervised_producer_facts(inventory)
    first = parse_plan(_plan("auto"), producer_facts=facts)
    second = parse_plan(first, producer_facts=facts)
    assert [f["plot_type"] for f in second["required_visualization"]] == ["oplsda_permutation"]


def test_ropls_function_name_alone_does_not_establish_a_supervised_method(tmp_path):
    _inventory(tmp_path, ["oplsda"])
    (tmp_path / "producer_1/method_audit.json").write_text(json.dumps({"model": "ropls::opls"}))
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert facts[0]["status"] == "unavailable"
    assert match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)[0]["status"] == "missing_data"


def test_symlink_and_artifact_aliases_are_one_physical_producer(tmp_path):
    _inventory(tmp_path, ["oplsda"])
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path / "producer_1", target_is_directory=True)
    manifest_path = tmp_path / "artifact_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"].append({"logical_name": "same_stats", "producer_stage": "statistical_analysis:2:SIMCA",
                                  "output_dir": str(alias)})
    manifest_path.write_text(json.dumps(manifest))
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert len(facts) == 1
    plan = _plan("auto")
    plan["visualizations"][0]["plot_config_hint"] = {"source_artifact": "same_stats"}
    assert match_figures(parse_plan(plan, producer_facts=facts), inventory)[0]["status"] == "ready"


def test_unregistered_historical_model_is_not_a_current_source(tmp_path):
    _inventory(tmp_path, ["oplsda"])
    stale = tmp_path / "unregistered_history"
    stale.mkdir()
    (stale / "plsda_scores.csv").write_text("Sample,PLS1\nS1,1\n")
    (stale / "plsda_permutation.csv").write_text("permutation,R2Y,Q2\n0,.8,.6\n")
    (stale / "method_audit.json").write_text(json.dumps({"model": "ropls::opls(orthoI=0)"}))
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert len(facts) == 1 and facts[0]["methods"] == ["oplsda"]
    assert match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)[0]["status"] == "ready"


@pytest.mark.parametrize("capacity", [-1, True, "unknown", float("nan")])
def test_invalid_actual_orthogonal_capacity_cannot_be_hidden_by_the_model_label(tmp_path, capacity):
    _inventory(tmp_path, ["oplsda"])
    path = tmp_path / "producer_1/method_audit.json"
    audit = json.loads(path.read_text())
    audit["orthogonal_components_used"] = capacity
    path.write_text(json.dumps(audit))
    inventory = inventory_results(tmp_path)
    facts = supervised_producer_facts(inventory)
    assert facts[0]["status"] == "conflict"
    assert match_figures(parse_plan(_plan("auto"), producer_facts=facts), inventory)[0]["status"] == "missing_data"


def test_future_auto_source_keeps_generic_intent_without_accessing_unmaterialized_data():
    plan = _plan("auto")
    plan["steps"][0]["input_filename"] = "future_feature_matrix"
    compiled = normalize_visualization_method_identities(plan)
    assert compiled["steps"][0]["tools"] == [_AUTO_TOOL]
    assert compiled["steps"][0]["tool_parameters"][_AUTO_TOOL] == {
        "model_type": "auto", "n_permutations": 100}
    assert compiled["visualizations"][0]["chart_type"] == "scatter"
    assert compiled["visualizations"][0]["plot_config_hint"]["supervised_view_intent"] == "permutation"


def test_legacy_generic_request_is_retained_until_real_inventory_resolves_it(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda"])
    facts = supervised_producer_facts(inventory)
    stages = [{"task": "Inspect validation", "expected_output": "置换检验图"}]
    unresolved = parse_plan(stages)
    assert len(unresolved["required_visualization"]) == 1
    assert not unresolved["required_visualization"][0]["plot_type"]
    parsed = parse_plan(stages, producer_facts=facts)
    assert [f["plot_type"] for f in parsed["required_visualization"]] == ["oplsda_permutation"]
    assert match_figures(parsed, inventory)[0]["status"] == "ready"


def test_declared_two_method_step_can_bind_one_real_artifact_without_collapsing_models(tmp_path):
    inventory = _inventory(tmp_path, ["oplsda", "plsda"])
    plan = _plan("oplsda")
    step = plan["steps"][0]
    # A second real declared supervised tool keeps both model identities (the
    # step is not collapsed onto the single model named by the artifact).
    step["tools"].append(_CURRENT_TOOLS["plsda"])
    step["tool_parameters"][_CURRENT_TOOLS["plsda"]] = {"parameters": {"n_permutations": 100}}
    plan["visualizations"][0]["plot_config_hint"] = {"source_artifact": "stats_1"}
    facts = supervised_producer_facts(inventory)
    parsed = parse_plan(plan, producer_facts=facts)
    assert [f["plot_type"] for f in parsed["required_visualization"]] == ["oplsda_permutation"]
    assert match_figures(parsed, inventory)[0]["status"] == "ready"
