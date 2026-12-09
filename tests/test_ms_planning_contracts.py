"""Regressions for reviewed contracts and coordinate-free statistical inputs."""
from copy import deepcopy
import json

from plan.inspect_data import _sniff_file, quantitative_matrix_facts
from plan.tool_decisions import bind_review_contracts, decision_errors, refresh_tool_decisions
from plan.validate_tools import _stat_tools_and_parameters, _profile_artifacts, validate_plan
from src.tool_capabilities import statistical_capability_issues
from src.type_planner import TypePlanner
from src.tool_catalog import TOOL_CATALOG

# Current public OPLS entry: identity comes from the tool name and scientific
# parameters live in the nested ``parameters`` object.
OPLS_DA = "statistics_supervised_opls_da"


def test_opls_name_does_not_insert_pls_capacity():
    _, params = _stat_tools_and_parameters([{"stage": "statistical_analysis", "tools": ["SIMCA"],
        "description": "OPLS-DA VIP analysis", "tool_parameters": {"SIMCA": {"model_type": "oplsda"}}}])
    assert "pred_components" not in params
    assert params["model_type"] == "oplsda"


def test_review_binds_single_snapshot_but_keeps_explicit_conflicts():
    reviewed = {"use_fc_threshold": False}
    plan = {"tool_selection_version": 1, "steps": [{"step_number": 1, "stage": "statistical_analysis",
        "tools": [OPLS_DA], "tool_parameters": {OPLS_DA: {"parameters": reviewed}},
        "input_filename": "source", "output_filename": "stats"}]}
    refresh_tool_decisions(plan)
    row = plan["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="real scientific review", review_reason="accepted actual OPLS contract",
               evidence_sufficiency="limited")
    row.pop("parameters")
    bind_review_contracts(plan)
    assert row["parameters"] == {"parameters": reviewed}
    from src.tool_registry import get_tool_registry
    assert decision_errors(plan, get_tool_registry()) == []
    # An explicit conflicting copy must not be overwritten; the original
    # executable configuration stays untouched and the contradiction is reported.
    row["parameters"] = {"parameters": {**reviewed, "use_fc_threshold": True}}
    plan["steps"][0]["tool_parameters"][OPLS_DA] = {"parameters": reviewed}
    bind_review_contracts(plan)
    assert row["parameters"] == {"parameters": {**reviewed, "use_fc_threshold": True}}
    assert plan["steps"][0]["tool_parameters"][OPLS_DA] == {"parameters": reviewed}
    assert any("contradict" in error["note"]
               for error in decision_errors(plan, get_tool_registry()))


def test_shared_capability_validates_conditional_not_union_domains():
    supported = {"model_type": "oplsda", "transform_method": "log10", "scale_method": "pareto", "pca_sample_scope": "sample_qc", "use_fc_threshold": False}
    assert statistical_capability_issues(supported, group_count=2) == []
    unsupported = dict(supported, validation_scope="fold_preprocessing", component_selection="cv")
    issues = statistical_capability_issues(unsupported, group_count=2)
    assert {issue["parameter"] for issue in issues} >= {"validation_scope", "component_selection"}
    assert statistical_capability_issues({"test_method": "mannwhitney_u"}, group_count=3)


def test_quantitative_artifact_not_admitted_to_peak_consumers():
    graph = TypePlanner(TOOL_CATALOG["tools"])
    available = graph.available({"quantitative_matrix"})
    # Reachability comes from the actual catalog: the quantitative matrix keeps
    # its real consumers, while the current PLS/OPLS entries read
    # feature_table_directory and peak-stage tools never consume the matrix.
    matrix_consumers = {
        entry["keyword"] for entry in TOOL_CATALOG["tools"]
        if entry.get("support_status") == "supported"
        and entry.get("primary_input", {}).get("artifact_type") == "quantitative_matrix"
    }
    assert available == matrix_consumers
    peak_entries = [
        entry for entry in TOOL_CATALOG["tools"]
        if entry.get("stage") in {"feature_detection", "peak_alignment", "redundant_filtering"}
        and entry.get("support_status") == "supported"
    ]
    assert peak_entries
    for entry in peak_entries:
        assert entry["keyword"] not in available
        if entry.get("mcp_tools"):
            assert not (set(entry["mcp_tools"]) & available)
    assert "statistics_supervised_pls_da" not in available
    assert OPLS_DA not in available
    assert _profile_artifacts({"stage": "table", "kinds": ["table_quantitative_matrix"]}) == {"quantitative_matrix"}
    assert _profile_artifacts({"stage": "table", "kinds": ["table_matrix"],
        "matrix_mapping": {"status": "declared", "input_type": "quantitative_matrix"}}) == {"quantitative_matrix"}


