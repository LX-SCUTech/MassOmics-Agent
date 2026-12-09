"""Planning transport boundaries: existing profile references and own identities."""
import json
from types import SimpleNamespace

import pytest

import config as cfg
from plan.planner import Planner


def _profile(tmp_path, *, api='openai-completions', base='https://opencode.ai/zen/go/v1'):
    settings = tmp_path / 'settings.yaml'
    credentials = tmp_path / 'credentials.yaml'
    settings.write_text(json.dumps({
        'agent-default-model': {'provider': 'test', 'model': 'deepseek-flash'},
        'llm-pi-ai': {'providers': {'test': {
            'api': api, 'baseURL': base, 'apiKeyEnv': 'MOA_TEST_TRANSPORT_KEY'}}}}))
    credentials.write_text(json.dumps({'MOA_TEST_TRANSPORT_KEY': 'fixture-secret'}))
    return {'settings_path': str(settings), 'credentials_path': str(credentials)}


def test_explicit_harness_reference_resolves_without_changing_files(tmp_path, monkeypatch):
    monkeypatch.delenv('MOA_TEST_TRANSPORT_KEY', raising=False)
    profile = _profile(tmp_path)
    before = {path: open(path, 'rb').read() for path in profile.values()}
    resolved = cfg._load_planning_harness_profile(profile)
    assert resolved == {'model': 'deepseek-flash', 'base_url': 'https://opencode.ai/zen/go/v1',
                        'api_key': 'fixture-secret', 'conversation_header': 'x-opencode-session'}
    assert before == {path: open(path, 'rb').read() for path in profile.values()}


def test_planning_profile_environment_reference_has_priority(tmp_path, monkeypatch):
    profile = _profile(tmp_path)
    monkeypatch.setenv('MOA_TEST_TRANSPORT_KEY', 'environment-secret')
    assert cfg._load_planning_harness_profile(profile)['api_key'] == 'environment-secret'


def test_missing_planning_credential_fails_without_general_key_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv('MOA_TEST_TRANSPORT_KEY', raising=False)
    profile = _profile(tmp_path)
    from pathlib import Path
    Path(profile['credentials_path']).write_text('{}')
    with pytest.raises(ValueError, match='credential reference could not be resolved'):
        cfg._load_planning_harness_profile(profile)


def test_unsupported_planning_protocol_is_explicit(tmp_path):
    with pytest.raises(ValueError, match='must use openai-completions'):
        cfg._load_planning_harness_profile(_profile(tmp_path, api='anthropic-messages'))


def test_other_endpoints_receive_no_gateway_conversation_header(tmp_path):
    assert cfg._load_planning_harness_profile(_profile(tmp_path, base='https://example.test/v1'))[
        'conversation_header'] is None
    assert cfg._load_planning_harness_profile(None) == {}


def test_planners_keep_distinct_stable_own_session_identities(monkeypatch):
    calls = []
    monkeypatch.setattr('plan.planner.OpenAI', lambda **kwargs: calls.append(kwargs) or SimpleNamespace())
    monkeypatch.setattr(cfg, 'MOA_PLANNING_API_KEY', 'fixture-key')
    monkeypatch.setattr(cfg, 'MOA_PLANNING_BASE_URL', 'https://opencode.ai/zen/go/v1')
    monkeypatch.setattr(cfg, 'MOA_PLANNING_CONVERSATION_HEADER', 'x-opencode-session')
    first, second = Planner(SimpleNamespace()), Planner(SimpleNamespace())
    assert first._planning_session_id != second._planning_session_id
    assert calls[0]['default_headers'] == {'x-opencode-session': first._planning_session_id}
    assert calls[1]['default_headers'] == {'x-opencode-session': second._planning_session_id}
    assert calls[0]['api_key'] == 'fixture-key'
    assert calls[0]['base_url'] == cfg.MOA_PLANNING_BASE_URL


