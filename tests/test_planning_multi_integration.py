"""Multi-agent planning through real active catalog/compilers, with offline model replies."""
import json

import pytest

from plan.knowledge import KnowledgeBase
from plan.planner import Planner
from plan.tool_decisions import refresh_tool_decisions
from plan.validate_tools import plan_with_tool_check


def _plan(source, *, staged=False):
    plan = {'goal': 'Convert source files', 'steps': [{
        'step_number': 7, 'phase': 'conversion', 'stage': 'data_conversion',
        'description': 'Convert source spectra preserving profile intensities',
        'tools': ['convert_raw_to_mzml_msconvert'], 'input_filename': str(source),
        'output_filename': 'converted_mzml',
        'tool_parameters': {'convert_raw_to_mzml_msconvert': {'peak_picking': False}},
    }], 'proposed_core_figures': []}
    if staged:
        plan.update(execution_strategy='staged_autonomous_replanning', exploration_phase='conversion',
                    replanning_budget=2)
    return plan


def _review(payload):
    document = json.loads(json.dumps(payload))
    document.setdefault('method_trace', {})['tool_decisions'] = []
    refresh_tool_decisions(document)
    rows = document['method_trace']['tool_decisions']
    for row in rows:
        row.update(candidates=[row['selected_tool']], data_facts=['Only format conversion requested'],
            knowledge_refs=[], rejected_reasons={}, decision_reason='Preserve observed spectral format',
            evidence_sufficiency='limited', trial_evidence=[], review_reason='Independent current-context review')
    return {'verdict': 'pass', 'tool_decisions': rows}


@pytest.fixture
def multi(tmp_path):
    workflows = tmp_path / 'workflows.json'
    workflows.write_text('[]')
    kb = KnowledgeBase(str(workflows), skills_dir=str(tmp_path / 'absent-skills'),
                       curated_chroma_path=str(tmp_path / 'absent-rag'), knowledge_policy='generic_only')
    source = tmp_path / 'raw'
    source.mkdir()
    (source / 'sample.raw').write_bytes(b'offline input identity')
    profile = {'stage': 'raw', 'platform': 'lcms', 'kinds': ['lcms_vendor_file']}
    return kb, source, profile


def test_real_compiler_roles_order_and_independent_contexts(multi):
    kb, source, profile = multi
    seen = []
    def completion(messages, *, role=None, **kwargs):
        inputs = json.loads(messages[1]['content'])
        seen.append((role, inputs, kwargs))
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'core_planner':
            return json.dumps(_plan(source))
        if role == 'scientific_reviewer':
            return json.dumps(_review(inputs['plan']))
        if role == 'visualization_report':
            return '{}'
        raise AssertionError(role)
    planner = Planner(kb, completion=completion, multi_agent=True)
    plan, report = plan_with_tool_check(planner, kb, 'Convert source files', str(source),
                                       'Vendor files; no downstream analysis requested', data_profile=profile)
    assert [row[0] for row in seen] == ['knowledge', 'core_planner', 'scientific_reviewer', 'visualization_report']
    assert plan.steps[0].step_number == 1
    assert plan.steps[0].tools == ['convert_raw_to_mzml_msconvert']
    assert all(row['status'] == 'ok' for row in report)
    reviewer = seen[2][1]
    visualizer = seen[3][1]
    assert 'current_plan' not in reviewer and 'references' not in reviewer
    assert 'tool_catalog' not in reviewer
    assert 'tool_parameters' not in visualizer['steps'][0]
    assert all(row[2]['max_tokens'] >= 32768 for row in seen)


def test_real_planner_truncation_has_one_three_candidate_budget(multi):
    from plan.agents.base import PlanningOutputTruncatedError
    kb, source, profile = multi
    roles = []
    def completion(messages, *, role=None, **kwargs):
        roles.append(role)
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        assert role == 'core_planner'
        return {'content': json.dumps(_plan(source)), 'finish_reason': 'length'}
    planner = Planner(kb, completion=completion, multi_agent=True)
    with pytest.raises(PlanningOutputTruncatedError):
        planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    assert roles == ['knowledge', 'core_planner', 'core_planner', 'core_planner']
    assert sum(row.get('truncation_detected', False) for row in planner.prompt_audit) == 3


