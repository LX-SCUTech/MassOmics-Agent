import json
from pathlib import Path
import pytest

from plan import planner_extension as extension
from agent_c.report_insights import collect_method_assessment, format_method_assessment, should_enable_insights


@pytest.mark.parametrize('declared, expected', [
    (['mzmine', 'mzmine'], ['mzmine', 'mzmine']),
    ('mzmine', ['mzmine', 'mzmine']),
    (['mzmine', 'corrected'], ['mzmine', 'corrected']),
    (json.dumps(['mzmine', 'mzmine']), ['mzmine', 'mzmine']),
    (json.dumps(['mzmine', 'corrected']), ['mzmine', 'corrected']),
    (['corrected', 'mzmine'], ['mzmine', 'corrected']),
    (json.dumps(['corrected', 'mzmine']), ['mzmine', 'corrected']),
])
def test_network_compilation_preserves_explicit_matrix_producer(declared, expected):
    from plan.validate_tools import compile_semantic_plan, to_mcp_plan

    original = {'goal': 'Use the explicitly selected network quantitative scope', 'steps': [
        {'step_number': 1, 'stage': 'feature_detection', 'description': 'Aligned MS1 and paired MS2',
         'tools': ['ms_preprocessing_mzmine'], 'input_filename': 'mzml', 'output_filename': 'mzmine',
         'tool_parameters': {'ms_preprocessing_mzmine': {'parameters': {'workflow': 'official', 'export_ms2': True}}}},
        {'step_number': 2, 'stage': 'statistical_analysis', 'description': 'QC response correction',
         'tools': ['pre_statistics_qc_pipeline'], 'input_filename': 'mzmine',
         'output_filename': 'corrected'},
        {'step_number': 3, 'stage': 'library_matching', 'description': 'Chosen producer determines node abundance scope',
         'tools': ['identification_gnps'], 'input_filename': declared, 'output_filename': 'network',
         'tool_parameters': {'identification_gnps': {'operation': 'fbmn'}}},
    ]}
    before = json.dumps(original, sort_keys=True)
    compiled = compile_semantic_plan(original)
    assert compiled['steps'][-1]['input_filename'] == expected
    mcp = to_mcp_plan(compiled)
    assert mcp['steps'][-1]['input_filename'] == expected
    assert json.dumps(original, sort_keys=True) == before


def test_plan_step_decodes_reference_array_before_contracts():
    from plan.schema import PlanStep

    step = PlanStep(step_number=1, stage='network_analysis', tools=['FBMN'],
                    description='Keep declared sources', input_filename='["raw", "corrected"]',
                    output_filename='["network"]')
    assert step.input_filename == ['raw', 'corrected']
    assert step.output_filename == ['network']


@pytest.mark.parametrize('literal', ['[temporary].mgf', '["unterminated"', '[1, null]'])
def test_reference_normalization_does_not_guess_paths(literal):
    from plan.type_repair import normalize_reference_value

    assert normalize_reference_value(literal) == literal


