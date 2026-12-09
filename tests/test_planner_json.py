from types import SimpleNamespace

import pytest

from plan.planner import Planner


class _FakeCompletions:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        content = self.outputs.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


class _FakeClient:
    def __init__(self, outputs):
        self.chat = SimpleNamespace(completions=_FakeCompletions(outputs))


class _RejectingResponseFormatCompletions(_FakeCompletions):
    def create(self, **kwargs):
        self.calls.append(kwargs)
        if "response_format" in kwargs:
            raise ValueError("unsupported parameter: response_format")
        content = self.outputs.pop(0)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


def _planner(outputs):
    planner = object.__new__(Planner)
    planner.client = _FakeClient(outputs)
    return planner


def test_chat_json_accepts_markdown_fence_and_surrounding_text():
    planner = _planner(['结果如下:\n```json\n{"goal": "LC-MS"}\n```'])

    assert planner._chat_json("prompt") == {"goal": "LC-MS"}


def test_chat_json_retries_after_invalid_json():
    planner = _planner(['{"goal" "broken"}', '{"goal": "fixed"}'])

    assert planner._chat_json("prompt") == {"goal": "fixed"}
    calls = planner.client.chat.completions.calls
    assert len(calls) == 2
    assert calls[0]["response_format"] == {"type": "json_object"}
    assert "合法 JSON" in calls[1]["messages"][-1]["content"]


def test_chat_json_reports_exhausted_parse_retries():
    planner = _planner(['{"goal" "broken"}'] * 3)

    with pytest.raises(RuntimeError, match="LLM 输出不是合法 JSON"):
        planner._chat_json("prompt")


def test_chat_json_propagates_unsupported_provider_without_downgrading():
    planner = object.__new__(Planner)
    completions = _RejectingResponseFormatCompletions(['{"goal": "fallback"}'])
    planner.client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    with pytest.raises(ValueError, match='unsupported parameter: response_format'):
        planner._chat_json("prompt")
    assert len(completions.calls) == 1
    assert completions.calls[0]['response_format'] == {'type': 'json_object'}


