"""Default model coverage and the real pairwise input boundary (no model fitting)."""
from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from plan import validate_tools
from src.run_directories import create_run_directory
from src.tools import step8_statistical_analysis as s8


def _step(number, model, pair=None):
    name = "statistics_supervised_pls_da" if model == "plsda" else "statistics_supervised_opls_da"
    params = {"pred_components": 1, "use_fc_threshold": False}
    if model == "oplsda":
        params["ortho_components"] = 1
    if pair is not None:
        params["comparison_groups"] = pair
    return {"step_number": number, "stage": "statistical_analysis", "mode": "sequential",
            "tools": [name], "tool_parameters": {name: {"parameters": params}},
            "input_filename": "normalized", "output_filename": f"model_{number}"}


def _plan(steps, text="比较所有生物组的差异"):
    return {"steps": steps, "method_trace": {"input_provenance": [
        {"kind": "user_input", "text": text}]}}


def _errors(plan, groups=("A", "B", "C", "BK", "QC")):
    return validate_tools._default_statistical_workflow_errors(
        plan, {"biological_groups": list(groups), "control_groups": []})


def _facts(plan, groups=("A", "B", "C", "BK", "QC"), extra_profile=None):
    profile = {"biological_groups": list(groups), "control_groups": []}
    profile.update(extra_profile or {})
    return validate_tools.default_statistical_workflow_facts(plan, profile)


def _full_plan(groups):
    from itertools import combinations
    return [_step(1, "plsda")] + [
        _step(index + 2, "oplsda", list(pair))
        for index, pair in enumerate(combinations(groups, 2))
    ]


def test_three_groups_require_global_pls_then_every_pair():
    steps = [_step(1, "plsda"), _step(2, "oplsda", ["A", "B"]),
             _step(3, "oplsda", ["A", "C"]), _step(4, "oplsda", ["B", "C"])]
    assert _errors(_plan(steps)) == []
    assert _errors(_plan(steps[:-1]))
    assert _errors(_plan(steps[1:]))
    assert _errors(_plan([steps[1], steps[0], *steps[2:]]))
    wrong_input = deepcopy(steps)
    wrong_input[2]["input_filename"] = "model_1"
    assert _errors(_plan(wrong_input))


def test_binary_default_is_opls_only():
    assert _errors(_plan([_step(1, "oplsda")]), ("A", "B", "BK", "QC")) == []
    assert _errors(_plan([_step(1, "plsda")]), ("A", "B"))


def test_four_groups_have_six_distinct_pairs_and_no_control_pairs():
    from itertools import combinations
    groups = ["A", "B", "C", "D"]
    steps = [_step(1, "plsda")] + [_step(i + 2, "oplsda", list(pair))
        for i, pair in enumerate(combinations(groups, 2))]
    assert _errors(_plan(steps), (*groups, "BK", "QC")) == []
    assert _errors(_plan([*steps, deepcopy(steps[-1])]), groups)


def test_default_request_does_not_disable_coverage_guard():
    assert _errors(_plan([_step(1, "plsda")], "按默认PLS-DA/OPLS-DA规则分析"))


def test_both_compilation_validators_enforce_policy():
    plan = _plan([_step(1, "plsda")])
    for validate in (validate_tools.validate_plan, validate_tools.validate_mcp_plan):
        report = validate(plan, {"biological_groups": ["A", "B", "C"]})
        assert any(row.get("type") == "default_statistical_workflow" for row in report)


def test_five_group_policy_facts_require_eleven_calls():
    groups = ["A", "B", "C", "D", "E"]
    plan = _plan(_full_plan(groups))
    facts = _facts(plan, (*groups, "BK", "QC"))
    assert facts["policy_applies"] is True
    assert facts["biological_groups"] == groups
    assert facts["requires_global_plsda"] is True
    assert len(facts["required_pairs"]) == 10
    assert facts["required_call_count"] == 11
    assert facts["cancellations"] == {"plsda": None, "oplsda": None}
    assert _errors(plan, (*groups, "BK", "QC")) == []