def test_user_revision_consumes_patch_and_preserves_host_goal(multi):
    kb, source, profile = multi
    revisions = []
    generated = False
    def completion(messages, *, role=None, **kwargs):
        nonlocal generated
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'scientific_reviewer':
            return json.dumps(_review(inputs['plan']))
        if role == 'visualization_report':
            return '{}'
        if role == 'core_planner' and not generated:
            generated = True
            return json.dumps(_plan(source))
        revisions.append(inputs)
        assert inputs['user_feedback'] == 'Document conversion runtime uncertainty'
        return json.dumps({'patch_reason': 'user risk clarification', 'operations': [{
            'op': 'update_plan_fields', 'fields': {'risks': ['Converter runtime must be verified']}}]})
    planner = Planner(kb, completion=completion, multi_agent=True)
    original = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    revised = planner.revise(original, 'Document conversion runtime uncertainty')
    assert revised.risks == ['Converter runtime must be verified']
    assert revised.goal == original.goal
    assert revisions
    assert any(row['kind'] == 'user_feedback' for row in revised.method_trace.input_provenance)


def test_runtime_patch_preserves_completed_identity_and_version(multi):
    kb, source, profile = multi
    roles = []
    generated = False
    def completion(messages, *, role=None, **kwargs):
        nonlocal generated
        roles.append(role)
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'scientific_reviewer':
            return json.dumps(_review(inputs['plan']))
        if role == 'visualization_report':
            return '{}'
        if role == 'core_planner' and not generated:
            generated = True
            return json.dumps(_plan(source, staged=True))
        assert inputs['scientific_diagnostic']['phase_id'] == 'conversion'
        return json.dumps({'patch_reason': 'confirmed runtime facts', 'operations': [
            {'op': 'update_plan_fields', 'fields': {'risks': ['Downstream analysis remains outside scope']}},
            {'op': 'append_replan_record', 'record': {
                'diagnostic_facts': ['Complete mzML files were observed'],
                'reasons': ['Preserve completed conversion and its profile intensities']}}
        ]})
    planner = Planner(kb, completion=completion, multi_agent=True)
    original = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    number = original.steps[0].step_number
    revised = planner.replan_from_diagnostics(original, {'phase_id': 'conversion', 'limitations': [],
            'conversion': {'output_count': {'value': 1, 'status': 'observed',
                'source': 'converted_mzml', 'method': 'filesystem enumeration'}}},
        executed=[{'phase': 'conversion', 'steps': [{'step_number': number}]}], data_profile=profile)
    assert revised.steps[0].step_number == number
    assert revised.steps[0].phase == 'conversion'
    assert revised.plan_version == original.plan_version + 1
    assert revised.execution_strategy == original.execution_strategy
    assert revised.replanning_budget == original.replanning_budget
    assert revised.replan_records[-1].diagnostic_facts
    assert revised.replan_records[-1].reasons


def test_scientific_concern_has_one_patch_revision_then_final_review(multi):
    kb, source, profile = multi
    roles = []
    reviews = 0
    generated = False
    def completion(messages, *, role=None, **kwargs):
        nonlocal reviews, generated
        roles.append(role)
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'core_planner' and not generated:
            generated = True
            return json.dumps(_plan(source))
        if role == 'scientific_reviewer':
            reviews += 1
            if reviews == 1:
                return json.dumps({'verdict': 'revise', 'scientific_concerns': [{
                    'step_number': inputs['plan']['steps'][0]['step_number'], 'field': 'risks',
                    'reason': 'External runtime is unverified',
                    'suggested_fix': 'Document external conversion availability risk'}]})
            assert inputs['plan']['risks'] == ['External converter availability requires verification']
            return json.dumps(_review(inputs['plan']))
        if role == 'core_planner':
            assert inputs['scientific_concerns']
            return json.dumps({'patch_reason': 'address runtime limitation', 'operations': [{
                'op': 'update_plan_fields', 'fields': {'risks': ['External converter availability requires verification']}}]})
        if role == 'visualization_report':
            return '{}'
        raise AssertionError(role)
    planner = Planner(kb, completion=completion, multi_agent=True)
    plan = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    assert roles == ['knowledge', 'core_planner', 'scientific_reviewer', 'core_planner',
                     'scientific_reviewer', 'visualization_report']
    assert plan.risks == ['External converter availability requires verification']


