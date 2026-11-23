from __future__ import annotations

import asyncio

from plan.trial import TrialController
from src.artifact_manifest import ArtifactManifest
from src.executor import RunConfig, StageResult, execute_plan
from src.massomics_adapter import adapt_massomics_plan
from src.plan_parser import Stage


def _registry(*tools):
    return {
        name: {"params": {"input_dir": {}, "output_dir": {}}, "required": []}
        for name in tools
    }


def test_trial_controller_stops_at_budget_and_keeps_outputs_isolated():
    controller = TrialController(["a", "b"], budget_seconds=3)
    summary = controller.execute(
        lambda candidate, remaining: {
            "candidate": candidate,
            "elapsed_seconds": 3,
            "manifest": {"candidate": candidate},
        }
    )
    assert summary["status"] == "budget_exhausted"
    assert len(summary["runs"]) == 1
    assert summary["runs"][0]["output_isolated"] is True
    assert summary["runs"][0]["formal_input_bound"] is False


def test_post_trial_a_selection_is_recorded_without_publishing_subset():
    from plan.trial import record_trial_selection
    trials = {"step_1": {"status": "unresolved", "candidates": ["A", "B"],
                         "runs": [{"candidate": "B", "status": "success"}]}}
    result = record_trial_selection(trials, [{"step_number": 1, "selected_tool": "B",
           "decision_reason": "Observed QC repeatability and blank limits", "evidence_sufficiency": "limited"}])
    assert result["step_1"]["status"] == "selected"
    assert result["step_1"]["selected_output_tool"] == "B"
    assert result["step_1"]["formal_input_binding"] is False
    assert trials["step_1"]["status"] == "unresolved"


def test_trial_adapter_defers_formal_output_alias_until_selection():
    plan = {
        "goal": "feature extraction trial",
        "steps": [{
            "step_number": 1,
            "stage": "feature_detection",
            "mode": "comparison",
            "tools": ["XCMS-Centwave", "KPIC"],
            "trial": {"budget_seconds": 42, "budget_adjustment_reason": "small mocked input",
                      "unresolved_question": "Compare feasible peak extraction candidates"},
            "output_filename": "features",
        }],
    }
    stages = adapt_massomics_plan(
        plan,
        data_path="/input/raw",
        registry=_registry("data_preprocessing_xcms", "data_preprocessing_kpic"),
    )
    assert len(stages) == 2
    assert all("features" not in s.extra["publish_artifacts"] for s in stages)
    assert all(s.extra["publish_artifacts"] == [] for s in stages)
    assert all(s.extra["trial"]["budget_seconds"] == 42 for s in stages)


def test_trial_candidates_accept_the_same_catalog_aliases_as_tools():
    from src.massomics_adapter import adapt_massomics_plan

    stages = adapt_massomics_plan({"goal": "trial", "steps": [{
        "step_number": 1, "stage": "feature_detection", "tools": ["data_preprocessing_mzmine"],
        "input_filename": "converted", "output_filename": "features",
        "trial": {"candidates": ["MZmine-Pipeline"], "unresolved_question": "runtime compatibility"},
        "tool_parameters": {"data_preprocessing_mzmine": {"workflow": "official", "export_ms2": True}}
    }]}, data_path="/input/mzml", registry={"data_preprocessing_mzmine": {
        "params": {"input_dir": {}, "output_dir": {}, "workflow": {}, "export_ms2": {}}, "required": []}})
    assert stages[0].extra["trial"]["candidates"] == ["MZMine-Pipeline"]


def test_representative_subset_uses_roles_and_covers_groups(tmp_path):
    from plan.trial import representative_subset
    raw = tmp_path / "raw"
    raw.mkdir()
    ids = ["q1", "q2", "q3", "blank", "a", "b"]
    for sample in ids:
        (raw / (sample + ".mzML")).write_text("data")
    meta = tmp_path / "metadata.csv"
    meta.write_text("Sample,Group,Role,Injection_Order\nq1,Q,qc,1\nq2,Q,qc,3\nq3,Q,qc,6\nblank,B,blank,2\na,A,sample,4\nb,BioB,sample,5\n")
    audit = representative_subset(str(raw), str(meta), str(tmp_path / "subset"))
    assert audit["roles"] == {"qc": 3, "blank": 1}
    assert set(audit["sample_ids"]) == set(ids)
    assert audit["formal_input_bound"] is False