def test_transposed_and_mixed_numeric_tables_do_not_guess_platform_or_roles(tmp_path):
    source = tmp_path / "matrix.csv"
    source.write_text("Sample,Age,kynurenic acid,quinolinic acid\ns1,31,42,83\ns2,50,17,91\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\ns1,A\ns2,B\n")
    item = _sniff_file(str(source))
    assert item["platform"] is None
    assert item["kind"] == "table_quantitative_matrix"
    facts = quantitative_matrix_facts(str(source), str(metadata))["matrix_mapping"]
    assert facts["status"] == "mapping_required"
    assert facts["axis_candidates"][0]["orientation"] == "sample_by_feature"
    assert "Age" in facts["axis_candidates"][0]["unclassified_columns"]
    source.write_text("Samples,s1,s2\ncompoundA,10,11\ncompoundB,30,41\n")
    facts = quantitative_matrix_facts(str(source), str(metadata))["matrix_mapping"]
    assert facts["axis_candidates"][0]["orientation"] == "feature_by_sample"


def test_last_contract_revision_receives_scientific_review(monkeypatch):
    from plan import validate_tools as module
    from plan.schema import PlanDocument
    proposal = PlanDocument(goal="test", steps=[{"step_number": 1, "stage": "statistical_analysis",
        "tools": ["SIMCA"], "description": "stats", "input_filename": "matrix", "output_filename": "stats"}])
    payload = json.loads(proposal.to_json())
    class Planner:
        reviewed = False
        def generate(self, *args, **kwargs): return proposal
        def revise(self, plan, *args, **kwargs): return plan
        def reground(self, plan, *args, **kwargs): return plan
        def review_tool_decisions(self, plan, **kwargs):
            assert kwargs == {"allow_revision": False}
            self.reviewed = True
            return plan
    planner = Planner()
    outcomes = iter([(payload, None, [{"type": "input_contract", "status": "error"}]),
                     (payload, None, [{"type": "tool_decision", "status": "error"}]),
                     (payload, payload, [])])
    monkeypatch.setattr(module, "_prepare_candidate", lambda *args: next(outcomes))
    monkeypatch.setattr(module, "validate_catalog_runtime", lambda: {})
    monkeypatch.setattr(module, "validate_plan", lambda *args, **kwargs: [])
    module.plan_with_tool_check(planner, None, "test", "matrix", "desc", max_rounds=1)
    assert planner.reviewed


def test_coordinate_peak_table_keeps_original_contract(tmp_path):
    source = tmp_path / "feature_table.csv"
    source.write_text("feature_id,mz,rt,s1,s2\nf1,100,60,10,20\nf2,110,70,12,22\n")
    assert quantitative_matrix_facts(str(source)) == {}
    assert _sniff_file(str(source))["kind"] == "table_peak"


def test_chinese_orthogonal_method_does_not_insert_pls_capacity():
    _, params = _stat_tools_and_parameters([{"stage": "statistical_analysis", "tools": ["SIMCA"],
        "description": "正交偏最小二乘判别分析", "tool_parameters": {"SIMCA": {"model_type": "oplsda"}}}])
    assert "pred_components" not in params


