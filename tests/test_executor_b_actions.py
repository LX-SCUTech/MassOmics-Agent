import asyncio
import json
from pathlib import Path

from agent_b.plan_facts import initialize_final_plan, record_step_failure, record_successful_step
from agent_b.route_editor import apply_action
from src.executor import RunConfig, execute_plan
from src.plan_parser import Stage

from tests.test_executor import make_fake_call


def test_inserted_recovery_step_runs_and_both_success_receipts_persist(tmp_path):
    run_dir = tmp_path / "run"
    initialize_final_plan(run_dir, {"goal": "test", "steps": [{
        "step_number": 1, "purpose": "preprocess", "tools": ["ms_preprocessing_xcms"]
    }]})
    call, state = make_fake_call()
    calls = []

    async def capture(tool_name, parameters):
        calls.append(tool_name)
        return await call(tool_name, parameters)

    def decision(context):
        if context["step_number"] == 1 and context["attempt"] == 1:
            route = apply_action(str(run_dir), {
                "action": "insert_step", "step_number": 1, "after_step": 1,
                "reason": "Retry preprocessing after an alternate backend pass",
                "step": {"purpose": "alternate preprocessing", "tool_candidates": ["ms_preprocessing_mzmine"],
                         "parameters": {}},
            })
            inserted = max(route["steps"], key=lambda item: item["step_number"])
            return {"action": "insert_step", "route_change": {"inserted_step": inserted}}
        return {"action": "execute", "parameters": {}}

    def record(facts):
        number = facts.get("step_number")
        if number is None:
            return
        if facts.get("status") == "success" or not facts.get("status"):
            record_successful_step(run_dir, int(number), facts)
        else:
            record_step_failure(run_dir, int(number), error=facts.get("error", "failed"),
                                tool_name=facts.get("tool_name", ""),
                                parameters=facts.get("effective_parameters"),
                                scientific=facts.get("status") == "scientific_infeasible")

    stage = Stage(stage="feature_detection", task="Use ms_preprocessing_xcms",
                  tool="ms_preprocessing_xcms", extra={"massomics_step_number": 1,
                  "massomics_tool": "ms_preprocessing_xcms"})
    result = asyncio.run(execute_plan([stage], config=RunConfig(
        run_output_dir=str(run_dir), step_decision_callback=decision,
        successful_call_callback=record), call_tool=capture))

    assert [item.status for item in result.results] == ["success", "success"]
    assert calls == ["ms_preprocessing_mzmine", "ms_preprocessing_xcms"]
    assert state["n"] == 2
    final = json.loads((run_dir / "plan_final.json").read_text(encoding="utf-8"))
    assert [step["execution"]["status"] for step in final["steps"]] == ["success", "success"]
    assert final["steps"][1]["route_changes"][0]["action"] == "insert_step"


def test_b_observes_tool_error_after_deterministic_retry_has_no_fix(tmp_path):
    from src.artifact_manifest import ArtifactManifest

    call, _state = make_fake_call(errors_until=1)
    decisions = []

    def decision(context):
        decisions.append(context)
        return {"action": "retry", "parameters": {}}

    result = asyncio.run(execute_plan([Stage(
        stage="feature_detection", task="Recover after observed tool error",
        tool="ms_preprocessing_xcms", extra={"massomics_step_number": 1},
    )], config=RunConfig(run_output_dir=str(tmp_path / "run"), max_retries=2,
        artifact_manifest=ArtifactManifest(), step_decision_callback=decision), call_tool=call))

    assert result.results[0].status == "success"
    assert len(decisions) == 2
    assert decisions[1]["last_result"]["issues"]


def test_switch_tool_rebuilds_clean_stage_and_keeps_b_decision_enabled(tmp_path, monkeypatch):
    from src.tool_registry import get_tool_registry

    call, _state = make_fake_call()
    decisions = []
    calls = []

    async def capture(tool_name, parameters):
        calls.append((tool_name, dict(parameters)))
        return await call(tool_name, parameters)

    def decision(context):
        decisions.append(context)
        if context["tool_name"] == "ms_preprocessing_xcms":
            return {"action": "switch_tool", "tool_name": "ms_preprocessing_mzmine",
                    "parameters": {"input_dir": str(alternate_input)}, "reason": "XCMS runtime failed"}
        return {"action": "execute", "parameters": {}}

    registry = get_tool_registry()
    registry["ms_preprocessing_xcms"] = {"params": {"input_dir": {}, "output_dir": {}, "xcms_only": {}}}
    registry["ms_preprocessing_mzmine"] = {"params": {"input_dir": {}, "output_dir": {}}}
    import src.executor
    import src.plan_validation
    monkeypatch.setattr(src.executor, "get_tool_registry", lambda: registry)
    monkeypatch.setattr(src.plan_validation, "get_tool_registry", lambda: registry)
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    alternate_input = tmp_path / "alternate_input"
    alternate_input.mkdir()
    result = asyncio.run(execute_plan([Stage(
        stage="feature_detection", task="Use ms_preprocessing_xcms", tool="ms_preprocessing_xcms",
        parameters={"input_dir": str(input_dir), "xcms_only": True},
        extra={"tool_candidates": ["ms_preprocessing_xcms", "ms_preprocessing_mzmine"]},
    )], config=RunConfig(run_output_dir=str(tmp_path / "switch"), max_retries=2,
        step_decision_callback=decision), call_tool=capture))

    assert calls
    assert all(name == "ms_preprocessing_mzmine" for name, _ in calls)
    assert calls[0][1].get("xcms_only") is None
    assert calls[0][1]["input_dir"] == str(alternate_input)
    assert decisions[0]["tool_name"] == "ms_preprocessing_xcms"
    assert any(item["tool_name"] == "ms_preprocessing_mzmine" for item in decisions[1:])
    assert result.results[-1].tool_name == "ms_preprocessing_mzmine"