def test_legacy_and_staged_phases_keep_compatible_deferral():
    legacy = {"steps": [_step(1, "plsda")]}
    facts = validate_tools.default_statistical_workflow_facts(
        legacy, {"biological_groups": ["A", "B", "C"], "control_groups": []})
    assert facts["policy_applies"] is False
    assert facts["policy_basis"] == "legacy_no_user_provenance"
    assert validate_tools._default_statistical_workflow_errors(
        legacy, {"biological_groups": ["A", "B", "C"], "control_groups": []}) == []

    staged = _plan([], "比较所有生物组的差异")
    staged["execution_strategy"] = "staged_autonomous_replanning"
    facts = _facts(staged)
    assert facts["policy_applies"] is True
    assert facts["deferred"] is True
    assert _errors(staged) == []


def test_policy_excludes_control_roles_from_groups_and_pairs():
    profile = {
        "biological_groups": ["A", "B", "C", "Pool", "BK", "QC"],
        "control_groups": ["Pool"],
        "group_roles": {"BK": "blank", "QC": "qc"},
    }
    plan = _plan([_step(1, "plsda"), _step(2, "oplsda", ["A", "B"]),
                  _step(3, "oplsda", ["A", "C"]), _step(4, "oplsda", ["B", "C"])])
    facts = validate_tools.default_statistical_workflow_facts(plan, profile)
    assert facts["biological_groups"] == ["A", "B", "C"]
    assert facts["excluded_control_groups"] == ["BK", "Pool", "QC"]
    assert all("Pool" not in pair and "BK" not in pair and "QC" not in pair
               for pair in facts["required_pairs"])
    assert validate_tools._default_statistical_workflow_errors(plan, profile) == []


def test_model_mention_does_not_cancel_but_only_pls_does():
    mentioned = _plan([_step(1, "plsda")], "按默认PLS-DA/OPLS-DA规则分析")
    facts = _facts(mentioned)
    assert facts["cancellations"] == {"plsda": None, "oplsda": None}
    assert facts["required_call_count"] == 4
    assert _errors(mentioned)

    only_pls = _plan([_step(1, "plsda")], "只做PLS-DA")
    facts = _facts(only_pls)
    assert facts["cancellations"]["plsda"] is None
    assert facts["cancellations"]["oplsda"]["text"] == "只做PLS-DA"
    assert facts["cancellations"]["oplsda"]["kind"] == "user_input"
    assert facts["requires_global_plsda"] is True
    assert facts["required_pairs"] == []
    assert facts["required_call_count"] == 1
    assert _errors(only_pls) == []


def test_no_pls_still_requires_every_pair():
    from itertools import combinations
    groups = ["A", "B", "C"]
    steps = [_step(index + 1, "oplsda", list(pair))
             for index, pair in enumerate(combinations(groups, 2))]
    plan = _plan(steps, "不做PLS-DA")
    facts = _facts(plan)
    assert facts["global_plsda_cancelled"] is True
    assert facts["requires_global_plsda"] is False
    assert facts["pairwise_oplsda_cancelled"] is False
    assert facts["required_call_count"] == 3
    assert len(facts["required_pairs"]) == 3
    assert _errors(plan) == []


def test_only_pca_or_no_supervised_cancels_both_models():
    for text in ("只做PCA，不做监督分析", "仅做PCA", "不做监督分析"):
        plan = _plan([], text)
        facts = _facts(plan)
        assert facts["cancellations"]["plsda"]["text"]
        assert facts["cancellations"]["oplsda"]["text"]
        assert facts["requires_global_plsda"] is False
        assert facts["required_pairs"] == []
        assert facts["required_call_count"] == 0
        assert _errors(plan) == []