def test_planning_model_is_separate_and_actual_response_model_is_audited(monkeypatch):
    import config as cfg
    monkeypatch.setattr(cfg, 'MOA_PLANNING_MODEL', 'planning-flash-test')
    monkeypatch.setattr(cfg, 'DEEPSEEK_MODEL', 'execution-test')
    planner = object.__new__(Planner)
    calls = []
    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(model='served-planning-flash-test', id='response-test',
            usage=SimpleNamespace(model_dump=lambda: {'total_tokens': 10}),
            choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{"ok":true}'))])
    planner.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert planner._chat_json('test') == {'ok': True}
    assert calls[0]['model'] == 'planning-flash-test'
    assert cfg.DEEPSEEK_MODEL == 'execution-test'
    audit = planner.prompt_audit[0]
    assert audit['response_model'] == 'served-planning-flash-test'
    assert audit['request_parameters']['model'] == 'planning-flash-test'
    assert audit['usage']['total_tokens'] == 10


def test_injected_transport_does_not_claim_default_planning_model():
    planner = object.__new__(Planner)
    planner._completion = lambda messages: '{"ok":true}'
    assert planner._chat_json('test') == {'ok': True}
    assert planner.prompt_audit[0]['model'] == 'injected/unknown'


def test_model_specific_thinking_budget_is_sent_and_audited_without_truncating_answer(monkeypatch):
    import config as cfg
    monkeypatch.setattr(cfg, 'MOA_PLANNING_MODEL', 'budget-flash-test')
    options = {'enable_thinking': True, 'thinking_budget': 8192}
    monkeypatch.setattr(cfg, 'MOA_PLANNING_REQUEST_OPTIONS_BY_MODEL', {'budget-flash-test': options})
    planner = _planner(['{"ok":true}'])
    assert planner._chat_json('test') == {'ok': True}
    call = planner.client.chat.completions.calls[0]
    assert call['extra_body'] == options
    assert call['max_tokens'] == cfg.MOA_PLANNING_MAX_TOKENS
    assert planner.prompt_audit[0]['request_parameters']['extra_body'] == options
    call['extra_body']['thinking_budget'] = 1
    assert options['thinking_budget'] == 8192
    assert planner.prompt_audit[0]['request_parameters']['extra_body']['thinking_budget'] == 8192


def test_chat_json_without_callback_does_not_validate_as_plan():
    """非计划用途的 ``_chat_json`` 不能拿 PlanDocument 校验普通 JSON（AC12）。"""
    planner = _planner(['{"figure_requirements": [{"name": "x"}]}'])

    assert planner._chat_json("prompt") == {"figure_requirements": [{"name": "x"}]}


def test_chat_json_plan_parse_exhaustion_is_controlled():
    """计划阶段连 JSON 都解析不了时，抛受控异常并带阶段/次数，而非普通 RuntimeError。"""
    from plan.validate_tools import PlanConstraintError

    planner = _planner(["not json"] * 3)

    with pytest.raises(PlanConstraintError) as raised:
        planner._chat_json("prompt", validate_candidate=lambda raw: None, phase="initial")

    calls = planner.client.chat.completions.calls
    assert len(calls) == 3
    assert raised.value.phase == "initial"
    assert raised.value.origin == "model"
    assert raised.value.attempts == 3
    assert raised.value.candidate is None
    assert raised.value.violations[0]["type"] == "json_parse"


def test_null_steps_is_rejected_within_the_plan_retry_budget():
    from plan.validate_tools import PlanConstraintError

    planner = _planner(['{"steps": null}'] * 3)
    planner._data_profile = {"biological_groups": ["A", "B"]}
    with pytest.raises(PlanConstraintError) as raised:
        planner._chat_plan("Return a valid plan", phase="initial",
                           prepare_candidate=lambda raw: planner._build_plan_candidate(raw, phase="initial"))

    assert len(planner.client.chat.completions.calls) == 3
    assert raised.value.attempts == 3
    assert raised.value.candidate["steps"] is None
    assert any(item["type"] == "plan_schema" and item["path"] == "steps"
               for item in raised.value.violations)


def test_sanitize_plan_normalizes_report_field_types():
    sanitized = Planner._sanitize_plan_dict({
        "goal": "LC-MS",
        "steps": [],
        "report": {
            "audience": ["研究人员"],
            "sections": "方法,结果",
            "references": "文献 A,文献 B",
            "decision_to_report": ["QC 合格", "报告差异代谢物"],
        },
    })

    assert sanitized["report"] == {
        "audience": "研究人员",
        "sections": ["方法", "结果"],
        "references": ["文献 A", "文献 B"],
        "decision_to_report": "QC 合格；报告差异代谢物",
    }


def test_revision_preserves_original_input_constraints(monkeypatch):
    from plan.schema import PlanDocument
    planner = _planner(['{"goal":"revised","steps":[]}'])
    planner._input_constraints = "Original constraint: no MS2, do not request injection order"
    monkeypatch.setattr(planner, "_tool_catalog_ctx", lambda: "registered tools")
    planner.revise(PlanDocument(goal="draft"), "fix inputs")
    prompt = planner.client.chat.completions.calls[0]["messages"][-1]["content"]
    assert planner._input_constraints in prompt


def test_revision_preserves_verbatim_user_goal(monkeypatch):
    from plan.schema import PlanDocument
    planner = _planner(['{"goal":"shortened supported scope","steps":[]}'])
    planner._original_goal = '完整目标：差异代谢物、Pearson、TPC和TFAA关联。'
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda:'registered tools')
    result=planner.revise(PlanDocument(goal=planner._original_goal),'Report missing measurements separately')
    assert result.goal == planner._original_goal