@pytest.mark.parametrize('selected,claimed', [('mzmine', 'corrected'), ('corrected', 'corrected')])
def test_network_role_claim_cannot_be_dropped_as_executor_owned(selected, claimed):
    from plan.validate_tools import (compile_semantic_plan, to_mcp_plan, validate_plan,
                                     validate_mcp_plan, UnsupportedToolParameterError)
    plan = {'goal': 'Preserve explicit role selection', 'steps': [
        {'step_number': 1, 'stage': 'feature_detection', 'description': 'MS1 plus paired spectra',
         'tools': ['ms_preprocessing_mzmine'], 'input_filename': 'mzml', 'output_filename': 'mzmine',
         'tool_parameters': {'ms_preprocessing_mzmine': {'parameters': {'workflow': 'official', 'export_ms2': True}}}},
        {'step_number': 2, 'stage': 'statistical_analysis', 'description': 'Corrected matrix',
         'tools': ['pre_statistics_qc_pipeline'], 'input_filename': 'mzmine', 'output_filename': 'corrected'},
        {'step_number': 3, 'stage': 'library_matching', 'description': 'Declared node abundance source',
         'tools': ['identification_gnps'], 'input_filename': ['mzmine', selected], 'output_filename': 'network',
         'tool_parameters': {'identification_gnps': {'operation': 'fbmn', 'input_feature_table': claimed}},
         'parameter_evidence': [{'tool': 'identification_gnps', 'parameter': 'input_feature_table', 'value': claimed,
                                'source_kind': 'inferred', 'source': 'Selected producer', 'rationale': 'Node abundance source'}]},
    ]}
    for validate in (validate_plan, validate_mcp_plan):
        conflicts = [row for row in validate(plan) if row.get('type') == 'input_binding_claim']
        assert bool(conflicts) is (selected != claimed)
    compiled = compile_semantic_plan(plan)
    if selected != claimed:
        with pytest.raises(UnsupportedToolParameterError, match='input_feature_table'):
            to_mcp_plan(compiled)
    else:
        assert to_mcp_plan(compiled)['steps'][-1]['input_filename'] == ['mzmine', 'corrected']


def test_requirements_keep_unsupported_and_agent_choices(monkeypatch):
    monkeypatch.setattr(extension, '_registry_param_names', lambda tool: {'threshold'})
    text = '```yaml\nmy_tool:\n  threshold: {value: 1.2, requirement: required}\n  permutations: 200\n```'
    plan = {'steps': [{'step_number': 1, 'tools': ['my_tool'],
                     'tool_parameters': {'my_tool': {'threshold': 2.0}},
                     'parameter_evidence': [{'tool': 'my_tool', 'parameter': 'threshold',
                         'value': 2.0, 'source_kind': 'user_provided', 'rationale': 'User sensitivity analysis'}]}]}
    extension.inject_skill_parameters(plan, 'example', text)
    assert plan['steps'][0]['tool_parameters']['my_tool'] == {'threshold': 2.0}
    requirements = plan['method_trace']['method_requirements']
    assert [r['status'] for r in requirements] == ['deviation', 'unsupported']
    extension.inject_skill_parameters(plan, 'example', text)
    assert plan['method_trace']['method_requirements'] == requirements


def test_default_replaced_and_evidence_matches(monkeypatch):
    monkeypatch.setattr(extension, '_registry_param_names', lambda tool: {'threshold'})
    plan = {'steps': [{'tools': ['my_tool'], 'tool_parameters': {'my_tool': {'threshold': 1}},
                     'parameter_evidence': [{'tool': 'my_tool', 'parameter': 'threshold',
                        'value': 1, 'source_kind': 'tool_default'}]}]}
    extension.inject_skill_parameters(plan, 'example', '```yaml\nmy_tool:\n  threshold: 1.2\n```')
    assert plan['steps'][0]['tool_parameters']['my_tool']['threshold'] == 1.2
    assert plan['steps'][0]['parameter_evidence'][0]['value'] == 1.2
    assert plan['method_trace']['method_requirements'][0]['status'] == 'planned'


def test_matching_skill_evidence_uses_actual_source_caveat(monkeypatch):
    monkeypatch.setattr(extension, '_registry_param_names', lambda tool: {'flag'})
    plan = {'steps': [{'tools': ['my_tool'], 'tool_parameters': {'my_tool': {'flag': False}},
        'parameter_evidence': [{'tool': 'my_tool', 'parameter': 'flag', 'value': False,
            'source_kind': 'skill', 'source': 'example Skill: SI',
            'rationale': 'The authors prohibited this operation'}]}]}
    extension.inject_skill_parameters(plan, 'example',
        '```yaml\nmy_tool:\n  flag: {value: false, source: "Not listed; not an author prohibition"}\n```')
    assert plan['steps'][0]['tool_parameters']['my_tool']['flag'] is False
    evidence = plan['steps'][0]['parameter_evidence'][0]
    assert evidence['source'] == 'example'
    assert evidence['rationale'] == 'Not listed; not an author prohibition'


