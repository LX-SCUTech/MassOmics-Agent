"""Contract tests for the four scientific data views in agent_c.scientific_plot_data."""
import json

import pandas as pd
import pytest

from agent_c.scientific_plot_data import prepare_scientific_views


def _write(path, frame):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def _hca_plan(**extra):
    figure = {'figure_id': 'HCA', 'plot_type': 'hca_dendrogram'}
    figure.update(extra)
    return {'required_visualization': [figure]}


def test_hca_excludes_only_qc_and_blank_keeps_control(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'pca_scores.csv', pd.DataFrame({
        'Sample': ['a', 'b', 'c', 'd'], 'Group': ['ctrl', 'ctrl', 't', 't'],
        'Role': ['control', 'control', 'qc', 'blank'],
        'PC1': [0, 1, 10, 11], 'PC2': [0, 0, 1, 2]}))
    result = prepare_scientific_views(_hca_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    samples = pd.read_csv(result['plottable'][0]['data_files']['hca_samples.csv'])
    assert samples.Sample.tolist() == ['a', 'b']
    assert samples.Group.tolist() == ['ctrl', 'ctrl']


def test_hca_metadata_qc_supplements_and_conflict_errors(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'pca_scores.csv', pd.DataFrame({
        'Sample': ['a', 'b', 'q'], 'Group': ['X', 'Y', 'QC'],
        'Role': ['sample', 'sample', 'qc'],
        'PC1': [0.0, 1.0, 5.0], 'PC2': [0.0, 0.0, 1.0]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['a', 'b', 'q'], 'Group': ['X', 'Y', 'QC'],
                               'SampleType': ['Sample', 'Sample', 'QC']}))
    result = prepare_scientific_views(_hca_plan(), tmp_path, tmp_path / 'out', meta)
    assert not result['errors'], result['errors']
    samples = pd.read_csv(result['plottable'][0]['data_files']['hca_samples.csv'])
    assert samples.Sample.tolist() == ['a', 'b']

    _write(meta, pd.DataFrame({'Sample': ['a', 'b', 'q'], 'Group': ['X', 'Y', 'QC'],
                               'SampleType': ['QC', 'Sample', 'QC']}))
    conflict = prepare_scientific_views(_hca_plan(), tmp_path, tmp_path / 'out2', meta)
    assert conflict['errors'] and not conflict['plottable']


def test_heatmap_keeps_original_selection_and_primary_candidate(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'vip_selected_features.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'VIP': [0.1, 9.0]}))
    _write(stats / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'f1', 'f2'], 'match': ['low', 'high', 'only'],
        'ref_smiles': ['C', 'CC', 'CCC'], 'score': [1.0, 5.0, 2.0]}))
    _write(stats / 'batch_effect_correction_metnormalizer_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'S1': [1.0, 2.0], 'S2': [3.0, 4.0], 'QC': [5.0, 6.0]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1', 'S2', 'QC'], 'Group': ['A', 'B', 'QC'],
                               'SampleType': ['Sample', 'Sample', 'QC']}))
    plan = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                        'plot_config_hint': {'selection': 'vip_only',
                                                             'row_scale': 'zscore'}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', meta)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    annotations = pd.read_csv(view['data_files']['feature_annotations.csv'])
    assert annotations.feature_id.tolist() == ['f1', 'f2']  # low VIP not thresholded out
    f1 = annotations.set_index('feature_id').loc['f1']
    assert f1['compound_name'] == 'high'  # max score candidate, full row
    assert int(f1['candidate_count']) == 2
    assert f1['VIP'] == pytest.approx(0.1)
    abundance = pd.read_csv(view['data_files']['annotated_abundance.csv'])
    assert list(abundance.columns) == ['feature_id', 'S1', 'S2']
    sample_annotations = pd.read_csv(view['data_files']['sample_annotations.csv'])
    assert sample_annotations.Sample.tolist() == ['S1', 'S2']


def test_heatmap_does_not_read_full_vip_scores(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'vip_selected_features.csv', pd.DataFrame({'feature_id': ['f1'], 'VIP': [0.5]}))
    _write(stats / 'vip_scores.csv', pd.DataFrame({'feature_id': ['f1', 'x1', 'x2'],
                                                   'VIP': [0.5, 9.0, 9.0]}))
    _write(stats / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'x1', 'x2'], 'compound_name': ['a', 'b', 'c'],
        'smiles': ['C', 'CC', 'CCC'], 'score': [1, 2, 3]}))
    _write(stats / 'feature_table.csv', pd.DataFrame({'feature_id': ['f1'], 'S1': [1.0], 'S2': [2.0]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1', 'S2'], 'Group': ['A', 'B'],
                               'SampleType': ['Sample', 'Sample']}))
    plan = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                        'plot_config_hint': {'selection': 'vip_only'}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', meta)
    assert not result['errors'], result['errors']
    annotations = pd.read_csv(result['plottable'][0]['data_files']['feature_annotations.csv'])
    assert annotations.feature_id.tolist() == ['f1']


