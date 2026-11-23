import json
from pathlib import Path

import pandas as pd
import pytest

from agent_c.scientific_plot_data import (
    load_explained_variance_axes,
    prepare_scientific_views,
)


def test_hca_uses_real_scores_and_excludes_controls(tmp_path):
    source = tmp_path / 'stats'
    source.mkdir()
    pd.DataFrame({'Sample': ['a', 'b', 'c', 'QC'], 'OriginalGroup': ['X', 'X', 'Y', 'QC'],
                  'Role': ['sample', 'sample', 'sample', 'qc'],
                  'PC1': [0, 1, 10, 4], 'PC2': [0, 0, 1, 4]}).to_csv(source / 'pca_scores.csv', index=False)
    plan = {'required_visualization': [{'figure_id': 'HCA', 'plot_type': 'hca_dendrogram',
                                      'plot_config_hint': {'components': 2}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert not result['errors']
    view = result['plottable'][0]
    tree = pd.read_csv(view['data_files']['hca_linkage.csv'])
    samples = pd.read_csv(view['data_files']['hca_samples.csv'])
    assert samples.Sample.tolist() == ['a', 'b', 'c']
    assert len(tree) == 2
    assert tree.iloc[0]['distance'] == pytest.approx(1)
    assert tree.iloc[0]['count'] == 2


def test_hca_does_not_guess_between_statistics_runs(tmp_path):
    for name in ['one', 'two']:
        p = tmp_path / name
        p.mkdir()
        pd.DataFrame({'Sample': ['a','b'], 'Group':['X','Y'], 'PC1':[1,2], 'PC2':[2,1]}).to_csv(p/'pca_scores.csv',index=False)
    plan = {'required_visualization': [{'figure_id':'HCA','plot_type':'hca_dendrogram'}]}
    result = prepare_scientific_views(plan,tmp_path,tmp_path/'out',None)
    assert result['errors']
    assert not result['plottable']


# ─────────────────────────────────────────────────────────────────────────────
# P2/C: mixOmics R write.csv 行名（首列空标题 → pandas Unnamed: 0）作为样本ID
# ─────────────────────────────────────────────────────────────────────────────

def _write_r_style_pca_scores(path, body):
    path.write_text(',OriginalGroup,Role,PC1,PC2\n' + body, encoding='utf-8')


def test_hca_accepts_r_writcsv_rownames_without_sample_column(tmp_path):
    """R write.csv 行名首列（Unnamed: 0）识别为样本ID，距离与样本集合保持真实。"""
    source = tmp_path / 'stats'
    source.mkdir()
    _write_r_style_pca_scores(
        source / 'pca_scores.csv',
        'a,X,sample,0,0\nb,X,sample,1,0\nc,Y,sample,10,1\nQC,QC,qc,4,4\n',
    )
    plan = {'required_visualization': [{'figure_id': 'HCA', 'plot_type': 'hca_dendrogram',
                                        'plot_config_hint': {'components': 2}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    samples = pd.read_csv(view['data_files']['hca_samples.csv'])
    assert samples.Sample.tolist() == ['a', 'b', 'c']  # QC/blank 仍按 Role 排除
    assert samples.Group.tolist() == ['X', 'X', 'Y']
    tree = pd.read_csv(view['data_files']['hca_linkage.csv'])
    assert tree.iloc[0]['distance'] == pytest.approx(1)
    assert tree.iloc[0]['count'] == 2
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['samples'] == ['a', 'b', 'c']


def test_hca_rejects_arbitrary_first_column_without_id(tmp_path):
    """无 Sample 列且首列不是规范R行名（如 foo）时拒绝，绝不猜任意第一列。"""
    source = tmp_path / 'stats'
    source.mkdir()
    pd.DataFrame({'foo': ['a', 'b'], 'Group': ['X', 'Y'],
                  'PC1': [0.0, 1.0], 'PC2': [0.0, 1.0]}).to_csv(
        source / 'pca_scores.csv', index=False)
    plan = {'required_visualization': [{'figure_id': 'HCA', 'plot_type': 'hca_dendrogram'}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert result['errors']
    assert not result['plottable']
    assert any('Sample' in error['reason'] for error in result['errors'])


def test_hca_r_rownames_missing_or_duplicate_rejected(tmp_path):
    """R行名同样执行ID缺失/重复校验。"""
    source = tmp_path / 'stats'
    source.mkdir()
    plan = {'required_visualization': [{'figure_id': 'HCA', 'plot_type': 'hca_dendrogram'}]}

    _write_r_style_pca_scores(source / 'pca_scores.csv', 'a,X,sample,0,0\n,X,sample,1,0\n')
    missing = prepare_scientific_views(plan, tmp_path, tmp_path / 'out1', None)
    assert missing['errors'] and not missing['plottable']

    _write_r_style_pca_scores(source / 'pca_scores.csv', 'a,X,sample,0,0\na,Y,sample,1,0\n')
    duplicate = prepare_scientific_views(plan, tmp_path, tmp_path / 'out2', None)
    assert duplicate['errors'] and not duplicate['plottable']


# ─────────────────────────────────────────────────────────────────────────────
# T5: 真实解释率 CSV 接入轴语义（PLS 只用 X 解释率，不用 R²Y）
# ─────────────────────────────────────────────────────────────────────────────

def test_explained_variance_pca_labels(tmp_path):
    pd.DataFrame({
        'PC': ['PC1', 'PC2'],
        'ExplainedVarianceRatio': [0.3491, 0.3226],
    }).to_csv(tmp_path / 'pca_explained_variance.csv', index=False)
    data = load_explained_variance_axes(tmp_path, 'pca')
    assert data is not None
    assert not data.get('unavailable')
    assert data['axis_labels'] == ['PC1 (34.91%)', 'PC2 (32.26%)']
    assert data['values_pct'] == pytest.approx([34.91, 32.26])


def test_explained_variance_pls_uses_x_not_r2y(tmp_path):
    pd.DataFrame({
        'Component': [1, 2], 'R2X': [0.21, 0.15], 'R2Y': [0.95, 0.90],
    }).to_csv(tmp_path / 'plsda_explained_variance.csv', index=False)
    data = load_explained_variance_axes(tmp_path, 'plsda')
    assert data is not None
    assert data['axis_labels'] == ['1 (X variance 21.00%)', '2 (X variance 15.00%)']
    assert data['r2y_column'] == 'R2Y'
    assert all('R2Y' not in label for label in data['axis_labels'])


def test_explained_variance_pls_only_r2y_unavailable(tmp_path):
    pd.DataFrame({'Component': [1], 'R2Y': [0.95]}).to_csv(
        tmp_path / 'plsda_explained_variance.csv', index=False)
    data = load_explained_variance_axes(tmp_path, 'plsda')
    assert data is not None
    assert data['unavailable'] is True
    assert data['axis_labels'] == []


def test_explained_variance_missing_returns_none(tmp_path):
    assert load_explained_variance_axes(tmp_path, 'pca') is None


def test_hca_audit_attaches_explained_variance(tmp_path):
    source = tmp_path / 'stats'
    source.mkdir()
    pd.DataFrame({'Sample': ['a', 'b', 'c'], 'Group': ['X', 'X', 'Y'],
                  'PC1': [0.0, 1.0, 10.0], 'PC2': [0.0, 0.0, 1.0]}).to_csv(
        source / 'pca_scores.csv', index=False)
    pd.DataFrame({'PC': ['PC1', 'PC2'], 'ExplainedVarianceRatio': [0.3491, 0.3226]}).to_csv(
        source / 'pca_explained_variance.csv', index=False)
    plan = {'required_visualization': [{'figure_id': 'HCA', 'plot_type': 'hca_dendrogram',
                                        'plot_config_hint': {'components': 2}}]}
    result = prepare_scientific_views(plan, tmp_path, tmp_path / 'out', None)
    assert not result['errors']
    audit_path = Path(result['plottable'][0]['data_dir']) / 'data_audit.json'
    audit = json.loads(audit_path.read_text())
    assert audit['explained_variance']['axis_labels'][0] == 'PC1 (34.91%)'


# ─────────────────────────────────────────────────────────────────────────────
# T4: 网络分类结构优先 + 候选类别冲突审计 + 布局重算
# ─────────────────────────────────────────────────────────────────────────────

def _write_network_inputs(tmp_path):
    source = tmp_path / 'network'
    source.mkdir()
    pd.DataFrame({'feature_id': ['F1', 'F2'], 'x': [0.0, 1.0], 'y': [0.0, 1.0]}).to_csv(
        source / 'network_layout.csv', index=False)
    pd.DataFrame({'feature_id': ['F1', 'F2'], 'precursor_mz': [300.0, 301.0]}).to_csv(
        source / 'fbmn_nodes.csv', index=False)
    pd.DataFrame({'source': ['F1'], 'target': ['F2'], 'cosine': [0.9]}).to_csv(
        source / 'fbmn_edges.csv', index=False)
    pd.DataFrame({
        'feature_id': ['F1', 'F1', 'F2'],
        'match': ['Quercetin', 'Kaempferol', 'Phenyl compound'],
        'smiles': ['', '', 'O1c2ccccc2CC(O)C1c1ccccc1'],
        'score': [0.9, 0.85, 0.8],
        'chemical_class': ['Flavonoids', 'Flavonoids', ''],
    }).to_csv(source / 'library_match_1_result.csv', index=False)
    return source


def _network_plan(**hint):
    return {'required_visualization': [{
        'figure_id': 'NET', 'plot_type': 'annotated_network',
        'inputs': {'network_dir': 'network'},
        'plot_config_hint': {'classification_method': 'heuristic', **hint},
    }]}


def test_network_view_structure_first_and_candidate_conflict(tmp_path):
    _write_network_inputs(tmp_path)
    result = prepare_scientific_views(_network_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    node_file = result['plottable'][0]['data_files']['network_nodes.csv']
    nodes = pd.read_csv(node_file)
    by_id = dict(zip(nodes['feature_id'], nodes.to_dict('records')))
    # F2 名称是宽泛苯环词，但结构为黄烷醇 → 结构优先
    assert by_id['F2']['chemical_class'] == 'Flavonoids'
    assert by_id['F2']['classification_source'] == 'smiles_heuristic'
    assert str(by_id['F2']['classification_rule']).startswith('flavonoid:')
    # F1 两个候选类别一致 → 无冲突；候选数保留
    assert int(by_id['F1']['candidate_count']) == 2
    assert bool(by_id['F1']['candidate_class_conflict']) is False
    audit_path = Path(result['plottable'][0]['data_dir']) / 'data_audit.json'
    audit = json.loads(audit_path.read_text())
    assert audit['layout_source'].endswith('network_layout.csv')  # 默认沿用旧布局


def test_network_view_explicit_component_layout_recomputed(tmp_path):
    _write_network_inputs(tmp_path)
    result = prepare_scientific_views(
        _network_plan(layout_method='component'), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    layout_file = result['plottable'][0]['data_files']['network_layout.csv']
    layout = pd.read_csv(layout_file)
    assert set(layout['node_id']) == {'F1', 'F2'}
    audit_path = Path(result['plottable'][0]['data_dir']) / 'data_audit.json'
    audit = json.loads(audit_path.read_text())
    assert audit['layout_source'] == 'computed:component'
    assert audit['layout_method'] == 'component'
    assert audit['layout_file_overridden'].endswith('network_layout.csv')


def test_network_view_unknown_layout_rejected(tmp_path):
    """显式未知 layout_method 不得静默退回 auto，按图报错。"""
    _write_network_inputs(tmp_path)
    result = prepare_scientific_views(
        _network_plan(layout_method='circular'), tmp_path, tmp_path / 'out', None)
    assert result['errors'], result
    assert not result['plottable']


def _write_network_inputs_no_class(tmp_path):
    """候选表无 chemical_class 列，含两个不同结构候选。"""
    source = tmp_path / 'network'
    source.mkdir()
    pd.DataFrame({'feature_id': ['F1', 'F2'], 'x': [0.0, 1.0], 'y': [0.0, 1.0]}).to_csv(
        source / 'network_layout.csv', index=False)
    pd.DataFrame({'feature_id': ['F1', 'F2'], 'precursor_mz': [300.0, 301.0]}).to_csv(
        source / 'fbmn_nodes.csv', index=False)
    pd.DataFrame({'source': ['F1'], 'target': ['F2'], 'cosine': [0.9]}).to_csv(
        source / 'fbmn_edges.csv', index=False)
    pd.DataFrame({
        'feature_id': ['F1', 'F1', 'F2'],
        'match': ['Quercetin', 'Glucose', 'Phenyl compound'],
        'smiles': ['', '', 'O1c2ccccc2CC(O)C1c1ccccc1'],
        'score': [0.9, 0.85, 0.8],
    }).to_csv(source / 'library_match_1_result.csv', index=False)
    return source


def test_candidate_table_without_class_uses_structure_conflict(tmp_path):
    """无 class 列时逐候选结构分类，合并不同类别并记录冲突（候选行不计作 feature）。"""
    _write_network_inputs_no_class(tmp_path)
    result = prepare_scientific_views(_network_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    nodes = pd.read_csv(result['plottable'][0]['data_files']['network_nodes.csv'])
    by_id = dict(zip(nodes['feature_id'], nodes.to_dict('records')))
    assert len(nodes) == 2  # 两个 feature，不是 3 个候选行
    assert int(by_id['F1']['candidate_count']) == 2
    assert bool(by_id['F1']['candidate_class_conflict']) is True
    classes = set(str(by_id['F1']['candidate_classes']).split('|'))
    assert {'Flavonoids', 'Carbohydrates and carbohydrate conjugates'} <= classes
    # F2 结构为黄烷醇；名称是宽泛苯环词，结构优先
    assert by_id['F2']['chemical_class'] == 'Flavonoids'
    assert by_id['F2']['classification_source'] == 'smiles_heuristic'


def test_network_view_rechecks_existing_name_heuristic(tmp_path):
    """已有 name_heuristic 类别不阻断结构复核；输出新类别并记录冲突与规则。"""
    source = _write_network_inputs(tmp_path)
    nodes = pd.read_csv(source / 'fbmn_nodes.csv')
    nodes['chemical_class'] = ['Benzenoids', '']
    nodes['chemical_classification_source'] = ['name_heuristic', '']
    nodes.to_csv(source / 'fbmn_nodes.csv', index=False)
    result = prepare_scientific_views(_network_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    out_nodes = pd.read_csv(result['plottable'][0]['data_files']['network_nodes.csv'])
    by_id = dict(zip(out_nodes['feature_id'], out_nodes.to_dict('records')))
    assert by_id['F1']['chemical_class'] == 'Flavonoids'  # 结构优先于苯环名称
    assert by_id['F1']['classification_source'] == 'name_heuristic'
    assert str(by_id['F1']['classification_rule']).startswith('flavonoid:')
    assert bool(by_id['F1']['classification_ambiguous']) is True
    assert 'Benzenoids' in str(by_id['F1']['classification_alternatives'])


def test_explained_variance_percent_column_not_rescaled(tmp_path):
    """percent/pct 列按明确单位处理，0.5 就是 0.5%，不按 <1 猜测放大 100 倍。"""
    pd.DataFrame({'Component': [1], 'ExplainedVariancePct': [0.5]}).to_csv(
        tmp_path / 'pca_explained_variance.csv', index=False)
    data = load_explained_variance_axes(tmp_path, 'pca')
    assert data is not None
    assert data['values_pct'] == pytest.approx([0.5])
    assert data['unit'] == 'percent'
    assert data['axis_labels'] == ['1 (0.50%)']


# ─────────────────────────────────────────────────────────────────────────────
# P1: 热图 annotation_scope 与 feature_id 注释映射
# ─────────────────────────────────────────────────────────────────────────────

def _fake_read_table(path):
    return pd.read_csv(path)


def _fake_normalize_feature_table(frame, require_coordinates=False):
    frame = frame.copy()
    frame['feature_id'] = frame['feature_id'].map(lambda value: str(value))
    samples = [column for column in frame.columns if column != 'feature_id']
    return frame, samples


def _heatmap_plan(**hint):
    return {'required_visualization': [{
        'figure_id': 'HM', 'plot_type': 'annotated_heatmap', 'plot_config_hint': hint}]}


def _heatmap_inputs(tmp_path, *, abundance_ids=('1', '2', '3')):
    pd.DataFrame({'feature_id': ['1', '2', '3'], 'vip': [2.0, 1.5, 1.2]}).to_csv(
        tmp_path / 'vip_selected_features.csv', index=False)
    pd.DataFrame(
        [['1', 'Compound A', 0.9, 'Flavonoids'], ['3', 'Compound C', 0.7, 'Alkaloids']],
        columns=['feature_id', 'match', 'score', 'chemical_class'],
    ).to_csv(tmp_path / 'library_match_1_result.csv', index=False)
    pd.DataFrame(
        [[feature, float(index + 1), float(3 - index)] for index, feature in enumerate(abundance_ids)],
        columns=['feature_id', 'S1', 'S2'],
    ).to_csv(tmp_path / 'feature_table.csv', index=False)


def _patch_heatmap_io(monkeypatch):
    import agent_c.scientific_plot_data as data_mod
    monkeypatch.setattr(data_mod, 'read_table', _fake_read_table)
    monkeypatch.setattr(data_mod, 'normalize_feature_table', _fake_normalize_feature_table)


def test_heatmap_all_selected_keeps_unannotated_ids(tmp_path, monkeypatch):
    """all_selected 保留全部入选 ID；未注释行显式标记而不伪造化合物名。"""
    _patch_heatmap_io(monkeypatch)
    _heatmap_inputs(tmp_path)
    result = prepare_scientific_views(
        _heatmap_plan(annotation_scope='all_selected'), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    matrix = pd.read_csv(view['data_files']['annotated_abundance.csv'], dtype=str)
    assert set(matrix['feature_id']) == {'1', '2', '3'}
    annotations = pd.read_csv(
        view['data_files']['feature_annotations.csv'], dtype=str, keep_default_na=False)
    status = dict(zip(annotations['feature_id'], annotations['annotation_status']))
    assert status == {'1': 'annotated', '2': 'unannotated', '3': 'annotated'}
    assert annotations.loc[annotations['feature_id'] == '2', 'compound_name'].iloc[0] == ''
    mapping = pd.read_csv(
        view['data_files']['feature_id_annotation_map.csv'], dtype=str, keep_default_na=False)
    by_id = dict(zip(mapping['feature_id'], mapping.to_dict('records')))
    assert by_id['1']['compound_name'] == 'Compound A'
    assert by_id['2']['annotation_status'] == 'unannotated'
    assert float(by_id['3']['VIP']) == pytest.approx(1.2)
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['annotation_scope'] == 'all_selected'
    assert audit['selected_ids'] == 3
    assert audit['annotated_selected_ids'] == 2
    assert audit['unannotated_selected_ids'] == 1
    assert audit['annotation_file_status'] == 'loaded'


def test_heatmap_default_scope_keeps_annotated_only(tmp_path, monkeypatch):
    """旧计划缺 annotation_scope 时保持 annotated_only 交集语义。"""
    _patch_heatmap_io(monkeypatch)
    _heatmap_inputs(tmp_path)
    result = prepare_scientific_views(_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    matrix = pd.read_csv(view['data_files']['annotated_abundance.csv'], dtype=str)
    assert set(matrix['feature_id']) == {'1', '3'}
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['annotation_scope'] == 'annotated_only'
    assert audit['features'] == 2


def test_heatmap_all_selected_missing_abundance_errors(tmp_path, monkeypatch):
    """all_selected 下选集 ID 在丰度表缺失必须显式报错，不静默丢行。"""
    _patch_heatmap_io(monkeypatch)
    _heatmap_inputs(tmp_path, abundance_ids=('1', '3'))
    result = prepare_scientific_views(
        _heatmap_plan(annotation_scope='all_selected'), tmp_path, tmp_path / 'out', None)
    assert result['errors']
    assert any('入选特征在丰度表缺失' in error['reason'] for error in result['errors'])
    assert not result['plottable']


def test_heatmap_all_selected_without_annotation_file_is_explicit(tmp_path, monkeypatch):
    """无注释文件时 all_selected 不报读取异常为零命中，而是显式标记缺失并全部未注释。"""
    _patch_heatmap_io(monkeypatch)
    pd.DataFrame({'feature_id': ['1', '2'], 'vip': [2.0, 1.5]}).to_csv(
        tmp_path / 'vip_selected_features.csv', index=False)
    pd.DataFrame({'feature_id': ['1', '2'], 'S1': [1.0, 2.0], 'S2': [2.0, 1.0]}).to_csv(
        tmp_path / 'feature_table.csv', index=False)
    result = prepare_scientific_views(
        _heatmap_plan(annotation_scope='all_selected'), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    audit = json.loads(
        (Path(result['plottable'][0]['data_dir']) / 'data_audit.json').read_text())
    assert audit['annotation_file_status'] == 'annotation_file_missing'
    assert audit['unannotated_selected_ids'] == 2


def test_selected_id_heatmap_prepares_and_renders_without_chemical_evidence(tmp_path):
    """真实读表/规范化/视图/渲染链路保留 ID，不从缺注释生成化合物名。"""
    from agent_c.scientific_plots import render_scientific_plot

    pd.DataFrame({'feature_id': ['F1', 'F2'], 'vip': [2.0, 1.5]}).to_csv(
        tmp_path / 'vip_selected_features.csv', index=False)
    pd.DataFrame({'feature_id': ['F1', 'F2'], 'S1': [1., 3.], 'S2': [2., 1.],
                  'S3': [3., 2.]}).to_csv(tmp_path / 'feature_table.csv', index=False)
    config = {'annotation_scope': 'all_selected', 'row_label': 'feature_id'}
    prepared = prepare_scientific_views(
        _heatmap_plan(**config), tmp_path, tmp_path / 'out', None)
    assert prepared['errors'] == []
    view = prepared['plottable'][0]
    annotations = pd.read_csv(view['data_files']['feature_annotations.csv'],
                              dtype=str, keep_default_na=False)
    assert set(annotations['feature_id']) == {'F1', 'F2'}
    assert set(annotations['annotation_status']) == {'unannotated'}
    assert set(annotations['compound_name']) == {''}
    rendered = render_scientific_plot(
        'annotated_heatmap', Path(view['data_dir']), tmp_path / 'id_heatmap.png', config)
    assert (tmp_path / 'id_heatmap.png').is_file()
    assert set(rendered['semantic_audit']['row_labels']) == {'F1', 'F2'}
    assert rendered['semantic_audit']['row_label_mode'] == 'feature_id'


def test_heatmap_annotated_only_still_requires_annotation_file(tmp_path, monkeypatch):
    """annotated_only 缺注释文件仍按旧契约报错，不产生空图。"""
    _patch_heatmap_io(monkeypatch)
    pd.DataFrame({'feature_id': ['1'], 'vip': [2.0]}).to_csv(
        tmp_path / 'vip_selected_features.csv', index=False)
    pd.DataFrame({'feature_id': ['1'], 'S1': [1.0], 'S2': [2.0]}).to_csv(
        tmp_path / 'feature_table.csv', index=False)
    result = prepare_scientific_views(_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert result['errors']
    assert not result['plottable']


def _write_rt_selection(tmp_path, *, with_unit):
    columns = ['feature_id', 'vip', 'rt_med']
    rows = [['1', 2.0, 3.25], ['2', 1.5, 4.5]]
    if with_unit:
        columns.append('rt_unit')
        rows = [row + ['min'] for row in rows]
    pd.DataFrame(rows, columns=columns).to_csv(
        tmp_path / 'vip_selected_features.csv', index=False)
    pd.DataFrame(
        [['1', 'A', 0.9, 'Flavonoids'], ['2', 'B', 0.8, 'Alkaloids']],
        columns=['feature_id', 'match', 'score', 'chemical_class'],
    ).to_csv(tmp_path / 'library_match_1_result.csv', index=False)
    pd.DataFrame({'feature_id': ['1', '2'], 'S1': [1.0, 2.0], 'S2': [2.0, 1.0]}).to_csv(
        tmp_path / 'feature_table.csv', index=False)


def test_heatmap_mapping_uses_rt_med_and_declared_unit(tmp_path, monkeypatch):
    """映射表使用实际 SIMCA 的 rt_med 列，并在有 rt_unit 声明时写出单位。"""
    _patch_heatmap_io(monkeypatch)
    _write_rt_selection(tmp_path, with_unit=True)
    result = prepare_scientific_views(
        _heatmap_plan(annotation_scope='all_selected'), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    mapping = pd.read_csv(
        view['data_files']['feature_id_annotation_map.csv'], dtype=str, keep_default_na=False)
    by_id = dict(zip(mapping['feature_id'], mapping.to_dict('records')))
    assert by_id['1']['rt'] == '3.25'
    assert by_id['1']['rt_unit'] == 'min'
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['rt_column'] == 'rt_med'
    assert audit['rt_unit'] == 'min'


def test_heatmap_mapping_does_not_guess_rt_unit(tmp_path, monkeypatch):
    """无明确单位声明时 rt_unit 留空，不根据数值或列名猜测。"""
    _patch_heatmap_io(monkeypatch)
    _write_rt_selection(tmp_path, with_unit=False)
    result = prepare_scientific_views(
        _heatmap_plan(annotation_scope='all_selected'), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    audit = json.loads(
        (Path(result['plottable'][0]['data_dir']) / 'data_audit.json').read_text())
    assert audit['rt_column'] == 'rt_med'
    assert audit['rt_unit'] == ''


# ─────────────────────────────────────────────────────────────────────────────
# P2/C: 热图丰度来源优先级（统计输入矩阵 > 校正 > 插补 > raw），歧义与坏数据严格拒绝
# ─────────────────────────────────────────────────────────────────────────────

def _write_heatmap_selection(stats, ids=('1', '2')):
    pd.DataFrame({'feature_id': list(ids), 'vip': [2.0, 1.5]}).to_csv(
        stats / 'vip_selected_features.csv', index=False)
    pd.DataFrame(
        [[feature, f'Compound {feature}', 0.9, 'Flavonoids'] for feature in ids],
        columns=['feature_id', 'match', 'score', 'chemical_class'],
    ).to_csv(stats / 'library_match_1_result.csv', index=False)


def _write_abundance_frame(path, s1, s2):
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({'feature_id': ['1', '2'], 'S1': s1, 'S2': s2}).to_csv(path, index=False)


def _plain_heatmap_plan(**hint):
    config = {'annotation_scope': 'all_selected', 'transform': 'none', 'row_scale': 'none'}
    config.update(hint)
    return {'required_visualization': [{
        'figure_id': 'HM', 'plot_type': 'annotated_heatmap', 'plot_config_hint': config}]}


def test_heatmap_prefers_statistical_canonical_input_over_raw_na(tmp_path):
    """raw feature_table 有NA且统计canonical有限时选canonical，ID与数值保持真实。"""
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(stats / '_canonical_inputs' / 'statistical_input_features.csv',
                           [1.0, 2.0], [3.0, 4.0])
    _write_abundance_frame(tmp_path / 'feature_table.csv',
                           [float('nan'), 2.0], [3.0, float('nan')])

    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['abundance_file'].endswith('statistical_input_features.csv')
    matrix = pd.read_csv(view['data_files']['annotated_abundance.csv'])
    matrix['feature_id'] = matrix['feature_id'].astype(str)
    matrix = matrix.set_index('feature_id')
    assert list(matrix.index) == ['1', '2']
    assert matrix.loc['1'].tolist() == [1.0, 3.0]
    assert matrix.loc['2'].tolist() == [2.0, 4.0]


def test_heatmap_selects_legal_knn_imputed_when_no_canonical(tmp_path):
    """无统计输入矩阵时合法KNN插补矩阵优于raw NA表。"""
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(stats / 'feature_table_filtered_imputed.csv', [1.0, 2.0], [3.0, 4.0])
    _write_abundance_frame(tmp_path / 'feature_table.csv',
                           [float('nan'), 2.0], [3.0, float('nan')])

    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    audit = json.loads((Path(view['data_dir']) / 'data_audit.json').read_text())
    assert audit['abundance_file'].endswith('feature_table_filtered_imputed.csv')
    matrix = pd.read_csv(view['data_files']['annotated_abundance.csv'])
    matrix['feature_id'] = matrix['feature_id'].astype(str)
    matrix = matrix.set_index('feature_id')
    assert matrix.loc['2'].tolist() == [2.0, 4.0]


def test_heatmap_explicit_bad_abundance_rejected_not_swapped(tmp_path):
    """显式abundance_file优先；显式坏矩阵报错，不静默换用有限canonical表。"""
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(stats / '_canonical_inputs' / 'statistical_input_features.csv',
                           [1.0, 2.0], [3.0, 4.0])
    _write_abundance_frame(tmp_path / 'bad_abundance.csv',
                           [float('nan'), 2.0], [3.0, float('nan')])

    result = prepare_scientific_views(
        _plain_heatmap_plan(abundance_file='bad_abundance.csv'),
        tmp_path, tmp_path / 'out', None)
    assert result['errors'] and not result['plottable']
    assert any('非有限' in error['reason'] for error in result['errors'])


def test_heatmap_bad_chosen_matrix_does_not_silently_switch(tmp_path):
    """已选canonical含非有限值时直接报错，不换用另一张有限表、不填0。"""
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(stats / '_canonical_inputs' / 'statistical_input_features.csv',
                           [float('nan'), 2.0], [3.0, 4.0])
    _write_abundance_frame(tmp_path / 'feature_table.csv', [1.0, 2.0], [3.0, 4.0])

    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert result['errors'] and not result['plottable']
    assert any('非有限' in error['reason'] for error in result['errors'])


def test_heatmap_ambiguous_abundance_candidates_rejected(tmp_path):
    """同一优先级出现多个候选必须拒绝，不按第一个猜测。"""
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(stats / 'feature_table_filtered_imputed.csv', [1.0, 2.0], [3.0, 4.0])
    _write_abundance_frame(stats / 'missing_value_imputation_missforest_result.csv', [1.0, 2.0], [3.0, 4.0])

    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert result['errors'] and not result['plottable']
    assert any('不唯一' in error['reason'] for error in result['errors'])


def test_heatmap_does_not_guess_between_statistics_runs(tmp_path):
    """多stats运行并存时不猜选集/来源，按图报错。"""
    for name in ('one', 'two'):
        stats = tmp_path / name
        stats.mkdir()
        _write_heatmap_selection(stats)
        _write_abundance_frame(stats / 'statistical_input_features.csv', [1.0, 2.0], [3.0, 4.0])

    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert result['errors'] and not result['plottable']
    assert any('不唯一' in error['reason'] for error in result['errors'])


def test_heatmap_retains_corrected_matrix_priority_over_imputation(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(tmp_path / 'corrected/batch_effect_correction_metnormalizer_result.csv',
                           [10.0, 20.0], [30.0, 40.0])
    _write_abundance_frame(tmp_path / 'knn/feature_table_filtered_imputed.csv',
                           [1.0, 2.0], [3.0, 4.0])
    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    frame = pd.read_csv(view['data_files']['annotated_abundance.csv'])
    assert frame['S1'].tolist() == [10.0, 20.0]
    assert frame['S2'].tolist() == [30.0, 40.0]


def test_heatmap_does_not_guess_imputed_audit_as_abundance(tmp_path):
    stats = tmp_path / 'stats'
    stats.mkdir()
    _write_heatmap_selection(stats)
    _write_abundance_frame(tmp_path / 'knn/feature_table_filtered_imputed.csv',
                           [1.0, 2.0], [3.0, 4.0])
    (tmp_path / 'knn/imputed_audit.csv').write_text('feature_id,reason\n1,\n2,\n')
    result = prepare_scientific_views(_plain_heatmap_plan(), tmp_path, tmp_path / 'out', None)
    assert not result['errors'], result['errors']
    view = result['plottable'][0]
    assert pd.read_csv(view['data_files']['annotated_abundance.csv'])['S1'].tolist() == [1.0, 2.0]
