from __future__ import annotations
import json
from pathlib import Path
import pandas as pd
import pytest
from agent_c.report_execution_facts import bind_figure_execution_facts, apply_execution_fact_fallback


def producer(root, *, known=True, same_scopes=False):
    root.mkdir(parents=True,exist_ok=True)
    full=pd.DataFrame({'feature_id':['001','002','003','004'],'log2fc':[-3.,-1.,1.,2.]})
    full.to_csv(root/'differential_feature_table.csv',index=False)
    vip=full[['feature_id']].iloc[:] if same_scopes else full[['feature_id']].iloc[[0,2,3]]
    joint=full.iloc[:] if same_scopes else full.iloc[[0,2]]
    vip.to_csv(root/'vip_selected_features.csv',index=False)
    joint.to_csv(root/'statistical_analysis_simca_differential.csv',index=False)
    (root/'method_audit.json').write_text(json.dumps({'counts':{'n_features':4,'n_vip_only':len(vip),'n_selected':len(joint)},
       'differential_statistics':{'effect_size_method':'legacy' if known else 'unknown',
        'effect_label':'difference of transformed means' if known else 'unknown','group1':'A','group2':'B','use_fdr':True}}))
    return root


def chart(root, *, fid='Figure 1', y='pvalue', known=True, same_scopes=False):
    source=producer(root/'producer',known=known,same_scopes=same_scopes)
    png=root/'volcano.png';png.write_bytes(b'fixture')
    title='-log10(p-value)' if y=='pvalue' else '-log10(FDR)'
    png.with_suffix('.vl.json').write_text(json.dumps({'mark':'point','encoding':{
        'x':{'field':'x','title':'difference of transformed means'},'y':{'field':'y','title':title}}}))
    return {'figure_id':fid,'plot_type':'volcano','data_dir':str(source),'png':str(png),'caption':'计划图','status':'rendered'}


def test_direction_observations_are_bound_to_saved_scopes_and_axis(tmp_path):
    f=chart(tmp_path)
    bind_figure_execution_facts([f])
    parsed={'key_findings':['联合筛选2个特征，其中2个负向效应，2个正向效应。'],
        'figure_interpretations':[{'figure_id':'Figure 1','what_it_shows':'纵轴是-log10(padj)，代表显著性。'}]}
    apply_execution_fact_fallback(parsed,[f])
    text=json.dumps(parsed,ensure_ascii=False)
    assert 'full：4 个特征；负向 2；正向 2' in text
    assert 'vip_only：3 个特征；负向 1；正向 2' in text
    assert 'joint：2 个特征；负向 1；正向 1' in text
    assert '纵轴是-log10(padj)' not in text
    assert 'Y=-log10(p-value)' in text


@pytest.mark.parametrize('same_scopes',[False,True])
def test_source_scopes_are_explicit_even_when_direction_counts_match(tmp_path,same_scopes):
    f=chart(tmp_path,same_scopes=same_scopes)
    bind_figure_execution_facts([f])
    scopes=f['execution_facts']['direction_scopes']
    assert set(scopes)=={'full','vip_only','joint'}
    assert scopes['vip_only']['negative']==(2 if same_scopes else 1)
    assert scopes['joint']['positive']==(2 if same_scopes else 1)
    assert 'full：' in f['caption'] and 'joint：' in f['caption']


def test_unknown_effect_has_no_invented_direction(tmp_path):
    f=chart(tmp_path,known=False)
    bind_figure_execution_facts([f])
    scopes=f['execution_facts']['direction_scopes']
    assert scopes['full']['n_features']==4
    assert scopes['joint']['positive'] is None and scopes['joint']['negative'] is None
    parsed={'summary':'联合集合下调2个特征。'}
    apply_execution_fact_fallback(parsed,[f])
    assert '方向 unknown' in parsed['summary']


def test_two_producers_and_real_padj_axis_preserve_hypotheses(tmp_path):
    a=chart(tmp_path/'a',fid='Figure 1')
    b=chart(tmp_path/'b',fid='Figure 2',y='padj')
    bind_figure_execution_facts([a,b])
    p={'summary':'下调2个特征。',
       'figure_interpretations':[{'figure_id':'Figure 2','what_it_shows':'纵轴是-log10(p-value)。'}],
       'claims':[{'type':'hypothesis','statement':'假设联合集合下调2个特征。'}],
       'limitations':['参考文献使用-log10(padj)。']}
    apply_execution_fact_fallback(p,[a,b])
    assert str(tmp_path/'a'/'producer') in p['summary'] and str(tmp_path/'b'/'producer') in p['summary']
    assert 'Y=-log10(FDR)' in p['figure_interpretations'][0]['what_it_shows']
    assert p['claims'][0]['statement']=='假设联合集合下调2个特征。'
    assert p['limitations']==['参考文献使用-log10(padj)。']