def test_heatmap_missing_annotated_abundance_errors(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'statistical_analysis_a_vs_b_differential.csv',
           pd.DataFrame({'feature_id': ['f1', 'f2']}))
    _write(stats / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'compound_name': ['a', 'b'], 'smiles': ['C', 'CC'],
        'score': [1, 2]}))
    _write(stats / 'feature_table.csv', pd.DataFrame({'feature_id': ['f1'], 'S1': [1.0], 'S2': [2.0]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1', 'S2'], 'Group': ['A', 'B'],
                               'SampleType': ['Sample', 'Sample']}))
    plan = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                        'plot_config_hint': {'selection': 'joint'}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', meta)
    assert result['errors'] and not result['plottable']


def test_heatmap_ambiguous_annotation_files_error(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'vip_selected_features.csv', pd.DataFrame({'feature_id': ['f1'], 'VIP': [1.0]}))
    _write(stats / 'feature_table.csv', pd.DataFrame({'feature_id': ['f1'], 'S1': [1.0]}))
    for name in ['lib_one', 'lib_two']:
        library = tmp_path / name
        library.mkdir()
        _write(library / 'library_match_lib_result.csv', pd.DataFrame({
            'feature_id': ['f1'], 'compound_name': ['a'], 'smiles': ['C'], 'score': [1]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1'], 'Group': ['A'], 'SampleType': ['Sample']}))
    plan = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                        'plot_config_hint': {'selection': 'vip_only'}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', meta)
    assert result['errors'] and not result['plottable']


def test_heatmap_log_rejects_negative_and_zscore_constant_is_zero(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'vip_selected_features.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'VIP': [1.0, 2.0]}))
    _write(stats / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'compound_name': ['a', 'b'], 'smiles': ['C', 'CC'],
        'score': [1, 2]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1', 'S2'], 'Group': ['A', 'B'],
                               'SampleType': ['Sample', 'Sample']}))
    table = stats / 'feature_table.csv'
    _write(table, pd.DataFrame({'feature_id': ['f1', 'f2'], 'S1': [5.0, 1.0], 'S2': [5.0, 3.0]}))

    scoped = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                          'plot_config_hint': {'selection': 'vip_only',
                                                               'row_scale': 'zscore'}}]}
    result = prepare_scientific_views(scoped, tmp_path, tmp_path / 'out', meta)
    assert not result['errors'], result['errors']
    abundance = pd.read_csv(result['plottable'][0]['data_files']['annotated_abundance.csv'])
    constant = abundance.set_index('feature_id').loc['f1']
    assert constant.tolist() == [0.0, 0.0]
    audit = json.loads((tmp_path / 'out' / 'scientific_data' / '1' / 'data_audit.json').read_text())
    assert audit['constant_features'] == ['f1']

    _write(table, pd.DataFrame({'feature_id': ['f1', 'f2'], 'S1': [-1.0, 1.0], 'S2': [5.0, 3.0]}))
    logged = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                          'plot_config_hint': {'selection': 'vip_only',
                                                               'transform': 'log2p1'}}]}
    negative = prepare_scientific_views(logged, tmp_path, tmp_path / 'out2', meta)
    assert negative['errors'] and not negative['plottable']


