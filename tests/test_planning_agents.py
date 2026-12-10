import pytest

from plan.agents.base import BasePlanningAgent, PlanningOutputTruncatedError


class Agent(BasePlanningAgent):
    role = 'core_planner'
    allowed_fields = frozenset({'goal'})


@pytest.mark.parametrize('raw,remaining', [('  ', None), ('secret prose', None),
    ('{"ok":true}\n\n{"secret":"private reference"}', 'object_start'),
    ('{"ok":true}\nprivate reference', 'letter'), ('```json\n{}\n```', None)])
def test_json_errors_have_structural_diagnostics_and_explicit_correction(raw, remaining):
    import json
    seen = []
    replies = iter([raw, '{"ok":true}'])
    def completion(messages):
        seen.append(messages)
        return next(replies)
    agent = Agent(completion)
    assert agent.ask({'goal': 'test'}) == {'ok': True}
    assert len(seen) == 2
    diagnostic = agent.attempts[0]['json_diagnostic']
    assert diagnostic['response_len'] == len(raw)
    assert diagnostic['is_empty'] == (not raw.strip())
    assert diagnostic['has_code_fence'] == ('```' in raw)
    if remaining:
        assert diagnostic['remaining_first_char_category'] == remaining
        assert diagnostic['remaining_len'] > 0
    assert 'private reference' not in json.dumps(agent.attempts)
    assert 'secret prose' not in json.dumps(agent.attempts)
    assert 'exactly one JSON object' in seen[1][-1]['content']


def test_common_json_contract_survives_role_and_independent_system_overrides():
    from plan.agents.knowledge_agent import KnowledgeAgent
    from plan.agents.core_planner_agent import CorePlannerAgent
    from plan.agents.scientific_reviewer_agent import ScientificReviewerAgent
    from plan.agents.visualization_report_agent import VisualizationReportAgent
    for cls in (CorePlannerAgent, ScientificReviewerAgent, VisualizationReportAgent):
        agent = cls(lambda messages: '{}')
        agent.ask({})
        assert 'exactly one JSON object' in agent.audit[0]['messages'][0]['content']
    agent = KnowledgeAgent(lambda messages: '{}', KnowledgeStub())
    agent.ask({}, system_prompt='Independent audit task')
    prompt = agent.audit[0]['messages'][0]['content']
    assert 'exactly one JSON object' in prompt
    assert 'Independent audit task' in prompt and 'read_skill' not in prompt


def test_single_argument_callbacks_and_context_isolation():
    seen = []
    agent = Agent(lambda messages: seen.append(messages) or '{"ok":true}')
    assert agent.ask({'goal': 'test', 'raw_reference': 'private', 'history': ['draft']}) == {'ok': True}
    assert 'private' not in str(seen)
    assert 'history' not in str(seen)
    assert agent.audit[0]['agent_role'] == 'core_planner'


def test_extended_callbacks_receive_role_options_and_usage():
    seen = []
    def completion(messages, *, max_tokens=None, temperature=None, model=None, role=None):
        seen.append((max_tokens, temperature, model, role))
        return {'content': '{"ok":true}', 'finish_reason': 'stop', 'usage': {'total_tokens': 4}}
    agent = Agent(completion)
    assert agent.ask({'goal': 'test'}) == {'ok': True}
    assert seen[0][0] == 65536
    assert seen[0][3] == 'core_planner'
    assert agent.audit[0]['usage'] == {'total_tokens': 4}


def test_truncation_retries_even_when_truncated_json_is_valid():
    calls = []
    def completion(messages):
        calls.append(messages)
        return {'content': '{"ok":true}', 'finish_reason': 'length'}
    agent = Agent(completion)
    with pytest.raises(PlanningOutputTruncatedError):
        agent.ask({'goal': 'test'})
    assert len(calls) == 3
    assert all(row['truncation_detected'] for row in agent.audit)


def test_callback_internal_type_error_is_not_retried():
    calls = []
    def completion(messages, **kwargs):
        calls.append(messages)
        raise TypeError('callback internal failure')
    with pytest.raises(TypeError, match='internal failure'):
        Agent(completion).ask({'goal': 'test'})
    assert len(calls) == 1


