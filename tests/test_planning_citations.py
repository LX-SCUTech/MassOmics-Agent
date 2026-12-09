import json
from types import SimpleNamespace

import pytest

from plan.citations import CitationRegistry, sanitize_audit_messages, sanitize_plan_references


def test_reference_passage_cannot_leak_through_reason_or_nested_list():
    registry = CitationRegistry()
    passage = 'An entire reference passage copied by the model into its reasoning.'
    citation = registry.add_user_reference(passage)
    payload = {'goal': 'Preserve the actual user goal', 'risks': [passage],
               'method_trace': {'selection_basis': ['Based on ' + passage]}}
    result = sanitize_plan_references(payload, registry)
    assert passage not in json.dumps(result)
    assert result['risks'] == [citation]
    assert result['goal'] == payload['goal']
    assert payload['risks'] == [passage]


def test_direct_reference_does_not_invent_bibliography():
    registry = CitationRegistry()
    direct = registry.add_user_reference('private methods')
    registry.add_reference_audit([{'source_path': '/paper.md', 'source_hash': 'abc',
        'text': 'do not copy', 'title': 'Known title', 'authors': ['A. Author'], 'year': '2025'}])
    assert 'User supplied reference. [unpublished material]' in direct
    assert 'private methods' not in str(registry.citations)
    assert registry.citations[1].startswith('A. Author. 2025. Known title.')
    assert '/paper.md; SHA-256 abc.' in registry.citations[1]
    before = registry.citations
    before.append('not admitted')
    assert 'not admitted' not in registry.citations


def test_retrieval_registration_rejects_model_metadata_and_keeps_real_citation():
    from plan.retrieval import RetrievalResult
    registry = CitationRegistry()
    with pytest.raises(TypeError):
        registry.add_retrieval_result(SimpleNamespace(text='forged'))
    result = RetrievalResult(chunk_id='c1', text='private retrieved passage', source_path='/reference.md',
        source_id='s1', title='Methods', source_type='method', domain='method', platform='',
        data_stage='', analysis_stage='', tool='', quality_score=1, index_version='v1',
        score=0.9, channels=('bm25',))
    citation = registry.add_retrieval_result(result)
    assert '[s1] Methods.' in citation and 'chunk c1' in citation
    assert result.text not in citation
    registry.add_retrieval_result(result)
    assert registry.citations == [citation]


def test_plan_sanitization_deep_copies_and_preserves_actual_user_input():
    registry = CitationRegistry()
    reference = registry.add_user_reference('private reference')
    original = {'goal': 'keep groups independent', 'references': ['copied article'],
        '_reference_audit': [{'text': 'duplicate'}], 'report': {'references': ['copied article']},
        'steps': [{'evidence_refs': [{'chunk_id': 'c1', 'quote': 'long raw source'}],
          'parameter_evidence': [{'source_kind': 'literature', 'source': 'raw source', 'value': 3}]}],
        'method_trace': {'input_provenance': [
          {'kind': 'user_reference', 'text': 'private reference'},
          {'kind': 'user_input', 'text': 'keep groups independent'}]}}
    result = sanitize_plan_references(original, registry)
    assert result['references'] == result['report']['references'] == [reference]
    assert result['steps'][0]['evidence_refs'][0]['quote'] == ''
    assert result['steps'][0]['parameter_evidence'][0]['value'] == 3
    assert result['method_trace']['input_provenance'][1]['text'] == 'keep groups independent'
    assert 'text' not in result['method_trace']['input_provenance'][0]
    assert '_reference_audit' not in result
    assert original['steps'][0]['evidence_refs'][0]['quote'] == 'long raw source'


def test_audit_removes_reference_skill_and_rag_passages_keeps_roles_and_goal():
    registry = CitationRegistry()
    registry.add_user_reference('private direct reference')
    registry.add_skill('admitted-method', 'private skill content')
    messages = [{'role': 'system', 'content': 'scientific role'}, {'role': 'user', 'content': json.dumps({
        'goal': 'keep original groups', 'references': 'private direct reference',
        'retrieval_results': [{'chunk_id': 'c1', 'text': 'private retrieval passage'}],
        'action_results': [{'skill_id': 'admitted-method', 'text': 'private skill content'}],
        '_reference_audit': [{'text': 'duplicate raw material'}]})}]
    result = sanitize_audit_messages(messages, registry)
    payload = json.loads(result[1]['content'])
    assert result[0] == messages[0]
    assert payload['goal'] == 'keep original groups'
    assert payload['retrieval_results'][0]['chunk_id'] == 'c1'
    assert 'private' not in str(result)
    assert 'duplicate raw material' not in str(result)
    assert '_reference_audit' not in payload
    assert messages[1]['content'] != result[1]['content']


def test_unstructured_prompt_replaces_only_registered_passages():
    registry = CitationRegistry()
    citation = registry.add_user_reference('body from article')
    messages = [{'role': 'user', 'content': 'Goal: test samples\nSource: body from article'}]
    result = sanitize_audit_messages(messages, registry)
    assert result[0]['content'] == 'Goal: test samples\nSource: ' + citation


def test_orchestrator_audit_keeps_diagnostics_and_redacts_sources():
    from plan.orchestrator import PlanningOrchestrator

    orchestrator = PlanningOrchestrator.__new__(PlanningOrchestrator)
    orchestrator.citation_registry = CitationRegistry()
    orchestrator.role_agents = {}
    orchestrator.planner = SimpleNamespace(_reference_audit=[{
        'source_path': '/paper.pdf', 'source_hash': 'abc123', 'title': 'Study',
        'authors': 'A. Author', 'year': '2025', 'text': 'private reference passage'}])
    raw_skill = 'private skill instructions'
    orchestrator.citation_registry.add_skill('analysis-skill', raw_skill)
    payload = {
        'goal': 'compare treatment groups',
        'data_profile': {'sample_count': 12, 'summary': '12 samples across two groups'},
        'validation_errors': [{'field': 'tools', 'message': 'unknown tool'}],
        'diagnostic': {'summary': 'missing input matrix'},
        'reference_text': 'private reference passage',
        'skill_text': raw_skill,
    }
    messages = [{'role': 'user', 'content': json.dumps(payload)}]

    audited = orchestrator._safe_audit(messages)
    audited_payload = json.loads(audited[0]['content'])
    assert audited_payload['goal'] == payload['goal']
    assert audited_payload['data_profile'] == payload['data_profile']
    assert audited_payload['validation_errors'] == payload['validation_errors']
    assert audited_payload['diagnostic'] == payload['diagnostic']
    assert 'private reference passage' not in audited[0]['content']
    assert raw_skill not in audited[0]['content']
    assert 'A. Author. 2025. Study.' in audited[0]['content']
    assert 'analysis-skill. [method Skill]. SHA-256' in audited[0]['content']
