import json
from types import SimpleNamespace

from web_frontend.backend.web_llm import WebLLMClient
from web_frontend.backend.agent_a import massomics_planner as web


def test_web_llm_preserves_string_contract_and_exposes_response_metadata():
    calls = []
    response = SimpleNamespace(content='{}', response_metadata={
        'finish_reason': 'length', 'token_usage': {'completion_tokens': 9}, 'model_name': 'provider/model'
    })
    client = WebLLMClient.__new__(WebLLMClient)
    client.model = 'default'
    client.llm = SimpleNamespace(invoke=lambda **kwargs: calls.append(kwargs) or response)
    assert client.think_complete([], max_tokens=2048) == '{}'
    structured = client.think_complete([], max_tokens=1024, return_metadata=True)
    assert structured == {'content': '{}', 'finish_reason': 'length',
                          'usage': {'completion_tokens': 9}, 'model': 'provider/model'}
    assert len(calls) == 2
    assert all(call['max_tokens'] in {1024, 2048} for call in calls)


def test_web_llm_forwards_role_model_budget_temperature_and_request_options(monkeypatch):
    calls = []
    class Bound:
        def invoke(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(content='{}', response_metadata={'finish_reason': 'stop'})
    class Client:
        def bind(self, **kwargs):
            calls.append({'bound': kwargs})
            return Bound()
    client = WebLLMClient.__new__(WebLLMClient)
    client.model = 'global'
    client.llm = Client()
    result = client.think_complete([], role='knowledge', model='knowledge-model',
                                   max_tokens=16384, temperature=0.2, return_metadata=True)
    assert result['finish_reason'] == 'stop'
    assert calls == [{'bound': {'model': 'knowledge-model'}},
                     {'input': [], 'temperature': 0.2, 'max_tokens': 16384}]


def test_web_completion_adapters_use_role_defaults_and_preserve_temperature(monkeypatch):
    recorded = []
    monkeypatch.setattr('config.planning_role_config', lambda role: {
        'model': role + '-model', 'max_tokens': 23456, 'temperature': 0.17,
        'request_options': {'enable_thinking': True},
    })
    llm = SimpleNamespace(think_complete=lambda *args, **kwargs: recorded.append(kwargs) or {'content': '{}'})
    # Exercise both production callback factories without constructing a KB or planner.
    cb = web._completion_adapter(llm, temperature=0.41)
    cb([], role='knowledge')
    cb([], role='core_planner', max_tokens=50000, temperature=0.7, model='explicit')
    assert recorded == [
        {'temperature': 0.41, 'max_tokens': 23456, 'return_metadata': True,
         'model': 'knowledge-model', 'role': 'knowledge'},
        {'temperature': 0.7, 'max_tokens': 50000, 'return_metadata': True,
         'model': 'explicit', 'role': 'core_planner'},
    ]


def test_knowledge_policy_persists_citation_only_retrieval_audit(tmp_path):
    kb = SimpleNamespace(
        available_skills=lambda: ['admitted'],
        retrieval_audit=[{'knowledge_policy': 'generic_only', 'purpose': 'method', 'sources': [{
            'source_id': 'S1', 'source_path': '/paper', 'chunk_id': 'C1', 'source_type': 'method_general',
            'evidence_kind': 'method', 'content_hash': 'abc', 'text': 'private full text'
        }]}],
    )
    path = web.save_knowledge_policy(tmp_path, knowledge_policy='generic_only', kb=kb)
    payload = json.loads(path.read_text())
    assert payload['allowed_skills'] == ['admitted']
    assert payload['retrieval_audit'][0]['sources'][0]['chunk_id'] == 'C1'
    assert 'text' not in payload['retrieval_audit'][0]['sources'][0]
    assert 'private full text' not in path.read_text()
