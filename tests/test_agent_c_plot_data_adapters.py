"""Agent C 出图数据适配：火山图源表别名/列名归一、分子网络 chart_type 与布局派生。

覆盖两个真实缺口：
- B 的差异表叫 differential_feature_table.csv（列 log2fc/pvalue/padj/significant），
  volcano 渲染器只认 volcano_results.csv + log2FC/neglog10p，需要别名与列名归一。
- 方案里写的是 chart_type「Molecular Network Graph / 分子网络图」，
  且 B 的旧运行目录不落盘 network_layout.csv，需要 chart_type 别名 + 坐标派生。
"""
import pandas as pd
import pytest

from agent_c.figure_pipeline import match_figures
from agent_c.plan_parser import resolve_plot_type
from agent_c.plotting.plot_edit_registry import (
    plot_data_files_ready,
    resolve_plot_data_file,
)
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec
from agent_c.plotting.volcano_data import (
    load_volcano_frame,
    normalize_volcano_columns,
    prepare_volcano_frame,
)

VOLCANO_CONFIG = {
    "transforms": ["y=-log10(y)"],
    "field_mapping": {"x": "log2FC", "y": "pvalue"},
    "thresholds": {"p": 0.05, "log2fc": 0.58},
}


@pytest.mark.parametrize('plot_type', ['pca', 'plsda'])
def test_render_scores_preserves_explicit_metadata_filename(tmp_path, monkeypatch, plot_type):
    import sys
    from PIL import Image
    from agent_c.figure_pipeline import _color_keys_for_job, render_jobs

    # Exercise the supported matplotlib exporter without any existing PNG to copy.
    monkeypatch.setitem(sys.modules, 'vl_convert', None)
    pd.DataFrame({'Sample': ['A1', 'A2', 'B1', 'B2'],
                  'PC1': [1., 2., -1., -2.], 'PC2': [2., 1., -2., -1.]}).to_csv(
        tmp_path / f'{plot_type}_scores.csv', index=False)
    metadata = tmp_path / 'DY_project_metadata.csv'
    pd.DataFrame({'Sample': ['A1', 'A2', 'B1', 'B2'],
                  'Group': ['A', 'A', 'B', 'B']}).to_csv(metadata, index=False)
    assert _color_keys_for_job(plot_type, tmp_path, metadata) == ['A', 'B']
    result = render_jobs([{'figure_id': 'Figure 1', 'plot_type': plot_type,
                          'status': 'ready', 'data_dir': str(tmp_path)}],
                        output_dir=tmp_path / 'out', metadata_csv=metadata,
                        use_literature=False, enable_quality_gates=False)[0]
    assert result['status'] == 'rendered', result.get('missing_reason')
    assert not result.get('missing_reason')
    with Image.open(result['png']) as image:
        image.load()
        assert min(image.size) > 0


def _differential_table(path, log2fc=(1.2, -1.4, 0.1)):
    """B 侧差异表：列名与 mixOmics 实测一致（小写 log2fc）。"""
    pd.DataFrame({
        "feature_id": ["FT00001", "FT00002", "FT00003"],
        "mz": [103.05, 119.05, 121.03],
        "rt_med": [79.68, 258.37, 184.14],
        "vip": [1.30, 1.40, 1.80],
        "statistic": [222.5, 20.9, 55.4],
        "pvalue": [1.0e-9, 7.5e-5, 8.6e-7],
        "padj": [9.3e-9, 3.4e-4, 4.8e-6],
        "log2fc": list(log2fc),
        "significant": [True, True, False],
    }).to_csv(path, index=False)
    return path


# ──────────────────────────────────────────────
# A. volcano 消费真实统计表
# ──────────────────────────────────────────────

def test_volcano_resolves_differential_feature_table(tmp_path):
    """volcano 的 data_files 走别名解析到 differential_feature_table.csv。"""
    _differential_table(tmp_path / "differential_feature_table.csv")
    resolved = resolve_plot_data_file(tmp_path, "volcano_results.csv")
    assert resolved is not None
    assert resolved.name == "differential_feature_table.csv"
    assert plot_data_files_ready(tmp_path, ("volcano_results.csv",))


