import pytest

from plan.agents.base import BasePlanningAgent, PlanningOutputTruncatedError


class Agent(BasePlanningAgent):
    role = 'core_planner'
    allowed_fields = frozenset({'goal'})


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
    assert seen[0][0] == 32768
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