def test_semantic_evidence_alias_uses_registered_skill_caveat():
    plan = {'steps': [{'stage': 'statistical_analysis', 'tools': ['QC-RLSC six-step pipeline'],
        'tool_parameters': {'QC-RLSC six-step pipeline': {'presence_filter': False}},
        'parameter_evidence': [{'tool': 'pre_statistics_qc_pipeline', 'parameter': 'presence_filter',
            'value': False, 'source_kind': 'skill', 'source': 'Paper SI Section 3',
            'rationale': 'The authors prohibited filtering'}]}]}
    extension.inject_skill_parameters(plan, 'generic-method',
        '```yaml\npre_statistics_qc_pipeline:\n  presence_filter: {value: false, source: "Not listed; not prohibited"}\n```')
    evidence = plan['steps'][0]['parameter_evidence'][0]
    assert evidence['rationale'] == 'Not listed; not prohibited'
    assert evidence['source'] == 'generic-method'


def test_structured_values_and_alias_survive():
    plan = {'steps': [{'stage': 'statistical_analysis', 'tools': ['PLS-DA']}]}
    extension.inject_skill_parameters(plan, 'example',
        '```yaml\nstatistics_supervised_pls_da:\n  parameters: {group_mapping: {DY-1: Group4, DY-2: Group4}}\n```')
    assert plan['steps'][0]['tool_parameters']['PLS-DA']['parameters']['group_mapping'] == {'DY-1': 'Group4', 'DY-2': 'Group4'}


def test_science_report_does_not_equate_execution_with_reproduction(tmp_path):
    (tmp_path / 'run_summary.json').write_text(json.dumps({'statistics': {'total_stages': 8, 'successful': 8}}))
    (tmp_path / 'vip_scores.csv').write_text('Feature,VIP\nf1,0.8\nf2,0.9\n')
    plan = {'method_trace': {'method_requirements': [
        {'tool': 'statistics', 'parameter': 'permutations', 'requested_value': 200,
         'status': 'unsupported', 'reason': 'unavailable'}]}}
    assessment = collect_method_assessment(plan, tmp_path)
    assert assessment['execution_status'] == 'success'
    assert assessment['method_status'] == 'gaps_identified'
    assert assessment['comparability_status'] == 'not_established'
    assert '200' in format_method_assessment(assessment)
    assert should_enable_insights(use_llm=True, repro_recipe_id='paper')


def test_report_does_not_invent_forced_grouping_cause():
    from agent_c.report_insights import apply_grouping_fact_fallback
    report = {'summary': '保留正常结果。', 'limitations': ['样本少。', 'A与B被迫合并建模。'],
              'next_steps': ['避免强制合并低丰度等级。']}
    assessment = {'execution_audits': [{'facts': {'group_map': {'A': 'G1', 'B': 'G1', 'C': 'G2'}}}],
                  'requirements': [{'parameter': 'group_mapping', 'source': 'method-paper'}]}
    changes = apply_grouping_fact_fallback(report, assessment)
    assert len(changes) == 2
    assert report['summary'] == '保留正常结果。'
    assert report['limitations'][0] == '样本少。'
    assert 'method-paper' in report['limitations'][1]
    assert '"A": "G1"' in report['limitations'][1]
    assert changes[0]['original'] == 'A与B被迫合并建模。'


def test_paper_skill_not_triggered_by_generic_tea_or_network():
    from plan.knowledge import SkillLibrary
    library = SkillLibrary(str(Path(__file__).resolve().parents[1] / 'skills'))
    assert not any(s['name'] == 'duyun-maojian-lcms-fochx-2026'
                   for s in library.search('绿茶 LC-MS MZmine GNPS FBMN QC'))