def test_two_group_only_pls_requires_one_global_pls():
    plan = _plan([_step(1, "plsda")], "只做PLS-DA")
    facts = _facts(plan, ("A", "B"))
    assert facts["requires_global_plsda"] is True
    assert facts["required_pairs"] == []
    assert facts["required_call_count"] == 1
    assert _errors(plan, ("A", "B")) == []
    assert _errors(_plan([_step(1, "oplsda")], "只做PLS-DA"), ("A", "B"))


def test_only_compare_restricts_pairs_but_keeps_global_pls():
    plan = _plan([_step(1, "plsda"), _step(2, "oplsda", ["A", "B"])], "仅比较 A 与 B")
    facts = _facts(plan)
    assert facts["pair_scope"] == ["A", "B"]
    assert facts["required_pairs"] == [["A", "B"]]
    assert facts["required_call_count"] == 2
    assert facts["requires_global_plsda"] is True
    assert _errors(plan) == []
    # "Only compare A and B" does not make a lone global PLS-DA acceptable.
    assert _errors(_plan([_step(1, "plsda")], "仅比较 A 与 B"))


def test_appended_pair_does_not_cancel_other_default_pairs():
    plan = _plan([_step(1, "plsda"), _step(2, "oplsda", ["A", "B"])],
                 "比较所有生物组，并追加 A 与 B 的组对")
    facts = _facts(plan)
    assert facts["pair_scope"] is None
    assert facts["required_call_count"] == 4
    assert len(facts["required_pairs"]) == 3
    assert _errors(plan)


def test_duplicate_missing_and_nested_pairs_are_rejected():
    groups = ["A", "B", "C"]
    base = _full_plan(groups)
    assert _errors(_plan(base)) == []
    duplicate = deepcopy(base) + [_step(5, "oplsda", ["B", "A"])]
    assert _errors(_plan(duplicate))
    assert _errors(_plan(base[:-1]))

    nested = deepcopy(base)
    nested[1]["tool_parameters"]["statistics_supervised_opls_da"]["parameters"]["comparison_groups"] = [["A", "B"], ["A", "C"]]
    errors = _errors(_plan(nested))
    assert errors
    assert any("二维" in row["note"] for row in errors)
    facts = _facts(_plan(nested))
    assert facts["comparison_groups_issues"]


def test_pairs_follow_global_use_same_matrix_and_have_independent_outputs():
    base = _full_plan(["A", "B", "C"])
    assert _errors(_plan([base[1], base[0], *base[2:]]))
    wrong_input = deepcopy(base)
    wrong_input[2]["input_filename"] = "model_1"
    assert _errors(_plan(wrong_input))
    duplicate_output = deepcopy(base)
    duplicate_output[2]["output_filename"] = duplicate_output[1]["output_filename"]
    assert _errors(_plan(duplicate_output))
    pair_mode = deepcopy(base)
    pair_mode[2]["mode"] = "comparison"
    assert _errors(_plan(pair_mode))


def test_real_user_specific_request_overrides_only_its_model():
    for text in ("只做PLS-DA", "仅做PCA，不做监督分析", "默认缩放，但只做PLS-DA"):
        assert _errors(_plan([_step(1, "plsda")], text)) == []


def test_model_reference_draft_or_requirements_cannot_cancel():
    plan = _plan([_step(1, "plsda")])
    for kind in ("user_reference", "literature", "model_draft", "planner_draft"):
        plan["method_trace"]["input_provenance"].append({"kind": kind, "text": "只做PLS-DA"})
    plan["method_trace"]["method_requirements"] = [
        {"source_kind": "user_provided", "text": "只做PLS-DA"}]
    facts = _facts(plan)
    assert facts["cancellations"] == {"plsda": None, "oplsda": None}
    assert _errors(plan)


