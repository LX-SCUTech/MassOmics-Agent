"""Bound numeric applicability and explicit A revisions; no API/R execution."""
from copy import deepcopy
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.validate_tools import PlanConstraintError, validate_mcp_plan
from src.table_contracts import matrix_numeric_facts, bound_statistical_numeric_facts
from src.tool_capabilities import (
    explicit_transform_constraints, statistical_transform_applicability,
    statistical_data_precondition_issues, matrix_normalization_capability_issues,
)


def source(tmp_path, values):
    path, meta = tmp_path / "table.csv", tmp_path / "metadata.csv"
    pd.DataFrame({"feature_id": ["f1", "f2"], "mz": [100, 200], "rt_med": [1, 2],
                  "A1": values[0], "B1": values[1]}).to_csv(path, index=False)
    pd.DataFrame({"Sample": ["A1", "B1"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    return path, matrix_numeric_facts(path, metadata_path=meta)


@pytest.mark.parametrize("values,expected", [
    (([0, 2], [1, 3]), ("invalid", "valid", "valid")),
    (([-.5, 2], [1, 3]), ("invalid", "valid", "valid")),
    (([-1, 2], [1, 3]), ("invalid", "invalid", "valid")),
    (([-2, 2], [1, 3]), ("invalid", "invalid", "valid")),
    (([1, 2], [2, 3]), ("valid", "valid", "valid")),
    (([np.nan, 2], [1, 3]), ("invalid", "invalid", "invalid")),
    (([np.inf, 2], [1, 3]), ("invalid", "invalid", "invalid")),
])
def test_observed_domains_expose_registered_choices_without_selecting(tmp_path, values, expected):
    path, facts = source(tmp_path, values)
    parameters = {"model_type": "oplsda", "transform_method": "log10"}
    before = deepcopy((parameters, facts))
    result = statistical_transform_applicability(parameters, numeric_facts=facts)
    methods = result["transforms"]
    assert tuple(methods[name]["numeric_status"] for name in ("log10", "log2p1", "none")) == expected
    assert result["source"].get("source_path", result["source"].get("input_path")) == str(path)
    if facts["status"] == "verified":
        assert result["source"]["source_sha256"] == facts["source_sha256"]
    assert "not scientific suitability" in result["interpretation"]
    assert parameters == before[0] and facts == before[1]
    for name, details in methods.items():
        assert details["applicable"] == (not statistical_data_precondition_issues(
            {"model_type": "oplsda", "transform_method": name}, numeric_facts=facts))


def test_pls_raw_nonfinite_is_invalid_before_constant_row_removal(tmp_path):
    _, facts = source(tmp_path, ([np.nan, 2], [np.nan, 3]))
    assert facts["globally_variable_measurements"]["n_nonfinite"] == 0
    assert facts["all_measurements"]["n_nonfinite"] == 2
    result = statistical_transform_applicability({"model_type": "plsda"}, numeric_facts=facts)
    assert all(item["numeric_status"] == "invalid" and item["applicable"] is False
               for item in result["transforms"].values())
    assert all(item["scopes"][0]["raw_input_n_nonfinite"] == 2
               for item in result["transforms"].values())
    # Infinity is rejected by the canonical reader before summary facts exist.
    _, rejected = source(tmp_path, ([np.inf, 2], [np.inf, 3]))
    assert rejected["status"] == "invalid_numeric_input"
    result = statistical_transform_applicability({"model_type": "plsda"}, numeric_facts=rejected)
    assert all(item["applicable"] is False for item in result["transforms"].values())
    assert all(item["scopes"][0]["raw_input_n_nonfinite"] is None
               for item in result["transforms"].values())


def test_scope_resolution_unknown_and_original_constraints(tmp_path):
    path, facts = source(tmp_path, ([0, 2], [0, 3]))
    pls = statistical_transform_applicability({"model_type": "plsda"}, numeric_facts=facts)
    assert pls["transforms"]["log10"]["applicable"] is True
    auto = statistical_transform_applicability({}, numeric_facts=facts)
    assert auto["transforms"]["log10"]["numeric_status"] == "conditional_on_model_scope"
    assert auto["transforms"]["log10"]["applicable"] is None
    opls = statistical_transform_applicability({}, group_count=2, numeric_facts=facts)
    assert opls["transforms"]["log10"]["applicable"] is False
    # Reference intent is not a prohibition; original prohibitions stay binding.
    reference = explicit_transform_constraints(goal="论文使用log10/Pareto，偏差如实记录")
    assert reference["prohibited_transform_methods"] == []
    constraint = explicit_transform_constraints("不要进行log变换")
    applicable = statistical_transform_applicability({"model_type": "oplsda"}, numeric_facts=facts,
                                                     transform_constraints=constraint)
    assert applicable["transforms"]["log2p1"]["numeric_status"] == "valid"
    assert applicable["transforms"]["log2p1"]["applicable"] is False
    assert applicable["transforms"]["none"]["applicable"] is True


def test_future_producer_unrelated_table_and_missing_raw_facts_are_unknown(tmp_path):
    path, facts = source(tmp_path, ([0, 2], [1, 3]))
    profile = {"matrix_numeric_facts": facts}
    future = str(tmp_path / "future.csv")
    for step, prior in (({"input_filename": future}, [future]),
                        ({"input_filename": str(tmp_path / "unrelated.csv")}, [])):
        bound = bound_statistical_numeric_facts(step, {}, profile, prior_outputs=prior)
        result = statistical_transform_applicability({"model_type": "oplsda"}, numeric_facts=bound)
        assert all(v["numeric_status"] == "unknown" and v["applicable"] is None
                   for v in result["transforms"].values())
        assert result["transforms"]["none"]["scopes"][0]["n_domain_invalid"] is None
    malformed = {"status": "verified", "globally_variable_measurements": facts["globally_variable_measurements"]}
    result = statistical_transform_applicability({"model_type": "plsda"}, numeric_facts=malformed)
    assert all(v["applicable"] is None for v in result["transforms"].values())


def test_real_a_validation_feedback_allows_explicit_pending_revision_without_rewrite(tmp_path):
    path, facts = source(tmp_path, ([0, 2], [1, 3]))
    profile = {"biological_groups": ["A", "B"], "matrix_numeric_facts": facts}
    bad = {"goal": "论文使用log10/Pareto，偏差如实记录", "steps": [{
        "step_number": 1, "phase": "analysis", "stage": "statistical_analysis", "description": "compare",
        "tools": ["statistical_analysis_simca"], "input_filename": str(path), "output_filename": "stats",
        "tool_parameters": {"statistical_analysis_simca": {
            "model_type": "oplsda", "transform_method": "log10", "use_fc_threshold": False}}}],
        "risks": ["If zeros occur, fallback later"]}
    good = deepcopy(bad)
    good["steps"][0]["tool_parameters"]["statistical_analysis_simca"]["transform_method"] = "log2p1"
    good["steps"][0]["description"] = "Source contains observed zeros: explicitly choose log2p1 and record paper deviation"
    good["replan_records"] = [{"version": 2, "diagnostic_facts": ["observed source zero count=1"],
        "reasons": ["transform_method log10 -> log2p1; measured min0 allows latter; paper deviation"],
        "plan_changes": ["pending transform explicitly revised by A"]}]
    responses, requests = iter([bad, good]), []
    def completion(messages):
        requests.append(messages[-1]["content"])
        return json.dumps(next(responses))
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    def prepare(raw):
        errors = [v for v in validate_mcp_plan(raw, profile) if v.get("type") == "data_precondition"]
        if errors:
            raise PlanConstraintError(errors, candidate=raw, phase="replan_from_diagnostics")
        return PlanDocument(**raw)
    result = planner._chat_plan("Replan from observed actual source", phase="replan_from_diagnostics",
                                prepare_candidate=prepare)
    assert len(requests) == 2
    assert '"log10"' in requests[1] and '"log2p1"' in requests[1]
    assert '"numeric_status": "valid"' in requests[1]
    assert "不能只写成" in requests[1] and "论文使用的方法或旧草稿" in requests[1]
    assert "replan_records" in requests[1] and "随后重新审阅" in requests[1]
    assert result.steps[0].tool_parameters["statistical_analysis_simca"]["transform_method"] == "log2p1"
    assert bad["steps"][0]["tool_parameters"]["statistical_analysis_simca"]["transform_method"] == "log10"
    # The host did not choose a different method before A's explicit response.
    assert json.loads(requests[1].split("失败候选（完整 JSON，仅供定位问题，请在此基础上修订）:\n")[1]
                      .split("\n需要修正的校验错误:")[0])["steps"][0]["tool_parameters"]["statistical_analysis_simca"]["transform_method"] == "log10"


@pytest.mark.parametrize("quantity,scale,standards,selected,status", [
    ("peak_area", "linear", ["IS"], None, None),
    ("peak_area", "unknown", ["IS"], None, "data_precondition"),
    ("signal_ratio", "linear", ["IS"], None, "data_precondition"),
    ("peak_height", "linear", [], None, "data_precondition"),
    ("intensity", "linear intensity", ["IS1", "IS2"], None, "mapping_required"),
    ("intensity", "linear intensity", ["IS1", "IS2"], "IS1", None),
])
def test_normalization_guard_uses_verified_source_not_identity(quantity, scale, standards, selected, status):
    result = matrix_normalization_capability_issues({"internal_standard_id": selected}, source_facts={
        "status": "verified", "quantity": quantity, "intensity_scale": scale,
        "internal_standard_ids": standards, "source_path": "bound.csv"})
    assert (result[0]["status"] if result else None) == status
    assert not matrix_normalization_capability_issues({}, source_facts={"status": "unavailable"})