def test_shared_analysis_group_count_handles_json_and_control_roles(tmp_path):
    from src.tool_capabilities import analysis_group_count, statistical_metadata_groups
    metadata = tmp_path / "meta.csv"
    metadata.write_text("Sample,Group,Role\na,A,sample\nb,B,sample\nc,C,sample\nq,Q,pooled qc\nx,X,method_blank\n")
    biological, observed = statistical_metadata_groups(str(metadata))
    assert biological == ["A", "B", "C"]
    mapping = {"C": "B", "Q": "Q"}
    assert analysis_group_count(biological, mapping, observed_groups=observed) == 2
    assert analysis_group_count(biological, json.dumps(mapping), observed_groups=observed) == 2
    parameters = {"model_type": "plsda", "ortho_components": 0, "test_method": "welch_t", "group_mapping": json.dumps(mapping)}
    assert statistical_capability_issues(parameters, group_count=2) == []
    from plan.validate_tools import _statistical_parameter_errors
    step = {"stage": "statistical_analysis", "tools": ["SIMCA"], "tool_parameters": {"SIMCA": parameters}}
    assert _statistical_parameter_errors(step, {"biological_groups": biological, "control_groups": ["Q", "X"]}) == []


import pytest

@pytest.mark.parametrize("parameters,count,expected,allowed", [
    ({"model_type": "auto", "ortho_components": 0, "pred_components": 2}, 2, "plsda", True),
    ({"model_type": "auto", "ortho_components": None, "pred_components": 1}, 2, "oplsda", True),
    ({"model_type": "auto", "ortho_components": 0, "pred_components": 2}, 3, "plsda", True),
    ({"model_type": "plsda", "ortho_components": 1}, 2, "plsda", False),
    ({"model_type": "oplsda", "ortho_components": 0}, 2, "oplsda", False),
])
def test_model_resolution_is_identical_at_runtime_boundary(monkeypatch, tmp_path, parameters, count, expected, allowed):
    import pandas as pd
    from src.tool_capabilities import resolve_statistical_model
    from src.tools import step8_statistical_analysis as stats
    from src.tools import ropls_plsda
    metadata = tmp_path / "meta.csv"
    metadata.write_text("Sample,Group\na,A\nb,B\n")
    roles = pd.DataFrame({"Sample": [f"s{i}" for i in range(count)], "Group": [str(i) for i in range(count)], "Role": ["sample"] * count})
    monkeypatch.setattr(stats, "_load_metadata_roles", lambda path: (roles, False))
    class Routed(Exception): pass
    monkeypatch.setattr(ropls_plsda, "run_ropls_plsda", lambda **kwargs: (_ for _ in ()).throw(Routed("plsda")))
    monkeypatch.setattr(stats, "_load_feature_table", lambda *args, **kwargs: (_ for _ in ()).throw(Routed("oplsda")))
    assert resolve_statistical_model(parameters, group_count=count) == expected
    assert (not statistical_capability_issues(parameters, group_count=count)) == allowed
    error = Routed if allowed else ValueError
    with pytest.raises(error) as caught:
        stats.statistical_analysis_simca_impl(str(tmp_path), str(tmp_path / "out"), str(metadata), **parameters)
    if allowed:
        assert expected in str(caught.value)


def test_new_matrix_fc_contract_is_front_loaded():
    assert statistical_capability_issues({"input_type": "quantitative_matrix", "use_fc_threshold": True})
    assert statistical_capability_issues({"input_type": "quantitative_matrix"}, group_count=2)
    assert not statistical_capability_issues({"input_type": "quantitative_matrix", "use_fc_threshold": False}, group_count=2)
    assert not statistical_capability_issues({"input_type": "quantitative_matrix"}, group_count=3)


def test_auto_binary_ortho_zero_keeps_pls_fold_capacity_guard():
    from plan.validate_tools import _statistical_sample_capacity_errors
    from src.tool_capabilities import resolve_statistical_model
    # The legacy ``auto`` identity with ortho_components=0 is still PLS-DA ...
    assert resolve_statistical_model({"model_type": "auto", "ortho_components": 0}, group_count=2) == "plsda"
    # ... and the current public PLS entry keeps the stratified-fold guard:
    # cv_folds=3 cannot cover the smallest observed group (n=2).
    step = {"stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
            "tool_parameters": {"statistics_supervised_pls_da": {
                "parameters": {"ortho_components": 0, "cv_folds": 3}}}}
    errors = _statistical_sample_capacity_errors(step, {"replicates": {"status": "observed", "value": {"A": 2, "B": 4}}})
    assert [error["type"] for error in errors] == ["statistical_sample_capacity"]