def test_pair_parameters_use_pair_count_in_planning():
    step = _step(1, "oplsda", ["A", "C"])
    assert validate_tools._statistical_parameter_errors(step, {"biological_groups": ["A", "B", "C"]}) == []
    step["tool_parameters"]["statistics_supervised_opls_da"]["parameters"]["comparison_groups"] = ["A", "QC"]
    assert validate_tools._statistical_parameter_errors(step, {"biological_groups": ["A", "B", "QC"]})


def test_pls_fold_capacity_excludes_singleton_control_groups():
    profile = {"biological_groups": ["A", "B", "C"],
               "replicates": {"status": "observed", "value": {"A": 3, "B": 3, "C": 3, "BK": 1, "QC": 1}}}
    assert validate_tools._statistical_sample_capacity_errors(_step(1, "plsda"), profile) == []
    profile["replicates"]["value"]["C"] = 2
    assert validate_tools._statistical_sample_capacity_errors(_step(1, "plsda"), profile)


def _inputs(tmp_path):
    samples = ["a1", "a2", "b1", "b2", "c1", "c2", "bk", "qc"]
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [100., 200.], "rt_med": [10., 20.],
                          **{s: [i + 1., i + 2.] for i, s in enumerate(samples)}})
    frame.to_csv(tmp_path / "feature_table.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A", "A", "B", "B", "C", "C", "BK", "QC"],
                  "Role": ["sample"] * 8}).to_csv(metadata, index=False)
    return metadata


@pytest.mark.parametrize("input_type", ["feature_table", "quantitative_matrix"])
def test_pair_r_input_really_excludes_other_groups_and_controls(tmp_path, input_type):
    metadata = _inputs(tmp_path)
    before = metadata.read_bytes()
    output = tmp_path / "result"
    schema = None
    if input_type == "quantitative_matrix":
        from src.quantitative_matrix import canonical_matrix_schema
        source = pd.read_csv(tmp_path / "feature_table.csv")
        schema = canonical_matrix_schema(source, list(source.columns[3:]))
    script = s8._build_ropls_script(str(tmp_path), str(metadata), str(output),
        1, 1, 0, 1., .05, .05, .58, True, 123, comparison_groups=["A", "C"],
        input_type=input_type, matrix_schema=schema)
    assert "opls(" in script
    matrix = pd.read_csv(output / "_canonical_inputs" / "statistical_input_features.csv")
    roles = pd.read_csv(output / "_canonical_inputs" / "statistical_input_metadata.csv")
    assert set(matrix.columns) == {"feature_id", "mz", "rt_med", "a1", "a2", "c1", "c2"}
    assert set(roles.Group) == {"A", "C"}
    assert metadata.read_bytes() == before
    assert "b1" in pd.read_csv(tmp_path / "feature_table.csv")


def test_runtime_dispatch_uses_pair_count_and_filtered_frame(tmp_path, monkeypatch):
    """Actual public wrapper/adapter/filtering; stubbed R execution proves no fitted values."""
    import asyncio
    import json
    from src.mcp_server.server import mcp
    metadata = _inputs(tmp_path)
    before = metadata.read_bytes()
    output = Path(create_run_directory(tmp_path))
    calls = []
    scripts = []

    def capture_r_script(script):
        scripts.append(script)
        (output / "ropls_plsda.log").write_text("# fixture R execution; exit_code=0\n")
        (output / "ropls_runtime_info.txt").write_text("ropls_version=fixture-not-a-model-fit\n")
        return 0

    monkeypatch.setattr(s8, "_run_r_script_code", capture_r_script)
    monkeypatch.setattr(s8, "_complete_ropls_opls_outputs", lambda frame, *a, **kw: calls.append(frame))
    raw = asyncio.run(mcp._tool_manager._tools["statistics_supervised_opls_da"].fn(
        str(tmp_path), str(output), metadata_csv=str(metadata),
        parameters={"comparison_groups": ["A", "C"], "n_permutations": 0,
                    "cv_folds": 2, "use_fc_threshold": False}))
    result = json.loads(raw)
    assert result["tool"] == "statistics_supervised_opls_da"
    assert result["result"]["backend"] == "R/ropls"
    assert calls[0].attrs["sample_columns"] == ["a1", "a2", "c1", "c2"]
    assert "crossvalI = 2," in scripts[0]
    matrix = pd.read_csv(output / "_canonical_inputs" / "statistical_input_features.csv")
    roles = pd.read_csv(output / "_canonical_inputs" / "statistical_input_metadata.csv")
    assert set(matrix.columns) == {"feature_id", "mz", "rt_med", "a1", "a2", "c1", "c2"}
    assert set(roles.Group) == {"A", "C"}
    assert metadata.read_bytes() == before
    audit = json.loads((output / "statistics_supervised_adapter.json").read_text())
    assert audit["method"] == "oplsda" and audit["comparison_groups"] == ["A", "C"]
    assert audit["backend_identity"] == "R/ropls"


