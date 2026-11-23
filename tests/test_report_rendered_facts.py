from __future__ import annotations
import json
from pathlib import Path
import pytest
from agent_c.report_builder import build_report_markdown
from agent_c.report_execution_facts import apply_execution_fact_fallback, bind_figure_execution_facts
from agent_c.report_insights import generate_report_insights


def figure(tmp_path, *, label='difference of transformed means', method='legacy', gate=False, fid='Figure 5', pt='volcano', render=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path/'method_audit.json').write_text(json.dumps({'differential_statistics': {
        'effect_label': label, 'effect_size_method': method, 'use_fc_threshold': gate,
        'log2fc_threshold': .58, 'use_fdr': True, 'padj_threshold': .05,
        'vip_threshold': 1., 'vip_operator': '>='}}))
    return {'figure_id':fid, 'plot_type':pt, 'data_dir':str(tmp_path), 'status':'rendered',
            'caption':'**Figure 5.** 展示Log2FC且变化倍数显著。行聚类反映相似性，列按Group排序。',
            'semantic_audit':render}


def test_public_report_builder_binds_captions_and_interpretations(tmp_path):
    f=figure(tmp_path)
    md=build_report_markdown(plan={},inventory={},figures=[f], insights_enabled=True,
        figure_interpretations={'Figure 5':{'figure_id':'Figure 5','what_it_shows':'变换均值差即Log2FC，联合效应量阈值筛选。'}})
    assert '即Log2FC' not in md
    assert '且变化倍数显著' not in md
    assert 'difference of transformed means' in md and 'FC/效应量阈值未启用' in md


@pytest.mark.parametrize('gate',[False,True,None])
@pytest.mark.parametrize('method,label',[('legacy','difference of transformed means'),('log2_mean_ratio','Log2FC')])
def test_effect_identity_and_gate_are_producer_local(tmp_path,gate,method,label):
    f=figure(tmp_path,label=label,method=method,gate=gate)
    bind_figure_execution_facts([f])
    parsed={'summary':'横轴是Log2FC。联合效应量阈值筛选显著特征。'}
    corrections=apply_execution_fact_fallback(parsed,[f])
    assert ('effect_identity' in {key for item in corrections for key in item['conflicts']}) == (method=='legacy')
    assert ('disabled_effect_gate' in {key for item in corrections for key in item['conflicts']}) == (gate is False)


def test_render_unknown_false_true_and_hypotheses(tmp_path):
    f=figure(tmp_path,pt='heatmap_vip',fid='Figure 6')
    bind_figure_execution_facts([f])
    parsed={'figure_interpretations':[{'figure_id':'Figure 6','what_it_shows':'行聚类反映相似性，列按Group排序。'}],
            'claims':[{'type':'hypothesis','text':'假设联合效应阈值筛选后差异更大。'}],
            'next_steps':['建议未来进行行聚类。'], 'limitations':['参考文献使用Log2FC。']}
    apply_execution_fact_fallback(parsed,[f])
    assert 'row_clustering=unknown' in parsed['figure_interpretations'][0]['what_it_shows']
    assert parsed['claims'][0]['text']=='假设联合效应阈值筛选后差异更大。'
    assert parsed['next_steps']==['建议未来进行行聚类。']
    assert parsed['limitations']==['参考文献使用Log2FC。']
    f['semantic_audit']={'row_clustering':{'applied':True},'column_clustering':{'applied':False},'column_ordering':'group','sample_group_bar':True}
    bind_figure_execution_facts([f])
    parsed={'figure_interpretations':[{'figure_id':'Figure 6','what_it_shows':'行聚类反映相似性，列按Group排序。'}]}
    assert not apply_execution_fact_fallback(parsed,[f])


@pytest.mark.parametrize('test_method', [None, 'one_way_anova'])
def test_heatmap_omnibus_anova_does_not_support_pairwise_significant_high_low(tmp_path, test_method):
    f = figure(tmp_path, pt='annotated_heatmap', fid='Figure 6')
    audit = json.loads((tmp_path / 'method_audit.json').read_text())
    if test_method:
        audit['differential_statistics']['effective_test_method'] = test_method
    (tmp_path / 'method_audit.json').write_text(json.dumps(audit))
    bind_figure_execution_facts([f])
    claim = 'DY-5组的颜色极化表明部分特征丰度显著高于或低于其他组。'
    parsed = {'figure_interpretations': [{'figure_id': 'Figure 6', 'what_it_shows': claim}]}
    corrections = apply_execution_fact_fallback(parsed, [f])
    assert {'omnibus_not_pairwise_significance', 'pairwise_significance_unverified'} & {c for row in corrections for c in row['conflicts']}
    assert '显著高于' not in parsed['figure_interpretations'][0]['what_it_shows']
    assert '组对检验' in parsed['figure_interpretations'][0]['what_it_shows']
    hypothesis = {'figure_interpretations': [{'figure_id': 'Figure 6', 'what_it_shows': '假设DY-5显著高于其他组，仍需组对检验。'}]}
    assert not apply_execution_fact_fallback(hypothesis, [f])


