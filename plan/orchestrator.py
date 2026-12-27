"""Coordinate Agent A's knowledge and core planning roles."""
from __future__ import annotations

from copy import deepcopy
from src.tools.shared.acquisition import bind_batch_declaration
import json

from plan.agents.base import invoke_completion, request_role_completion
from plan.agents.knowledge_agent import KnowledgeAgent, KnowledgeBrief
from plan.agents.core_planner_agent import CorePlannerAgent
from plan.schema import PlanDocument, UserFigureIntentSource
from plan.citations import CitationRegistry, sanitize_audit_messages


class PlanningOrchestrator:
    def __init__(self, planner, *, role_agents=None):
        self.planner = planner
        planner.prompt_audit = getattr(planner, 'prompt_audit', [])
        planner.planning_attempts = getattr(planner, 'planning_attempts', [])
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
        self.citation_registry.add_reference_audit(getattr(self.planner, '_reference_audit', []))
        return sanitize_audit_messages(messages, self.citation_registry)

    def _optional_knowledge(self, inputs, warnings):
        """Keep optional retrieval, synthesis and ledger checks outside core planning."""
        agent = self.role_agents['knowledge']
        try:
            brief = agent.run(inputs)
            ledger = getattr(agent, 'ledger', None)
            if ledger is not None:
                for row in ledger.rows.values():
                    self.citation_registry.add_retrieval_result(row)
            for name, text in getattr(agent, 'verified_skills', {}).items():
                self.citation_registry.add_skill(name, text)
            return brief
        except Exception as exc:
            warnings.append({'type': 'knowledge_degraded',
                             'note': f'可选知识处理失败，跳过知识摘要（{type(exc).__name__}）'})
            return KnowledgeBrief()
        finally:
            warnings.extend(getattr(agent, 'planning_warnings', []))

    def _role_completion(self, messages, **options):
        if len(messages) == 2:
            self.planner._logical_request_count = getattr(self.planner, '_logical_request_count', 0) + 1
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
        return request_role_completion(self.planner.client, **request)

    def _repair(self, plan, inputs, *, max_rounds, prepare):
        """Only publish validated routes, preserving host state on every retry."""
        from plan.route_validation import validate_route

        limit = max(0, int(max_rounds))
        excluded = set()
        for attempt in range(limit + 1):
            payload = plan.model_dump(mode="json")
            result = validate_route(payload, data_profile=inputs.get("data_profile"), excluded_models=excluded)
            objectives = (inputs.get("knowledge_brief") or {}).get("research_objectives", [])
            if objectives and not inputs.get("user_feedback"):
                covered = {e.objective.strip() for s in plan.steps for e in s.objective_evidence}
                for objective in objectives:
                    if objective.strip() not in covered and not any(objective in note for note in plan.risks):
                        result.errors.append({"type": "objective_evidence", "step": None,
                            "note": f"请为目标 {objective!r} 声明对应步骤产物，或在 limitations 引用该目标说明限制"})
            if not any(s.objective_evidence for s in plan.steps) and not plan.risks:
                result.warnings.append({"type": "objective_evidence", "note": "尚未逐项声明目标产物或未满足的目标"})
            excluded.update(result.excluded_models)
            # One opportunity to reconsider an unresolved, exclusive method. A justified
            # single route remains valid when alternatives would change the objective.
            if attempt == 0 and attempt < limit:
                for issue in result.warnings:
                    if issue.get("type") != "method_prerequisite" or issue.get("status") != "pending":
                        continue
                    step = next(s for s in plan.steps if s.step_number == issue["step"])
                    if step.mode != "choice" and step.allow_replacement and not step.selected_output_tool:
                        result.errors.append({**issue, "note": issue["note"] +
                            "。请核对是否应使用 choice。若目的要求唯一方法，保留并说明前提。"})
            if not result.errors:
                mapped = any(s.supervised_scope and s.supervised_scope.group_mapping for s in plan.steps)
                conditional = any(s.supervised_scope and s.supervised_scope.permission and
                                  s.supervised_scope.permission.mode == "conditional" for s in plan.steps)
                plan.group_design_policy = "conditional" if conditional else "explicit_user_defined" if mapped else "preserve_input"
                plan.steps = PlanDocument.model_validate(payload).steps
                plan.method_trace.planning_warnings.extend(result.warnings)
                return plan
            if attempt == limit:
                from plan.validate_tools import PlanConstraintError

                raise PlanConstraintError(result.errors, candidate=payload, phase="route_validation",
                                          origin="model", attempts=attempt + 1)
            raw = self.role_agents["core_planner"].revise({
                **inputs, "current_plan": payload, "validation_errors": result.errors})
            plan = prepare(raw)

    def plan_inputs(self, plan, *, data_profile=None):
        """Assemble a fresh role context without draft history or reference passages."""
        p = self.planner
        profile = dict(getattr(p, '_data_profile', {}) if data_profile is None else data_profile)
        trace = plan.method_trace
        boundaries = p._provenance_snapshot(plan)
        facts = next((row['text'] for row in boundaries if row.get('kind') == 'data_fact' and row.get('text')), '')
        return {'goal': plan.goal, 'user_constraints': trace.user_constraints,
            'data_desc': facts,
            'data_profile': profile, 'analysis_context': plan.analysis_context,
            'source_boundaries': boundaries,
            'reference_libraries': p._reference_library_ctx(data_profile=profile),
            'knowledge_brief': trace.knowledge_brief,
            'tool_catalog': p._lightweight_tool_catalog_ctx()}

    def revise_after_failure(self, plan, failures, completed):
        """Keep reviewed requirements and successful steps locked throughout repair."""
        from plan.route_validation import validate_route
        from plan.schema import execution_mode

        failed = {item["step"] for item in failures if item.get("step") is not None}
        locked = set(completed) - failed
        inputs = self.plan_inputs(plan)
        from plan.route_validation import revision_issues

        issues = revision_issues(failures, inputs["data_profile"], plan.steps)
        inputs["validation_errors"] = [*issues, {"type": "locked_steps",
            "note": "Preserve the goal, user constraints, comparison scope and completed steps. "
                    "Only change the unfinished route. Return the complete plan.",
            "step_numbers": sorted(locked)}]
        original = plan.model_dump(mode="json")
        for step in original["steps"]:
            step["mode"] = execution_mode(step["mode"], step["module"], step["tools"],
                                          plan.tool_selection_version)
        original["tool_selection_version"] = max(2, plan.tool_selection_version)
        by_number = {s["step_number"]: s for s in original["steps"]}
        fields = ("tools", "depends_on", "mode", "selected_output_tool")
        errors = []
        for _ in range(3):
            raw = self.role_agents["core_planner"].revise({**inputs, "current_plan": original,
                "validation_errors": inputs["validation_errors"] + errors})
            candidate = self._as_plan_document(raw, goal=plan.goal)
            payload = {**original, "plan_version": plan.plan_version + 1,
                       "risks": list(candidate.risks), "assumptions": list(candidate.assumptions),
                       "figure_hints": [item.model_dump(mode="json") for item in candidate.figure_hints],
                       "steps": [s.model_dump(mode="json") for s in candidate.steps]}
            for index, step in enumerate(payload["steps"]):
                number = step["step_number"]
                if number in locked and all(step[k] == by_number[number][k] for k in fields):
                    payload["steps"][index] = by_number[number]
            errors = validate_route(payload, original_plan=original, data_profile=inputs.get("data_profile"),
                completed_steps=[{"step_number": n} for n in locked]).errors
            if [s["step_number"] for s in payload["steps"] if s["step_number"] in locked] != [
                    n for n in by_number if n in locked]:
                errors.append({"type": "completed_step", "note": "不能更改已完成步骤的顺序"})
            revised = {s["step_number"]: s for s in payload["steps"]}
            for number in failed:
                if number not in revised:
                    errors.append({"type": "missing_failure", "step": number, "note": "不能直接删除失败步骤"})
                    continue
                pending, seen = [number], set()
                while pending:
                    n = pending.pop()
                    if n in seen or n not in revised:
                        continue
                    seen.add(n)
                    pending.extend(revised[n]["depends_on"])
                if all(n in by_number and all(revised[n][k] == by_number[n][k]
                       for k in (*fields, "tool_parameters")) for n in seen):
                    errors.append({"type": "unchanged_failure", "step": number, "note": "请调整失败步骤或其供数依赖"})
            if not errors:
                return PlanDocument.model_validate(payload)
        raise ValueError(f"A 未能在保留已完成步骤及用户要求的前提下修订计划: {errors}")

    def _supplement_brief(self, inputs, references, warnings):
        from plan.reference_processing import prepare_references

        p = self.planner
        notes = []
        try:
            context, p._reference_audit = prepare_references(
                references, goal=inputs["goal"], data_desc=inputs["data_desc"],
                run_dir=getattr(p.kb, "run_dir", None), warnings=notes)
        except Exception as exc:
            notes.append(f"补充资料处理失败，沿用原摘要（{type(exc).__name__}）")
            context = ""
        warnings.extend({"type": "reference_warning", "note": note} for note in notes)
        if not context:
            return
        self.citation_registry.add_user_reference(context)
        fields = ("goal", "user_constraints", "data_desc", "data_profile", "analysis_context")
        extra = self._optional_knowledge({**{k: inputs[k] for k in fields}, "references": context}, warnings)
        merged = deepcopy(inputs["knowledge_brief"])
        for key, value in extra.model_dump(mode="json").items():
            if not value:
                continue
            if key == "primary_skill":
                if not merged.get(key):
                    merged[key] = value
                    continue
                key, value = "supporting_skills", [value]
            entries = merged.setdefault(key, [])
            for item in value:
                if item not in entries and item != merged.get("primary_skill"):
                    entries.append(item)
        inputs["knowledge_brief"] = merged

    def revise_plan(self, plan, *, feedback='', failures=None, origin='user', max_rounds=3,
                    data_profile=None, references=None):
        """Rewrite the complete lightweight route and publish it after route checks."""
        p = self.planner
        inputs = self.plan_inputs(plan, data_profile=data_profile)
        warnings = []
        if origin == "user" and references is not None:
            self._supplement_brief(inputs, references, warnings)
        provenance = p._provenance_snapshot(plan)
        if feedback:
            provenance.append(p._provenance_record(
                'user_feedback' if origin == 'user' else 'program_validation', feedback,
                'user' if origin == 'user' else 'program_validation'))
        if feedback and origin == 'user':
            bind_batch_declaration(provenance, inputs['data_profile'], feedback_only=True)
        inputs['source_boundaries'] = provenance

        errors = list(failures or [])
        if feedback and origin != 'user':
            errors.append({'type': origin, 'note': feedback})
        if feedback and origin == 'user':
            inputs['user_feedback'] = feedback
        raw = self.role_agents['core_planner'].revise({**inputs,
            'current_plan': plan.model_dump(mode='json'), 'validation_errors': errors})
        def prepare(candidate):
            final = self._as_plan_document(candidate, goal=plan.goal,
                analysis_context=plan.analysis_context, provenance=provenance,
                group_design_policy=plan.group_design_policy)
            final.method_trace = plan.method_trace.model_copy(deep=True)
            final.method_trace.input_provenance = provenance
            final.method_trace.planning_warnings.extend(warnings)
            if references is not None:
                brief = inputs["knowledge_brief"]
                final.method_trace.knowledge_brief = deepcopy(brief)
                final.method_trace.applied_skill = brief.get("primary_skill") or final.method_trace.applied_skill
                for name in [final.method_trace.applied_skill, *brief.get("supporting_skills", [])]:
                    if name and name not in final.method_trace.applied_skills:
                        final.method_trace.applied_skills.append(name)
            final.plan_version = plan.plan_version + 1
            final.user_figure_intent = deepcopy(plan.user_figure_intent)
            if origin == 'user' and feedback:
                final.user_figure_intent.append(UserFigureIntentSource(source='plan_review', text=feedback))
            return final

        final = self._repair(prepare(raw), inputs, max_rounds=max_rounds, prepare=prepare)
        p._provenance = provenance
        return final

    @staticmethod
    def _as_plan_document(raw, *, goal, analysis_context='expert', provenance=None,
                          group_design_policy='preserve_input'):
        """Adapt the route-only A contract to the shared execution-plan container."""
        payload = raw.model_dump(mode='json') if hasattr(raw, 'model_dump') else dict(raw)
        if 'steps' in payload and payload['steps'] and 'purpose' in payload['steps'][0]:
            payload = CorePlannerAgent._route_payload(payload)
        payload['goal'] = goal
        payload['analysis_context'] = analysis_context
        payload['method_trace'] = {'input_provenance': deepcopy(provenance or [])}
        payload['group_design_policy'] = group_design_policy
        return PlanDocument.model_validate(payload)

    def run_initial_planning(self, *, kb, goal, data_path, data_desc, references='', data_inspect='',
                             max_rounds=3, data_profile=None, user_description=None):
        from plan.reference_processing import prepare_references
        from plan.schema import resolve_analysis_context
        p = self.planner
        constraints = user_description or ""
        p.analysis_context = resolve_analysis_context(getattr(p, '_context_override', None),
            user_text=f'{goal}\n{constraints}')
        p._data_profile = dict(data_profile or {})
        p._provenance = p._build_input_provenance(goal, user_description or "", data_desc, references)
        if data_path:
            p._data_profile["dataset_path"] = str(data_path)
        bind_batch_declaration(p._provenance, p._data_profile)
        p._record_provenance('analysis_context', p.analysis_context, 'host_or_original_user_input')
        warnings = []
        try:
            context, p._reference_audit = prepare_references(
                references, goal=goal, data_desc='\n'.join(dict.fromkeys(filter(None, (constraints, data_desc)))),
                run_dir=getattr(p.kb, 'run_dir', None),
                warnings=warnings)
        except Exception as exc:
            context, p._reference_audit = '', []
            warnings.append(f"参考资料处理失败，继续规划（{type(exc).__name__}）")
        self.citation_registry = CitationRegistry()
        if context:
            self.citation_registry.add_user_reference(context)
        planning_warnings = [{'type': 'reference_warning', 'note': note} for note in warnings]
        knowledge = self._optional_knowledge({'goal': goal, 'user_constraints': constraints, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'references': context}, planning_warnings)
        skills = list(dict.fromkeys([*([knowledge.primary_skill] if knowledge.primary_skill else []),
                                    *knowledge.supporting_skills]))
        inputs = {'goal': goal, 'user_constraints': constraints, 'data_path': data_path, 'data_desc': data_desc,
            'data_profile': p._data_profile, 'data_inspect': data_inspect, 'analysis_context': p.analysis_context,
            'source_boundaries': p._provenance, 'reference_libraries': p._reference_library_ctx(),
            'knowledge_brief': knowledge.model_dump(mode='json'), 'tool_catalog': p._lightweight_tool_catalog_ctx()}
        raw = self.role_agents['core_planner'].generate(inputs)
        plan = self._as_plan_document(raw, goal=goal, analysis_context=p.analysis_context,
            provenance=p._provenance)
        plan.method_trace.applied_skill = knowledge.primary_skill
        plan.method_trace.applied_skills = skills
        plan.method_trace.user_constraints = constraints
        plan.method_trace.knowledge_brief = inputs['knowledge_brief']
        plan.method_trace.planning_warnings = planning_warnings

        def prepare(candidate):
            revised = self._as_plan_document(candidate, goal=goal, analysis_context=p.analysis_context,
                provenance=p._provenance, group_design_policy=plan.group_design_policy)
            revised.method_trace = plan.method_trace.model_copy(deep=True)
            return revised

        plan = self._repair(plan, inputs, max_rounds=max_rounds, prepare=prepare)
        return plan, []
