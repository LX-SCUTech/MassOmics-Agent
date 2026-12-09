"""C complete-response contract against the deployment invocation boundary."""
from types import SimpleNamespace
import pytest
from agent_c.plotting.web_llm import WebLLMClient


@pytest.mark.parametrize('budget', [2048, 8192])
def test_complete_response_passes_budget_and_records_finish(budget):
    calls = []
    def invoke(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content='{"status":"ok"}', response_metadata={'finish_reason':'stop'})
    client = WebLLMClient.__new__(WebLLMClient)
    client.model = 'offline'
    client.llm = SimpleNamespace(invoke=invoke)
    result = client.think_complete([{'role':'user','content':'test'}], temperature=.2, max_tokens=budget)
    assert result == '{"status":"ok"}'
    assert calls == [{'input':[{'role':'user','content':'test'}], 'temperature':.2, 'max_tokens':budget}]
    assert client.last_response_metadata['token_budget']['applied'] == budget
    assert client.last_response_metadata['finish_reason'] == 'stop'


def test_complete_response_retains_parent_bounded_truncation_retry():
    calls=[]
    def invoke(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content='truncated' if len(calls)==1 else '{}',
            response_metadata={'finish_reason':'length' if len(calls)==1 else 'stop'})
    client=WebLLMClient.__new__(WebLLMClient);client.model='offline';client.llm=SimpleNamespace(invoke=invoke)
    assert client.think_complete([],max_tokens=2048)=='{}'
    assert len(calls)==2
    assert calls[1]['max_tokens']==4096
    assert calls[1]['extra_body']=={'enable_thinking':False}
    assert client.last_response_metadata['token_budget']['applied']==4096


def test_complete_response_keeps_finish_reason_of_returned_fallback():
    replies = iter([
        SimpleNamespace(content='truncated', response_metadata={'finish_reason':'length'}),
        SimpleNamespace(content='', response_metadata={'finish_reason':'stop'}),
    ])
    client = WebLLMClient.__new__(WebLLMClient)
    client.model = 'offline'
    client.llm = SimpleNamespace(invoke=lambda **kwargs: next(replies))
    assert client.think_complete([], max_tokens=2048) == 'truncated'
    assert client.last_response_metadata['finish_reason'] == 'length'


def test_deepseek_complete_uses_documented_thinking_parameter():
    calls = []
    def invoke(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content='{}', response_metadata={'finish_reason':'stop'})
    client = WebLLMClient.__new__(WebLLMClient)
    client.model = 'deepseek-v4.1-flash'
    client.llm = SimpleNamespace(invoke=invoke)
    assert client.think_complete([], max_tokens=8192) == '{}'
    assert calls[0]['extra_body'] == {'thinking': {'type': 'disabled'}}


def test_preserved_biology_uses_c_report_transport(monkeypatch, tmp_path):
    import agent_c.plotting.web_llm as report_transport
    import web_frontend.backend.web_llm as deployment_transport
    from web_frontend.backend.agent_c.bio_interpretation import generate_bio_interpretation
    calls = []
    class ReportClient:
        def think_complete(self, *args, **kwargs):
            calls.append(kwargs)
            return '{"summary":"Evidence remains limited", "findings":[]}'
    def wrong_client():
        raise AssertionError('bypassed C transport')
    monkeypatch.setattr(report_transport, 'WebLLMClient', ReportClient)
    monkeypatch.setattr(deployment_transport, 'WebLLMClient', wrong_client)
    result = generate_bio_interpretation({}, tmp_path, use_llm=True)
    assert calls and calls[0]['max_tokens'] == 8192
    assert 'error' not in result