def test_canonical_plan_preserves_method_requirements():
    from agent_c.plan_parser import parse_plan
    trace = {'method_requirements': [{'tool': 'statistics', 'parameter': 'n_permutations', 'status': 'unsupported'}]}
    result = parse_plan({'goal': 'test', 'steps': [], 'method_trace': trace})
    assert result['method_trace'] == trace


def test_not_detected_encoding_requires_native_status_evidence(tmp_path):
    import pandas as pd
    import pytest
    from src.tools.step6_missing_value_imputation import lcms_preprocessing_si_impl
    table = tmp_path / 'features.csv'
    metadata = tmp_path / 'meta.csv'
    metadata.write_text('Sample,SampleType\nS1,sample\nQC1,qc\n')
    pd.DataFrame({'feature_id': ['F1'], 'mz': [100], 'rt_med': [60],
                  'S1': [float('nan')], 'QC1': [2000],
                  'datafile:S1.mzML:feature_state': ['UNKNOWN'],
                  'datafile:S1.mzML:fwhm': [float('nan')]}).to_csv(table, index=False)
    with pytest.raises(ValueError, match='缺失'):
        lcms_preprocessing_si_impl(str(table), str(tmp_path / 'refused'), str(metadata))
    lcms_preprocessing_si_impl(str(table), str(tmp_path / 'encoded'), str(metadata),
                              missing_value_policy='mzmine_not_detected_zero')
    result = pd.read_csv(tmp_path / 'encoded/feature_table_lcms_preprocessed.csv')
    assert result['S1'].tolist() == [0]
    assert result['QC1'].tolist() == [1000]
    assert not result.isna().to_numpy().any()  # Native optional metadata must not fail the matrix no-NA contract.
    assert len(pd.read_csv(tmp_path / 'encoded/not_detected_encoding.csv')) == 1
    audit = json.loads((tmp_path / 'encoded/preprocessing_method_audit.json').read_text())
    assert audit['not_detected_cells_encoded'] == 1
    table.write_text(table.read_text().replace('UNKNOWN', 'DETECTED'))
    with pytest.raises(ValueError, match='缺失'):
        lcms_preprocessing_si_impl(str(table), str(tmp_path / 'invalid'), str(metadata),
                                  missing_value_policy='mzmine_not_detected_zero')


def test_statistical_method_parameters_survive_full_compilation():
    from plan.validate_tools import compile_semantic_plan, to_mcp_plan
    params = {'ncomp_plsda':4, 'group_mapping':{'DY-1':'G4','DY-2':'G4'},
              'n_permutations':200, 'pca_sample_scope':'sample_qc', 'vip_strict':True,
              'transform_method':'none', 'scale_method':'none', 'center':True, 'use_fdr':False}
    plan = {'goal':'statistics', 'steps':[{'step_number':1, 'stage':'statistical_analysis',
            'description':'PLS-DA with FDR reported separately', 'tools':['statistical_analysis_mixomics'],
            'input_filename':'features','output_filename':'stats','mode':'sequential',
            'tool_parameters':{'statistical_analysis_mixomics':params}}]}
    result = to_mcp_plan(compile_semantic_plan(plan))
    assert result['steps'][0]['tool_parameters']['statistical_analysis_mixomics'] == params


def test_report_accepts_legacy_adapted_stage_list(tmp_path):
    (tmp_path/'adapted_plan.json').write_text('[{"stage":"statistics"}]')
    assessment = collect_method_assessment({'method_trace':{'method_requirements':[]}},tmp_path)
    assert assessment['execution_status'] == 'unknown'


def test_numeric_serialization_is_not_a_scientific_deviation():
    plan={'steps':[{'tools':['pre_statistics_qc_pipeline'],
                   'tool_parameters':{'pre_statistics_qc_pipeline':{'qc_rlsc_frac':'0.67'}}}]}
    extension.inject_skill_parameters(plan,'numeric','```yaml\npre_statistics_qc_pipeline:\n  qc_rlsc_frac: 0.67\n```')
    assert plan['method_trace']['method_requirements'][0]['status']=='planned'