def _retrieval_result():
    from plan.retrieval import RetrievalResult
    return RetrievalResult(chunk_id='real-1', text='private source passage', source_path='/paper.txt',
        source_id='source-1', title='Methods', source_type='method', domain='method', platform='',
        data_stage='', analysis_stage='', tool='', quality_score=1, index_version='v1',
        score=0.9, channels=('bm25',))


class KnowledgeStub:
    _knowledge_policy = 'generic_only'
    source_review_manifest = None
    def __init__(self):
        self._retriever = object()
        self.requests = []
    def knowledge_policy(self):
        return self._knowledge_policy
    def available_skills(self):
        return ['flow', 'params']
    def retrieve(self, request):
        from plan.retrieval import RetrievalResponse
        self.requests.append(request)
        return RetrievalResponse(status='ok', request=request, results=(_retrieval_result(),))


def test_knowledge_action_loop_gates_multiple_skills_and_drops_forged_evidence(monkeypatch):
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    calls = []
    def load(name, **kwargs):
        calls.append((name, kwargs))
        return 'admitted skill body'
    monkeypatch.setattr('plan.agents.knowledge_agent.load_skill_text', load)
    queue = iter([
        {'action': 'read_skill', 'skill_id': 'flow'},
        {'action': 'search_rag', 'query': 'parameters', 'purpose': 'parameter'},
        {'action': 'finalize', 'brief': {'primary_skill': 'flow', 'supporting_skills': ['params'],
         'method_points': [{'summary': 'methods', 'chunk_ids': ['real-1', 'forged'],
                            'skills': ['flow', 'forged'], 'score': 1.0, 'source_id': 'forged'}]}},
    ])
    kb = KnowledgeStub()
    agent = KnowledgeAgent(lambda messages: json.dumps(next(queue)), kb)
    brief = agent.run({'goal': 'analyze', 'raw_tool_catalog': 'must not be sent'})
    assert brief.primary_skill == 'flow'
    assert brief.supporting_skills == ['params']
    assert brief.method_points[0].chunk_ids == ['real-1']
    assert brief.method_points[0].skills == ['flow']
    assert all(row[1]['knowledge_policy'] == 'generic_only' for row in calls)
    assert len(kb.requests) == 2
    assert agent.ledger.references(['real-1', 'forged'])[0].quote == ''
    with pytest.raises(TypeError):
        agent.ledger.rows['forged'] = _retrieval_result()
    kb._retriever = object()
    with pytest.raises(RuntimeError, match='context changed'):
        agent.ledger.references(['real-1'])


def test_knowledge_rejects_unadmitted_skill_and_blind_reference():
    from plan.agents.knowledge_agent import KnowledgeAgent
    agent = KnowledgeAgent(lambda messages: '{}', KnowledgeStub())
    with pytest.raises(ValueError, match='not admitted'):
        agent.read_skill('forged')
    with pytest.raises(RuntimeError, match='benchmark_blind'):
        agent.run({'analysis_context': 'benchmark_blind', 'references': 'target paper'})


def test_all_roles_have_disjoint_history_and_raw_context_boundaries():
    from plan.agents.core_planner_agent import CorePlannerAgent
    from plan.agents.scientific_reviewer_agent import ScientificReviewerAgent
    from plan.agents.visualization_report_agent import VisualizationReportAgent
    for cls in [CorePlannerAgent, ScientificReviewerAgent, VisualizationReportAgent]:
        agent = cls(lambda messages: '{}')
        selected = agent.context({'goal': 'task', 'raw_reference': 'secret', 'history': 'draft',
                                  'numeric_upstream_parameters': 'details'})
        assert selected == {'goal': 'task'}
    reviewer = ScientificReviewerAgent(lambda messages: '{}')
    assert reviewer.context({'tool_catalog': 'all tools', 'tool_capabilities': 'selected stage'}) == {
        'tool_capabilities': 'selected stage'}


