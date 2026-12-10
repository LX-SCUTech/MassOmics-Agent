import json
import pytest

from agent_b.data_probe import probe_table
from agent_b.decision_agent import SingleStepDecisionAgent, StepAction
from agent_b.plan_facts import initialize_final_plan, record_successful_step


def test_probe_table_returns_shape_missingness_head_and_group_counts(tmp_path):
    table = tmp_path / "metadata.csv"
    table.write_text("Sample,Group,Age\nS1,A,20\nS2,B,\nS3,A,22\n", encoding="utf-8")

    result = probe_table(table)

    assert result["status"] == "ok"
    assert result["columns"] == ["Sample", "Group", "Age"]
    assert result["observed_rows"] == 3
    assert result["missing_fraction"]["Age"] == pytest.approx(1 / 3)
    assert result["category_counts"]["Group"] == {"A": 2, "B": 1}
    assert len(result["head"]) == 3


def test_decision_context_preserves_alternate_and_attempted_tool_routes():
    agent = SingleStepDecisionAgent(lambda _messages: "{}")

    context = agent.context({
        "goal": "recover after a runtime failure",
        "available_tool_candidates": ["ms_preprocessing_openms"],
        "attempted_tool_names": ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"],
    })

    assert context["available_tool_candidates"] == ["ms_preprocessing_openms"]
    assert context["attempted_tool_names"] == ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"]


def test_step_loop_inspects_reads_manual_retries_and_continues_after_repeated_error():
    actions = iter([
        StepAction(action="inspect_data", parameters={"path": "matrix.csv"}),
        StepAction(action="read_tool_manual", tool_name="statistics_pca"),
        StepAction(action="execute", tool_name="statistics_pca", parameters={"components": 3}),
        StepAction(action="retry", tool_name="statistics_pca", parameters={"components": 3}),
        StepAction(action="retry", tool_name="statistics_pca", parameters={"components": 3}),
        StepAction(action="retry", tool_name="statistics_pca", parameters={"components": 2}),
    ])
    seen = []

    class Agent(SingleStepDecisionAgent):
        def decide(self, context):
            seen.append(dict(context))
            return next(actions)

    calls = []
    result = Agent(lambda _messages: "{}").run_step(
        {"goal": "inspect groups", "step": {"tool_name": "statistics_pca"}},
        inspect=lambda path: {"path": path, "columns": ["Group"]},
        manual=lambda tool: [{"tool": tool, "text": "manual"}],
        execute=lambda tool, parameters: calls.append((tool, parameters)) or
            ({"success": True} if parameters.get("components") == 2 else
             {"success": False, "error": "invalid component count"}),
    )

    assert result["status"] == "success"
    assert seen[1]["data_facts"]["columns"] == ["Group"]
    assert seen[2]["tool_manual"][0]["tool"] == "statistics_pca"
    assert "相同工具" in seen[5]["repeated_error_hint"]
    assert len(calls) == 4


def test_tool_manual_lookup_is_bound_to_exact_tool_name(tmp_path):
    from plan.knowledge_service import INDEX_FILE, load_skill_for_tool

    skill = tmp_path / "manual" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("---\nname: pca-manual\nkind: tool_documentation\ntools:\n  - statistics_pca\n---\nPCA docs", encoding="utf-8")
    (tmp_path / INDEX_FILE).write_text(json.dumps({"version": 1,
        "skills": [{"name": "pca-manual", "kind": "tool_documentation",
                    "path": str(skill), "sha256": __import__("hashlib").sha256(
                        skill.read_bytes()).hexdigest()}],
        "tool_manuals": {"statistics_pca": ["pca-manual"]}}), encoding="utf-8")

    assert load_skill_for_tool(tmp_path, "statistics_pca")[0]["text"].endswith("PCA docs")
    assert load_skill_for_tool(tmp_path, "statistics_hca") == []


def test_final_plan_persists_framework_owned_success_facts_and_preserves_initial(tmp_path):
    initial = {"goal": "compare groups", "constraints": ["keep groups separate"], "steps": [{
        "purpose": "Run supervised model", "reason": "compare groups",
        "tool_candidates": ["statistics_supervised_pls_da"], "depends_on": []}]}
    path = initialize_final_plan(tmp_path, initial)
    initial["steps"][0]["purpose"] = "mutated after initialization"

    updated = record_successful_step(tmp_path, 1, {
        "tool_name": "statistics_supervised_opls_da", "method_identity": "OPLS-DA",
        "effective_parameters": {"n_components": 2}, "input_paths": ["matrix.csv"],
        "output_paths": ["results/opls"], "metrics": {"r2": 0.81},
    })

    persisted = json.loads(path.read_text(encoding="utf-8"))
    step = persisted["steps"][0]
    assert persisted["goal"] == "compare groups"
    assert step["purpose"] == "Run supervised model"
    assert step["execution"]["tool_name"] == "statistics_supervised_opls_da"
    assert step["execution"]["method_identity"] == "OPLS-DA"
    assert step["execution"]["effective_parameters"] == {"n_components": 2}
    assert step["execution"]["output_paths"] == ["results/opls"]
    assert step["route_change"]["tool_name"] == "statistics_supervised_opls_da"
    assert len(updated["steps"][0]["execution_history"]) == 1
