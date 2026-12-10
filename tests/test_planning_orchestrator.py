from types import SimpleNamespace

from plan.agents.knowledge_agent import KnowledgeBrief
from plan.agents.scientific_reviewer_agent import ScientificReviewResult
from plan.agents.visualization_report_agent import VisualizationReportPlan
from plan.orchestrator import PlanningOrchestrator
from plan.schema import PlanDocument
from plan.planner import Planner
from plan.reviewer import review_loop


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
    assert [event[0] for event in events] == ["knowledge", "core"]
    assert result.steps[0].step_number == 4
    assert result.method_trace.applied_skill == "workflow"
    assert result.method_trace.applied_skills == ["workflow", "parameters"]
    assert result.steps[0].tool_parameters == {}
    assert report == []


def test_route_validation_accepts_multiple_tools_and_candidate_free_direction():
    route = {"goal": "compare samples", "steps": [
        {"step_number": 1, "description": "Inspect sample structure", "tools": [], "depends_on": []},
        {"step_number": 2, "description": "Compare groups", "tools": ["statistics_unsupervised_pca", "statistics_unsupervised_hca"],
         "depends_on": [1]},
    ]}
    assert PlanningOrchestrator._route_errors(route) == []


def test_route_validation_rejects_dependency_cycle():
    route = {"steps": [
        {"step_number": 1, "description": "first", "tools": [], "depends_on": [2]},
        {"step_number": 2, "description": "second", "tools": [], "depends_on": [1]},
    ]}
    assert any(item["type"] == "dependency_cycle"
               for item in PlanningOrchestrator._route_errors(route))


def test_review_loop_renders_and_accepts_plan_document(monkeypatch, capsys):
    plan = PlanDocument(goal="compare tea grades")
    monkeypatch.setattr("builtins.input", lambda _prompt: "ok")

    reviewed, feedbacks = review_loop(SimpleNamespace(), plan)

    assert reviewed is plan
    assert feedbacks == []
    assert "compare tea grades" in capsys.readouterr().out
    assert '"goal": "compare tea grades"' in plan.to_json()
