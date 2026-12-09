"""Regress the heart full-flow's contradictory chart/model identity (no models)."""
from copy import deepcopy

import pytest

from agent_c.contract import STANDARD_RESULT_FILES
from agent_c.plan_parser import parse_plan
from plan.figure_requirements import (
    FIGURE_CAPABILITIES,
    requests_permutation_view,
    validate_figure_dependencies,
)

# Current certified B identity is the registered catalog tool itself; the
# retired SIMCA `model_type` switch must not be used to name a method here.
TOOLS = {"plsda": "statistics_supervised_pls_da", "oplsda": "statistics_supervised_opls_da"}


def _plan(name="OPLS-DA Score Plot", chart="OPLS-DA", model="oplsda"):
    tool = TOOLS[model]
    return {"goal": "compare HF and controls", "steps": [{
        "step_number": 1, "stage": "statistical_analysis",
        "tools": [tool], "output_filename": "statistics",
        "tool_parameters": {tool: {"parameters": {
            "pred_components": 1 if model == "oplsda" else 2,
            "ortho_components": 1 if model == "oplsda" else 0,
            "n_permutations": 200}}}}],
        "visualizations": [{"name": name, "chart_type": chart, "source_step": 1,
                            "description": "展示实际模型得分。"}]}


def test_planning_capability_names_include_real_opls_views():
    assert "oplsda:" in FIGURE_CAPABILITIES
    assert "oplsda_permutation" in FIGURE_CAPABILITIES


def test_explicit_opls_permutation_is_recognized_without_pls_substring():
    assert requests_permutation_view({"chart_type": "oplsda_permutation"})


@pytest.mark.parametrize("model,label", [("oplsda", "OPLS-DA"), ("plsda", "PLS-DA")])
@pytest.mark.parametrize("chart", ["置换检验图", "置换检验散点图", "Permutation Test Plot",
                                   " permutation test chart "])
def test_generic_localized_permutation_keeps_declared_method_before_legacy_aliases(model, label, chart):
    plan = _plan(f"{label} Permutation Plot", chart, model)
    plan["visualizations"][0]["description"] = "展示实际监督模型的置换检验。"
    original = deepcopy(plan)
    assert not [e for e in validate_figure_dependencies(plan)
                if e.get("type") == "visualization_method_identity"]
    parsed = parse_plan(plan)
    kinds = [f["plot_type"] for f in parsed["required_visualization"]]
    assert kinds.count(f"{model}_permutation") == 1
    assert set(kinds).issubset({model, f"{model}_permutation"})
    if model == "oplsda":
        assert kinds == ["oplsda_permutation"]
    assert plan == original


@pytest.mark.parametrize("name,chart,model", [
    ("OPLS-DA Score Plot", "PLS-DA得分图", "oplsda"),
    ("PLS-DA scores", "PLS-DA得分图", "oplsda"),
    ("OPLS-DA scores", "scatter", "plsda"),
])
def test_planning_returns_explicit_method_conflicts_to_a(name, chart, model):
    plan = _plan(name, chart, model)
    original = deepcopy(plan)
    errors = validate_figure_dependencies(plan)
    assert any(e.get("type") == "visualization_method_identity" for e in errors), errors
    assert plan == original, "An explicit PLS request must not silently become OPLS"


def test_saved_heart_mismatch_cannot_expand_into_both_pls_and_opls_jobs():
    plan = _plan(chart="PLS-DA得分图")
    plan["visualizations"][0]["description"] = (
        "展示HF与CTRL组在OPLS-DA第一预测成分上的分离情况，叠加置换检验结果以验证模型显著性。")
    with pytest.raises(ValueError, match="(?i)(identity|身份|矛盾|conflict)"):
        parse_plan(plan)


@pytest.mark.parametrize("model,label", [("oplsda", "OPLS-DA"), ("plsda", "PLS-DA")])
def test_consistent_explicit_and_generic_views_keep_the_requested_method(model, label):
    for chart in (label, "scatter"):
        plan = _plan(f"{label} scores", chart, model)
        assert not [e for e in validate_figure_dependencies(plan)
                    if e.get("type") == "visualization_method_identity"]
        parsed = parse_plan(plan)
        assert [f["plot_type"] for f in parsed["required_visualization"]] == [model]


