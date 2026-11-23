"""Ranked displays and final colour scales must stay distinct from model thresholds."""
import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from agent_c.report_execution_facts import apply_execution_fact_fallback
from agent_c.scientific_plots import render_scientific_plot


def _figure():
    return {'figure_id': 'H', 'plot_type': 'heatmap_vip', 'execution_facts': {
        'figure_id': 'H', 'plot_type': 'heatmap_vip', 'source': 'producer/method_audit.json',
        'selection': 'vip_display_source', 'n_selected': 8, 'n_samples': 116,
        'matrix_features': 8, 'rendered_features': 8, 'display_top_n': 30,
        'display_transform': 'none', 'row_scale': 'zscore',
        'annotation_evidence': {'status': 'unavailable', 'candidate_features': None},
        'counts': {'n_vip_only': 2}, 'statistics': {'vip_threshold': 1., 'vip_operator': '>='}}}


@pytest.mark.parametrize('text', [
    '本图对VIP筛选出的8个特征绘制热图。',
    'The heatmap displays 8 VIP-selected features.',
    '颜色梯度反映log2(x+1)变换后的相对强度。',
    'The color scale shows log2-transformed intensity values.',
])
def test_rank_or_zscore_observation_cannot_become_threshold_or_unscaled_values(text):
    p = {'figure_interpretations': [{'figure_id': 'H', 'what_it_shows': text}]}
    corrections = apply_execution_fact_fallback(p, [_figure()])
    assert corrections
    actual = p['figure_interpretations'][0]['what_it_shows']
    assert text not in actual
    assert 'vip_display_source' in actual and 'zscore' in actual


@pytest.mark.parametrize('text', [
    '本图按VIP排名展示Top 8个特征，没有执行VIP阈值筛选。',
    '先进行log2(x+1)变换，再做行z-score，颜色表示标准化后的值。',
    'The colors show row z-scores after log2 transformation.',
    '假设VIP筛选出的8个特征需要独立验证。',
])
def test_rank_and_sequential_method_or_hypothesis_remain_unchanged(text):
    p = {'figure_interpretations': [{'figure_id': 'H', 'what_it_shows': text}]}
    before = copy.deepcopy(p)
    assert not apply_execution_fact_fallback(p, [_figure()])
    assert p == before


@pytest.mark.parametrize('transform,row_scale,stale_label,expected', [
    ('none', 'zscore', 'log2(x+1)', 'Row Z-score'),
    ('log2p1', 'zscore', 'log2(x+1)', 'Row Z-score (log2(x+1))'),
    ('log10', 'none', 'log10(x)', 'log10(x)'),
    ('none', 'none', 'Input measurement scale', 'Input measurement scale'),
])
def test_final_scale_labels_actual_values_without_retransforming(tmp_path, transform, row_scale, stale_label, expected):
    values = np.arange(8 * 116, dtype=float).reshape(8, 116) + 1
    if transform == 'log2p1':
        values = np.log2(values + 1)
    elif transform == 'log10':
        values = np.log10(values)
    if row_scale == 'zscore':
        values = (values - values.mean(axis=1, keepdims=True)) / values.std(axis=1, keepdims=True)
    ids, samples = [f'author_label_{i}' for i in range(8)], [f'S{i}' for i in range(116)]
    frame = pd.DataFrame(values, index=ids, columns=samples)
    frame.index.name = 'feature_id'
    frame.to_csv(tmp_path / 'annotated_abundance.csv')
    pd.DataFrame({'feature_id': ids, 'compound_name': ids, 'VIP': [None]*8,
                  'annotation_source': ['unknown']*8, 'candidate_count': [0]*8}).to_csv(
        tmp_path / 'feature_annotations.csv', index=False)
    pd.DataFrame({'Sample': samples, 'Group': ['LN']*63+['N']*53}).to_csv(
        tmp_path / 'sample_annotations.csv', index=False)
    (tmp_path / 'data_audit.json').write_text(json.dumps({'selection': 'vip_display_source',
        'selected_ids': 8, 'features': 8, 'n_samples': 116, 'transform': transform,
        'row_scale': row_scale, 'annotation_evidence_status': 'unavailable'}))
    original = (tmp_path / 'annotated_abundance.csv').read_bytes()
    result = render_scientific_plot('annotated_heatmap', tmp_path, tmp_path / 'heat.png', {
        'colorbar_label': stale_label, 'row_label': 'feature_id', 'cluster_rows': False,
        'sample_group_bar': True, 'display_top_n': 30})
    semantic = result['semantic_audit']
    assert semantic['sizing']['colorbar_label'] == expected
    assert semantic['counts']['n_samples'] == 116
    assert semantic['counts']['n_ambiguous_features'] is None
    assert (tmp_path / 'annotated_abundance.csv').read_bytes() == original


def test_generic_config_does_not_serialize_source_log_label_after_zscore(tmp_path):
    from agent_c.figure_pipeline import render_jobs
    from agent_c.plotting.plot_theme import plot_config_path_for_png

    values = pd.DataFrame({'S1': [1., 2.], 'S2': [3., 5.],
                           'S3': [4., 8.], 'S4': [5., 9.]}, index=['f1', 'f2'])
    values.index.name = 'feature_id'
    values.to_csv(tmp_path / 'heatmap_top_vip_matrix.csv')
    (tmp_path / 'method_audit.json').write_text(json.dumps({'transform_method': 'log2p1'}))
    pd.DataFrame({'Sample': values.columns, 'Group': ['A', 'A', 'B', 'B']}).to_csv(
        tmp_path / 'metadata.csv', index=False)
    item = render_jobs([{'figure_id': 'H', 'plot_type': 'heatmap_vip',
                         'data_dir': str(tmp_path), 'status': 'ready',
                         'plot_config_hint': {'row_scale': 'zscore', 'display_top_n': 30}}],
                       output_dir=tmp_path / 'out', metadata_csv=tmp_path / 'metadata.csv',
                       use_literature=False)[0]
    assert item['status'] == 'rendered', item.get('missing_reason')
    config = json.loads(Path(plot_config_path_for_png(item['png'])).read_text())
    assert config['row_scale'] == 'zscore'
    assert config.get('colorbar_label') != 'log2(x+1)'
    assert item['semantic_audit']['semantic_audit']['matrix']['colorbar_label'] == 'Row Z-score'