def test_report_reads_nested_tool_result_facts_without_its_own_cached_report(tmp_path):
    result = tmp_path / 'mixOmics' / '结果'
    result.mkdir(parents=True)
    (result/'vip_selected_features.csv').write_text('feature_id,vip\nF1,1.4\n')
    (result/'plsda_metrics.csv').write_text('component,R2Y,Q2\ncomp4,0.98,0.8\n')
    cached = tmp_path/'agent_c_output'
    cached.mkdir()
    (cached/'vip_selected_features.csv').write_text('feature_id,vip\nF1,1.4\nF2,2\n')
    facts = collect_method_assessment({},tmp_path)['result_facts']
    assert any('VIP-only筛选 1' in fact for fact in facts)
    assert any('Q2' in fact and '0.8' in fact for fact in facts)
    assert not any('agent_c_output' in fact for fact in facts)


def test_report_does_not_treat_typed_serialization_as_method_deviation(tmp_path):
    trace={'method_requirements':[{'tool':'statistics_supervised_pls_da','parameter':'parameters',
           'status':'deviation','requested_value':{'A':'one'},'actual_value':'{"A":"one"}'},
           {'tool':'pre_statistics_qc_pipeline','parameter':'presence_filter',
            'status':'deviation','requested_value':True,'actual_value':'true'}]}
    assert collect_method_assessment({'method_trace':trace},tmp_path)['method_gaps']==[]
    assert trace['method_requirements'][0]['status']=='deviation'


def test_registry_failed_load_does_not_cache_an_empty_capability_map(monkeypatch):
    import pytest
    from src import tool_registry
    monkeypatch.setattr(tool_registry, '_registry_cache', None)
    def unavailable():
        raise ImportError('missing-runtime-dependency')
    monkeypatch.setattr(tool_registry, '_load_registered_tools', unavailable)
    for _ in range(2):
        with pytest.raises(ImportError, match='missing-runtime-dependency'):
            tool_registry.get_tool_registry()
        assert tool_registry._registry_cache is None


def test_planning_memory_honors_isolated_runtime(tmp_path, monkeypatch):
    import runpy
    monkeypatch.setenv('MOA_RUNTIME_ROOT', str(tmp_path/'runtime'))
    module=runpy.run_path(str(Path(__file__).resolve().parents[1]/'plan/memory.py'))
    module['_append']({'goal':'isolated check'})
    records=module['_load']()
    assert records==[{'goal':'isolated check'}]
    assert Path(module['SESSIONS']).is_relative_to(tmp_path/'runtime')


def test_b_keeps_valid_string_network_parameters_and_strict_statistics():
    from src.pipeline_template import validate_params_against_template
    assert validate_params_against_template('network_analysis','molecular_networking_fbmn',
        {'min_matched_peaks':'6','top_k':'3','min_cosine':'0.95'})['is_valid']
    assert validate_params_against_template('statistical_analysis','statistical_analysis_mixomics',
        {'pvalue_threshold':'0.001','vip_threshold':'3.0'})['is_valid']
    assert not validate_params_against_template('network_analysis','molecular_networking_fbmn',
        {'min_matched_peaks':'2.5'})['is_valid']


def test_report_llm_preserves_stream_content_when_usage_chunk_has_no_choices(capsys):
    from types import SimpleNamespace
    from src.llm_client import LLM_Client
    client=LLM_Client.__new__(LLM_Client)
    client.model='test'
    chunks=[SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content='facts'))]),
            SimpleNamespace(choices=[])]
    client.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw:iter(chunks))))
    assert client.think([{'role':'user','content':'test'}])=='facts'
    assert '错误' not in capsys.readouterr().out


