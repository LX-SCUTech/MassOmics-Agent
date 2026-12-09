"""Same user scope reaches generation/revision/review without inventing cancellations."""
import json

import pytest

from plan.planner import Planner
from plan.schema import PlanDocument
from plan.validate_tools import default_statistical_workflow_facts


def _facts(text):
    return default_statistical_workflow_facts(
        {"method_trace": {"input_provenance": [{"kind": "user_input", "text": text}]}},
        {"biological_groups": ["A", "B", "C", "D", "E", "QC", "BK"]})


@pytest.mark.parametrize("text", [
    "请做PLS-DA", "请做OPLS-DA", "另外比较 A 与 B",
    "不需要改变PLS-DA参数", "不要取消OPLS-DA", "仅当QC通过时做PLS-DA",
    "不要因为论文使用PLS-DA就省略OPLS-DA",
])
def test_mentions_and_conditional_instructions_do_not_cancel_models(text):
    facts = _facts(text)
    assert facts["requires_global_plsda"] is True
    assert len(facts["required_pairs"]) == 10
    assert facts["required_call_count"] == 11


def test_catalog_handoff_includes_same_policy_and_ten_metadata_pairs(monkeypatch):
    planner = object.__new__(Planner)
    planner._data_profile = {"biological_groups": ["A", "B", "C", "D", "E", "QC", "BK"]}
    planner._provenance = [{"kind": "user_input", "text": "请做PLS-DA"}]
    context = planner._statistical_workflow_ctx()
    facts = _facts("请做PLS-DA")
    assert json.dumps(facts, ensure_ascii=False) in context
    assert facts["biological_groups"] == ["A", "B", "C", "D", "E"]


def test_pending_user_feedback_changes_prompt_facts_without_committing_provenance():
    planner = object.__new__(Planner)
    planner._data_profile = {"biological_groups": ["A", "B", "C"]}
    planner._provenance = [{"kind": "user_input", "text": "比较各组"}]
    plan = PlanDocument(goal="compare", steps=[])
    context = planner._statistical_workflow_ctx(plan, user_feedback="不要OPLS-DA")
    assert '"required_pairs": []' in context
    assert planner._provenance == [{"kind": "user_input", "text": "比较各组"}]


def test_no_pls_exemption_still_requires_one_shared_matrix_for_all_pairs():
    from plan.validate_tools import _default_statistical_workflow_errors
    from itertools import combinations
    tool = "statistics_supervised_opls_da"
    steps = [{"step_number": i + 1, "stage": "statistical_analysis", "tools": [tool],
              "tool_parameters": {tool: {"parameters": {"comparison_groups": list(pair),
                                                          "use_fc_threshold": False}}},
              "input_filename": "matrix" if i != 1 else "different_matrix",
              "output_filename": f"stats_{i}"} for i, pair in enumerate(combinations(["A", "B", "C"], 2))]
    plan = {"steps": steps, "method_trace": {"input_provenance": [{"kind": "user_input", "text": "不要PLS-DA"}]}}
    errors = _default_statistical_workflow_errors(plan, {"biological_groups": ["A", "B", "C"]})
    assert any("矩阵" in row["note"] for row in errors)


def test_binary_default_rejects_unrequested_additional_pls():
    from plan.validate_tools import _default_statistical_workflow_errors
    steps = [{"step_number": i + 1, "stage": "statistical_analysis", "tools": [tool],
              "tool_parameters": {tool: {"parameters": {"use_fc_threshold": False}}},
              "input_filename": "matrix", "output_filename": f"stats_{i}"}
             for i, tool in enumerate(["statistics_supervised_opls_da", "statistics_supervised_pls_da"])]
    plan = {"steps": steps, "method_trace": {"input_provenance": [{"kind": "user_input", "text": "比较各组差异"}]}}
    assert _default_statistical_workflow_errors(plan, {"biological_groups": ["A", "B"]})


def test_previous_explicit_cancellation_survives_later_mere_mention():
    facts = default_statistical_workflow_facts({"method_trace": {"input_provenance": [
        {"kind": "user_input", "text": "不要OPLS-DA"},
        {"kind": "user_feedback", "text": "PLS-DA的说明需要更详细"},
    ]}}, {"biological_groups": ["A", "B", "C"]})
    assert facts["required_pairs"] == []
    assert facts["requires_global_plsda"]
