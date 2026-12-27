"""Hand the confirmed CLI or Web route to Agent B in its reserved run directory."""

from dataclasses import dataclass
from pathlib import Path

from plan.schema import LightweightPlan, LightweightPlanStep, PlanDocument, execution_mode
from run_executor import CONFIRMED_PLAN, run_execution, save_confirmed_document
from src.run_directories import existing_run_directory


def _lightweight_plan_payload(plan):
    """Serialize the immutable A handoff without execution parameters or paths."""
    steps = []
    for step in plan.steps:
        description = step.description or step.expected_output
        purpose = step.expected_output or description
        reason = description[len(purpose):].lstrip(" —") if description.startswith(purpose) else ""
        from plan.type_repair import find_entry
        tool = step.tools[0] if len(step.tools) == 1 else None
        dispatch = ((find_entry(None, tool) or {}).get("dispatch") or {}) if tool else {}
        selectors = {k: v for k, v in step.tool_parameters.get(tool, {}).items()
                     if k in dispatch.get("selector_parameters", ())}
        steps.append(LightweightPlanStep(purpose=purpose, reason=reason, selectors=selectors,
            step_number=step.step_number, phase=step.phase,
            tool_candidates=list(step.tools), depends_on=list(step.depends_on),
            mode=execution_mode(step.mode, step.module, step.tools, plan.tool_selection_version),
            allow_replacement=step.allow_replacement, selected_output_tool=step.selected_output_tool,
            objective_evidence=step.objective_evidence, supervised_scope=step.supervised_scope))
    return LightweightPlan(goal=plan.goal, limitations=plan.risks, constraints=list(plan.constraints), steps=steps,
        tool_selection_version=plan.tool_selection_version,
        user_figure_intent=list(plan.user_figure_intent), figure_hints=list(plan.figure_hints))


def save_confirmed_plan(plan: PlanDocument, root: Path) -> LightweightPlan:
    """Persist the exact confirmed document and return the Markdown view model."""
    save_confirmed_document(existing_run_directory(root.parent, root), plan.model_dump(mode="json"))
    return _lightweight_plan_payload(plan)


@dataclass
class ActAgent:
    plan: PlanDocument
    outputspace: str
    run_output_dir: str
    data_path: str
    metadata_path: str = ""

    def run(self) -> dict:
        root = existing_run_directory(self.outputspace, self.run_output_dir)
        path = root / CONFIRMED_PLAN
        outcome = run_execution(
            plan_path=str(path), data_path=self.data_path, metadata_path=self.metadata_path,
            outputspace=self.outputspace, goal=self.plan.goal, run_output_dir=str(root),
        )
        outcome["run_dir"] = str(root)
        outcome["execution_plan_path"] = str(path)
        return outcome
