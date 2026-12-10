import asyncio
import json
from pathlib import Path

from agent_b.plan_facts import initialize_final_plan, record_step_failure, record_successful_step
from agent_b.route_editor import apply_action
from src.executor import RunConfig, execute_plan
from src.plan_parser import Stage

from tests.test_executor import make_fake_call


def test_reordered_steps_execute_once_and_still_obtain_b_decisions(tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    observed = []
    calls = []
    fake, _ = make_fake_call()

    def decide(context):
        observed.append(context["step_number"])
        if len(observed) == 1:
            return {"action": "reorder_steps", "route_change": {
                "action": "reorder_steps", "order": [2, 1], "reason": "independent steps"}}
        return {"action": "execute", "parameters": {}}

    async def call(tool, params):
        calls.append(params["output_dir"])
        return await fake(tool, params)

    stages = [Stage(stage=f"feature_detection:{number}:ms_preprocessing_xcms",
        task="Use ms_preprocessing_xcms", tool="ms_preprocessing_xcms",
        parameters={"input_dir": str(input_dir)}, extra={"massomics_step_number": number})
        for number in (1, 2)]
    result = asyncio.run(execute_plan(stages, call_tool=call,
        config=RunConfig(run_output_dir=str(tmp_path / "run"), step_decision_callback=decide)))
    assert observed == [1, 2, 1]
    assert [item.status for item in result.results] == ["route_changed", "success", "success"]
    assert len(calls) == len(set(calls)) == 2


def test_failed_archive_rejects_ancestor_symlink(tmp_path):
    from src.executor import _clean_failed_output_dir

    run = tmp_path / "run"
    outside = tmp_path / "outside"
    run.mkdir()
    output = outside / "result"
    output.mkdir(parents=True)
    (output / "evidence.txt").write_text("retain", encoding="utf-8")
    (run / "steps").symlink_to(outside, target_is_directory=True)
    _clean_failed_output_dir(str(run / "steps" / "result"), str(run), [])
    assert (output / "evidence.txt").read_text() == "retain"
    assert not (run / "_invalidated").exists()


def test_missing_view_returns_to_b_before_matrix_is_materialized(tmp_path):
    matrix = tmp_path / "matrix.csv"
    matrix.write_text("feature_id,S1,S2,S3\nf1,1,2,4\nf2,4,3,2\n")
    observations = []
    call, state = make_fake_call()

    def decide(context):
        observations.append(context)
        assert "table" not in context["parameters"]
        if len(observations) == 1:
            return {"action": "execute", "parameters": {}}
        assert "view" in context["last_result"]["issues"][0]
        return {"action": "retry", "parameters": {"view": "scaled"}}

    stage = Stage(stage="statistics", task="Use statistics_unsupervised_pca",
        tool="statistics_unsupervised_pca", parameters={"feature_namespace": "n", "n_components": 1},
        extra={"module_method": True, "module_input_binding": {
            "parameter": "table", "source": str(matrix), "tool_name": "statistics_unsupervised_pca"}})
    result = asyncio.run(execute_plan([stage], call_tool=call, config=RunConfig(
        run_output_dir=str(tmp_path / "run"), max_retries=2, step_decision_callback=decide)))
    assert result.results[0].status == "success", result.results[0].issues
    assert len(observations) == 2
    assert state["n"] == 1
    assert state["last_args"]["table"]["rows"] == [[1, 4], [2, 3], [4, 2]]


def test_decision_cannot_override_nested_or_outer_managed_paths():
    from src.executor import _decision_parameter_error
    from src.tool_registry import get_tool_registry

    registry = get_tool_registry()
    base = {"input_dir": "/bound", "metadata_csv": "/metadata", "parameters": {}}
    for override in ({"input_dir": "/other"}, {"metadata_csv": "/other"},
                     {"parameters": {"metadata_csv": "/other"}}):
        assert "executor-owned" in _decision_parameter_error(
            "statistics_supervised_pls_da", override, base, registry, has_binding=False)


def test_illegal_scientific_parameter_is_returned_to_b_for_repair(tmp_path):
    from src.tool_registry import get_tool_registry

    matrix = tmp_path / "matrix.csv"
    matrix.write_text("feature_id,S1,S2,S3\nf1,1,2,4\nf2,4,3,2\n")
    registry = get_tool_registry()
    decisions = []
    calls = []

    def decide(context):
        decisions.append(context)
        if len(decisions) == 1:
            return {"action": "execute", "parameters": {}}
        assert "view" in context["last_result"]["issues"][0]
        return {"action": "retry", "parameters": {"view": "linear"}}

    async def call(tool, parameters):
        calls.append(parameters)
        return await make_fake_call()[0](tool, parameters)

    stage = Stage(stage="statistics", task="Use statistics_unsupervised_pca",
        tool="statistics_unsupervised_pca", parameters={"feature_namespace": "n",
        "view": "invalid", "n_components": 1}, extra={"module_method": True,
        "module_input_binding": {"parameter": "table", "source": str(matrix),
                                  "tool_name": "statistics_unsupervised_pca"}})
    result = asyncio.run(execute_plan([stage], call_tool=call, config=RunConfig(
        run_output_dir=str(tmp_path / "run"), max_retries=2, step_decision_callback=decide)))
    assert result.results[0].status == "success", result.results[0].issues
    assert len(decisions) == 2
    assert calls[0]["view"] == "linear"


def test_unrecoverable_sample_identity_mismatch_stops_and_keeps_diagnostic(tmp_path):
    matrix = tmp_path / "matrix.csv"
    matrix.write_text("feature_id,S1,S2\nf1,1,2\nf2,3,4\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nX1,A\nX2,B\n")
    decisions = []
    call, _state = make_fake_call()

    def decide(context):
        decisions.append(context)
        return {"action": "execute", "parameters": {}}

    stage = Stage(stage="statistics", task="Use statistics_univariate_two_group",
        tool="statistics_univariate_two_group", parameters={"feature_namespace": "n",
        "contrast_id": "A_vs_B"}, extra={"module_method": True,
        "module_input_binding": {"parameter": "table", "source": str(matrix),
            "requires_rows": True, "tool_name": "statistics_univariate_two_group"}})
    result = asyncio.run(execute_plan([stage], call_tool=call, config=RunConfig(
        run_output_dir=str(tmp_path / "run"), metadata_csv_path=str(metadata),
        max_retries=3, step_decision_callback=decide)))

    assert result.results[0].status == "failed"
    assert "准备失败" in result.results[0].issues[0]
    assert len(decisions) == 1


def test_inserted_recovery_step_runs_and_both_success_receipts_persist(tmp_path):
    run_dir = tmp_path / "run"
    initialize_final_plan(run_dir, {"goal": "test", "steps": [{
        "step_number": 1, "purpose": "preprocess", "tools": ["ms_preprocessing_xcms"]
    }]})
    call, state = make_fake_call()
    input_dir = tmp_path / "input"
    input_dir.mkdir()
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
                             "parameters": {"input_dir": str(input_dir)}},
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
                  parameters={"input_dir": str(input_dir)},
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
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    decisions = []

    def decision(context):
        decisions.append(context)
        return {"action": "retry", "parameters": {}}

    result = asyncio.run(execute_plan([Stage(
        stage="feature_detection", task="Recover after observed tool error",
        parameters={"input_dir": str(input_dir)},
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
                    "parameters": {}, "reason": "XCMS runtime failed"}
        return {"action": "execute", "parameters": {}}

    from copy import deepcopy

    registry = deepcopy(get_tool_registry())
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
    assert calls[0][1]["input_dir"] == str(input_dir)
    assert decisions[0]["tool_name"] == "ms_preprocessing_xcms"
    assert any(item["tool_name"] == "ms_preprocessing_mzmine" for item in decisions[1:])
    assert all("ms_preprocessing_xcms" not in item["attempted_tool_names"]
               for item in decisions[1:])
    assert result.results[-1].tool_name == "ms_preprocessing_mzmine"
