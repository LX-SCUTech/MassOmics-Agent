"""Deterministic, bounded owner of Agent A's four independent planning roles."""
from __future__ import annotations

from copy import deepcopy
import json

from plan.agents.base import invoke_completion
from plan.agents.knowledge_agent import KnowledgeAgent
from plan.agents.core_planner_agent import CorePlannerAgent
from plan.agents.scientific_reviewer_agent import ScientificReviewerAgent
from plan.agents.visualization_report_agent import VisualizationReportAgent
from plan.patch import PatchApplyError, apply_plan_patch, renumber_initial_plan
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
                'scientific_reviewer': ScientificReviewerAgent(self._role_completion, **shared),
                'visualization_report': VisualizationReportAgent(self._role_completion, **shared),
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
        from plan.validate_tools import _prepare_candidate
        enriched, compiled, failures = _prepare_candidate(plan, profile, defer_tool_decisions=defer,
                                                         preserve_step_numbers=True)
        self.planner._record_planning_attempt(phase='compiled_contract', candidate=enriched,
            violations=failures, status='rejected' if failures else 'validated')
        return enriched, compiled, failures

    def _repair(self, plan, inputs, *, max_rounds=3, prepare=None, first_errors=None):
        """One bounded patch loop, including rejected atomic batches."""
        from plan.validate_tools import PlanConstraintError
        errors = first_errors or []
        current = plan
        for attempt in range(max_rounds + 1):
            self.planner._planning_outer_round = attempt
            if not errors:
                from plan.validate_tools import _apply_skill_postprocess
                brief = inputs.get('knowledge_brief') or {}
                skills = list(dict.fromkeys([*([brief.get('primary_skill')] if brief.get('primary_skill') else []),
                                             *brief.get('supporting_skills', [])]))
                if skills:
                    current = _apply_skill_postprocess(current, skills, phase='patch_skill_merge', kb=self.planner.kb)
                enriched, compiled, errors = self._compile(current, inputs.get('data_profile'))
                errors = list(errors)
                for row in compiled.get('method_trace', {}).get('method_requirements', []):
                    if row.get('status') == 'deviation' and not (
                            str(row.get('decision') or '').strip()
                            and str(row.get('decision_reason') or '').strip()):
                        errors.append({'type': 'skill_parameter_conflict', 'status': 'error',
                            'step': row.get('step_number'), 'tool': row.get('tool'),
                            'parameter': row.get('parameter'), 'source': row.get('source'),
                            'requested_value': row.get('requested_value'), 'actual_value': row.get('actual_value'),
                            'note': 'Resolve this Skill conflict explicitly in method_trace.method_requirements '
                                    'with decision and evidence-based decision_reason; preserve source and values.'})
                if not errors:
                    return PlanDocument.model_validate(compiled)
                current = PlanDocument.model_validate(enriched)
            if attempt == max_rounds:
                raise PlanConstraintError(errors, candidate=current.model_dump(mode='json'),
                    phase='core_validation', origin='orchestrator', attempts=max_rounds)
            patch = self.role_agents['core_planner'].revise({**inputs,
                'current_plan': current.model_dump(mode='json'), 'validation_errors': errors})
            try:
                applied = apply_plan_patch(current, patch)
                if prepare:
                    applied = prepare(applied.model_dump(mode='json'))
                current = applied
                errors = []
            except PatchApplyError as exc:
                errors = [{'type': 'patch', 'status': 'error', 'note': str(exc),
                           'operation_index': exc.operation_index}]
            except PlanConstraintError as exc:
                errors = exc.violations
        raise RuntimeError('unreachable repair state')

    def plan_inputs(self, plan):
        """Assemble a fresh role context without draft history or reference passages."""
        p = self.planner
        brief = getattr(p, '_knowledge_brief', None)
        return {'goal': plan.goal, 'data_desc': getattr(p, '_input_constraints', ''),
            'data_profile': getattr(p, '_data_profile', {}), 'analysis_context': p.analysis_context,
            'source_boundaries': p._provenance_snapshot(plan),
            'reference_libraries': p._reference_library_ctx(),
            'knowledge_brief': brief.model_dump(mode='json') if brief is not None else {},
            'tool_catalog': p._tool_catalog_ctx()}

    def revise_plan(self, plan, *, feedback='', failures=None, origin='user'):
        """Apply a user/validator patch and publish state only after final validation."""
        from plan.validate_tools import PlanConstraintError
        from plan.tool_decisions import bind_review_contracts
        p = self.planner
        inputs = self.plan_inputs(plan)
        from plan.schema import classify_group_requirement
        provenance = deepcopy(p._provenance_snapshot(plan))
        if feedback:
            p._append_provenance(provenance, p._provenance_record(
                'user_feedback' if origin == 'user' else 'program_validation', feedback,
                'user' if origin == 'user' else 'program_validation',
                classify_group_requirement(feedback) if origin == 'user' else ''))

        def prepare(raw):
            candidate = PlanDocument.model_validate(raw)
            candidate.goal = plan.goal
            candidate.analysis_context = plan.analysis_context
            candidate.method_trace.input_provenance = deepcopy(provenance)
            candidate.group_design_policy = ('explicit_user_defined' if any(
                row.get('group_requirement') == 'merge' for row in provenance) else plan.group_design_policy)
            return candidate
        if feedback:
            inputs['user_feedback' if origin == 'user' else 'validation_errors'] = feedback
        errors = list(failures or [])
        current = plan
        for attempt in range(3):
            patch = self.role_agents['core_planner'].revise({**inputs,
                'current_plan': current.model_dump(mode='json'), 'validation_errors': errors or
                    (feedback if origin == 'validation' else [])})
            try:
                current = prepare(apply_plan_patch(current, patch).model_dump(mode='json'))
                break
            except PatchApplyError as exc:
                errors = [{'type': 'patch', 'status': 'error', 'note': str(exc),
                           'operation_index': exc.operation_index}]
                if attempt == 2:
                    raise PlanConstraintError(errors, candidate=plan.model_dump(mode='json'),
                        phase='user_revision', origin=origin) from exc
        skills = list(dict.fromkeys([*([plan.method_trace.applied_skill] if plan.method_trace.applied_skill else []),
                                     *plan.method_trace.applied_skills]))
        current = self._repair(current, inputs, prepare=prepare)
        current = self.review_core(current, inputs, prepare=prepare)
        current, mapping = renumber_initial_plan(current)
        payload = current.model_dump(mode='json')
        bind_review_contracts(payload)
        current = self.visualize(PlanDocument.model_validate(payload), inputs, number_map=mapping,
            original_requirements=[row.model_dump(mode='json') for row in plan.figure_requirements])
        enriched, compiled, errors = self._compile(current, p._data_profile, defer=False)
        if errors:
            raise PlanConstraintError(errors, candidate=enriched, phase='revision_validation', origin=origin)
        compiled.setdefault('method_trace', {})['input_provenance'] = provenance
        compiled['method_trace']['applied_skill'] = plan.method_trace.applied_skill
        compiled['method_trace']['applied_skills'] = skills
        final = PlanDocument.model_validate(sanitize_plan_references(compiled, self.citation_registry))
        p._provenance = provenance
        p._figure_requirements = list(final.figure_requirements)
        return final

    def _evidence(self, plan, goal, data_desc, profile):
        rows = self.planner._retrieve_step_evidence(plan, goal, data_desc, profile)
        ledger = getattr(self.role_agents['knowledge'], 'ledger', None)
        if ledger:
            for values in rows.values():
                for _purpose, result in values:
                    ledger.admit(result)
        return self.planner._attach_evidence(plan, rows, self.planner._step_evidence_states)

    def review_core(self, plan, inputs, *, prepare=None, allow_revision=True, review_steps=None):
        """Review a hard-validated snapshot; at most one concern repair and final review."""
        from plan.tool_decisions import bind_review_contracts, accept_model_reviews, decision_errors
        from plan.validate_tools import PlanConstraintError
        plan = self._evidence(plan, inputs['goal'], inputs.get('data_desc', ''), inputs.get('data_profile'))
        for round_index in range(2 if allow_revision else 1):
            payload = plan.model_dump(mode='json')
            review_payload = {key: value for key, value in payload.items()
                              if key not in {'visualizations', 'figure_requirements', 'plot_specs',
                                             'interpretations', 'report', 'references'}}
            # The selected-stage catalog is separate from raw references/history.
            selected_stages = {step.stage for step in plan.steps}
            from plan.validate_tools import _catalog
            capabilities = [entry for entry in _catalog().get('tools', [])
                            if entry.get('stage') in selected_stages]
            from src.tool_registry import get_tool_registry
            registry = get_tool_registry()
            capabilities = [{**entry, 'registered_parameters': {
                name: (registry.get(name) or {}).get('params', {})
                for name in entry.get('mcp_tools', [])}} for entry in capabilities]
            if hasattr(self.planner, '_tool_capability_facts'):
                from plan.type_repair import find_entry, step_params
                for entry in capabilities:
                    selected = next((step for step in payload['steps'] if entry['keyword'] in step['tools']), None)
                    if selected is not None and len(entry.get('mcp_tools', [])) == 1:
                        entry['selected_capability_facts'] = self.planner._tool_capability_facts(
                            entry['mcp_tools'][0], step_params(selected, find_entry(selected['stage'], entry['keyword'])),
                            selected, payload['steps'])
            review = self.role_agents['scientific_reviewer'].review({
                'plan': review_payload, 'goal': inputs['goal'], 'data_desc': inputs.get('data_desc', ''),
                'data_profile': inputs.get('data_profile', {}), 'analysis_context': self.planner.analysis_context,
                'tool_capabilities': capabilities,
                'method_points': inputs.get('knowledge_brief', {}).get('method_points', []),
                'step_evidence': {step.step_number: [row.model_dump(mode='json') for row in step.evidence_refs]
                                  for step in plan.steps}, 'review_steps': review_steps or [],
            })
            if review.verdict == 'pass':
                incoming = deepcopy(review.tool_decisions)
                if review_steps:
                    incoming = [row for row in payload.get('method_trace', {}).get('tool_decisions', [])
                                if row.get('step_number') not in review_steps] + incoming
                payload.setdefault('method_trace', {})['tool_decisions'] = incoming
                bind_review_contracts(payload)
                accept_model_reviews(payload)
                issues = decision_errors(payload)
                if issues:
                    raise PlanConstraintError(issues, candidate=payload, phase='scientific_review', origin='orchestrator')
                self.planner._remember_reviewed_step_evidence(payload)
                return PlanDocument.model_validate(payload)
            if round_index or not allow_revision:
                raise PlanConstraintError([{'type': 'scientific_concern', 'status': 'error',
                    'step': item.step_number, 'note': item.reason} for item in review.scientific_concerns],
                    candidate=payload, phase='scientific_review', origin='orchestrator')
            patch = self.role_agents['core_planner'].revise({**inputs, 'current_plan': payload,
                'scientific_concerns': [item.model_dump() for item in review.scientific_concerns]})
            try:
                plan = apply_plan_patch(plan, patch)
                if prepare:
                    plan = prepare(plan.model_dump(mode='json'))
                plan = self._repair(plan, inputs, prepare=prepare)
            except PatchApplyError as exc:
                plan = self._repair(plan, inputs, prepare=prepare,
                    first_errors=[{'type': 'patch', 'status': 'error', 'note': str(exc)}])
            plan = self._evidence(plan, inputs['goal'], inputs.get('data_desc', ''), inputs.get('data_profile'))
        raise RuntimeError('unreachable review state')

    def visualize(self, plan, inputs, *, hints=None, number_map=None, original_requirements=None):
        from plan.figure_requirements import FIGURE_CAPABILITIES
        library = getattr(self.planner.kb, '_redis', None)
        skills = VisualizationReportAgent.available_skills(library)
        from plan.retrieval import RetrievalRequest
        ledger = getattr(self.role_agents.get('knowledge'), 'ledger', None)
        # Retrieve figure guidance before asking the visualization role. Only the
        # host registers results; model-supplied citations cannot enter the ledger.
        if hasattr(self.planner.kb, 'retrieve') and hasattr(ledger, 'retrieve'):
            for requirement in plan.figure_requirements:
                response = ledger.retrieve(RetrievalRequest(purpose='figure', query=' '.join([
                    inputs['goal'], requirement.name, requirement.chart_type])))
                for row in response.results:
                    self.citation_registry.add_retrieval_result(row)
        slim = [{key: deepcopy(step.get(key)) for key in ('step_number', 'phase', 'stage', 'description',
                 'tools', 'input_filename', 'output_filename', 'output_contract', 'expected_output')}
                for step in plan.model_dump(mode='json')['steps']]
        result = self.role_agents['visualization_report'].generate({
            'goal': inputs['goal'], 'analysis_context': self.planner.analysis_context,
            'steps': slim, 'proposed_core_figures': hints or [], 'step_number_map': number_map or {},
            'reference_figure_requirements': original_requirements if original_requirements is not None else
                [row.model_dump(mode='json') for row in plan.figure_requirements],
            'figure_capabilities': FIGURE_CAPABILITIES, 'plot_evidence': self.citations(),
            'visualization_skills': skills})
        payload = plan.model_dump(mode='json')
        additions = result.model_dump(mode='json')
        additions.pop('references', None)
        payload.update(additions)
        return PlanDocument.model_validate(payload)

    def run_initial_planning(self, *, kb, goal, data_path, data_desc, references='', data_inspect='',
                             max_rounds=3, data_profile=None, user_description=None):
        from plan import type_repair
        from plan.reference_processing import prepare_references
        from plan.schema import resolve_analysis_context
        from plan.validate_tools import _profile_artifacts, validate_plan, PlanConstraintError
        from src.tool_capabilities import explicit_transform_constraints
        p = self.planner
        p.analysis_context = resolve_analysis_context(getattr(p, '_context_override', None),
            user_text=f'{goal}\n{data_desc if user_description is None else user_description}')
        if p.analysis_context == 'benchmark_blind' and references:
            raise RuntimeError('benchmark_blind rejects supplied references')
        p._data_profile = {**(data_profile or {}), 'transform_constraints': explicit_transform_constraints(
            data_desc if user_description is None else user_description, goal)}
        p._source_bindings = type_repair.bind_profile_source(data_path, _profile_artifacts(p._data_profile),
                                                           p._data_profile.get('matrix_mapping'))
        p._original_goal = goal
        p._input_constraints = f'Goal: {goal}\nUser: {user_description or data_desc}\nFacts: {data_desc}\n{data_inspect}'
        p._provenance = p._build_input_provenance(goal, user_description or data_desc, data_desc, references)
        p._record_provenance('analysis_context', p.analysis_context, 'host_or_original_user_input')
        context, p._reference_audit = prepare_references(references, goal=goal, data_desc=data_desc)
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
            self.role_agents['knowledge'].ledger = EvidenceLedger(p.kb)
            self.role_agents['knowledge'].verified_skills = {}
        knowledge = self.role_agents['knowledge'].run({'goal': goal, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'references': context})
        p._knowledge_brief = knowledge
        for name, text in getattr(self.role_agents['knowledge'], 'verified_skills', {}).items():
            self.citation_registry.add_skill(name, text)
        p._figure_requirements = list(knowledge.reference_figure_requirements)
        if context:
            p._figure_requirements = self.role_agents['knowledge'].extract_reference_requirements(
                context, f'{goal}\n{data_desc}\n{data_inspect}')
        skills = list(dict.fromkeys([*([knowledge.primary_skill] if knowledge.primary_skill else []),
                                    *knowledge.supporting_skills]))
        inputs = {'goal': goal, 'data_path': data_path, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'source_boundaries': p._provenance, 'reference_libraries': p._reference_library_ctx(),
            'knowledge_brief': knowledge.model_dump(mode='json'), 'tool_catalog': p._tool_catalog_ctx()}
        raw = self.role_agents['core_planner'].generate(inputs)
        hints = raw.pop('proposed_core_figures', [])
        plan = p._build_plan_candidate(raw, phase='initial', goal=goal,
            figure_requirements=p._figure_requirements, applied_skill=knowledge.primary_skill)
        plan.method_trace.applied_skill = knowledge.primary_skill
        plan.method_trace.applied_skills = skills
        host_provenance = deepcopy(plan.method_trace.input_provenance)
        host_group_policy = plan.group_design_policy

        def prepare_initial(raw):
            candidate = PlanDocument.model_validate(raw)
            candidate.goal = goal
            candidate.analysis_context = inputs['analysis_context']
            candidate.group_design_policy = host_group_policy
            candidate.method_trace.input_provenance = deepcopy(host_provenance)
            return candidate

        plan = self._repair(plan, inputs, max_rounds=max_rounds, prepare=prepare_initial)
        plan = self.review_core(plan, inputs, prepare=prepare_initial)
        plan, mapping = renumber_initial_plan(plan)
        for hint in hints:
            hint['source_step'] = mapping.get(hint.get('source_step'), hint.get('source_step'))
        # Renumbering is mechanical, but the accepted review's fingerprint includes its number.
        from plan.tool_decisions import bind_review_contracts
        payload = plan.model_dump(mode='json')
        bind_review_contracts(payload)
        plan = PlanDocument.model_validate(payload)
        for backflow in range(2):
            plan = self.visualize(plan, inputs, hints=hints, number_map=mapping)
            plan.method_trace.applied_skill = knowledge.primary_skill
            plan.method_trace.applied_skills = skills
            enriched, compiled, failures = self._compile(plan, p._data_profile, defer=False)
            if not failures:
                final = PlanDocument.model_validate(compiled)
                if hasattr(p, '_retrieve_plot_evidence'):
                    p._figure_requirements = list(final.figure_requirements)
                    plot_rows = p._retrieve_plot_evidence(final, goal, data_desc)
                    for rows in plot_rows.values():
                        for row in rows:
                            self.citation_registry.add_retrieval_result(row)
                    final = p._attach_plot_evidence(final, plot_rows, p._plot_evidence_states)
                self.citations()
                from plan.citations import sanitize_plan_references
                final = PlanDocument.model_validate(sanitize_plan_references(final.model_dump(mode='json'), self.citation_registry))
                p._figure_requirements = final.figure_requirements
                return final, validate_plan(final.model_dump(mode='json'), data_profile=p._data_profile)
            figure_failures = [row for row in failures if str(row.get('type', '')).startswith(('figure_', 'visualization_'))
                               or row.get('tool') in {'scientific_figure_dependencies', 'plot_specs'}]
            if backflow or len(figure_failures) != len(failures):
                raise PlanConstraintError(failures, candidate=enriched, phase='figure_validation', origin='orchestrator')
            plan = self._repair(plan, inputs, max_rounds=1, first_errors=figure_failures, prepare=prepare_initial)
            plan = self.review_core(plan, inputs, allow_revision=False, prepare=prepare_initial)
            plan, mapping = renumber_initial_plan(plan)
            for hint in hints:
                hint['source_step'] = mapping.get(hint.get('source_step'), hint.get('source_step'))
        raise RuntimeError('unreachable figure validation state')

    def run_replan(self, original_plan, scientific_diagnostic, **kwargs):
        return self.planner._replan_from_diagnostics(original_plan, scientific_diagnostic, **kwargs)