def test_heatmap_empty_annotation_intersection_is_empty_table(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'vip_selected_features.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2'], 'VIP': [1.0, 2.0]}))
    _write(stats / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['g1'], 'compound_name': ['other'], 'smiles': ['C'], 'score': [1]}))
    _write(stats / 'feature_table.csv', pd.DataFrame({'feature_id': ['f1', 'f2'],
                                                      'S1': [1.0, 2.0], 'S2': [3.0, 4.0]}))
    meta = tmp_path / 'metadata.csv'
    _write(meta, pd.DataFrame({'Sample': ['S1', 'S2'], 'Group': ['A', 'B'],
                               'SampleType': ['Sample', 'Sample']}))
    plan = {'required_visualization': [{'figure_id': 'HM', 'plot_type': 'annotated_heatmap',
                                        'plot_config_hint': {'selection': 'vip_only'}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', meta)
    assert not result['errors'], result['errors']
    abundance = pd.read_csv(result['plottable'][0]['data_files']['annotated_abundance.csv'])
    assert abundance.empty
    assert list(abundance.columns) == ['feature_id', 'S1', 'S2']


def test_network_preserves_nodes_edges_and_class_sources(tmp_path):
    net = tmp_path / 'network'
    net.mkdir()
    _write(net / 'network_nodes.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2', 'f3'], 'chemical_class': ['Alkaloid', '', '']}))
    _write(net / 'network_edges.csv', pd.DataFrame({
        'source': ['f1', 'f2'], 'target': ['f2', 'f3'], 'cosine': [0.9, 0.8]}))
    _write(net / 'network_layout.csv', pd.DataFrame({
        'node_id': ['f1', 'f2', 'f3'], 'x': [0.0, 1.0, 2.0], 'y': [0.0, 1.0, 0.0]}))
    _write(net / 'library_match_lib_result.csv', pd.DataFrame({
        'feature_id': ['f1', 'f2', 'f3'], 'match': ['A', 'B', 'C'],
        'ref_smiles': ['C', 'CC', 'CCC'], 'score': [1, 2, 3]}))
    plan = {'required_visualization': [
        {'figure_id': 'NET', 'plot_type': 'annotated_network', 'network_dir': str(net)},
        {'figure_id': 'BAR', 'plot_type': 'chemical_class_bar', 'network_dir': str(net)}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    net_view = result['plottable'][0]
    nodes = pd.read_csv(net_view['data_files']['network_nodes.csv']).set_index('feature_id')
    assert nodes.index.tolist() == ['f1', 'f2', 'f3']
    assert nodes.loc['f1', 'classification_source'] == 'existing'
    assert nodes.loc['f1', 'chemical_class'] == 'Alkaloid'
    assert nodes.loc['f2', 'classification_source'] == 'unknown'
    assert nodes.loc['f2', 'chemical_class'] == 'Unknown'
    assert nodes.loc['f2', 'compound_name'] == 'B'
    assert nodes.loc['f1', 'degree'] == 1
    edges = pd.read_csv(net_view['data_files']['network_edges.csv'])
    assert len(edges) == 2

    bar_view = result['plottable'][1]
    counts = pd.read_csv(bar_view['data_files']['chemical_class_counts.csv'])
    assert set(counts.columns) == {'chemical_class', 'count', 'classification_source'}
    assert int(counts.loc[counts.chemical_class == 'Unknown', 'count'].iloc[0]) == 2


def test_network_unknown_endpoint_and_duplicate_edge_error(tmp_path):
    net = tmp_path / 'network'
    net.mkdir()
    _write(net / 'network_nodes.csv', pd.DataFrame({'feature_id': ['f1', 'f2']}))
    _write(net / 'network_edges.csv', pd.DataFrame({'source': ['f1'], 'target': ['nope'],
                                                   'cosine': [0.9]}))
    _write(net / 'network_layout.csv', pd.DataFrame({'node_id': ['f1', 'f2'],
                                                    'x': [0.0, 1.0], 'y': [0.0, 1.0]}))
    plan = {'required_visualization': [{'figure_id': 'NET', 'plot_type': 'annotated_network',
                                        'network_dir': str(net)}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert result['errors'] and not result['plottable']

    _write(net / 'network_edges.csv', pd.DataFrame({'source': ['f1', 'f1'],
                                                   'target': ['f2', 'f2'],
                                                   'cosine': [0.9, 0.8]}))
    duplicate = prepare_scientific_views(plan, tmp_path, tmp_path / 'out2', None)
    assert duplicate['errors'] and not duplicate['plottable']


def test_unsupported_plot_type_is_reported_without_aborting_others(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write(stats / 'pca_scores.csv', pd.DataFrame({'Sample': ['a', 'b'], 'Group': ['X', 'Y'],
                                                   'PC1': [0.0, 1.0], 'PC2': [0.0, 0.0]}))
    plan = {'required_visualization': [
        {'figure_id': 'BAD', 'plot_type': 'volcano_plot'},
        {'figure_id': 'HCA', 'plot_type': 'hca_dendrogram'}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert [p['figure_id'] for p in result['plottable']] == ['HCA']
    assert result['errors'] == []


def test_network_classification_uses_real_dict_contract_and_hint(tmp_path, monkeypatch):
    from agent_c import scientific_plot_data as data
    net = tmp_path / 'network'
    _write(net / 'network_nodes.csv', pd.DataFrame({'node_id':['001','002'],
                                                  'chemical_class':['Known','Unknown']}))
    _write(net / 'network_edges.csv', pd.DataFrame({'source':['001'],'target':['002'],'cosine':[.8]}))
    _write(net / 'network_layout.csv', pd.DataFrame({'node_id':['001','002'],'x':[0,1],'y':[0,1]}))
    _write(tmp_path / 'library_match_test_result.csv', pd.DataFrame({
        'feature_id':['001','002'],'match':['A','B'],'ref_smiles':['C','CC'],'score':[.8,.9]}))
    monkeypatch.setattr(data, '_step12_classifiers', lambda: (
        lambda name, smiles, external_class: ({'category': external_class or 'Predicted'},
                                              'external' if external_class else 'name', False)))
    plan={'required_visualization':[{'figure_id':'N','plot_type':'annotated_network',
        'plot_config_hint':{'network_dir':'network','classification_method':'heuristic'}}]}
    result=data.prepare_scientific_views(plan,tmp_path,tmp_path/'out',None)
    assert not result['errors'], result['errors']
    nodes=pd.read_csv(result['plottable'][0]['data_files']['network_nodes.csv'],dtype={'feature_id':str})
    assert nodes.feature_id.tolist()==['001','002']
    assert nodes.chemical_class.tolist()==['Known','Predicted']
    assert nodes.classification_source.tolist()==['existing','name_heuristic']