def test_missing_figure_producer_has_at_most_one_core_backflow(multi):
    from plan.validate_tools import PlanConstraintError
    kb, source, profile = multi
    roles = []
    generated = False
    repairs = []
    def completion(messages, *, role=None, **kwargs):
        nonlocal generated
        roles.append(role)
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'core_planner' and not generated:
            generated = True
            return json.dumps(_plan(source))
        if role == 'core_planner':
            repairs.append(inputs['validation_errors'])
            return json.dumps({'patch_reason': 'remove unsupported view before independent recheck',
                               'full_replace_plan': _plan(source)})
        if role == 'scientific_reviewer':
            return json.dumps(_review(inputs['plan']))
        if role == 'visualization_report':
            return json.dumps({'visualizations': [{
                'name': 'PLS-DA permutation', 'chart_type': 'plsda_permutation',
                'source_step': inputs['steps'][0]['step_number']}]})
        raise AssertionError(role)
    planner = Planner(kb, completion=completion, multi_agent=True)
    with pytest.raises(PlanConstraintError):
        planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    assert len(repairs) == 1
    assert roles == ['knowledge', 'core_planner', 'scientific_reviewer', 'visualization_report',
                     'core_planner', 'scientific_reviewer', 'visualization_report']
    assert all(row.get('status') == 'error' for row in repairs[0])


@pytest.mark.parametrize('corrupt_review_contract', [False, True])
def test_runtime_nonsequential_completed_number_and_review_contract_gate(multi, corrupt_review_contract):
    from plan.schema import PlanDocument
    from plan.tool_decisions import bind_review_contracts
    from plan.validate_tools import PlanConstraintError
    kb, source, profile = multi
    generated = False
    runtime = False
    concern_seen = []

    def completion(messages, *, role=None, **kwargs):
        nonlocal generated
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'visualization_report':
            return '{}'
        if role == 'scientific_reviewer':
            if runtime and corrupt_review_contract:
                concern_seen.append(inputs)
                return json.dumps({'verdict': 'revise', 'scientific_concerns': [{
                    'step_number': inputs['plan']['steps'][-1]['step_number'], 'field': 'risks',
                    'reason': 'New conversion requires a bounded uncertainty statement',
                    'suggested_fix': 'State the uncertainty without changing host constraints'}]})
            review = _review(inputs['plan'])
            if inputs.get('review_steps'):
                review['tool_decisions'] = [row for row in review['tool_decisions']
                                          if row['step_number'] in inputs['review_steps']]
            return json.dumps(review)
        assert role == 'core_planner'
        if not generated:
            generated = True
            return json.dumps(_plan(source, staged=True))
        if inputs.get('scientific_concerns'):
            replacement = json.loads(json.dumps(inputs['current_plan']))
            replacement['goal'] = 'Changed scientific objective'
            replacement['replanning_budget'] = 3
            return json.dumps({'patch_reason': 'adversarial independent review replacement',
                               'full_replace_plan': replacement})
        followup = _plan(source)['steps'][0]
        followup.update(step_number=42, phase='followup', output_filename='second_converted_mzml')
        return json.dumps({'patch_reason': 'preserve completed conversion and add independent conversion',
            'operations': [
                {'op': 'insert_step', 'position': 'append', 'step': followup},
                {'op': 'append_replan_record', 'record': {
                    'diagnostic_facts': ['One converted output was observed'],
                    'reasons': ['Preserve completed conversion; inspect separate downstream conversion']}}
            ]})

    planner = Planner(kb, completion=completion, multi_agent=True)
    original = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    payload = original.model_dump(mode='json')
    payload['steps'][0]['step_number'] = 7
    for decision in payload['method_trace']['tool_decisions']:
        decision['step_number'] = 7
    bind_review_contracts(payload)
    original = PlanDocument.model_validate(payload)
    runtime = True
    diagnostic = {'phase_id': 'conversion', 'conversion': {'output_count': {
        'value': 1, 'status': 'observed', 'source': 'converted_mzml', 'method': 'filesystem enumeration'}}}
    executed = [{'phase': 'conversion', 'steps': [{'step_number': 7}]}]
    if corrupt_review_contract:
        with pytest.raises(PlanConstraintError) as rejected:
            planner.replan_from_diagnostics(original, diagnostic, executed=executed, data_profile=profile)
        assert concern_seen
        assert any(row.get('type') == 'host_contract' and 'goal' in row['note']
                   and 'replanning_budget' in row['note'] for row in rejected.value.violations), rejected.value.violations
        assert original.goal == 'Convert source files' and original.replanning_budget == 2
        assert [step.step_number for step in original.steps] == [7]
    else:
        revised = planner.replan_from_diagnostics(original, diagnostic, executed=executed, data_profile=profile)
        assert [step.step_number for step in revised.steps] == [7, 8]
        for field in ('step_number', 'phase', 'tools', 'tool_parameters', 'input_filename', 'output_filename'):
            assert getattr(revised.steps[0], field) == getattr(original.steps[0], field)
        assert {row['step_number'] for row in revised.method_trace.tool_decisions} == {7, 8}
        assert revised.plan_version == original.plan_version + 1