def test_visualization_skill_interface_filters_category_and_uses_gates(monkeypatch):
    from types import SimpleNamespace
    from plan.agents.visualization_report_agent import VisualizationReportAgent
    calls = []
    monkeypatch.setattr('plan.agents.visualization_report_agent.load_skill_text',
                        lambda name, **kwargs: calls.append((name, kwargs)) or 'body')
    library = SimpleNamespace(
        enabled_names=lambda: ['plot', 'workflow', 'denied'],
        skills={'plot': {'metadata': {'category': 'visualization_report'}},
                'workflow': {'metadata': {'category': 'workflow'}},
                'denied': {'metadata': {'category': 'visualization_report'}, 'denied': True}},
        _allowed=lambda skill: not skill.get('denied'), _knowledge_policy='generic_only',
        source_review_manifest='review.json')
    assert VisualizationReportAgent.available_skills(library) == {'plot': 'body'}
    assert calls == [('plot', {'knowledge_policy': 'generic_only', 'source_review_manifest': 'review.json'})]
    assert VisualizationReportAgent.available_skills(None) == {}


def test_visualization_preserves_reference_identity_and_unavailable_observation_lock():
    import json
    from plan.agents.visualization_report_agent import VisualizationReportAgent
    original = {'name': 'independent measurement', 'reference_panel': 'Fig 1A', 'applicability': 'blocked',
                'reason': 'unavailable_observations', 'source_step': 0,
                'plot_config_hint': {'blocking_input_kind': 'external_measurement'}}
    agent = VisualizationReportAgent(lambda messages: json.dumps({'figure_requirements': [
        {**original, 'applicability': 'applicable', 'reason': 'invented', 'plot_config_hint': {}}
    ]}))
    result = agent.generate({'goal': 'task', 'reference_figure_requirements': [original]})
    assert result.figure_requirements[0].applicability == 'blocked'
    assert result.figure_requirements[0].reason == 'unavailable_observations'


def test_knowledge_bad_figure_shape_is_retried_and_final_round_requires_finalize(monkeypatch):
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    monkeypatch.setattr('plan.agents.knowledge_agent.load_skill_text', lambda *a, **k: 'skill')
    replies = iter([
        {'action': 'finalize', 'brief': {'reference_figure_requirements': ['bad']}},
        {'action': 'finalize', 'brief': {'reference_figure_requirements': []}},
    ])
    seen = []
    def completion(messages):
        seen.append(messages[0]['content'])
        return json.dumps(next(replies))
    agent = KnowledgeAgent(completion, KnowledgeStub())
    result = agent.run({'goal': 'tea'}, direct=True)
    assert result.reference_figure_requirements == []
    assert len(seen) == 2
    assert 'FigureRequirement' in seen[0]
    assert '留空' in seen[0] or '[]' in seen[0]


def test_knowledge_actions_final_round_must_finalize():
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    agent = KnowledgeAgent(lambda messages: json.dumps({'action': 'search_rag', 'query': 'x'}), KnowledgeStub())
    with pytest.raises(ValueError, match='finalize'):
        agent.run({'goal': 'tea'})
    assert agent.attempts[-1]['status'] == 'rejected'


def test_reference_extraction_uses_stage_specific_validators_and_system_prompts(monkeypatch):
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    monkeypatch.setattr('plan.agents.knowledge_agent.load_skill_text', lambda *a, **k: 'skill')
    calls = []
    replies = iter([
        {'figure_requirements': [{'name': 'PCA', 'reference_panel': 'Fig. 1A', 'chart_type': 'pca_score'}]},
        {'input_audit': [{'audit_id': '0', 'applicability': 'applicable', 'reason': 'LC-MS profile'}]},
    ])
    def completion(messages):
        calls.append(messages[0]['content'])
        return json.dumps(next(replies))
    agent = KnowledgeAgent(completion, KnowledgeStub())
    result = agent.extract_reference_requirements('**Fig. 1.** (A) PCA.', 'tea')
    assert len(result) == 1
    assert len(calls) == 2
    assert '科研数据来源审查智能体' in calls[1]
    assert 'read_skill' not in calls[1]


@pytest.mark.parametrize('invalid', [
    {'verdict': 'pass', 'scientific_concerns': [{'step_number': 9, 'reason': 'bad', 'suggested_fix': 'x'}]},
    {'verdict': 'revise'},
    {'verdict': 'pass', 'scientific_concerns': [{'step_number': 1, 'reason': 'bad', 'suggested_fix': 'x'}]},
])
def test_scientific_reviewer_retries_invalid_verdict_constraints(invalid):
    import json
    from plan.agents.scientific_reviewer_agent import ScientificReviewerAgent
    replies = iter([
        invalid,
        {'verdict': 'revise', 'scientific_concerns': [{'step_number': 1, 'reason': 'bad', 'suggested_fix': 'x'}]},
    ])
    agent = ScientificReviewerAgent(lambda messages: json.dumps(next(replies)))
    result = agent.review({'plan': {'steps': [{'step_number': 1}]}})
    assert result.verdict == 'revise'
    assert [a['status'] for a in agent.attempts] == ['rejected', 'validated']


