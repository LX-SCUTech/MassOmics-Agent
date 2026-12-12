"""Deterministic, bounded owner of Agent A's four independent planning roles."""
from __future__ import annotations

from copy import deepcopy
import json

from plan.agents.base import invoke_completion
from plan.agents.knowledge_agent import KnowledgeAgent
from plan.agents.core_planner_agent import CorePlannerAgent
from plan.patch import renumber_initial_plan
from plan.schema import PlanDocument
from plan.citations import CitationRegistry, sanitize_audit_messages, sanitize_plan_references


class PlanningOrchestrator:
    def __init__(self, planner, *, role_agents=None):
        self.planner = planner
        planner.prompt_audit = getattr(planner, 'prompt_audit', [])
        planner.planning_attempts = getattr(planner, 'planning_attempts', [])
        self.audit = []
        self.citation_registry = CitationRegistry()
        self.role_agents = role_agents or {}
        if not self.role_agents:
            shared = dict(audit=planner.prompt_audit, attempts=planner.planning_attempts,
                          audit_filter=self._safe_audit)
            self.role_agents = {
                'knowledge': KnowledgeAgent(self._role_completion, planner.kb, **shared),
                'core_planner': CorePlannerAgent(self._role_completion, **shared),
            }

    def _safe_audit(self, messages):
        # Keep planning diagnostics while replacing raw references and Skill text.
        self.citations()
        return sanitize_audit_messages(messages, self.citation_registry)

    def citations(self):
        self.citation_registry.add_reference_audit(getattr(self.planner, '_reference_audit', []))
        ledger = getattr(self.role_agents.get('knowledge'), 'ledger', None)
        if ledger is not None:
            for row in ledger.rows.values():
                self.citation_registry.add_retrieval_result(row)
        return self.citation_registry.citations

    def _role_completion(self, messages, **options):
        if len(messages) == 2:
            self.planner._logical_request_count = getattr(self.planner, '_logical_request_count', 0) + 1
        self.planner._request_audit_context = {'agent_role': options.get('role'),
                                              'phase': options.get('role')}
        injected = getattr(self.planner, '_completion', None)
        if injected is not None:
            return invoke_completion(injected, messages, **options)
        # Keep all messages, including the original context on a retry.
        import config as cfg
        role = options.get('role', 'core_planner')
        settings = cfg.planning_role_config(role)
        request = dict(messages=messages, model=options.get('model') or settings['model'],
                       max_tokens=options.get('max_tokens') or settings['max_tokens'],
                       temperature=options.get('temperature', settings['temperature']),
                       response_format={'type': 'json_object'})
        extra = settings.get('request_options') or cfg.MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL.get(request['model'])
        if extra:
            request['extra_body'] = deepcopy(extra)
        response = self.planner.client.chat.completions.create(**request)
        usage = getattr(response, 'usage', None)
        return {'content': response.choices[0].message.content or '',
                'finish_reason': getattr(response.choices[0], 'finish_reason', None),
                'model': getattr(response, 'model', request['model']),
                'usage': usage.model_dump() if hasattr(usage, 'model_dump') else usage}

    def _compile(self, plan, profile, *, defer=True):
        payload = plan.model_dump(mode='json') if hasattr(plan, 'model_dump') else deepcopy(plan)
        failures = self._route_errors(payload)
        return payload, payload if not failures else None, failures

    @staticmethod
    def _route_errors(payload):
        from plan.route_validation import validate_route
        return validate_route(payload).errors

    def _repair(self, plan, inputs, *, max_rounds=3, prepare=None, first_errors=None):
        """Ask for a full route rewrite until the lightweight route contract is valid."""
        errors = first_errors or []
        current = plan
        limit = max(0, int(max_rounds))
        for attempt in range(limit + 1):
            self.planner._planning_outer_round = attempt
            if not errors:
                enriched, compiled, errors = self._compile(current, inputs.get('data_profile'))
                errors = list(errors)
                if not errors:
                    return PlanDocument.model_validate(compiled)
                current = PlanDocument.model_validate(enriched)
            if attempt == limit:
                break
            raw = self.role_agents['core_planner'].revise({**inputs,
                'current_plan': current.model_dump(mode='json'), 'validation_errors': errors})
            current = prepare(raw) if prepare else PlanDocument.model_validate(raw)
            errors = []
        raise RuntimeError(f'Route repair remained invalid after {limit} rounds: {errors}')

    def plan_inputs(self, plan):
        """Assemble a fresh role context without draft history or reference passages."""
        p = self.planner
        brief = getattr(p, '_knowledge_brief', None)
        return {'goal': plan.goal, 'user_constraints': getattr(p, '_input_constraints', ''),
            'data_desc': getattr(p, '_input_constraints', ''),
            'data_profile': getattr(p, '_data_profile', {}), 'analysis_context': p.analysis_context,
            'source_boundaries': p._provenance_snapshot(plan),
            'reference_libraries': p._reference_library_ctx(),
            'knowledge_brief': brief.model_dump(mode='json') if brief is not None else {},
            'tool_catalog': p._lightweight_tool_catalog_ctx()}

    def revise_plan(self, plan, *, feedback='', failures=None, origin='user'):
        """Rewrite the complete lightweight route and publish it after route checks."""
        p = self.planner
        inputs = self.plan_inputs(plan)
        provenance = deepcopy(p._provenance_snapshot(plan))
        if feedback:
            p._append_provenance(provenance, p._provenance_record(
                'user_feedback' if origin == 'user' else 'program_validation', feedback,
                'user' if origin == 'user' else 'program_validation',
                ''))

        errors = list(failures or [])
        if feedback:
            errors.append({'type': origin, 'note': feedback})
        raw = self.role_agents['core_planner'].revise({**inputs,
            'current_plan': plan.model_dump(mode='json'), 'validation_errors': errors})
        final = self._as_plan_document(raw, goal=plan.goal,
            analysis_context=plan.analysis_context, provenance=provenance,
            group_design_policy=plan.group_design_policy)
        final.method_trace = plan.method_trace.model_copy(deep=True)
        final.method_trace.input_provenance = provenance
        errors = self._route_errors(final.model_dump(mode='json'))
        if errors:
            raise ValueError(f'Lightweight route rewrite is invalid: {errors}')
        p._provenance = provenance
        p._figure_requirements = []
        return final

    @staticmethod
    def _as_plan_document(raw, *, goal, analysis_context='expert', provenance=None,
                          group_design_policy='preserve_input'):
        """Adapt the route-only A contract to the shared execution-plan container."""
        from plan.schema import PlanDocument
        payload = raw.model_dump(mode='json') if hasattr(raw, 'model_dump') else dict(raw)
        if 'steps' in payload and payload['steps'] and 'purpose' in payload['steps'][0]:
            from plan.agents.core_planner_agent import CorePlannerAgent
            payload = CorePlannerAgent._route_payload(payload)
        payload['goal'] = goal
        payload['analysis_context'] = analysis_context
        payload['method_trace'] = {'input_provenance': deepcopy(provenance or [])}
        payload['group_design_policy'] = group_design_policy
        return PlanDocument.model_validate(payload)

    def _evidence(self, plan, goal, data_desc, profile):
        rows = self.planner._retrieve_step_evidence(plan, goal, data_desc, profile)
        ledger = getattr(self.role_agents['knowledge'], 'ledger', None)
        if ledger:
            for values in rows.values():
                for _purpose, result in values:
                    ledger.admit(result)
        return self.planner._attach_evidence(plan, rows, self.planner._step_evidence_states)

    def review_core(self, plan, inputs, *, prepare=None, allow_revision=True, review_steps=None):
        """Attach sourced knowledge; an optional independent review cannot block Agent A."""
        return self._evidence(plan, inputs['goal'], inputs.get('data_desc', ''), inputs.get('data_profile'))

    def visualize(self, plan, inputs, *, hints=None, number_map=None, original_requirements=None):
        return plan

    def run_initial_planning(self, *, kb, goal, data_path, data_desc, references='', data_inspect='',
                             max_rounds=3, data_profile=None, user_description=None):
        from plan import type_repair
        from plan.reference_processing import prepare_references
        from plan.schema import resolve_analysis_context
        from plan.validate_tools import _profile_artifacts
        from src.tool_capabilities import explicit_transform_constraints
        p = self.planner
        p.analysis_context = resolve_analysis_context(getattr(p, '_context_override', None),
            user_text=f'{goal}\n{data_desc if user_description is None else user_description}')
        p._data_profile = {**(data_profile or {}), 'transform_constraints': explicit_transform_constraints(
            data_desc if user_description is None else user_description, goal)}
        p._source_bindings = type_repair.bind_profile_source(data_path, _profile_artifacts(p._data_profile),
                                                           p._data_profile.get('matrix_mapping'))
        p._original_goal = goal
        p._input_constraints = f'Goal: {goal}\nUser: {user_description or data_desc}\nFacts: {data_desc}\n{data_inspect}'
        p._provenance = p._build_input_provenance(goal, user_description or data_desc, data_desc, references)
        p._record_provenance('analysis_context', p.analysis_context, 'host_or_original_user_input')
        context, p._reference_audit = prepare_references(references, goal=goal, data_desc=data_desc)
        run_dir = getattr(p.kb, 'run_dir', None)
        if run_dir:
            from plan.knowledge_service import append_reference_passages
            append_reference_passages(run_dir, context, p._reference_audit)
        from plan.method_packages import method_package_references
        package_context = {**dict(getattr(p.kb, 'knowledge_context', {}) or {}),
                           'analysis_context': p.analysis_context}
        package_reference = method_package_references(package_context)
        context = '\n\n'.join(value for value in (context, package_reference) if value)
        p._task_reference_context = context
        self.citation_registry = CitationRegistry()
        if references:
            self.citation_registry.add_user_reference(references)
        if context:
            self.citation_registry.add_user_reference(context)
        self.citation_registry.add_reference_audit(p._reference_audit)
        p._citation_registry = self.citation_registry
        if isinstance(self.role_agents.get('knowledge'), KnowledgeAgent):
            from plan.agents.knowledge_agent import EvidenceLedger
            self.role_agents['knowledge'].ledger = EvidenceLedger(p.kb, getattr(p.kb, 'run_dir', None))
            self.role_agents['knowledge'].verified_skills = {}
        knowledge = self.role_agents['knowledge'].run({'goal': goal, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'references': context})
        p._knowledge_brief = knowledge
        for name, text in getattr(self.role_agents['knowledge'], 'verified_skills', {}).items():
            self.citation_registry.add_skill(name, text)
        p._figure_requirements = []
        skills = list(dict.fromkeys([*([knowledge.primary_skill] if knowledge.primary_skill else []),
                                    *knowledge.supporting_skills]))
        inputs = {'goal': goal, 'user_constraints': user_description or data_desc, 'data_path': data_path, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'source_boundaries': p._provenance, 'reference_libraries': p._reference_library_ctx(),
            'knowledge_brief': knowledge.model_dump(mode='json'), 'tool_catalog': p._lightweight_tool_catalog_ctx()}
        raw = self.role_agents['core_planner'].generate(inputs)
        plan = self._as_plan_document(raw, goal=goal, analysis_context=p.analysis_context,
            provenance=p._provenance,
            group_design_policy='explicit_user_defined' if any(
                row.get('group_requirement') == 'merge' for row in p._provenance) else 'preserve_input')
        plan.method_trace.applied_skill = knowledge.primary_skill
        plan.method_trace.applied_skills = skills
        plan.method_trace.planning_warnings = list(getattr(self.role_agents['knowledge'], 'planning_warnings', []))
        route_errors = self._route_errors(plan.model_dump(mode='json'))
        limit = max(0, int(max_rounds))
        for attempt in range(limit):
            if not route_errors:
                break
            raw = self.role_agents['core_planner'].revise({**inputs,
                'current_plan': plan.model_dump(mode='json'), 'validation_errors': route_errors})
            trace = plan.method_trace.model_copy(deep=True)
            plan = self._as_plan_document(raw, goal=goal, analysis_context=p.analysis_context,
                provenance=p._provenance, group_design_policy=plan.group_design_policy)
            plan.method_trace = trace
            route_errors = self._route_errors(plan.model_dump(mode='json'))
        if route_errors:
            raise RuntimeError(f'Initial route remained invalid after {limit} repair rounds: {route_errors}')
        from plan.route_validation import validate_route
        plan.method_trace.planning_warnings.extend(validate_route(plan.model_dump(mode='json'),
                                                                  data_profile=p._data_profile).warnings)
        self.citations()
        return plan, []

    def run_replan(self, original_plan, scientific_diagnostic, **kwargs):
        original = original_plan if isinstance(original_plan, PlanDocument) else PlanDocument.model_validate(original_plan)
        completed = kwargs.get('completed_steps', kwargs.get('executed', [])) or []
        completed = [step for item in completed for step in item.get('steps', [item])]
        inputs = self.plan_inputs(original)
        raw = self.role_agents['core_planner'].replan({**inputs,
            'current_plan': original.model_dump(mode='json'), 'completed_steps': completed,
            'scientific_diagnostic': scientific_diagnostic})
        candidate = dict(raw)
        for field in ('execution_strategy', 'exploration_phase', 'replanning_budget', 'group_design_policy'):
            candidate.setdefault(field, getattr(original, field))
        candidate.setdefault('method_trace', original.method_trace.model_dump(mode='json'))
        candidate = PlanDocument.model_validate(candidate).model_dump(mode='json')
        previous = {step.step_number: step.model_dump(mode='json') for step in original.steps}
        completed_numbers = {step.get('step_number') for step in completed}
        identity_fields = ('description', 'tools', 'depends_on', 'phase', 'mode',
                           'selected_output_tool', 'supervised_scope')
        for position, step in enumerate(candidate['steps']):
            number = step['step_number']
            before = previous.get(number)
            if number in completed_numbers and before and all(
                    step.get(field) == before.get(field) for field in identity_fields):
                candidate['steps'][position] = deepcopy(before)
        from plan.validate_tools import validate_route
        result = validate_route(candidate, original_plan=original.model_dump(mode='json'), completed_steps=completed,
                                data_profile=kwargs.get('data_profile'))
        if result.errors:
            raise ValueError(f'Invalid replanning route: {result.errors}')
        candidate['plan_version'] = original.plan_version + 1
        return PlanDocument.model_validate(candidate)