def test_runtime_completed_scientific_parameter_requires_named_reason(multi):
    from plan.validate_tools import PlanConstraintError
    kb, source, profile = multi
    generated = False
    attempts = []
    def completion(messages, *, role=None, **kwargs):
        nonlocal generated
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'scientific_reviewer':
            return json.dumps(_review(inputs['plan']))
        if role == 'visualization_report':
            return '{}'
        assert role == 'core_planner'
        if not generated:
            generated = True
            return json.dumps(_plan(source, staged=True))
        attempts.append(inputs)
        return json.dumps({'patch_reason': 'generic runtime adjustment', 'operations': [
            {'op': 'update_tool_parameters', 'step_number': 1,
             'tool': 'convert_raw_to_mzml_msconvert', 'set_parameters': {'peak_picking': True}},
            {'op': 'append_replan_record', 'record': {
                'diagnostic_facts': ['One converted file was observed'],
                'reasons': ['Continue downstream processing with generic adjustments']}}
        ]})
    planner = Planner(kb, completion=completion, multi_agent=True)
    original = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    diagnostic = {'phase_id': 'conversion', 'conversion': {'output_count': {
        'value': 1, 'status': 'observed', 'source': 'converted_mzml', 'method': 'filesystem enumeration'}}}
    with pytest.raises(PlanConstraintError) as rejected:
        planner.replan_from_diagnostics(original, diagnostic,
            executed=[{'phase': 'conversion', 'steps': [{'step_number': 1}]}], data_profile=profile)
    assert len(attempts) == 3
    assert any(row.get('type') == 'completed_parameter_change' and 'peak_picking' in row['note']
               for row in rejected.value.violations), rejected.value.violations
    assert original.steps[0].tool_parameters['convert_raw_to_mzml_msconvert']['peak_picking'] is False


def test_initial_scientific_repair_preserves_host_goal_and_context(multi):
    kb, source, profile = multi
    reviews = 0
    revised = False

    def completion(messages, *, role=None, **kwargs):
        nonlocal reviews, revised
        inputs = json.loads(messages[1]['content'])
        if role == 'knowledge':
            return json.dumps({'action': 'finalize', 'brief': {}})
        if role == 'scientific_reviewer':
            reviews += 1
            if reviews == 1:
                return json.dumps({'verdict': 'revise', 'scientific_concerns': [{
                    'step_number': 7, 'reason': 'Clarify conversion uncertainty',
                    'suggested_fix': 'Add a risk statement'}]})
            assert inputs['plan']['goal'] == 'Convert source files'
            assert inputs['plan']['analysis_context'] == 'benchmark_blind'
            return json.dumps(_review(inputs['plan']))
        if role == 'core_planner' and 'current_plan' in inputs:
            revised = True
            replacement = inputs['current_plan']
            replacement.update(goal='MODEL_CHANGED_GOAL', analysis_context='expert')
            return json.dumps({'patch_reason': 'Clarify risk', 'full_replace_plan': replacement})
        if role == 'core_planner':
            return json.dumps(_plan(source))
        return '{}'

    planner = Planner(kb, completion=completion, multi_agent=True, analysis_context='benchmark_blind')
    result = planner.generate(str(source), 'Vendor files', 'Convert source files', data_profile=profile)
    assert revised and reviews == 2
    assert result.goal == 'Convert source files' and result.analysis_context == 'benchmark_blind'