@pytest.mark.parametrize('field,panel', [
    ('figure_requirements', 'Figure 9A'),
    ('visualizations', 'Fig. 9A, 9B'),
])
def test_revision_keeps_chosen_classification_with_original_figure_scope(monkeypatch, field, panel):
    import json
    from plan.schema import PlanDocument, FigureRequirement
    from plan.figure_requirements import validate_figure_dependencies
    revised = {'goal': 'network', 'steps': [], field: [{
        'name': 'Candidate network', 'chart_type': 'annotated_network',
        'reference_panel': panel, 'plot_config_hint': {'classification_method': 'heuristic'},
    }]}
    planner = _planner([json.dumps(revised)])
    planner._figure_requirements = [FigureRequirement(
        name='Candidate network', chart_type='annotated_network', reference_panel='Figure 9A'),
        FigureRequirement(name='Assay association', chart_type='correlation_heatmap',
                          applicability='blocked', reason='No paired assays')]
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda: 'registered tools')
    result = planner.revise(PlanDocument(goal='network'), 'Choose a classification provider')
    assert result.figure_requirements[0].plot_config_hint['classification_method'] == 'heuristic'
    assert result.figure_requirements[0].reference_panel == 'Figure 9A'
    assert result.figure_requirements[1].applicability == 'blocked'
    payload = result.model_dump()
    payload['steps'] = [{'stage': 'library_matching', 'tools': ['library_match_cosine']}]
    assert validate_figure_dependencies(payload) == []


def test_revision_keeps_resolved_applicability_without_losing_external_limit(monkeypatch):
    import json
    from plan.schema import PlanDocument, FigureRequirement
    planner = _planner([json.dumps({'goal': 'network', 'figure_requirements': [{
        'name': 'Class distribution', 'chart_type': 'chemical_class_bar',
        'reference_panel': 'Fig. 7B', 'applicability': 'applicable',
        'reason': 'Network and candidate annotations are planned',
        'plot_config_hint': {'classification_method': 'heuristic'}}]})])
    planner._figure_requirements = [FigureRequirement(
        name='Class distribution', chart_type='chemical_class_bar', reference_panel='Fig. 7B',
        applicability='not_applicable', reason='No class column yet'), FigureRequirement(
        name='Assay association', chart_type='correlation_heatmap', applicability='blocked',
        reason='No paired assays')]
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda: 'registered tools')
    result = planner.revise(PlanDocument(goal='network'), 'Reconcile planned inputs')
    assert result.figure_requirements[0].applicability == 'applicable'
    assert result.figure_requirements[0].reason == 'Network and candidate annotations are planned'
    assert result.figure_requirements[1].applicability == 'blocked'


def test_revision_does_not_copy_lcms_configuration_to_other_platform_panel(monkeypatch):
    import json
    from plan.schema import PlanDocument, FigureRequirement
    planner = _planner([json.dumps({'goal': 'LCMS', 'visualizations': [{
        'name': 'LC-MS network', 'chart_type': 'annotated_network', 'reference_panel': 'Fig. 4A',
        'plot_config_hint': {'classification_method': 'heuristic'}}]})])
    planner._figure_requirements = [FigureRequirement(
        name='GC-MS network', chart_type='annotated_network', reference_panel='Fig. 2C',
        applicability='not_applicable', reason='Different platform')]
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda: 'registered tools')
    result = planner.revise(PlanDocument(goal='LCMS'), 'Preserve scientific scope')
    assert result.figure_requirements[0].plot_config_hint == {}
    assert result.figure_requirements[0].applicability == 'not_applicable'


def test_revision_cannot_create_audited_missing_observations(monkeypatch):
    import json
    from plan.schema import PlanDocument, FigureRequirement
    planner = _planner([json.dumps({'goal': 'LCMS', 'figure_requirements': [{
        'name': 'Independent assay', 'chart_type': 'annotated_heatmap', 'reference_panel': 'Fig. 12',
        'applicability': 'applicable', 'reason': 'A statistical source exists'}]})])
    planner._figure_requirements = [FigureRequirement(
        name='Independent assay', chart_type='annotated_heatmap', reference_panel='Fig. 12',
        applicability='blocked', reason='No assay measurements',
        plot_config_hint={'unavailable_observations': 'No assay measurements'})]
    monkeypatch.setattr(planner, '_tool_catalog_ctx', lambda: 'registered tools')
    result = planner.revise(PlanDocument(goal='LCMS'), 'Fix other inputs')
    assert result.figure_requirements[0].applicability == 'blocked'
    assert result.figure_requirements[0].reason == 'No assay measurements'