@pytest.mark.parametrize("invalid", [None, ["A", "missing"], ["A", "QC"], ["A", "A"],
                                     [["A", "B"], ["A", "C"]]])
def test_current_opls_runtime_rejects_invalid_pair_before_r(tmp_path, monkeypatch, invalid):
    import asyncio
    from src.mcp_server.server import mcp
    metadata = _inputs(tmp_path)
    monkeypatch.setattr(s8, "_run_r_script_code", lambda *_: pytest.fail("invalid pair must not run R"))
    output = create_run_directory(tmp_path)
    with pytest.raises(ValueError):
        asyncio.run(mcp._tool_manager._tools["statistics_supervised_opls_da"].fn(
            str(tmp_path), str(output), metadata_csv=str(metadata),
            parameters={"comparison_groups": invalid, "use_fc_threshold": False}))


def test_current_opls_requires_both_declared_groups_in_matrix(tmp_path, monkeypatch):
    import asyncio
    from src.mcp_server.server import mcp
    metadata = _inputs(tmp_path)
    path = tmp_path / "feature_table.csv"
    frame = pd.read_csv(path).drop(columns=["c1", "c2"])
    frame.to_csv(path, index=False)
    monkeypatch.setattr(s8, "_run_r_script_code", lambda *_: pytest.fail("absent pair samples must not run R"))
    output = create_run_directory(tmp_path)
    with pytest.raises(ValueError):
        asyncio.run(mcp._tool_manager._tools["statistics_supervised_opls_da"].fn(
            str(tmp_path), str(output), metadata_csv=str(metadata),
            parameters={"comparison_groups": ["A", "C"], "use_fc_threshold": False}))


def test_reserved_controls_are_not_biological_even_when_labelled_sample(tmp_path):
    from src.tool_capabilities import statistical_metadata_groups
    metadata = _inputs(tmp_path)
    biological, _ = statistical_metadata_groups(str(metadata))
    assert set(biological) == {"A", "B", "C"}
    roles, _ = s8._load_metadata_roles(str(metadata))
    assert set(roles.loc[roles.Role == "sample", "Group"]) == {"A", "B", "C"}
    assert set(s8._load_metadata(str(metadata)).Group) == {"A", "B", "C"}


def test_pair_numeric_facts_do_not_inherit_other_group_transform_failures(tmp_path):
    from src.table_contracts import matrix_numeric_facts
    metadata = _inputs(tmp_path)
    path = tmp_path / "feature_table.csv"
    frame = pd.read_csv(path)
    frame["b1"] = -10.
    frame.to_csv(path, index=False)
    facts = matrix_numeric_facts(str(path), metadata_path=str(metadata), comparison_groups=["A", "C"])
    assert facts["status"] == "verified"
    assert facts["all_measurements"]["n_nonpositive"] == 0
    assert facts["sample_ids"] == ["a1", "a2", "c1", "c2"]