def test_successful_execution_preserves_parameter_override_warning_for_report(tmp_path):
    from src.agent import build_run_summary
    warning='FR-2.2: 参数 min_matched_peaks=6 越界 → 回退模板建议值 3'
    summary=build_run_summary(stage_results=[{'stage':'network','tool':'molecular_networking_fbmn',
        'success':True,'status':'success','warnings':[warning],
        'result':{'warnings':[],'errors':[]}}],history_summary=[],tasks=[],goal_description='test',run_output_dir=str(tmp_path))
    assert summary['tool_usage'][0]['warnings']==[warning]
    (tmp_path/'run_summary.json').write_text(json.dumps(summary))
    assessment=collect_method_assessment({},tmp_path)
    assert assessment['method_status']=='gaps_identified'
    assert assessment['runtime_parameter_adjustments'][0]['summary']==warning


def test_planner_does_not_apply_paper_parameters_for_cultivar_name_alone():
    from types import SimpleNamespace
    from plan.planner import Planner
    from plan.knowledge import SkillLibrary
    planner=Planner.__new__(Planner)
    planner.kb=SimpleNamespace(_redis=SkillLibrary(str(Path(__file__).resolve().parents[1]/'skills')))
    generic=planner._select_skill('都匀毛尖 LC-MS 五个等级比较')
    assert generic is None or generic[2]['name']!='duyun-maojian-lcms-fochx-2026'
    explicit=planner._select_skill('参考 10.1016/j.fochx.2026.103843 都匀毛尖 LC-MS')
    assert explicit[2]['name']=='duyun-maojian-lcms-fochx-2026'


def test_current_qc_pipeline_preserves_preprocessing_then_statistics_chain(tmp_path):
    from plan.validate_tools import compile_semantic_plan, to_mcp_plan, validate_plan
    tool='pre_statistics_qc_pipeline'
    parameters={'qc_rlsc_frac':0.5,'contrast_id':'treated_vs_control'}
    metadata=tmp_path/'metadata.csv'
    metadata.write_text('sample,group\nA,control\nB,treated\n')
    plan={'goal':'preprocess', 'steps':[{'step_number':1,'stage':'statistical_analysis','description':'filter then QC correct',
          'tools':[tool],'mode':'sequential','input_filename':['matrix',str(metadata)],'output_filename':'normalized',
          'tool_parameters':{tool:parameters}},
          {'step_number':2,'stage':'statistical_analysis','description':'statistics','tools':['statistics_supervised_pls_da'],
           'input_filename':['normalized',str(metadata)],'output_filename':'stats','mode':'sequential'}]}
    compiled=compile_semantic_plan(plan)
    assert [s['stage'] for s in compiled['steps']]==['statistical_analysis','statistical_analysis']
    assert compiled['steps'][1]['input_filename']==[compiled['steps'][0]['output_filename'],str(metadata)]
    assert compiled['steps'][0]['output_filename']=='normalized'
    report=validate_plan(compiled,data_profile={'stage':'table','kinds':['feature_table']})
    assert not [item for item in report if item['status']!='ok'], json.dumps(report,ensure_ascii=False)
    mcp=to_mcp_plan(compiled)
    assert mcp['steps'][0]['tool_parameters'][tool]==parameters
    assert len(plan['steps'])==2


def test_long_supplied_reference_identity_survives_context_truncation(tmp_path):
    from types import SimpleNamespace
    from plan.planner import Planner
    from plan.knowledge import SkillLibrary
    paper=tmp_path/'main.md'
    paper.write_text('# Supplied Duyun Maojian paper\n'+'body '*11000+
                     '\nSupplement https://doi.org/10.1016/j.fochx.2026.103843\n### **References**\n10.1234/unrelated-citation')
    context=Planner._reference_context(str(paper))
    assert '10.1016/j.fochx.2026.103843' in context
    assert '10.1234/unrelated-citation' not in context
    planner=Planner.__new__(Planner)
    planner.kb=SimpleNamespace(_redis=SkillLibrary(str(Path(__file__).resolve().parents[1]/'skills')))
    assert planner._select_skill('都匀毛尖 LC-MS '+context)[2]['name']=='duyun-maojian-lcms-fochx-2026'