def test_multiple_producers_never_choose_an_arbitrary_method(tmp_path):
    a=figure(tmp_path/'a',fid='Figure 1')
    b=figure(tmp_path/'b',method='log2_mean_ratio',label='Log2FC',gate=True,fid='Figure 2')
    bind_figure_execution_facts([a,b])
    p={'summary':'本次变化即Log2FC。','figure_interpretations':[{'figure_id':'Figure 2','what_it_shows':'横轴Log2FC。'}]}
    apply_execution_fact_fallback(p,[a,b])
    assert str(tmp_path/'a') in p['summary'] and str(tmp_path/'b') in p['summary']
    assert p['figure_interpretations'][0]['what_it_shows']=='横轴Log2FC。'


def test_false_render_audit_and_vision_are_bound(tmp_path):
    f=figure(tmp_path,pt='heatmap_vip',fid='Figure 6', render={
        'row_clustering':{'applied':False},'column_clustering':False,'sample_group_bar':False})
    f['vision_observation']={'visible_patterns':['行聚类反映相似性，列按Group排序。'],
                             'notable_features':'横轴标为Log2FC。'}
    bind_figure_execution_facts([f])
    assert 'row_clustering=false' in f['vision_observation']['visible_patterns'][0]
    assert '横轴标为Log2FC' not in f['vision_observation']['notable_features']
    assert f['execution_fact_corrections']


def test_unknown_audit_never_invents_statistics(tmp_path):
    f={'figure_id':'Figure 1','plot_type':'volcano','data_dir':str(tmp_path),
       'caption':'待确认','status':'rendered'}
    bind_figure_execution_facts([f])
    assert not f['execution_facts']['statistics']
    assert 'unknown' in f['caption'] and '缺少生产者统计审计' in f['caption']
    parsed={'summary':'效应量未知，不能认定为Log2FC。'}
    assert not apply_execution_fact_fallback(parsed,[f])


def test_data_narrative_names_legacy_column_without_equating_its_identity(tmp_path):
    import pandas as pd
    from agent_c.figure_data_narrative import build_figure_data_narrative
    f=figure(tmp_path)
    pd.DataFrame({'log2FC':[1.,-1.],'pvalue':[.01,.5],'Significant':[True,False]}).to_csv(tmp_path/'volcano_results.csv',index=False)
    narrative=build_figure_data_narrative('volcano',tmp_path)
    assert narrative['stats']['differential_statistics']['effect_label']=='difference of transformed means'
    assert any('FC/效应量阈值未启用' in b for b in narrative['bullets'])


def test_true_log2_ratio_is_not_transformed_mean_difference(tmp_path):
    f=figure(tmp_path,method='log2_mean_ratio',label='Log2FC',gate=True)
    bind_figure_execution_facts([f])
    parsed={'summary':'效应量是difference of transformed means。'}
    corrections=apply_execution_fact_fallback(parsed,[f])
    assert corrections and 'log2(mean(group2)/mean(group1))' in parsed['summary']


def test_global_clustering_claim_uses_heatmap_audits(tmp_path):
    f=figure(tmp_path,pt='heatmap_vip',fid='Figure 6', render={'row_clustering':False})
    bind_figure_execution_facts([f])
    parsed={'summary':'行聚类反映相似性，列按Group排序。'}
    corrections=apply_execution_fact_fallback(parsed,[f])
    assert corrections and 'row_clustering=false' in parsed['summary']


@pytest.mark.parametrize('selection,count',[('vip_only',653),('joint',646)])
@pytest.mark.parametrize('gate',[True,False])
def test_prepared_heatmap_binds_explicit_producer_and_own_selection(tmp_path,selection,count,gate):
    from agent_c.report_execution_facts import figure_execution_facts
    producer=tmp_path/'producer'
    figure(producer,gate=gate)
    source=producer/('vip_selected_features.csv' if selection=='vip_only' else 'statistical_analysis_simca_differential.csv')
    source.write_text('feature_id\nA\n')
    abundance=producer/'_canonical_inputs'/'statistical_input_features.csv'
    abundance.parent.mkdir();abundance.write_text('feature_id,S1\nA,1\n')
    view=tmp_path/'view';view.mkdir()
    (view/'data_audit.json').write_text(json.dumps({'selection':selection,'selection_file':str(source),
        'abundance_file':str(abundance),'selected_ids':count,'features':count,'annotation_scope':'all_selected'}))
    f={'figure_id':'Figure 6','plot_type':'annotated_heatmap','data_dir':str(view),'status':'rendered','caption':'原计划联合筛选'}
    facts=figure_execution_facts(f)
    assert facts['statistics']['use_fc_threshold'] is gate
    assert facts['source']==str(producer/'method_audit.json')
    bind_figure_execution_facts([f])
    assert f'本图选集：{selection}' in f['caption']
    assert f'入选特征 {count} 个' in f['caption']
    assert '模型统计口径（不代表本图选集条件）' in f['caption']
    if selection=='vip_only':
        assert '本图选集：joint' not in f['caption']
    assert ('FC/效应量阈值未启用' in f['caption']) == (not gate)


