from types import SimpleNamespace

from plan.agents.knowledge_agent import KnowledgeBrief
from plan.agents.scientific_reviewer_agent import ScientificReviewResult
from plan.agents.visualization_report_agent import VisualizationReportPlan
from plan.orchestrator import PlanningOrchestrator
from plan.schema import PlanDocument
from plan.planner import Planner


def test_orchestrator_calls_roles_in_order_and_merges_verified_skills(monkeypatch):
    events = []
    brief = KnowledgeBrief(primary_skill="workflow", supporting_skills=["parameters"])

    class Knowledge:
        ledger = SimpleNamespace(rows={})
        def run(self, inputs):
            events.append(("knowledge", inputs["goal"]))
            return brief

    class Reviewer:
        def review(self, inputs):
            events.append(("review", inputs["plan"]["steps"][0]["step_number"]))
            return ScientificReviewResult(verdict="pass")

    class Visualizer:
        def generate(self, inputs):
            events.append(("visualization", inputs["steps"][0]["step_number"]))
            return VisualizationReportPlan()

    class Core:
        def generate(self, inputs):
            events.append(("core", inputs["goal"]))
            return {"goal": inputs["goal"], "steps": [{
                "step_number": 4, "stage": "data_conversion", "phase": "phase_1",
                "description": "convert", "tools": ["msconvert"],
                "input_filename": "raw", "output_filename": "mzml"}],
                "proposed_core_figures": []}
        def revise(self, inputs):
            raise AssertionError("passing review must not trigger a repair")

    class EmptyKB:
        def as_prompt_context(self, *args, **kwargs): return ""
        def available_skills(self): return []

    planner = SimpleNamespace(kb=EmptyKB(), analysis_context="expert", prompt_audit=[], planning_attempts=[],
                              orchestrator=None, _retrieve_step_evidence=lambda *args: {},
                              _step_evidence_states={}, _attach_evidence=lambda plan, *args: plan,
                              _remember_reviewed_step_evidence=lambda payload: None,
                              _record_planning_attempt=lambda **kwargs: None,
                              _build_input_provenance=Planner._build_input_provenance,
                              _record_provenance=lambda *args: None,
                              _reference_library_ctx=lambda: "", _tool_catalog_ctx=lambda: "",
                              _scientific_review_catalog=lambda: [],
                              _build_plan_candidate=lambda raw, **kwargs: PlanDocument(**raw))
    orchestrator = PlanningOrchestrator(planner, role_agents={
        "knowledge": Knowledge(), "scientific_reviewer": Reviewer(),
        "visualization_report": Visualizer(), "core_planner": Core(),
    })
    monkeypatch.setattr("plan.validate_tools._apply_skill_postprocess",
                        lambda plan, skills, **kwargs: events.append(("skills", skills)) or plan)
    monkeypatch.setattr("plan.validate_tools._prepare_candidate",
                        lambda plan, profile, **kwargs: (plan.model_dump(mode="json"), plan.model_dump(mode="json"), []))
    monkeypatch.setattr("plan.validate_tools.validate_plan", lambda *args, **kwargs: [])

    result, report = orchestrator.run_initial_planning(
        kb=planner.kb, goal="task", data_path="raw", data_desc="facts")
    assert [event[0] for event in events] == ["knowledge", "core", "skills", "review", "visualization"]
    assert events[2][1] == ["workflow", "parameters"]
    assert result.steps[0].step_number == 1
    assert result.method_trace.applied_skill == "workflow"
    assert result.method_trace.applied_skills == ["workflow", "parameters"]
    assert report == []


def test_skill_conflict_requires_core_decision_before_repair_returns(monkeypatch):
    from plan.patch import PlanPatch

    conflict = {"tool": "ms_preprocessing_xcms", "parameter": "parameters.ppm",
        "requested_value": 8, "actual_value": 12, "status": "deviation", "source": "support"}
    plan = PlanDocument(goal="task", steps=[], method_trace={"method_requirements": [conflict]})
    seen = []

    class Core:
        def revise(self, inputs):
            seen.append(inputs)
            decided = {**conflict, "decision": "retain", "decision_reason": "Primary ppm matches instrument mass accuracy."}
            return PlanPatch.model_validate({"patch_reason": "Resolve evidence conflict", "operations": [
                {"op": "update_plan_fields", "data": {"fields": {
                    "method_trace.method_requirements": [decided]}}}]})

    planner = SimpleNamespace(_record_planning_attempt=lambda **kwargs: None)
    orchestrator = PlanningOrchestrator(planner, role_agents={"core_planner": Core()})
    monkeypatch.setattr(orchestrator, "_compile", lambda current, profile:
        (current.model_dump(mode="json"), current.model_dump(mode="json"), []))
    result = orchestrator._repair(plan, {"goal": "task"})
    assert len(seen) == 1
    assert seen[0]["validation_errors"][0]["type"] == "skill_parameter_conflict"
    assert seen[0]["validation_errors"][0]["parameter"] == "parameters.ppm"
    assert result.method_trace.method_requirements[0]["decision_reason"]