def test_volcano_prefers_canonical_file_when_both_exist(tmp_path):
    """同目录同时存在规范文件时仍取 volcano_results.csv（别名只做兜底）。"""
    _differential_table(tmp_path / "differential_feature_table.csv")
    pd.DataFrame({"log2FC": [1.0], "pvalue": [0.01], "neglog10p": [2.0]}).to_csv(
        tmp_path / "volcano_results.csv", index=False,
    )
    assert resolve_plot_data_file(tmp_path, "volcano_results.csv").name == "volcano_results.csv"


def test_volcano_column_aliases_feed_renderer(tmp_path):
    """小写 log2fc / significant 显式映射成渲染器列名，数值逐行不变。"""
    path = _differential_table(tmp_path / "differential_feature_table.csv")
    source = pd.read_csv(path)
    frame = normalize_volcano_columns(source)
    assert list(frame["log2FC"]) == list(source["log2fc"])
    assert list(frame["Significant"]) == list(source["significant"])

    out, y_title, _line_cutoff, fc_cut = load_volcano_frame(tmp_path, VOLCANO_CONFIG)
    assert len(out) == 3
    assert y_title == "-log10(p-value)"
    assert fc_cut == 0.58
    assert set(out["_status"]) == {"Upregulated", "Downregulated", "Not significant"}
    assert out["_status"].tolist() == ["Upregulated", "Downregulated", "Not significant"]


def test_volcano_rejects_all_empty_effect_size(tmp_path):
    """log2fc 全空（多组设计）时明确报错，不静默产出空图。"""
    _differential_table(tmp_path / "differential_feature_table.csv", log2fc=(None, None, None))
    with pytest.raises(ValueError) as excinfo:
        load_volcano_frame(tmp_path, VOLCANO_CONFIG)
    message = str(excinfo.value)
    assert "无可绘制数据点" in message
    assert "log2FC 有效值 0/3" in message
    assert "pvalue 有效值 3/3" in message


def test_volcano_missing_everything_reports_alias_contract(tmp_path):
    """两个文件名都没有时，报错点名可选文件名而不是渲染崩溃。"""
    with pytest.raises(ValueError) as excinfo:
        load_volcano_frame(tmp_path, VOLCANO_CONFIG)
    assert "differential_feature_table.csv" in str(excinfo.value)


def test_volcano_series_with_single_finite_row_still_plots():
    """部分行有 log2FC 时保留有效行（只是过滤，不整表丢弃）。"""
    frame = pd.DataFrame({
        "log2fc": [1.2, None, None],
        "pvalue": [1e-4, 0.5, 0.2],
        "padj": [1e-3, 0.6, 0.3],
    })
    out, _y_title, _line_cutoff, _fc_cut = prepare_volcano_frame(
        normalize_volcano_columns(frame), VOLCANO_CONFIG,
    )
    assert len(out) == 1
    assert out["_x"].tolist() == [1.2]


def test_plan_figure_skips_explicitly_when_several_candidates(tmp_path):
    """同一图型有多处候选目录时明确跳过并写明原因，不静默挑一个。"""
    plan = {"required_visualization": [
        {"figure_id": "Figure 4", "plot_type": "volcano", "title": "火山图", "source_step": 5},
    ]}
    inventory = {"plottable": [
        {"plot_type": "volcano", "stem": "volcano_plot", "data_dir": str(tmp_path / "mixOmics" / "结果"),
         "data_files": {}, "existing_png": None},
        {"plot_type": "volcano", "stem": "volcano_plot", "data_dir": str(tmp_path / "extract" / "结果"),
         "data_files": {}, "existing_png": None},
    ]}
    jobs = match_figures(plan, inventory, figure_mode="plan")
    assert len(jobs) == 1
    assert jobs[0]["status"] == "missing_data"
    assert "2 处候选数据" in jobs[0]["missing_reason"]
    assert "无法唯一确定" in jobs[0]["missing_reason"]

    inventory["plottable"] = inventory["plottable"][:1]
    unique = match_figures(plan, inventory, figure_mode="plan")
    assert unique[0]["status"] == "ready"
    assert unique[0]["data_dir"] == str(tmp_path / "mixOmics" / "结果")


# ──────────────────────────────────────────────
# B. 分子网络 chart_type 与布局
# ──────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "Molecular Network Graph",
    "molecular network graph",
    "Molecular Networking Graph",
    "network graph",
    "分子网络图 (FBMN)",
    "分子网络",
])
def test_molecular_network_chart_type_maps_to_topology(text):
    assert resolve_plot_type(text) == "network_topology"


