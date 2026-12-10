"""Scientific review in an independent, evidence-bound context."""
import json
from typing import Any, Literal
from pydantic import BaseModel, Field
from plan.agents.base import BasePlanningAgent


class ScientificConcern(BaseModel):
    step_number: int
    field: str = ''
    severity: Literal['blocking', 'warning'] = 'blocking'
    reason: str
    suggested_fix: str


class ScientificReviewResult(BaseModel):
    verdict: Literal['pass', 'revise']
    tool_decisions: list[dict[str, Any]] = Field(default_factory=list)
    scientific_concerns: list[ScientificConcern] = Field(default_factory=list)


class ScientificReviewerAgent(BasePlanningAgent):
    role = 'scientific_reviewer'
    allowed_fields = frozenset({'plan', 'goal', 'data_profile', 'data_desc', 'analysis_context',
                               'tool_capabilities', 'method_points', 'step_evidence', 'review_steps'})
    system_prompt = ('Independently review the supplied validated core plan and real evidence. Return '
        'ScientificReviewResult JSON: verdict pass|revise, tool_decisions and scientific_concerns '
        '(step_number,field,severity blocking|warning,reason,suggested_fix). Never rewrite steps. '
        'Each executable tool requires a reasoned decision with selected_tool, step_number, candidates, '
        'data_facts, knowledge_refs (only chunk IDs attached to that step), rejected_reasons, decision_reason, '
        'evidence_sufficiency sufficient|limited|unresolved, trial_evidence, review_reason. '
        'When review_steps is nonempty, return decisions only for those steps; other accepted reviews are host-owned. '
        'Retrieved evidence is not verified scientific support by itself. Reject unjustified methods or parameters. '
        'Independently assess every method_trace.method_requirements deviation and its decision_reason against '
        'data and evidence. Skill priority is a merge rule, never scientific justification for a parameter value.')

    def review(self, inputs):
        numbers = {step['step_number'] for step in inputs['plan'].get('steps', [])}
        def validate(raw):
            result = ScientificReviewResult.model_validate(raw)
            if any(row.step_number not in numbers for row in result.scientific_concerns):
                raise ValueError('scientific concern references an absent step')
            if result.verdict == 'revise' and not result.scientific_concerns:
                raise ValueError('revise verdict requires scientific concerns')
            if result.verdict == 'pass' and any(row.severity == 'blocking' for row in result.scientific_concerns):
                raise ValueError('pass verdict cannot contain blocking concerns')
            return result
        return self.ask(inputs, instruction='ScientificReviewResult JSON schema:\n' + json.dumps(
            ScientificReviewResult.model_json_schema(), ensure_ascii=False), validator=validate)