def test_pair_volcano_is_not_pruned_by_full_group_pls(tmp_path):
    from agent_b.preflight import _prune_inapplicable_visualizations
    metadata = _inputs(tmp_path)
    plan = {"steps": [_step(1, "plsda"), _step(2, "oplsda", ["A", "C"])],
            "visualizations": [{"name": "Global volcano", "chart_type": "volcano", "source_step": 1},
                               {"name": "Pair volcano", "chart_type": "volcano", "source_step": 2}]}
    # Retained private legacy-plan input; public workflow coverage is tested above.
    for step, model in zip(plan["steps"], ("plsda", "oplsda")):
        values = step["tool_parameters"][step["tools"][0]]["parameters"]
        step["tools"] = ["SIMCA"]
        step["tool_parameters"] = {"SIMCA": {**values, "model_type": model}}
    _prune_inapplicable_visualizations(plan, metadata_path=str(metadata))
    assert [item["source_step"] for item in plan["visualizations"]] == [2]


def test_registered_mcp_forwards_pair_selection(tmp_path, monkeypatch):
    import asyncio
    import json
    from src.mcp_server.server import mcp
    from src.tools.statistics.supervised import opls_da
    captured = []
    monkeypatch.setattr(opls_da, "run_opls_da", lambda **kw: captured.append(kw) or {"status": "ok"})
    output = create_run_directory(tmp_path)
    raw = asyncio.run(mcp._tool_manager._tools["statistics_supervised_opls_da"].fn(
        str(tmp_path), str(output),
        parameters={"comparison_groups": ["A", "C"], "use_fc_threshold": False}))
    assert captured[0]["comparison_groups"] == ["A", "C"]
    assert "model_type" not in captured[0]
    assert json.loads(raw)["tool"] == "statistics_supervised_opls_da"


@pytest.mark.parametrize("alias", ["PLS-DA", "OPLS-DA"])
def test_current_catalog_aliases_keep_fixed_model_identity(alias):
    model = "plsda" if alias == "PLS-DA" else "oplsda"
    step = _step(1, model)
    old = step["tools"][0]
    step["tools"] = [alias]
    step["tool_parameters"] = {alias: step["tool_parameters"][old]}
    text = "只做PLS-DA" if model == "plsda" else "比较所有生物组的差异"
    plan = _plan([step], text)
    assert _errors(plan, ("A", "B")) == []
    models = validate_tools._statistical_workflow_models(plan, ["A", "B"])
    assert [(row["model"], row["scope"]) for row in models] == [(model, frozenset({"A", "B"}))]
    assert "model_type" not in step["tool_parameters"][alias]["parameters"]


@pytest.mark.parametrize("invalid", [None, ["A", "missing"], ["A", "QC"], ["A", "A"],
                                     [["A", "B"], ["A", "C"]]])
def test_current_opls_rejects_missing_unknown_control_or_nested_pairs(invalid):
    steps = _full_plan(["A", "B", "C"])
    options = steps[1]["tool_parameters"]["statistics_supervised_opls_da"]["parameters"]
    options["comparison_groups"] = invalid
    assert _errors(_plan(steps))


@pytest.mark.parametrize("model", ["plsda", "oplsda"])
def test_public_model_identity_cannot_be_injected(model):
    step = _step(1, model)
    options = step["tool_parameters"][step["tools"][0]]["parameters"]
    options["model_type"] = "oplsda" if model == "plsda" else "plsda"
    plan = _plan([step], "不做监督分析")
    assert _errors(plan, ("A", "B"))
    assert validate_tools._statistical_parameter_errors(step, {"biological_groups": ["A", "B"]})


def test_both_compilation_validators_accept_current_complete_coverage():
    plan = _plan(_full_plan(["A", "B", "C"]))
    for validate in (validate_tools.validate_plan, validate_tools.validate_mcp_plan):
        report = validate(plan, {"biological_groups": ["A", "B", "C"]})
        assert not [row for row in report if row.get("type") == "default_statistical_workflow"], report