def test_different_sources_can_request_pls_and_opls_independently():
    plan = _plan()
    other = _plan("PLS-DA scores", "PLS-DA", "plsda")
    other["steps"][0]["step_number"] = 2
    other["visualizations"][0]["source_step"] = 2
    plan["steps"].extend(other["steps"])
    plan["visualizations"].extend(other["visualizations"])
    assert not [e for e in validate_figure_dependencies(plan)
                if e.get("type") == "visualization_method_identity"]
    parsed = parse_plan(plan)
    assert [f["plot_type"] for f in parsed["required_visualization"]] == ["oplsda", "plsda"]


def test_pca_from_opls_statistics_source_is_valid_and_not_relabelled():
    plan = _plan("PCA scores", "scatter")
    assert not validate_figure_dependencies(plan)
    assert parse_plan(plan)["required_visualization"][0]["plot_type"] == "pca"


def test_canonical_saved_plan_also_rejects_explicit_identity_conflict():
    with pytest.raises(ValueError, match="身份矛盾"):
        parse_plan({"objective": "compare groups", "required_visualization": [
            {"title": "OPLS-DA scores", "plot_type": "plsda"}]})


def test_compiler_only_resolves_unambiguous_supervised_scatter():
    from src.plot_contract import compile_registered_plot_specs

    plan = _plan("Supervised score plot", "scatter")
    compiled = compile_registered_plot_specs(plan)
    assert compiled["visualizations"][0]["chart_type"] == "oplsda"
    assert plan["visualizations"][0]["chart_type"] == "scatter"
    arbitrary = _plan("Measured abundance scatter", "scatter")
    assert compile_registered_plot_specs(arbitrary)["visualizations"][0]["chart_type"] == "scatter"
    conflict = _plan("OPLS-DA scores", "PLS-DA")
    assert compile_registered_plot_specs(conflict)["visualizations"][0]["chart_type"] == "PLS-DA"


def test_canonical_score_file_cannot_claim_other_method():
    plan = _plan("OPLS-DA scores", "scatter")
    plan["visualizations"][0]["plot_config_hint"] = {"source_file": "plsda_scores.csv"}
    assert any(e["type"] == "visualization_method_identity" for e in validate_figure_dependencies(plan))


def test_report_semantics_keep_opls_separate_from_pls():
    from agent_c.report_view import _plot_semantic_key
    from agent_c.contract import STANDARD_RESULT_FILES

    assert _plot_semantic_key("Figure_1__oplsda_plot") == "oplsda"
    assert _plot_semantic_key("Figure_1__plsda_plot") == "plsda"
    assert STANDARD_RESULT_FILES["oplsda_scores.csv"] == ("oplsda_scores.csv",)
    assert "oplsda_scores.csv" not in STANDARD_RESULT_FILES["embeddings.csv"]
    # Historical compatibility: reports must keep consuming the older
    # SIMCA-named permutation table. Only the current planning fixture above
    # moves to statistics_supervised_*; this logical alias is intentionally
    # NOT renamed to a current tool output filename.
    assert STANDARD_RESULT_FILES["oplsda_permutation.csv"] == (
        "statistical_analysis_simca_permutation.csv",)


def test_report_hints_count_native_original_row_separately(tmp_path):
    import pandas as pd
    from agent_c.report_insights import _scan_quantitative_hints, _opls_permutation_hint

    pd.DataFrame({"sample": ["S1", "S2"], "t1": [1., -1.], "to1": [.2, -.1]}).to_csv(
        tmp_path / "oplsda_scores.csv", index=False)
    native = pd.DataFrame({"sim": [1., .6, .3], "R2Y(cum)": [.8, .4, .3], "Q2(cum)": [.4, .1, -.3]})
    native.to_csv(tmp_path / "statistical_analysis_simca_permutation.csv", index=False)
    hints = " ".join(_scan_quantitative_hints(tmp_path))
    assert "OPLS-DA 得分 2 行" in hints and "实际置换 2 次" in hints and "sim" in hints
    assert "没有实际置换分布" in _opls_permutation_hint(native.iloc[:0])