@pytest.mark.parametrize("text,expected", [
    ("network topology", "network_topology"),
    ("网络拓扑", "network_topology"),
    ("topology", "network_topology"),
    ("mass2motif network", "mass2motif_network"),
    ("motif network", "mass2motif_network"),
    ("fbmn", "fbmn_group_intensity"),
    ("Volcano plot", "volcano"),
    ("PCA scores plot", "pca"),
    ("Family Size Distribution", "family_size"),
    ("Cosine Similarity Distribution", "cosine_hist"),
])
def test_existing_plot_type_mappings_unchanged(text, expected):
    """新别名不得抢走既有映射（按别名长度倒序匹配）。"""
    assert resolve_plot_type(text) == expected


def _fbmn_dir(tmp_path):
    """真实 FBMN 产物结构：节点表 + 边表 + 家族表，但没有 network_layout.csv。"""
    pd.DataFrame({
        "feature_id": ["FT00001", "FT00002", "FT00003"],
        "precursor_mz": [103.05, 119.05, 121.03],
        "rt": [79.68, 258.37, 184.14],
        "charge": ["1+", "1+", "1+"],
        "num_peaks": [10, 8, 9],
        "degree": [1, 1, 0],
        "molecular_family": ["MF_0001", "MF_0001", "MF_0002"],
    }).to_csv(tmp_path / "fbmn_nodes.csv", index=False)
    pd.DataFrame({
        "source": ["FT00001"], "target": ["FT00002"], "cosine": [0.91],
        "matched_peaks": [8], "precursor_delta_ppm": [3.2],
        "pearson_r": [0.4], "precursor_delta_da": [0.001],
    }).to_csv(tmp_path / "fbmn_edges.csv", index=False)
    return tmp_path


def test_network_layout_ready_from_node_table_alias(tmp_path):
    """没有 network_layout.csv 时，节点表别名让 network_topology 可出图。"""
    data_dir = _fbmn_dir(tmp_path)
    assert plot_data_files_ready(data_dir, ("network_layout.csv",))
    assert resolve_plot_data_file(data_dir, "network_layout.csv").name == "fbmn_nodes.csv"


def test_network_topology_derives_layout_when_missing(tmp_path):
    """缺坐标表时从节点/边表现算确定性 spring 布局，节点数一致且可复现。"""
    data_dir = _fbmn_dir(tmp_path)
    spec = build_vegalite_spec(
        plot_type="network_topology", data_dir=data_dir,
        metadata_csv=None, plot_config={"title": "Topology", "color_by": "family"},
    )
    again = build_vegalite_spec(
        plot_type="network_topology", data_dir=data_dir,
        metadata_csv=None, plot_config={"title": "Topology", "color_by": "family"},
    )
    nodes = spec["layer"][-1]["data"]["values"]
    assert len(nodes) == 3
    assert {n["node_id"] for n in nodes} == {"FT00001", "FT00002", "FT00003"}
    assert all(isinstance(n["x"], float) and isinstance(n["y"], float) for n in nodes)
    assert nodes == again["layer"][-1]["data"]["values"]  # seed 固定 → 布局可复现
    assert any(layer["mark"]["type"] == "rule" for layer in spec["layer"])  # 边层存在


def test_network_topology_prefers_persisted_layout(tmp_path):
    """B 落盘 network_layout.csv 时直接用其坐标，不再现算。"""
    data_dir = _fbmn_dir(tmp_path)
    pd.DataFrame({
        "node_id": ["FT00001", "FT00002", "FT00003"],
        "x": [0.0, 1.0, 2.0],
        "y": [0.0, 0.5, 1.5],
    }).to_csv(data_dir / "network_layout.csv", index=False)
    spec = build_vegalite_spec(
        plot_type="network_topology", data_dir=data_dir,
        metadata_csv=None, plot_config={"title": "Topology", "color_by": "family"},
    )
    nodes = spec["layer"][-1]["data"]["values"]
    assert sorted((n["node_id"], n["x"], n["y"]) for n in nodes) == [
        ("FT00001", 0.0, 0.0), ("FT00002", 1.0, 0.5), ("FT00003", 2.0, 1.5),
    ]


