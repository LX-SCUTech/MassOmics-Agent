import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import run_executor
from act_agent import ActAgent
from plan.schema import PlanDocument
from src.executor import execute_plan
from src.mcp_server.server import _format_tool_result


@pytest.fixture(autouse=True)
def offline_runtime_capability_probes(monkeypatch):
    # These tests exercise plan contracts with injected completion/tool execution.
    # Runtime installation readiness has separate integration coverage.
    from plan.runtime_capabilities import Capability

    monkeypatch.setattr("plan.runtime_capabilities.inspect_candidates", lambda _names: {})
    monkeypatch.setattr("plan.runtime_capabilities.inspect_tool",
                        lambda name, *_args, **_kwargs: Capability(name, "offline fixture", None, "unknown"))


def test_real_phase_boundary_reuses_manifest_and_does_not_repeat_tools(tmp_path, monkeypatch):
    data = tmp_path / "mzml"
    data.mkdir()
    (data / "A.mzML").write_text("fixture")
    meta = tmp_path / "metadata.csv"
    meta.write_text(
        "Sample,Group,SampleType,is_qc,InjectionOrder\n"
        "Q1,QC,qc,true,1\nA,G1,sample,false,2\nB,G2,sample,false,3\n"
        "Q2,QC,qc,true,4\nQ3,QC,qc,true,5\n", encoding="utf-8")
    plan = PlanDocument(**{
        "goal": "Compare groups", "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "prepare", "replanning_budget": 1,
        "steps": [
            {"step_number": 1, "phase": "prepare", "stage": "feature_detection",
             "description": "Extract features", "tools": ["ms_preprocessing_xcms"],
             "input_filename": str(data), "output_filename": "features"},
            {"step_number": 2, "phase": "analyze", "stage": "statistical_analysis",
             "description": "Handle observed missingness", "tools": ["pre_statistics_qc_pipeline"],
             "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "G1_vs_G2"}},
             "input_filename": "features", "output_filename": "finite_features"},
        ]})
    source = tmp_path / "plan.json"
    source.write_text(plan.to_json())
    calls = []

    async def fake_tool(name, args):
        calls.append((name, dict(args)))
        out = Path(args["output_dir"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "feature_table.csv").write_text("feature_id,mz,rt,Q1,A,B,Q2,Q3\nF1,100,20,12,10,15,13,14\nF2,200,30,23,20,25,24,25\n")
        return SimpleNamespace(isError=False, content=[SimpleNamespace(
            type="text", text=_format_tool_result(name, [str(out)]))])

    async def real_core(stages, config):
        return await execute_plan(stages, config=config, call_tool=fake_tool)

    monkeypatch.setattr(run_executor, "execute_plan", real_core)
    class Planner:
        def replan_from_diagnostics(self, original, diagnostic, **kwargs):
            assert diagnostic["data_inventory"]["biological_groups"]["value"] == {"G1": 1, "G2": 1}
            assert kwargs["executed"][0]["phase"] == "prepare"
            assert diagnostic["available_artifacts"]
            revised = original.model_copy(deep=True)
            revised.plan_version += 1
            actual = str(Path(diagnostic["available_artifacts"][0]).parent)
            revised.steps[0].output_filename = actual
            revised.steps[1].input_filename = actual
            return revised

    outcome = ActAgent(plan, plan_path=str(source), data_path=str(data),
                       metadata_path=str(meta), outputspace=str(tmp_path / "outputs"),
                       planner=Planner()).run()
    assert outcome["status"] == "completed", outcome
    assert [name for name, _ in calls] == ["ms_preprocessing_xcms", "pre_statistics_qc_pipeline"]
    from src.table_contracts import normalize_feature_table, read_table
    from src.tools._artifact_resolve import resolve_feature_table_csv
    upstream, _ = normalize_feature_table(read_table(Path(calls[0][1]["output_dir"]) / "feature_table.csv"))
    downstream, _ = normalize_feature_table(read_table(resolve_feature_table_csv(calls[1][1]["input_dir"])))
    assert downstream.set_index("feature_id")[["A", "B"]].equals(upstream.set_index("feature_id")[["A", "B"]])
    root = Path(outcome["run_dir"])
    assert Path(outcome["execution_plan_path"]).name.startswith("execution_plan_full_v")
    assert json.loads(Path(outcome["execution_plan_path"]).read_text())["execution_strategy"] == ""
    manifest = json.loads((root / "artifact_manifest.json").read_text())
    assert {item["logical_name"] for item in manifest["artifacts"]} >= {"features", "finite_features"}
    assert len(json.loads((root / "run_summary.json").read_text())["tool_usage"]) == 2
    assert json.loads((root / "run_summary.json").read_text())["statistics"]["successful"] == 2
    assert (root / "replan_trace.json").is_file()


def test_failed_replanning_saves_candidate_and_audit_before_downstream(tmp_path, monkeypatch):
    from plan.validate_tools import PlanConstraintError

    data = tmp_path / "mzml"
    data.mkdir()
    (data / "A.mzML").write_text("fixture")
    meta = tmp_path / "metadata.csv"
    meta.write_text(
        "Sample,Group,SampleType,is_qc,InjectionOrder\n"
        "Q1,QC,qc,true,1\nA,G1,sample,false,2\nB,G2,sample,false,3\n"
        "Q2,QC,qc,true,4\nQ3,QC,qc,true,5\n", encoding="utf-8")
    plan = PlanDocument(**{
        "goal": "Compare groups", "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "prepare", "replanning_budget": 1,
        "steps": [
            {"step_number": 1, "phase": "prepare", "stage": "feature_detection",
             "description": "Extract features", "tools": ["ms_preprocessing_xcms"],
             "input_filename": str(data), "output_filename": "features"},
            {"step_number": 2, "phase": "analyze", "stage": "statistical_analysis",
             "description": "Handle missingness", "tools": ["pre_statistics_qc_pipeline"],
             "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "G1_vs_G2"}},
             "input_filename": "features", "output_filename": "finite_features"},
        ]})
    source = tmp_path / "plan.json"
    source.write_text(plan.to_json())
    candidate = json.loads(plan.to_json())
    candidate["steps"][1]["input_filename"] = "unavailable_features"
    violations = [{"step": 2, "type": "input_contract", "path": "input_filename",
                   "note": "No observed artifact supplies unavailable_features"}]
    audit = [{"phase": "contract_revision", "candidate_number": 3}]
    attempts = [{"attempt": 3, "status": "rejected", "violations": violations}]
    calls = []

    async def fake_tool(name, args):
        calls.append(name)
        out = Path(args["output_dir"])
        out.mkdir(parents=True, exist_ok=True)
        (out / "feature_table.csv").write_text("feature_id,mz,rt,Q1,A,B,Q2,Q3\nF1,100,20,12,10,15,13,14\nF2,200,30,23,20,25,24,25\n")
        return SimpleNamespace(isError=False, content=[SimpleNamespace(
            type="text", text=_format_tool_result(name, [str(out)]))])

    async def real_core(stages, config):
        return await execute_plan(stages, config=config, call_tool=fake_tool)

    class Planner:
        prompt_audit = audit
        planning_attempts = attempts

        def replan_from_diagnostics(self, original, diagnostic, **kwargs):
            assert diagnostic["available_artifacts"]
            assert kwargs["executed"][0]["phase"] == "prepare"
            raise PlanConstraintError(violations, candidate=candidate,
                                      phase="contract_revision", origin="model", attempts=3)

    monkeypatch.setattr(run_executor, "execute_plan", real_core)
    outcome = ActAgent(plan, plan_path=str(source), data_path=str(data),
                       metadata_path=str(meta), outputspace=str(tmp_path / "outputs"),
                       planner=Planner()).run()
    assert outcome["status"] != "completed"
    assert outcome["exit_code"] == 3
    assert calls == ["ms_preprocessing_xcms"]
    root = Path(outcome["run_dir"])
    failure_dir = root / "replanning_failure" / "attempt_1"
    failure = json.loads((failure_dir / "planning_failure.json").read_text())
    assert failure["status"] == "planning_failed"
    assert failure["phase"] == "contract_revision"
    assert failure["origin"] == "model"
    assert failure["trigger_phase"] == "prepare"
    assert failure["attempts"] == 3
    assert failure["violations"] == violations
    assert failure["downstream_executed"] is False
    assert json.loads((failure_dir / failure["candidate_file"]).read_text()) == candidate
    assert json.loads((failure_dir / "planning_prompt_audit.json").read_text()) == audit
    assert json.loads((failure_dir / "planning_attempts.json").read_text()) == attempts
    trace = json.loads((root / "replan_trace.json").read_text())
    assert "PlanConstraintError" in trace["replan_error"]
    assert trace["executed_phases"] == ["prepare"]


def test_phase_selection_handles_multiple_tools_per_step():
    from src.plan_parser import Stage
    stages = [Stage(stage=str(i), extra={"phase": phase})
              for i, phase in enumerate(["prepare", "prepare", "analyze"])]
    assert run_executor._select_stages_by_phase(stages, "analyze", ["prepare", "analyze"]) == stages[2:]


def test_legacy_plan_stays_one_shot(monkeypatch):
    plan = PlanDocument(goal="Legacy")
    monkeypatch.setattr(ActAgent, "run_one_shot", lambda self: {"legacy": True})
    assert ActAgent(plan).run() == {"legacy": True}


def test_registered_xcms_tuple_parameters_reject_comma_strings():
    from plan.validate_tools import _dispatch_plan_errors
    from src.tool_registry import get_tool_registry

    assert "parameters" in get_tool_registry()["ms_preprocessing_xcms"]["params"]
    step = {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"],
            "input_filename": "mzml", "output_filename": "features", "tool_parameters": {
                "ms_preprocessing_xcms": {"parameters": {"peakwidth": "5,50", "prefilter": "3,10"}}}}
    errors = _dispatch_plan_errors({"steps": [step]})
    assert any("peakwidth" in row["note"] for row in errors)
    assert any("prefilter" in row["note"] for row in errors)
    step["tool_parameters"]["ms_preprocessing_xcms"]["parameters"] = {
        "peakwidth": [5, 50], "prefilter": [3, 10]}
    assert _dispatch_plan_errors({"steps": [step]}) == []


def test_model_cannot_self_certify_evidence():
    from plan.planner import Planner
    payload = {"goal": "g", "steps": [{"step_number": 1, "description": "inspect",
        "tools": ["tool"], "evidence_status": "verified", "evidence_reason": "trust me",
        "confidence": 0.99, "relevance_score": 1.0}]}
    clean = Planner._sanitize_plan_dict(payload)
    step = PlanDocument(**clean).steps[0]
    assert step.evidence_status == "unverified"
    assert step.confidence == step.relevance_score == 0
    assert step.evidence_reason == ""


def test_replanner_requires_completed_producer_in_full_plan():
    from plan.planner import Planner
    from plan.tool_decisions import refresh_tool_decisions

    base = {"goal": "generic task", "execution_strategy": "staged_autonomous_replanning",
            "exploration_phase": "prepare", "replanning_budget": 2, "steps": [
        {"step_number": 1, "phase": "prepare", "stage": "feature_detection", "description": "extract",
         "tools": ["ms_preprocessing_xcms"], "input_filename": "/input", "output_filename": "features"},
        {"step_number": 2, "phase": "analyze", "stage": "statistical_analysis", "description": "handle",
         "tools": ["pre_statistics_qc_pipeline"],
             "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "G1_vs_G2"}}, "input_filename": "features",
         "output_filename": "finite_features"}]}
    pending_only = json.loads(json.dumps(base))
    pending_only["steps"] = pending_only["steps"][1:]
    pending_only["exploration_phase"] = "analyze"
    for payload in (base, pending_only):
        payload["tool_selection_version"] = 1
        refresh_tool_decisions(payload)
        for decision in payload["method_trace"]["tool_decisions"]:
            decision.update(decision_reason="Current data contract supports this choice", evidence_sufficiency="limited")
    responses = iter([pending_only, base])
    prompts = []
    def completion(messages):
        prompts.append(messages[-1]["content"])
        return json.dumps(next(responses))
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    result = planner.replan_from_diagnostics(PlanDocument(**base), {"phase_id": "prepare"},
        data_profile={"stage": "converted", "platform": "lcms"},
        executed=[{"phase": "prepare", "steps": [{"step_number": 1}]}])
    assert [(step.phase, step.step_number) for step in result.steps] == [("prepare", 1), ("analyze", 2)]
    assert len(prompts) == 2
    assert "缺少已完成步骤" in prompts[1]


@pytest.mark.parametrize("explain", [False, True])
def test_completed_scientific_parameter_change_requires_a_specific_reason(explain):
    from plan.planner import Planner
    from plan.tool_decisions import refresh_tool_decisions

    base = {"goal": "Compare metabolites", "tool_selection_version": 1,
        "execution_strategy": "staged_autonomous_replanning", "exploration_phase": "prepare",
        "replanning_budget": 2, "steps": [{"step_number": 1, "phase": "prepare",
            "stage": "feature_detection", "tools": ["ms_preprocessing_mzmine"],
            "description": "Extract measured features", "input_filename": "/mzml", "output_filename": "features",
            "tool_parameters": {"ms_preprocessing_mzmine": {"parameters": {"workflow": "official", "group_mz_ppm_tol": 10}}}}]}
    bad = json.loads(json.dumps(base))
    bad["steps"][0]["tool_parameters"]["ms_preprocessing_mzmine"] = {"parameters": {"workflow": "official", "group_mz_tol": 10}}
    bad["replan_records"] = [{"version": 2, "trigger_phase": "prepare",
        "diagnostic_facts": ["Observed missing values"], "reasons": ["Add missing value handling"]}]
    justified = json.loads(json.dumps(bad))
    justified["steps"][0]["tool_parameters"]["ms_preprocessing_mzmine"]["parameters"]["group_mz_tol"] = .01
    justified["replan_records"][0].update(diagnostic_facts=["Observed calibrated centroid m/z precision"],
        reasons=["Replace group_mz_ppm_tol=10 ppm with group_mz_tol=0.01 Da based on observed calibrated precision"])
    for payload in (base, bad, justified):
        refresh_tool_decisions(payload)
        for row in payload["method_trace"]["tool_decisions"]:
            row.update(decision_reason="A selected registered feature extraction for current data",
                       evidence_sufficiency="limited")
    responses = iter([bad, justified if explain else base])
    prompts = []

    def completion(messages):
        prompts.append(messages[-1]["content"])
        return json.dumps(next(responses))

    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    result = planner.replan_from_diagnostics(PlanDocument(**base), {"phase_id": "prepare"},
        data_profile={"stage": "converted", "platform": "lcms"},
        executed=[{"phase": "prepare", "steps": [{"step_number": 1}]}])
    assert len(prompts) == 2
    assert "group_mz_ppm_tol" in prompts[1]
    assert "group_mz_tol" in prompts[1]
    expected = {"workflow": "official", "group_mz_tol": .01} if explain else {"workflow": "official", "group_mz_ppm_tol": 10}
    assert result.steps[0].tool_parameters["ms_preprocessing_mzmine"]["parameters"] == expected


def test_mzmine_grouping_units_follow_real_nested_producer_boundary():
    from src.tool_catalog import CATALOG_ENTRIES, producer_parameter_contracts
    from src.tools.ms_preprocessing.mzmine import _build_official_pipeline_batch_xml
    from src.tool_registry import get_tool_registry

    assert "parameters" in get_tool_registry()["ms_preprocessing_mzmine"]["params"]
    entry = next(row for row in CATALOG_ENTRIES if row["keyword"] == "ms_preprocessing_mzmine")
    contract = producer_parameter_contracts(entry)[0]["parameters"]
    assert {"group_mz_tol", "group_mz_ppm_tol"} <= contract.keys()
    xml = _build_official_pipeline_batch_xml(
        ["sample.mzML"], "features", "centroid", 100.0, 10.0,
        group_mz_tol=.0123, group_mz_ppm_tol=7.0)
    assert "<absolutetolerance>0.0123</absolutetolerance>" in xml
    assert "<ppmtolerance>7.0</ppmtolerance>" in xml


@pytest.mark.parametrize("repair", [True, False])
def test_replanner_returns_unsupported_compiled_parameter_to_a(repair):
    from plan.planner import Planner
    from plan.tool_decisions import refresh_tool_decisions
    from plan.validate_tools import PlanConstraintError

    base = {"goal": "Compare metabolites", "tool_selection_version": 1,
        "execution_strategy": "staged_autonomous_replanning", "exploration_phase": "prepare",
        "replanning_budget": 2, "steps": [
            {"step_number": 1, "phase": "prepare", "stage": "feature_detection",
             "description": "Extract features and spectra", "tools": ["ms_preprocessing_xcms"],
             "input_filename": "/input", "output_filename": "features",
             "tool_parameters": {"ms_preprocessing_xcms": {"parameters": {"extract_ms2": True}}}},
            {"step_number": 2, "phase": "annotate", "stage": "library_matching",
             "description": "Match observed spectra", "tools": ["identification_cfmid"],
             "input_filename": "features", "output_filename": "annotation",
             "tool_parameters": {"identification_cfmid": {"parameters": {"top_k": 3, "ppm_tol": 10.0}}}}]}
    bad = json.loads(json.dumps(base))
    bad["steps"][1]["tool_parameters"]["identification_cfmid"]["parameters"]["ion_mode"] = "positive"
    for payload in (base, bad):
        refresh_tool_decisions(payload)
        for row in payload["method_trace"]["tool_decisions"]:
            row.update(decision_reason="A selected a registered method for the observed spectra",
                       evidence_sufficiency="limited")
    responses = iter([bad, base] if repair else [bad] * 3)
    prompts = []

    def completion(messages):
        prompts.append(messages[-1]["content"])
        return json.dumps(next(responses))

    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    kwargs = {"data_profile": {"stage": "converted", "platform": "lcms"},
              "executed": [{"phase": "prepare", "steps": [{"step_number": 1}]}]}
    if repair:
        result = planner.replan_from_diagnostics(PlanDocument(**base), {"phase_id": "prepare"}, **kwargs)
        params = result.steps[1].tool_parameters["identification_cfmid"]["parameters"]
        assert params == {"top_k": 3, "ppm_tol": 10.0}
        assert result.goal == "Compare metabolites"
        assert len(prompts) == 2
    else:
        with pytest.raises(PlanConstraintError) as caught:
            planner.replan_from_diagnostics(PlanDocument(**base), {"phase_id": "prepare"}, **kwargs)
        assert caught.value.attempts == len(prompts) == 3
        assert "ion_mode" in str(caught.value)
    assert "ion_mode" in prompts[1]
    assert "identification_cfmid" in prompts[1]


def test_current_artifact_filter_excludes_obsolete_attempts(tmp_path):
    from src.active_artifacts import current_artifact_filter
    old = tmp_path / "steps" / "s" / "attempt_1" / "result.csv"
    new = tmp_path / "steps" / "s" / "attempt_2" / "result.csv"
    (tmp_path / "replan_trace.json").write_text("{}")
    (tmp_path / "artifact_manifest.json").write_text(json.dumps({"artifacts": [{"output_dir": str(new.parent)}]}))
    accept = current_artifact_filter(tmp_path)
    assert accept(new)
    assert not accept(old)


def test_replanner_repairs_observed_missing_input_before_statistics():
    from plan.planner import Planner
    base = {
        "goal": "Compare groups", "execution_strategy": "staged_autonomous_replanning",
        "exploration_phase": "prepare", "replanning_budget": 1,
        "steps": [
            {"step_number": 1, "phase": "prepare", "stage": "feature_detection",
             "description": "Extract features", "tools": ["ms_preprocessing_xcms"],
             "input_filename": "/input", "output_filename": "features"},
            {"step_number": 3, "phase": "analyze", "stage": "statistical_analysis",
             "description": "Compare", "tools": ["statistics_supervised_pls_da"],
             "input_filename": "features", "output_filename": "statistics",
             "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {"contrast_id": "A_vs_B"}}}},
        ]}
    repaired = json.loads(json.dumps(base))
    repaired["steps"].insert(1, {"step_number": 2, "phase": "prepare", "stage": "statistical_analysis",
        "description": "Handle observed missingness", "tools": ["pre_statistics_qc_pipeline"],
             "tool_parameters": {"pre_statistics_qc_pipeline": {"contrast_id": "G1_vs_G2"}},
        "input_filename": "features", "output_filename": "finite_features"})
    repaired["steps"][-1]["input_filename"] = "finite_features"
    from plan.tool_decisions import refresh_tool_decisions
    for payload in (base, repaired):
        payload["tool_selection_version"] = 1
        refresh_tool_decisions(payload)
        for decision in payload["method_trace"]["tool_decisions"]:
            decision.update(decision_reason="Synthetic planner selects this registered tool from current contracts",
                            evidence_sufficiency="limited")
    responses = iter([base, repaired])
    prompts = []
    def completion(messages):
        prompts.append(messages[-1]["content"])
        try:
            return json.dumps(next(responses))
        except StopIteration:
            pytest.fail("Unexpected extra plan response requested:\n" + prompts[-1])
    kb = SimpleNamespace(generic_only=True)
    planner = Planner(kb, completion=completion)
    diagnostic = {"phase_id": "prepare", "preprocessing_facts": {"feature_tables": [
        {"source": "features", "status": "observed", "facts": {
            "missing_count": {"value": 4, "status": "observed", "source": "features"},
            "nonfinite_count": {"value": 0, "status": "observed", "source": "features"}}}]}}
    result = planner.replan_from_diagnostics(PlanDocument(**base), diagnostic,
        data_profile={"stage": "raw", "platform": "lcms", "biological_groups": ["A", "B"]}, executed=[{"phase": "prepare", "steps": [{"step_number": 1}]}])
    assert len(prompts) == 2
    assert "实测特征矩阵存在缺失值" in prompts[-1]
    assert result.steps[1].tools == ["pre_statistics_qc_pipeline"]
    assert result.plan_version == 2


def test_diagnostic_replan_without_decisions_gets_separate_a_review(monkeypatch):
    from plan.planner import Planner
    from plan.tool_decisions import refresh_tool_decisions, decision_errors
    base = {"goal": "Compare observed matrix", "tool_selection_version": 1,
        "execution_strategy": "staged_autonomous_replanning", "exploration_phase": "prepare",
        "replanning_budget": 1, "steps": [{"step_number": 1, "phase": "prepare",
            "stage": "statistical_analysis", "description": "Compare groups",
            "tools": ["statistics_supervised_pls_da"], "input_filename": "features", "output_filename": "stats",
            "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {"contrast_id": "A_vs_B"}}}}]}
    reviewed = json.loads(json.dumps(base))
    refresh_tool_decisions(reviewed)
    row = reviewed["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A selected PLS-DA for finite observed matrix", evidence_sufficiency="limited",
               review_reason="A reviewed diagnostic replan contract")
    responses = iter([base, {"tool_decisions": [row]}])
    requests = []
    def completion(messages):
        requests.append(messages)
        if len(requests) == 2:
            assert "审阅当前已编译步骤" in messages[-1]["content"], messages[-1]["content"]
        return json.dumps(next(responses))
    planner = Planner(SimpleNamespace(generic_only=True), completion=completion)
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "synthetic registered contracts")
    result = planner.replan_from_diagnostics(PlanDocument(**base), {"phase_id": "prepare"},
        data_profile={"stage": "table", "platform": "lcms", "kinds": ["table_feature"],
                      "biological_groups": ["A", "B"]})
    assert len(requests) == 2
    assert result.method_trace.tool_decisions[0]["decision_reason"] == row["decision_reason"]
    assert decision_errors(json.loads(result.to_json()), {"statistics_supervised_pls_da": {}}) == []


def test_preflight_parameter_change_requires_a_review(tmp_path, monkeypatch):
    import act_agent
    from plan.tool_decisions import refresh_tool_decisions
    payload = {"goal": "x", "tool_selection_version": 1, "steps": [{
        "step_number": 1, "phase": "prepare", "stage": "feature_detection", "description": "Extract features",
        "tools": ["ms_preprocessing_xcms"], "input_filename": "raw", "output_filename": "features"}]}
    refresh_tool_decisions(payload)
    row = payload["method_trace"]["tool_decisions"][0]
    row.update(decision_reason="A reviewed choice", evidence_sufficiency="limited")
    plan = PlanDocument(**payload)
    calls = []
    def preflight(document, **kwargs):
        document["steps"][0]["tool_parameters"] = {"ms_preprocessing_xcms": {"parameters": {"blank_pattern": "BK-"}}}
        return document, [{"type": "set_parameter"}]
    class Reviewer:
        def review_tool_decisions(self, current):
            calls.append(current)
            updated = json.loads(current.to_json())
            refresh_tool_decisions(updated)
            decision = updated["method_trace"]["tool_decisions"][0]
            decision.update(decision_reason="A reviewed metadata-derived blank pattern", evidence_sufficiency="limited",
                            review_reason="approved current contract")
            decision.pop("status", None)
            return PlanDocument(**updated)
    monkeypatch.setattr(act_agent, "prepare_execution_plan", preflight)
    agent = ActAgent(plan, planner=Reviewer())
    path, _ = agent._preflight_full_plan(plan, tmp_path)
    assert len(calls) == 1
    assert calls[0].method_trace.tool_decisions[0]["status"] == "stale"
    assert json.loads(Path(path).read_text())["steps"][0]["tool_parameters"]["ms_preprocessing_xcms"]["parameters"]["blank_pattern"] == "BK-"


def test_manifest_alias_restore_preserves_reviewed_decision_fingerprint(tmp_path):
    from plan.tool_decisions import refresh_tool_decisions, step_fingerprint
    payload = {"goal": "x", "tool_selection_version": 1, "steps": [{"step_number": 1,
        "phase": "prepare", "stage": "feature_detection", "description": "extract",
        "tools": ["ms_preprocessing_xcms"], "input_filename": "raw", "output_filename": "features"}]}
    old = PlanDocument(**payload)
    revised = old.model_copy(deep=True)
    revised.steps[0].output_filename = str(tmp_path / "physical")
    updated = json.loads(revised.to_json());refresh_tool_decisions(updated);revised = PlanDocument(**updated)
    decision = revised.method_trace.tool_decisions[0]
    decision['reviewed_step_fingerprint'] = decision['step_fingerprint']
    agent = ActAgent(old)
    agent._executed_phases = {'prepare'}
    agent._artifact_manifest = SimpleNamespace(to_dict=lambda: {'artifacts': [
        {'logical_name': 'features', 'output_dir': str(tmp_path / 'physical'), 'files': []}]})
    agent._restore_artifact_aliases(old, revised)
    assert revised.steps[0].output_filename == 'features'
    assert decision['step_fingerprint'] == step_fingerprint(revised.steps[0].model_dump())
    assert decision['reviewed_step_fingerprint'] == decision['step_fingerprint']
    assert decision['binding_transformations'][0]['kind'] == 'manifest_physical_to_logical_alias'