@pytest.mark.parametrize('brief', [
    {'primary_skill': 'forged'}, {'supporting_skills': ['forged']},
    {'conflicts_and_unknowns': ['x' * 12001]},
])
def test_knowledge_finalize_limits_retry_without_skill_side_effects(monkeypatch, brief):
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    loaded = []
    monkeypatch.setattr('plan.agents.knowledge_agent.load_skill_text', lambda *a, **k: loaded.append(a) or 'skill')
    replies = iter([brief, {}])
    agent = KnowledgeAgent(lambda messages: json.dumps(next(replies)), KnowledgeStub())
    assert agent.run({'goal': 'tea'}, direct=True).primary_skill is None
    assert loaded == []
    assert [a['status'] for a in agent.attempts] == ['rejected', 'validated']


def test_reference_extraction_and_audit_retry_separately():
    import json
    from plan.agents.knowledge_agent import KnowledgeAgent
    replies = iter([
        {'figure_requirements': ['bad']},
        {'figure_requirements': [{'source_caption_id': 'caption_1', 'name': 'total', 'chart_type': 'bar'}]},
        {'input_audit': []},
        {'input_audit': [{'audit_id': '0', 'applicability': 'blocked',
                          'blocking_input_kind': 'external_measurement', 'reason': 'missing measurement'}]},
    ])
    agent = KnowledgeAgent(lambda messages: json.dumps(next(replies)), KnowledgeStub())
    result = agent.extract_reference_requirements('**Fig. 1.** (A) total.', 'tea')
    assert result[0].reference_panel == 'Fig. 1A'
    assert result[0].plot_config_hint['unavailable_observations'] == 'missing measurement'
    assert [a['status'] for a in agent.attempts] == ['rejected', 'validated', 'rejected', 'validated']


def test_visualization_receives_nested_schema_and_retries_bad_requirement():
    import json
    from plan.agents.visualization_report_agent import VisualizationReportAgent
    replies = iter([{'figure_requirements': ['bad']}, {'figure_requirements': []}])
    seen = []
    def completion(messages):
        seen.append(messages[0]['content'])
        return json.dumps(next(replies))
    agent = VisualizationReportAgent(completion)
    assert agent.generate({'goal': 'tea'}).figure_requirements == []
    schema = json.loads(seen[0].split('VisualizationReportPlan JSON schema:\n')[1])
    assert {'FigureRequirement', 'VisualizationItem', 'ReportPlan'} <= set(schema['$defs'])
    assert [a['status'] for a in agent.attempts] == ['rejected', 'validated']


def test_core_schema_requests_lightweight_route_and_retries_invalid_step():
    import json
    from plan.agents.core_planner_agent import CorePlannerAgent
    bad = {'goal': 'tea', 'steps': []}
    good = {'goal': 'tea', 'constraints': [], 'steps': [
        {'purpose': 'Explore sample grouping', 'reason': 'Check overall structure',
         'tool_candidates': ['statistics_unsupervised_pca'], 'depends_on': []}], 'figure_hints': []}
    replies = iter([bad, good])
    seen = []
    def completion(messages):
        seen.append(messages[0]['content'])
        return json.dumps(next(replies))
    agent = CorePlannerAgent(completion)
    result = agent.generate({'goal': 'tea'})
    assert result['steps'][0]['tools'] == ['statistics_unsupervised_pca']
    assert result['steps'][0]['description'] == 'Explore sample grouping — Check overall structure'
    schema_text = seen[0].split('LightweightPlan JSON schema:\n', 1)[1]
    schema = json.loads(schema_text.split('\nRewrite the route directly.', 1)[0])
    assert 'tool_candidates' in json.dumps(schema)
    assert 'tool_parameters' not in json.dumps(schema)
    assert [a['status'] for a in agent.attempts] == ['rejected', 'validated']