def test_prepared_view_source_conflicts_remain_unknown(tmp_path):
    from agent_c.report_execution_facts import figure_execution_facts
    a=tmp_path/'a';b=tmp_path/'b';view=tmp_path/'view'
    figure(a,gate=False);figure(b,gate=True);view.mkdir()
    (view/'data_audit.json').write_text(json.dumps({'selection':'vip_only',
        'selection_file':str(a/'vip_selected_features.csv'),'abundance_file':str(b/'input.csv'),'selected_ids':3}))
    facts=figure_execution_facts({'data_dir':str(view),'plot_type':'annotated_heatmap'})
    assert facts['statistics']=={} and facts['source_status']=='conflicting_explicit_producers'


def test_generic_heatmap_render_envelope_supplies_actual_selection_and_counts(tmp_path):
    from agent_c.report_execution_facts import figure_execution_facts
    f=figure(tmp_path,pt='heatmap_vip',render={'semantic_audit':{
        'data_audit':{'selection':'vip_display_source','source_file':'heatmap_top_vip_matrix.csv'},
        'counts':{'n_selected_features':50,'n_unique_features':30},
        'row_clustering':{'applied':True},'pagination':{'sample_group_bar':True}}})
    facts=figure_execution_facts(f)
    assert facts['statistics']['use_fc_threshold'] is False
    assert facts['row_clustering'] is True and facts['sample_group_bar'] is True
    bind_figure_execution_facts([f])
    assert '本图选集：vip_display_source；入选特征 50 个' in f['caption']
    assert '主面板绘制 30 个特征' in f['caption']
    assert '本图选集：joint' not in f['caption']


@pytest.mark.parametrize('display_audit', [True, False])
def test_report_display_scale_comes_from_render_audit_not_model_or_hint(tmp_path, display_audit):
    from agent_c.report_execution_facts import figure_execution_facts
    producer = tmp_path / 'producer'
    figure(producer, gate=False)
    method_file = producer / 'method_audit.json'
    model_audit = json.loads(method_file.read_text())
    model_audit['transform_method'] = 'none'
    method_file.write_text(json.dumps(model_audit))
    source = producer / 'vip_selected_features.csv'
    source.write_text('feature_id\nA\n')
    view = tmp_path / 'prepared'
    view.mkdir()
    displayed_matrix = view / 'annotated_abundance.csv'
    displayed_matrix.write_text('feature_id,S1,S2\nA,-1,1\n')
    data_audit = {'selection': 'vip_only', 'selection_file': str(source),
                  'selected_ids': 50, 'features': 50, 'annotation_scope': 'all_selected'}
    if display_audit:
        data_audit.update(transform='log2p1', row_scale='zscore',
                          row_scale_definition='(displayed_value - row_mean) / row_sd',
                          default_origin='explicit_display_request')
    (view / 'data_audit.json').write_text(json.dumps(data_audit))
    f = {'figure_id': 'Figure 6', 'plot_type': 'annotated_heatmap', 'data_dir': str(view),
         'status': 'rendered', 'caption': '计划热图',
         # These requested hints must never manufacture absent execution evidence.
         'plot_config_hint': {'transform': 'log2p1', 'row_scale': 'zscore', 'display_top_n': 30},
         'semantic_audit': {'counts': {'n_selected_features': 50, 'n_unique_features': 30},
                            'pagination': {'display_top_n': 30} if display_audit else {}}}
    original_method, original_values = method_file.read_bytes(), displayed_matrix.read_bytes()
    facts = figure_execution_facts(f)
    bind_figure_execution_facts([f])
    assert facts['n_selected'] == 50 and facts['rendered_features'] == 30
    assert '入选特征 50 个' in f['caption'] and '主面板绘制 30 个特征' in f['caption']
    if display_audit:
        assert facts['display_transform'] == 'log2p1'
        assert facts['row_scale'] == 'zscore'
        assert facts['row_scale_definition'] == data_audit['row_scale_definition']
        assert facts['display_default_origin'] == 'explicit_display_request'
        assert facts['display_top_n'] == 30
        assert '显示变换=log2p1；行尺度=zscore' in f['caption']
        assert '主面板TopN=30' in f['caption'] and '显示变换=none' not in f['caption']
    else:
        assert facts['display_transform'] is None and facts['row_scale'] is None
        assert facts['row_scale_definition'] is None and facts['display_default_origin'] is None
        assert facts['display_top_n'] is None
        assert '显示变换=log2p1' not in f['caption'] and '行尺度=zscore' not in f['caption']
        assert '主面板TopN=30' not in f['caption']
    # Reporting consumes the already displayed values and never transforms them again.
    assert method_file.read_bytes() == original_method
    assert displayed_matrix.read_bytes() == original_values