def test_missing_ids_or_explicit_namespace_conflicts_keep_directions_unknown(tmp_path):
    f=chart(tmp_path)
    source=Path(f['data_dir'])
    vip=pd.read_csv(source/'vip_selected_features.csv',dtype=str)
    vip.loc[0,'feature_id']='missing'
    vip.to_csv(source/'vip_selected_features.csv',index=False)
    joint=pd.read_csv(source/'statistical_analysis_simca_differential.csv',dtype=str)
    joint['feature_namespace']='different'
    joint.to_csv(source/'statistical_analysis_simca_differential.csv',index=False)
    full=pd.read_csv(source/'differential_feature_table.csv',dtype=str)
    full['feature_namespace']='NS1'
    full.to_csv(source/'differential_feature_table.csv',index=False)
    bind_figure_execution_facts([f])
    scopes=f['execution_facts']['direction_scopes']
    assert scopes['vip_only']['status']=='saved_set_conflict'
    assert scopes['joint']['status']=='saved_namespace_conflict'
    assert scopes['vip_only']['positive'] is None and scopes['joint']['negative'] is None


def test_unrelated_clinical_effect_column_is_not_a_statistical_estimand(tmp_path):
    f=chart(tmp_path)
    source=Path(f['data_dir'])
    for name in ['differential_feature_table.csv','statistical_analysis_simca_differential.csv']:
        df=pd.read_csv(source/name,dtype=str).rename(columns={'log2fc':'effect'})
        df.to_csv(source/name,index=False)
    bind_figure_execution_facts([f])
    assert f['execution_facts']['direction_scopes']['full']['positive'] is None


def test_generated_ordinate_audit_uses_actual_mapping_not_fdr_gate(tmp_path):
    from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec
    source=producer(tmp_path/'producer')
    pd.DataFrame({'log2FC':[-1.,1.],'pvalue':[.01,.2],'padj':[.02,.4],
                  'Significant':[True,False]}).to_csv(source/'volcano_results.csv',index=False)
    # Missing threshold detail in this fixture is unrelated; use ordinary renderer without audit.
    (source/'method_audit.json').write_text('{}')
    spec=build_vegalite_spec(plot_type='volcano',data_dir=source,metadata_csv=None,plot_config={'field_mapping':{'x':'log2FC','y':'padj'},
        'transforms':['y=-log10(y)'],'thresholds':{'p':.05,'log2fc':1}})
    assert spec['usermeta']['moa_axes']['y']=={'encoding_field':'padj','source_field':'padj','transform':'-log10'}
    spec=build_vegalite_spec(plot_type='volcano',data_dir=source,metadata_csv=None,plot_config={'thresholds':{'padj':.05,'log2fc':1}})
    assert spec['usermeta']['moa_axes']['y']['source_field']=='pvalue'
    assert spec['usermeta']['moa_axes']['y']['transform']=='-log10'


def test_serialized_null_correction_history_is_repaired_without_losing_facts(tmp_path):
    f=chart(tmp_path)
    f['execution_fact_corrections']=None
    f['vision_observation']={'visible_patterns':['下调2个特征。']}
    bind_figure_execution_facts([f])
    assert f['execution_fact_corrections']
    assert 'joint：2 个特征；负向 1；正向 1' in f['vision_observation']['visible_patterns'][0]


def test_negative_ion_mode_is_not_misread_as_effect_direction(tmp_path):
    f=chart(tmp_path)
    bind_figure_execution_facts([f])
    parsed={'summary':'Negative ion mode contains 4 features.'}
    assert not apply_execution_fact_fallback(parsed,[f])
    assert parsed['summary']=='Negative ion mode contains 4 features.'


def test_analysis_without_saved_statistical_sets_does_not_invent_scopes(tmp_path):
    (tmp_path/'method_audit.json').write_text(json.dumps({'model':'PCA'}))
    from agent_c.report_execution_facts import figure_execution_facts
    facts=figure_execution_facts({'figure_id':'Figure 1','plot_type':'pca','data_dir':str(tmp_path)})
    assert facts['direction_scopes']=={}


def test_actual_raw_probability_axis_is_not_claimed_as_logged(tmp_path):
    f=chart(tmp_path,y='padj')
    spec=json.loads(Path(f['png']).with_suffix('.vl.json').read_text())
    spec['encoding']['y']['title']='padj'
    spec['usermeta']={'moa_axes':{'y':{'source_field':'padj','transform':'identity'}}}
    Path(f['png']).with_suffix('.vl.json').write_text(json.dumps(spec))
    bind_figure_execution_facts([f])
    parsed={'figure_interpretations':[{'figure_id':'Figure 1','what_it_shows':'纵轴是-log10(padj)。'}]}
    apply_execution_fact_fallback(parsed,[f])
    assert '纵轴是-log10(padj)' not in parsed['figure_interpretations'][0]['what_it_shows']
    assert 'Y=padj（变量=padj；变换=identity）' in parsed['figure_interpretations'][0]['what_it_shows']