def test_context_budget_rejection_records_lengths_without_values(monkeypatch):
    import json
    import config
    monkeypatch.setattr(config, 'planning_role_config', lambda role: {
        'context_budget_chars': 20, 'model': 'test', 'max_tokens': 100, 'temperature': 0})
    calls = []
    agent = Agent(lambda messages: calls.append(messages))
    with pytest.raises(ValueError, match='actual_chars='):
        agent.ask({'goal': 'private reference passage'})
    assert not calls
    record = agent.attempts[0]
    assert record['status'] == 'context_budget_exceeded'
    assert record['context_diagnostic']['actual_chars'] == len(json.dumps({'goal': 'private reference passage'}, ensure_ascii=False))
    assert record['context_diagnostic']['budget_chars'] == 20
    assert record['context_diagnostic']['field_value_chars'] == {'goal': len(json.dumps('private reference passage'))}
    assert 'private reference' not in json.dumps(agent.attempts + agent.audit)


def test_context_budget_rejection_message_reports_lengths_without_context_values(monkeypatch):
    import config
    monkeypatch.setattr(config, 'planning_role_config', lambda role: {
        'context_budget_chars': 20, 'model': 'test', 'max_tokens': 100, 'temperature': 0})
    with pytest.raises(ValueError) as caught:
        Agent(lambda messages: '{}').ask({'goal': 'private reference passage'})
    assert 'actual_chars=' in str(caught.value)
    assert 'budget_chars=20' in str(caught.value)
    assert 'goal=' in str(caught.value)
    assert 'private reference' not in str(caught.value)


def test_core_context_omits_only_library_copy_already_in_catalog():
    from plan.agents.core_planner_agent import CorePlannerAgent
    agent = CorePlannerAgent(lambda messages: '{}')
    assert 'reference_libraries' not in agent.context({
        'reference_libraries': 'library facts', 'tool_catalog': 'tools\nlibrary facts'})
    assert agent.context({'reference_libraries': 'library facts', 'tool_catalog': 'tools'})['reference_libraries'] == 'library facts'


@pytest.mark.parametrize('scientific', [False, True])
def test_core_revision_context_omits_host_duplicates_without_mutating_input(scientific):
    from copy import deepcopy
    from plan.agents.core_planner_agent import CorePlannerAgent
    provenance = [{'source': 'user', 'text': 'facts'}]
    decisions = [{'step_number': 1, 'evidence_sufficiency': 'unresolved'}]
    inputs = {'goal': 'task', 'source_boundaries': provenance, 'current_plan': {
        'goal': 'task', 'steps': [{'step_number': 1}], 'method_trace': {
            'input_provenance': provenance, 'tool_decisions': decisions,
            'method_requirements': [{'parameter': 'ppm'}], 'selection_basis': 'keep'}}}
    if scientific:
        inputs['scientific_concerns'] = [{'step_number': 1, 'reason': 'review'}]
    original = deepcopy(inputs)
    context = CorePlannerAgent(lambda messages: '{}').context(inputs)
    current = context['current_plan']
    assert 'goal' not in current
    assert 'input_provenance' not in current['method_trace']
    assert ('tool_decisions' in current['method_trace']) == scientific
    assert current['steps'] == original['current_plan']['steps']
    assert current['method_trace']['method_requirements'] == [{'parameter': 'ppm'}]
    assert current['method_trace']['selection_basis'] == 'keep'
    assert inputs == original


def test_core_revision_context_preserves_nonduplicate_host_fields():
    from plan.agents.core_planner_agent import CorePlannerAgent
    context = CorePlannerAgent(lambda messages: '{}').context({
        'goal': 'outer', 'source_boundaries': [], 'current_plan': {
            'goal': 'different', 'method_trace': {'input_provenance': [{'source': 'other'}]}}})
    assert context['current_plan']['goal'] == 'different'
    assert context['current_plan']['method_trace']['input_provenance'] == [{'source': 'other'}]


def test_core_revision_context_preserves_substantive_decisions_without_concerns():
    from plan.agents.core_planner_agent import CorePlannerAgent
    decisions = [{'step_number': 1, 'decision_reason': 'scientific basis', 'evidence_sufficiency': 'sufficient'}]
    context = CorePlannerAgent(lambda messages: '{}').context({
        'current_plan': {'method_trace': {'tool_decisions': decisions}}})
    assert context['current_plan']['method_trace']['tool_decisions'] == decisions