def test_plsda_colors_analysis_groups_while_pca_keeps_original_grades(tmp_path):
    from agent_c.plotting.plot_renderer import load_scores_and_groups
    from agent_c.figure_pipeline import _color_keys_for_job
    metadata = tmp_path/'metadata.csv'
    pd.DataFrame({'Sample':['S1','S2','S3','S4'], 'Group':['DY-1','DY-2','DY-3','DY-3']}).to_csv(metadata,index=False)
    before = metadata.read_bytes()
    (tmp_path/'_canonical_inputs').mkdir()
    pd.DataFrame({'Group':['DY-1','DY-2','DY-3'], 'AnalysisGroup':['G4','G4','G2']}).to_csv(
        tmp_path/'_canonical_inputs/statistical_input_group_map.csv',index=False)
    scores = pd.DataFrame({'PC1':[1,2,3,4], 'PC2':[4,3,2,1]},index=['S1','S2','S3','S4'])
    scores.to_csv(tmp_path/'plsda_scores.csv')
    scores.to_csv(tmp_path/'pca_scores.csv')
    config={}
    assert load_scores_and_groups(tmp_path/'plsda_scores.csv',metadata,plot_config=config)[1]==['G4','G4','G2','G2']
    assert config['color_by']=='AnalysisGroup'
    assert load_scores_and_groups(tmp_path/'plsda_scores.csv',metadata,plot_config=config)[1]==['G4','G4','G2','G2']
    assert _color_keys_for_job('plsda',tmp_path,metadata)==['G4','G2']
    assert load_scores_and_groups(tmp_path/'pca_scores.csv',metadata)[1]==['DY-1','DY-2','DY-3','DY-3']
    assert load_scores_and_groups(tmp_path/'plsda_scores.csv',metadata,plot_config={'color_by':'OriginalGroup'})[1]==['DY-1','DY-2','DY-3','DY-3']
    assert metadata.read_bytes()==before


def test_ropls_embedded_analysis_groups_do_not_become_numeric_axes(tmp_path):
    from agent_c.plotting.plot_renderer import load_scores_and_groups
    meta = tmp_path/'metadata.csv'
    meta.write_text('Sample,Group\nS1,DY-1\nS2,DY-2\n')
    pls = tmp_path/'plsda_scores.csv'
    pls.write_text('Sample,Group,OriginalGroup,Role,comp1,comp2\nS1,Group4,DY-1,sample,1,2\nS2,Group4,DY-2,sample,3,4\n')
    scores, groups, samples, axes = load_scores_and_groups(pls, meta)
    assert groups == ['Group4', 'Group4']
    assert axes == ['comp1','comp2'] and scores.shape == (2, 2)
    assert samples == ['S1', 'S2']
    pca = tmp_path/'pca_scores.csv'
    pca.write_text(pls.read_text().replace('comp1,comp2','PC1,PC2'))
    assert load_scores_and_groups(pca, meta)[1] == ['DY-1','DY-2']
    assert load_scores_and_groups(pls, meta, plot_config={'color_by':'OriginalGroup'})[1] == ['DY-1','DY-2']


def test_score_axes_use_real_small_percent_explained_variance(tmp_path):
    """真实 pca_explained_variance.csv（0.5%）按列名单位为百分数，不做 >1.5 猜测。"""
    from agent_c.plotting.plot_renderer import load_scores_and_groups

    meta = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    pd.DataFrame({"PC1": [1.0, 2.0], "PC2": [2.0, 1.0]}, index=["S1", "S2"]).to_csv(
        tmp_path / "pca_scores.csv"
    )
    pd.DataFrame(
        {"component": ["PC1", "PC2"], "explained_variance_percent": [0.5, 0.4]}
    ).to_csv(tmp_path / "pca_explained_variance.csv", index=False)
    _, _, _, axes = load_scores_and_groups(tmp_path / "pca_scores.csv", meta)
    assert axes == ["PC1 (0.50%)", "PC2 (0.40%)"]


def test_semantic_group_color_survives_row_reorder_and_user_palette(tmp_path):
    """行重排不改色；用户 palette 优先；缺省时同一语义组跨图同色。"""
    from agent_c.plotting.plot_renderer import _group_color

    assert _group_color({}, "Group2", 0) == _group_color({}, "Group2", 5)
    assert _group_color({"Group2": "#ABCDEF"}, "Group2", 0) == "#ABCDEF"