def _trial_stages(raw_dir, *, budget=1800, selected=None):
    return [Stage(
        stage="feature_detection:" + tool, task="Use " + tool, tool=tool,
        parameters={"input_dir": str(raw_dir)},
        extra={"publish_artifacts": ["features"], "trial": {
            "group": "step_1", "candidate": tool, "candidates": ["a", "b"],
            "budget_seconds": budget, "selected_output_tool": selected,
            "budget_adjustment_reason": "bounded mocked execution" if budget != 1800 else "",
        }},
    ) for tool in ("a", "b")]


def test_new_plan_does_not_insert_implicit_conversion(monkeypatch, tmp_path):
    import src.executor as executor
    monkeypatch.setattr(executor, "get_tool_registry", lambda: {
        "a": {"params": {"input_dir": {}, "output_dir": {}}, "category": "feature_detection"}})
    def forbidden(*args):
        raise AssertionError("new autonomous plan must not inject a default conversion tool")
    monkeypatch.setattr(executor, "_ensure_input_conversion", forbidden)
    async def stage_call(st, *args):
        return StageResult(stage=st.stage, status="success", tool_name="a")
    monkeypatch.setattr(executor, "_execute_stage", stage_call)
    stage = Stage(stage="extract", tool="a", task="Use a",
                  parameters={"input_dir": str(tmp_path)}, extra={"tool_selection_version": 1})
    result = asyncio.run(execute_plan([stage], config=RunConfig(run_output_dir=str(tmp_path / "out")),
                                     call_tool=lambda *args: None))
    assert result.results[0].status == "success"


def test_executor_interrupts_first_candidate_at_total_budget(monkeypatch, tmp_path):
    import src.executor as executor
    calls = []
    monkeypatch.setattr(executor, "get_tool_registry", lambda: {
        tool: {"params": {"input_dir": {}, "output_dir": {}}, "category": "feature_detection"}
        for tool in ("a", "b")
    })
    async def stage_call(st, vs, cfg, reg, call_tool, dirs, stats):
        assert cfg.max_retries == 1
        assert cfg.artifact_manifest is None
        calls.append(st.tool)
        await asyncio.sleep(2)
        raise AssertionError("must time out")
    monkeypatch.setattr(executor, "_execute_stage", stage_call)
    result = asyncio.run(execute_plan(
        _trial_stages(tmp_path, budget=1),
        config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=lambda *_: None,
    ))
    assert calls == ["a"]
    assert result.trials["step_1"]["status"] == "budget_exhausted"
    assert result.results[1].status == "skipped"


def test_selected_trial_stays_out_of_formal_manifest_and_downstream(monkeypatch, tmp_path):
    import src.executor as executor
    calls = []
    monkeypatch.setattr(executor, "get_tool_registry", lambda: {
        tool: {"params": {"input_dir": {}, "output_dir": {}}, "category": "feature_detection"}
        for tool in ("a", "b", "c")
    })
    async def stage_call(st, vs, cfg, reg, call_tool, dirs, stats):
        assert cfg.max_retries == 1
        assert cfg.artifact_manifest is None
        calls.append(st.tool)
        dirs.append({"output_dir": vs.output_dir, "tool": st.tool})
        stats["success"] += 1
        return StageResult(stage=st.stage, status="success", tool_name=st.tool,
                           output_dir=vs.output_dir, structured={"files_created": []})
    monkeypatch.setattr(executor, "_execute_stage", stage_call)
    stages = _trial_stages(tmp_path, selected="a")
    stages.append(Stage(stage="statistics", task="Use c", tool="c",
                        parameters={"input_dir": "artifact://features"}))
    manifest = ArtifactManifest()
    result = asyncio.run(execute_plan(
        stages, config=RunConfig(run_output_dir=str(tmp_path / "run"), artifact_manifest=manifest),
        call_tool=lambda *_: None,
    ))
    assert calls == ["a", "b"]
    assert len({r.output_dir for r in result.results[:2]}) == 2
    assert result.trials["step_1"]["status"] == "unresolved"
    assert result.trials["step_1"]["formal_input_binding"] is False
    assert all(r["formal_input_bound"] is False for r in result.trials["step_1"]["runs"])
    assert manifest.logical_names() == []
    assert result.stage_output_dirs == []
    assert result.results[-1].status == "skipped"