def test_ropls_method_parameters_survive_compilation():
    from plan.validate_tools import compile_semantic_plan, to_mcp_plan
    params = {'model_type':'plsda', 'pred_components':4, 'ortho_components':0,
              'group_mapping':{'DY-1':'G4','DY-2':'G4'}, 'n_permutations':200,
              'pca_sample_scope':'sample_qc', 'vip_strict':True, 'vip_threshold':1.2,
              'transform_method':'none', 'scale_method':'pareto', 'cv_folds':3}
    plan = {'goal':'statistics', 'steps':[{'step_number':1, 'stage':'statistical_analysis',
            'description':'PLS-DA', 'tools':['statistical_analysis_simca'],
            'input_filename':'features','output_filename':'stats','mode':'sequential',
            'tool_parameters':{'statistical_analysis_simca':params}}]}
    result = to_mcp_plan(compile_semantic_plan(plan))
    assert result['steps'][0]['tool_parameters']['statistical_analysis_simca'] == params


def test_candidate_intersection_counts_features_separately_from_matches(tmp_path):
    import pandas as pd
    from agent_c.report_insights import collect_annotation_intersections
    stats = tmp_path / 'stats'
    stats.mkdir()
    (stats/'vip_selected_features.csv').write_text('feature_id,vip\n10,2.2\n20,1.3\n')
    (stats/'statistical_analysis_simca_differential.csv').write_text('feature_id,vip\n')
    (tmp_path/'library_match_cosine_result.csv').write_text(
        'feature_id,match,score\n10,A,0.8\n10,B,0.75\n30,C,0.9\n')
    out = tmp_path/'agent_c_output'
    out.mkdir()
    (out/'vip_selected_features.csv').write_text('feature_id,vip\n30,4\n')
    result = collect_annotation_intersections(tmp_path, out)
    vip, joint = result['comparisons']
    assert (vip['selected_features'], vip['annotated_features'], vip['intersection_features'],
            vip['candidate_rows']) == (2, 2, 1, 2)
    assert joint['selected_features'] == joint['intersection_features'] == 0
    assert len(pd.read_csv(result['table'])) == 2
    assert not result['read_errors']


def test_combined_plsda_permutation_request_produces_two_actual_jobs():
    from agent_c.plan_adapter import normalize_massomics_plan
    doc = {'goal':'validation', 'steps':[], 'visualizations':[
        {'name':'PLS-DA Score Plot & Permutation Test', 'chart_type':'PLS-DA得分图', 'source_step':5}]}
    result = normalize_massomics_plan(doc)
    figures = result['required_visualization']
    assert [f['plot_type'] for f in figures] == ['plsda','plsda_permutation']
    assert len({f['figure_id'] for f in figures}) == 2
    assert 'Permutation' not in figures[0]['title']
    doc['visualizations'].append({'name':'Permutation', 'chart_type':'plsda_permutation','source_step':5})
    assert [f['plot_type'] for f in normalize_massomics_plan(doc)['required_visualization']].count('plsda_permutation') == 1


def test_generic_chart_forms_use_the_explicit_scientific_name():
    from agent_c.plan_adapter import normalize_massomics_plan
    doc = {'goal':'validation','steps':[], 'visualizations':[
        {'name':'VIP条形图','chart_type':'条形图','source_step':5},
        {'name':'分子网络图','chart_type':'网络图','source_step':6},
        {'name':'PLS-DA得分图','chart_type':'PLS-DA得分图','source_step':5,
         'description':'展示分离情况，并标注置换检验结果'}]}
    figures = normalize_massomics_plan(doc)['required_visualization']
    assert [f['plot_type'] for f in figures] == ['vip_bar','network_topology','plsda','plsda_permutation']
    assert len({f['figure_id'] for f in figures}) == 4