def test_injected_transport_never_resolves_sdk_or_uses_harness_headers(monkeypatch):
    monkeypatch.setattr('plan.planner.OpenAI', lambda **kwargs: pytest.fail('unexpected SDK transport'))
    planner = Planner(SimpleNamespace(), completion=lambda messages: '{"ok":true}')
    assert planner._chat_json('test') == {'ok': True}
    assert planner.prompt_audit[0]['model'] == 'injected/unknown'
    assert 'conversation_id' not in planner.prompt_audit[0]


def test_deepseek_thinking_options_are_sent_and_audited(monkeypatch):
    monkeypatch.setattr(cfg, 'MOA_PLANNING_MODEL', 'deepseek-flash')
    options = {'thinking': {'type': 'enabled'}, 'reasoning_effort': 'high'}
    monkeypatch.setattr(cfg, 'MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL', {'deepseek-flash': options})
    planner = object.__new__(Planner)
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))])
    planner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert planner._chat_json('test') == {'ok': True}
    assert calls[0]['extra_body'] == options
    assert planner.prompt_audit[0]['request_parameters']['extra_body'] == options
    assert calls[0]['max_tokens'] == cfg.MOA_PLANNING_MAX_TOKENS


def test_env_configured_planner_sends_gateway_session_header(monkeypatch):
    calls = []
    monkeypatch.setattr('plan.planner.OpenAI', lambda **kwargs: calls.append(kwargs) or SimpleNamespace())
    monkeypatch.setattr(cfg, 'MOA_PLANNING_API_KEY', 'fixture-key')
    monkeypatch.setattr(cfg, 'MOA_PLANNING_BASE_URL', 'https://opencode.ai/zen/go/v1')
    monkeypatch.setattr(cfg, 'MOA_PLANNING_CONVERSATION_HEADER', None)
    planner = Planner(SimpleNamespace())
    assert calls[0]['default_headers'] == {'x-opencode-session': planner._planning_session_id}


@pytest.mark.parametrize('client_module,class_name,sdk_name', [
    ('src.llm_client', 'LLM_Client', 'OpenAI'),
    ('web_frontend.backend.web_llm', 'WebLLMClient', 'ChatOpenAI'),
])
def test_streaming_clients_keep_distinct_gateway_sessions(monkeypatch, client_module, class_name, sdk_name):
    import importlib
    from uuid import UUID

    module = importlib.import_module(client_module)
    calls = []
    monkeypatch.setattr(module, sdk_name, lambda **kwargs: calls.append(kwargs) or SimpleNamespace())
    monkeypatch.setenv('LLM_API_KEY', 'fixture-key')
    monkeypatch.setenv('LLM_BASE_URL', 'https://opencode.ai/zen/go/v1')
    monkeypatch.setenv('LLM_MODEL_ID', 'deepseek-flash')
    getattr(module, class_name)()
    getattr(module, class_name)()
    first = calls[0]['default_headers']['x-opencode-session']
    second = calls[1]['default_headers']['x-opencode-session']
    assert UUID(first) != UUID(second)


@pytest.mark.parametrize('base_url', [
    'https://api.deepseek.com', 'https://opencode.ai/zen/v1',
    'https://opencode.ai/zen/gopher/v1', 'https://opencode.ai.example.com/zen/go/v1',
    'http://opencode.ai/zen/go/v1',
])
def test_gateway_identity_is_not_sent_to_other_endpoints(base_url):
    from src.llm_client import gateway_session_headers

    assert gateway_session_headers(base_url) == {}


def test_current_deepseek_planner_defaults_fit_real_complete_plan(monkeypatch):
    monkeypatch.setattr(cfg, 'MOA_PLANNING_MODEL', 'deepseek-v4.1-flash')
    monkeypatch.setattr(cfg, 'MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL', {})
    planner = object.__new__(Planner)
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))])
    planner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert planner._chat_json('test') == {'ok':True}
    assert calls[0]['max_tokens'] == cfg.MOA_PLANNING_MAX_TOKENS
    assert 'extra_body' not in calls[0]
