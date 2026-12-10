"""Visualization/report completion with a gated SkillLibrary extension point."""
import json
from pydantic import BaseModel, Field
from plan.agents.base import BasePlanningAgent
from plan.schema import FigureRequirement, VisualizationItem, InterpretationItem, ReportPlan
from plan.skill_loader import load_skill_text


class VisualizationReportPlan(BaseModel):
    visualizations: list[VisualizationItem] = Field(default_factory=list)
    figure_requirements: list[FigureRequirement] = Field(default_factory=list)
    interpretations: list[InterpretationItem] = Field(default_factory=list)
    report: ReportPlan = Field(default_factory=ReportPlan)
    references: list[str] = Field(default_factory=list)


class VisualizationReportAgent(BasePlanningAgent):
    role = 'visualization_report'
    allowed_fields = frozenset({'goal', 'analysis_context', 'steps', 'proposed_core_figures',
        'reference_figure_requirements', 'figure_requirements', 'step_number_map', 'figure_capabilities',
        'plot_evidence', 'visualization_skills'})
    system_prompt = ('Complete visualization/report fields only. Return visualizations, figure_requirements, '
        'interpretations, report and references. Use real finalized source_step IDs. Keep every original reference '
        'panel identity and blocked requirement. Never invent unavailable observations. References must be concise '
        'standard bibliographic citations, not source passages. Do not alter upstream steps or numeric parameters.')

    @staticmethod
    def available_skills(library):
        if library is None:
            return {}
        selected = {}
        for name in library.enabled_names():
            skill = library.skills[name]
            if not library._allowed(skill):
                continue
            metadata = skill.get('metadata') or {}
            if metadata.get('category') != 'visualization_report':
                continue
            text = load_skill_text(name, knowledge_policy=library._knowledge_policy,
                                   source_review_manifest=library.source_review_manifest)
            if text:
                selected[name] = text
        return selected

    def generate(self, inputs):
        result = self.ask(inputs, instruction='VisualizationReportPlan JSON schema:\n' + json.dumps(
            VisualizationReportPlan.model_json_schema(), ensure_ascii=False),
            validator=VisualizationReportPlan.model_validate)
        original = inputs.get('reference_figure_requirements') or inputs.get('figure_requirements') or []
        for requirement in original:
            original_row = requirement.model_dump() if hasattr(requirement, 'model_dump') else requirement
            key = (original_row.get('reference_panel'), original_row.get('name'))
            match = next((row for row in result.figure_requirements
                          if (row.reference_panel, row.name) == key), None)
            locked = ('unavailable_observations' in original_row.get('plot_config_hint', {})
                      or (original_row.get('applicability') == 'blocked' and
                          original_row.get('plot_config_hint', {}).get('blocking_input_kind') == 'external_measurement'))
            if match is None:
                result.figure_requirements.append(FigureRequirement.model_validate(original_row))
            elif locked:
                match.applicability = 'blocked'
                match.reason = original_row.get('reason', '')
                match.plot_config_hint = original_row.get('plot_config_hint') or {}
        return result