def test_conversion_retention_does_not_drop_downstream_ms1():
    from plan.validate_tools import validate_plan
    plan = {'steps':[
        {'step_number':1,'stage':'data_conversion','tools':['msconvert'],
         'input_filename':'raw','output_filename':'mzml',
         'tool_parameters':{'msconvert':{'ms_level':'2'}}},
        {'step_number':2,'stage':'feature_detection','tools':['ms_preprocessing_mzmine'],
         'input_filename':'mzml','output_filename':'peaks'}]}
    assert any('ms_level filters' in item.get('note','') for item in validate_plan(plan))
    plan['steps'][0]['tool_parameters']['msconvert']['ms_level']='1-'
    assert not any('ms_level filters' in item.get('note','') for item in validate_plan(plan))


def test_proteowizard_types_and_algorithms_fail_during_planning():
    import pytest
    from plan.param_domains import check_value_type, normalize_param
    schema={'anyOf':[{'type':'string'},{'type':'null'}]}
    assert check_value_type(schema, 2, param='ms_level')
    assert check_value_type(schema, '1-', param='ms_level') is None
    assert check_value_type(schema, None, param='ms_level') is None
    with pytest.raises(ValueError,match='peak_picking_algorithm'):
        normalize_param('data_transformation_proteowizard','peak_picking_algorithm','centroid')


def test_msconvert_level_aliases_preserve_scan_selection():
    import pytest
    from plan.param_domains import normalize_param
    tool='data_transformation_proteowizard'
    assert normalize_param(tool,'peak_picking_ms_level','1,2') == '1-2'
    assert normalize_param(tool,'ms_level',2) == '2'
    assert normalize_param(tool,'ms_level',None) is None
    for value in ['1-','1-2','2','[1,2]']:
        assert normalize_param(tool,'ms_level',value) == value
    for value in ['1,3','centroid',True,2.5]:
        with pytest.raises(ValueError):
            normalize_param(tool,'ms_level',value)


def test_group_requirement_classifier_reads_real_user_text():
    from plan.schema import classify_group_requirement

    assert classify_group_requirement("保持各组独立，不要合并") == "independent"
    assert classify_group_requirement("把DY-1与DY-2合并为一个分析组") == "merge"
    assert classify_group_requirement("分析五个等级的代谢物差异") == ""
    assert classify_group_requirement("请合并同位素和加合物的真实信号") == ""
    assert classify_group_requirement("比较五个等级。合并重复色谱峰") == ""
    assert classify_group_requirement("保留原始等级，对会合并真实信号的参数先核查") == "independent"


def test_catalog_scale_hint_reuses_registered_domains():
    from plan.planner import Planner

    context = object.__new__(Planner)._tool_catalog_ctx()
    assert "Pareto/帕累托 在本项目中不可用" not in context
    assert "只有 autoscale 与 none" not in context
    assert "statistical_analysis_simca" in context
    assert "pareto" in context


def test_cli_and_web_share_raw_user_description_handoff():
    root = Path(__file__).resolve().parents[1]
    cli = (root / "agent_a.py").read_text(encoding="utf-8")
    web = (root / "web_frontend/backend/agent_a/massomics_planner.py").read_text(encoding="utf-8")

    assert "user_description=user_data_desc" in cli
    assert "user_description=user_text" in web
    # CLI 不再向用户数据描述注入"必须独立/恒等映射"的程序指令。
    assert "保持各组独立" not in cli
    assert "一一对应映射" not in cli


def test_permutation_is_available_in_normal_main_mode(monkeypatch):
    from agent_c.plan_parser import parse_plan, resolve_plot_type
    from agent_c.plotting.plot_edit_registry import get_plot_spec
    monkeypatch.delenv('MOA_REPRO_RECIPES_DIR', raising=False)
    assert get_plot_spec('plsda_permutation') is not None
    assert resolve_plot_type('plsda_permutation') == 'plsda_permutation'
    doc={'goal':'validation','steps':[],'visualizations':[
        {'name':'PLS-DA Score Plot & Permutation Test','chart_type':'PLS-DA得分图','source_step':5}]}
    assert [f['plot_type'] for f in parse_plan(doc)['required_visualization']] == ['plsda','plsda_permutation']
