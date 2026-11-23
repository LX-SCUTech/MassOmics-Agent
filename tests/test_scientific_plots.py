"""回归测试：通用科研作图渲染器（HCA、注释热图、结构网络、化学类别柱图）。

覆盖 docs/design/scientific-figures-design.md 的数据契约与一次修正要求：
- 四种通用图型通过 render_scientific_plot 输出 PNG/SVG/渲染审计 JSON，返回可序列化结果；
- 真实 scipy linkage 与可见行 dendrogram 对齐；唯一特征热图带 feature_id + name + VIP；
- 正负 z-score 默认发散色且 0 居中；类别柱图按 source 一致着色并对同类多 source 累计；
- 无效/冲突数据显式失败，字符串 ID 保留前导零，Inf 被拒绝，非法聚类方法抛错；
- 空选择集诚实面板，任意组名/标签可用，facts 面向科研读者。
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # 优先常规包导入；若 agent_c 是带副作用的包则退回按文件加载
    from agent_c import scientific_plots  # type: ignore
except Exception:  # pragma: no cover - 仅当包导入不可用时走此分支
    _SPEC = importlib.util.spec_from_file_location("scientific_plots", ROOT / "agent_c" / "scientific_plots.py")
    assert _SPEC is not None and _SPEC.loader is not None
    scientific_plots = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(scientific_plots)


# --------------------------------------------------------------------------- helpers


def _write_csv(path: Path, columns: list[str], rows: list[list[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _assert_result(result: dict[str, Any]) -> None:
    assert isinstance(result, dict)
    assert result["plot_type"] in scientific_plots.SCIENTIFIC_PLOT_TYPES
    for key in ("png", "svg", "render_audit"):
        assert Path(result["outputs"][key]).is_file(), f"missing output {key}"
    assert Path(result["outputs"]["render_audit"]).name.endswith(".render_audit.json")
    assert isinstance(result["facts"], list) and result["facts"]
    assert isinstance(result["limitations"], list)
    assert isinstance(result["semantic_audit"], dict)
    json.dumps(result)  # 必须可序列化（含 numpy 类型/NaN 已被清理）
    json.dumps(result["semantic_audit"])


def _write_hca(root: Path, groups: list[str] | None = None) -> None:
    groups = groups or ["batch_A", "batch_A", "ctrl", "ctrl"]
    samples = [[f"S{i + 1}", groups[i]] for i in range(len(groups))]
    _write_csv(root / "hca_samples.csv", ["Sample", "Group"], samples)
    _write_csv(
        root / "hca_linkage.csv",
        ["left", "right", "distance", "count"],
        [[0, 1, 0.5, 2], [2, 3, 1.0, 2], [4, 5, 1.5, 4]],
    )


def _write_heatmap_files(
    root: Path,
    abundance_columns: list[str],
    abundance_rows: list[list[Any]],
    annotation_rows: list[list[Any]],
    sample_rows: list[list[Any]],
) -> None:
    _write_csv(root / "annotated_abundance.csv", abundance_columns, abundance_rows)
    _write_csv(
        root / "feature_annotations.csv",
        ["feature_id", "compound_name", "VIP", "annotation_source", "candidate_count"],
        annotation_rows,
    )
    _write_csv(root / "sample_annotations.csv", ["Sample", "Group"], sample_rows)


def _write_heatmap(root: Path) -> None:
    _write_heatmap_files(
        root,
        ["feature_id", "S1", "S2", "S3", "S4"],
        [["F1", 1.0, 1.1, 0.9, 1.0], ["F2", 5.0, 5.2, 0.1, 0.2], ["F3", 0.3, 0.2, 4.9, 5.1]],
        [
            ["F1", "Compound A", 2.1, "ms2_match", 1],
            ["F2", "Compound B", 1.5, "ms2_match", 3],
            ["F3", "A very long candidate compound name for clipping check", 1.0, "formula_match", 1],
        ],
        [["S1", "batch_A"], ["S2", "batch_A"], ["S3", "ctrl"], ["S4", "ctrl"]],
    )


def _write_network(root: Path, node_count: int = 4, invalid_edge: bool = False) -> None:
    classes = ["Alkaloids", "Flavonoids", "Terpenoids", "Unknown"]
    nodes = []
    layout = []
    for index in range(node_count):
        node_id = f"N{index + 1}"
        smiles = ["CCO", "c1ccccc1", "CC(=O)O", ""][index % 4]
        nodes.append([node_id, classes[index % len(classes)], "ms2_match", f"Compound {index + 1}", smiles, index])
        layout.append([node_id, float(index), float(index % 3)])
    _write_csv(
        root / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        nodes,
    )
    edges = []
    for index in range(node_count - 1):
        edges.append([f"N{index + 1}", f"N{index + 2}", 0.5 + 0.01 * index])
    if invalid_edge:
        edges.append(["N1", "DOES_NOT_EXIST", 0.9])
    _write_csv(root / "network_edges.csv", ["source", "target", "cosine"], edges)
    _write_csv(root / "network_layout.csv", ["node_id", "x", "y"], layout)


# --------------------------------------------------------------------------- AC-1 / AC-2 per type


def test_chemical_class_bar_source_colors_consistent_and_accumulated(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [
            ["Alkaloids", 5, "ms2_match"],
            ["Alkaloids", 2, "heuristic"],
            ["Flavonoids", 3, "ms2_match"],
            ["Unknown", 2, "unclassified"],
        ],
    )
    result = scientific_plots.render_scientific_plot(
        "chemical_class_bar", tmp_path, tmp_path / "class_bar.png", {}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["counts"]["n_classes"] == 3
    assert audit["counts"]["total_count"] == 12
    assert audit["class_counts"]["Alkaloids"] == 7
    assert audit["class_counts"]["Unknown"] == 2
    assert audit["source_counts"] == {"ms2_match": 8, "heuristic": 2, "unclassified": 2}
    assert audit["class_sources"]["Alkaloids"] == ["ms2_match", "heuristic"]
    assert audit["color_encoding"] == "chemical_class"
    assert audit["unknown_separated"] is True
    assert audit["checks"]["class_colors_match_bars"] is True
    assert any("multiple classification sources" in fact for fact in result["facts"])


@pytest.mark.parametrize("value,expected", [("1.5", "non-integer"), ("inf", "non-integer"), ("-3", "negative")])
def test_chemical_class_bar_rejects_invalid_counts(tmp_path: Path, value: str, expected: str) -> None:
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [["Alkaloids", value, "ms2_match"]],
    )
    with pytest.raises(ValueError, match=expected):
        scientific_plots.render_scientific_plot("chemical_class_bar", tmp_path, tmp_path / "bad.png", {})


def test_hca_dendrogram_consumes_real_linkage(tmp_path: Path) -> None:
    _write_hca(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "hca_dendrogram", tmp_path, tmp_path / "hca.png", {"title": "Sample HCA"}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["counts"]["n_samples"] == 4
    assert audit["counts"]["n_merges"] == 3
    assert sorted(audit["leaf_order"]) == ["S1", "S2", "S3", "S4"]
    assert audit["checks"]["scipy_dendrogram"] is True
    assert audit["checks"]["n_merges_equals_n_minus_1"] is True
    assert audit["linkage_distance_range"] == pytest.approx([0.5, 1.5])


def test_annotated_heatmap_has_row_dendrogram_and_rich_labels(tmp_path: Path) -> None:
    _write_heatmap(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "heatmap.png", {}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["counts"]["n_unique_features"] == 3
    assert audit["counts"]["n_samples"] == 4
    assert audit["counts"]["n_ambiguous_features"] == 1
    assert audit["row_clustering"]["applied"] is True
    assert audit["row_clustering"]["dendrogram_drawn"] is True
    assert audit["row_clustering"]["leaf_order"] == audit["row_order"]
    assert set(audit["row_order"]) == {"F1", "F2", "F3"}
    labels = audit["row_labels"]
    assert len(labels) == 3
    assert all(label.split(" | ", 1)[0] in {"F1", "F2", "F3"} for label in labels)
    assert all("VIP=" in label for label in labels)
    assert any(label.startswith("F2 | Compound B") for label in labels)
    assert "[+2 cand.]" in " ".join(labels)
    assert "no log" in audit["matrix"]["transform"]
    assert audit["matrix"]["diverging"] is False
    assert audit["matrix"]["value_range"] == pytest.approx([0.1, 5.2])


def test_heatmap_uses_diverging_colormap_centered_at_zero(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2", "S3"],
        [["F1", -2.0, 1.0, 0.5], ["F2", 1.5, -1.0, 0.0], ["F3", 0.5, 0.7, -0.5]],
        [
            ["F1", "A", 1.0, "ms2_match", 1],
            ["F2", "B", 1.0, "ms2_match", 1],
            ["F3", "C", 1.0, "ms2_match", 1],
        ],
        [["S1", "g1"], ["S2", "g1"], ["S3", "g2"]],
    )
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "zscore.png", {}
    )
    _assert_result(result)
    matrix = result["semantic_audit"]["matrix"]
    assert matrix["diverging"] is True
    assert matrix["centered_at_zero"] is True
    assert matrix["cmap"] == "RdBu_r"
    assert matrix["vmin"] == pytest.approx(-2.0)
    assert matrix["vmax"] == pytest.approx(2.0)


def test_heatmap_preserves_leading_zero_feature_ids(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["001", 1.0, 2.0], ["002", 3.0, 4.0]],
        [["001", "A", 1.0, "ms2_match", 1], ["002", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S2", "g2"]],
    )
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "zero.png", {}
    )
    _assert_result(result)
    labels = result["semantic_audit"]["row_labels"]
    assert set(result["semantic_audit"]["row_order"]) == {"001", "002"}
    assert any(label.startswith("001 |") for label in labels)


def test_heatmap_illegal_cluster_method_raises(tmp_path: Path) -> None:
    _write_heatmap(tmp_path)
    with pytest.raises(ValueError, match="Unsupported cluster_method"):
        scientific_plots.render_scientific_plot(
            "annotated_heatmap", tmp_path, tmp_path / "bad_cluster.png", {"cluster_method": "nope"}
        )


def test_heatmap_infinite_value_rejected(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", "inf", 1.0], ["F2", 1.0, 2.0]],
        [["F1", "A", 1.0, "ms2_match", 1], ["F2", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S2", "g2"]],
    )
    with pytest.raises(ValueError, match="non-finite"):
        scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "inf.png", {})


def test_heatmap_identical_duplicate_features_de_duplicated(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 2.0], ["F1", 1.0, 2.0], ["F2", 3.0, 4.0]],
        [["F1", "A", 1.0, "ms2_match", 1], ["F2", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S2", "g2"]],
    )
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "dedupe.png", {}
    )
    _assert_result(result)
    assert result["semantic_audit"]["counts"]["n_unique_features"] == 2
    assert any("repeated feature_id" in note for note in result["limitations"])


def test_heatmap_conflicting_duplicate_features_rejected(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 2.0], ["F1", 9.0, 9.0], ["F2", 3.0, 4.0]],
        [["F1", "A", 1.0, "ms2_match", 1], ["F2", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S2", "g2"]],
    )
    with pytest.raises(ValueError, match="conflicting duplicate feature_id"):
        scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "conflict.png", {})


def test_heatmap_conflicting_annotations_rejected(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 2.0], ["F2", 3.0, 4.0]],
        [["F1", "A", 2.0, "ms2_match", 1], ["F1", "Other", 1.0, "formula_match", 1], ["F2", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S2", "g2"]],
    )
    with pytest.raises(ValueError, match="conflicting duplicate feature_id"):
        scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "ann_conflict.png", {})


def test_heatmap_conflicting_samples_rejected(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 2.0], ["F2", 3.0, 4.0]],
        [["F1", "A", 1.0, "ms2_match", 1], ["F2", "B", 1.0, "ms2_match", 1]],
        [["S1", "g1"], ["S1", "g2"], ["S2", "g2"]],
    )
    with pytest.raises(ValueError, match="conflicting duplicate Sample"):
        scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "s_conflict.png", {})


def test_annotated_network_all_nodes_edges_and_structure_correspondence(tmp_path: Path) -> None:
    _write_network(tmp_path, node_count=4)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "network.png", {}
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    assert network["n_nodes"] == 4
    assert network["n_edges"] == 3
    node_ids = {f"N{i + 1}" for i in range(4)}
    if network["rdkit_available"]:
        structures = network["structures"]
        assert structures, "RDKit available but no structure was rendered"
        numbers = [item["number"] for item in structures]
        assert numbers == list(range(1, len(structures) + 1))
        for item in structures:
            assert item["node_id"] in node_ids
            assert item["smiles"]
        assert network["n_structures"] == len(structures)
    else:
        assert network["structures"] == []
        assert any("RDKit" in note for note in result["limitations"])


def test_network_not_truncated_by_feature_count(tmp_path: Path) -> None:
    _write_network(tmp_path, node_count=60)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "network_large.png", {"show_node_labels": False}
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    assert network["n_nodes"] == 60
    assert network["n_edges"] == 59
    assert result["semantic_audit"]["checks"]["all_nodes_drawn"] is True


def test_network_preserves_leading_zero_node_ids(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        [["001", "Alkaloids", "ms2_match", "A", "CCO", 1], ["002", "Flavonoids", "ms2_match", "B", "c1ccccc1", 1]],
    )
    _write_csv(tmp_path / "network_edges.csv", ["source", "target", "cosine"], [["001", "002", 0.7]])
    _write_csv(tmp_path / "network_layout.csv", ["node_id", "x", "y"], [["001", 0.0, 0.0], ["002", 1.0, 1.0]])
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "zero_net.png", {}
    )
    _assert_result(result)
    assert result["semantic_audit"]["network"]["node_ids"] == ["001", "002"]


def test_network_conflicting_duplicate_nodes_rejected(tmp_path: Path) -> None:
    _write_network(tmp_path, node_count=2)
    _write_csv(
        tmp_path / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        [
            ["N1", "Alkaloids", "ms2_match", "A", "CCO", 1],
            ["N1", "Flavonoids", "ms2_match", "A2", "c1ccccc1", 1],
            ["N2", "Terpenoids", "ms2_match", "B", "CC(=O)O", 1],
        ],
    )
    with pytest.raises(ValueError, match="conflicting duplicate feature_id"):
        scientific_plots.render_scientific_plot("annotated_network", tmp_path, tmp_path / "node_conflict.png", {})


def test_network_infinite_layout_rejected(tmp_path: Path) -> None:
    _write_network(tmp_path, node_count=2)
    _write_csv(tmp_path / "network_layout.csv", ["node_id", "x", "y"], [["N1", "inf", 0.0], ["N2", 1.0, 1.0]])
    with pytest.raises(ValueError, match="non-finite"):
        scientific_plots.render_scientific_plot("annotated_network", tmp_path, tmp_path / "layout_inf.png", {})


# --------------------------------------------------------------------------- AC-3 honest empty / arbitrary labels / invalid


@pytest.mark.parametrize(
    "plot_type,setup",
    [
        (
            "hca_dendrogram",
            lambda root: (
                _write_csv(root / "hca_samples.csv", ["Sample", "Group"], []),
                _write_csv(root / "hca_linkage.csv", ["left", "right", "distance", "count"], []),
            ),
        ),
        (
            "annotated_heatmap",
            lambda root: (
                _write_csv(root / "annotated_abundance.csv", ["feature_id", "S1"], []),
                _write_csv(
                    root / "feature_annotations.csv",
                    ["feature_id", "compound_name", "VIP", "annotation_source", "candidate_count"],
                    [],
                ),
                _write_csv(root / "sample_annotations.csv", ["Sample", "Group"], []),
            ),
        ),
        (
            "annotated_network",
            lambda root: (
                _write_csv(
                    root / "network_nodes.csv",
                    ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
                    [],
                ),
                _write_csv(root / "network_edges.csv", ["source", "target", "cosine"], []),
                _write_csv(root / "network_layout.csv", ["node_id", "x", "y"], []),
            ),
        ),
        (
            "chemical_class_bar",
            lambda root: _write_csv(
                root / "chemical_class_counts.csv",
                ["chemical_class", "count", "classification_source"],
                [],
            ),
        ),
    ],
)
def test_empty_selection_renders_honest_panel(tmp_path: Path, plot_type: str, setup) -> None:
    setup(tmp_path)
    result = scientific_plots.render_scientific_plot(plot_type, tmp_path, tmp_path / "empty.png", {})
    _assert_result(result)
    assert result["semantic_audit"]["checks"]["empty_selection"] is True
    assert result["limitations"]


def test_arbitrary_group_names_and_feature_counts(tmp_path: Path) -> None:
    groups = ["Batch-7", "ctrl group", "quant"] * 2
    _write_hca(tmp_path, groups=groups)
    _write_csv(
        tmp_path / "hca_linkage.csv",
        ["left", "right", "distance", "count"],
        [[0, 1, 0.2, 2], [2, 3, 0.3, 2], [4, 5, 0.4, 2], [6, 7, 0.6, 4], [8, 9, 0.9, 6]],
    )
    result = scientific_plots.render_scientific_plot("hca_dendrogram", tmp_path, tmp_path / "arbitrary.png", {})
    _assert_result(result)
    assert result["semantic_audit"]["counts"]["n_samples"] == 6
    assert set(result["semantic_audit"]["groups"]) == set(groups)


def test_heatmap_constant_rows_do_not_crash(tmp_path: Path) -> None:
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 1.0], ["F2", 1.0, 1.0]],
        [["F1", "A", 1.0, "s", 1], ["F2", "B", 1.0, "s", 1]],
        [["S1", "g"], ["S2", "g"]],
    )
    result = scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "const.png", {})
    _assert_result(result)
    assert result["semantic_audit"]["counts"]["n_unique_features"] == 2


def test_unknown_plot_type_fails_visibly(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown scientific plot_type"):
        scientific_plots.render_scientific_plot("does_not_exist", tmp_path, tmp_path / "x.png", {})


def test_invalid_abundance_header_fails_visibly(tmp_path: Path) -> None:
    _write_csv(tmp_path / "annotated_abundance.csv", ["feature", "S1"], [["F1", 1.0]])
    with pytest.raises(ValueError, match="feature_id"):
        scientific_plots.render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "bad.png", {})


def test_invalid_linkage_row_count_fails_visibly(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "hca_samples.csv",
        ["Sample", "Group"],
        [["S1", "a"], ["S2", "a"], ["S3", "b"], ["S4", "b"]],
    )
    _write_csv(tmp_path / "hca_linkage.csv", ["left", "right", "distance", "count"], [[0, 1, 0.5, 2]])
    with pytest.raises(ValueError, match="N-1"):
        scientific_plots.render_scientific_plot("hca_dendrogram", tmp_path, tmp_path / "bad_hca.png", {})


def test_invalid_network_edge_endpoint_fails_visibly(tmp_path: Path) -> None:
    _write_network(tmp_path, node_count=3, invalid_edge=True)
    with pytest.raises(ValueError, match="absent from"):
        scientific_plots.render_scientific_plot("annotated_network", tmp_path, tmp_path / "bad_net.png", {})


def test_missing_required_file_fails_visibly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        scientific_plots.render_scientific_plot("chemical_class_bar", tmp_path, tmp_path / "missing.png", {})


def test_data_audit_facts_are_reader_facing(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [["Alkaloids", 4, "ms2_match"]],
    )
    _write_json(
        tmp_path / "data_audit.json",
        {
            "method": "TIC peak area normalization",
            "transformations": ["log2"],
            "limitations": ["no authentic standards for two features"],
        },
    )
    result = scientific_plots.render_scientific_plot("chemical_class_bar", tmp_path, tmp_path / "audit.png", {})
    _assert_result(result)
    joined = " ".join(result["facts"])
    assert "TIC peak area normalization" in joined
    assert "log2" in joined
    assert not any("keys:" in fact or "data_audit.json" in fact for fact in result["facts"])
    assert any("upstream data preparation limitation" in note for note in result["limitations"])


# --------------------------------------------------------------------------- AC-2 visual layout


def _render_capturing_figure(
    plot_type: str, root: Path, output: Path, config: dict[str, Any]
) -> tuple[dict[str, Any], Any]:
    """渲染后保留真实 figure 以便直接量测 axes/legend 几何（不关闭画布）。"""
    original_close = scientific_plots.plt.close
    scientific_plots.plt.close = lambda *args, **kwargs: None  # type: ignore[assignment]
    try:
        result = scientific_plots.render_scientific_plot(plot_type, root, output, config)
        fig = scientific_plots.plt.gcf()
    finally:
        scientific_plots.plt.close = original_close  # type: ignore[assignment]
    return result, fig


def _axes_by_gid(fig: Any) -> dict[str, Any]:
    return {ax.get_gid(): ax for ax in fig.axes if ax.get_gid()}


def test_heatmap_row_labels_are_right_of_heatmap_and_clear_of_dendrogram(tmp_path: Path) -> None:
    """实测 axes 位置：行标签注释轴在热图右侧，左侧树与热图分区不重叠。"""
    _write_heatmap(tmp_path)
    _, fig = _render_capturing_figure("annotated_heatmap", tmp_path, tmp_path / "layout.png", {})
    try:
        axes = _axes_by_gid(fig)
        assert {"hca_dendrogram", "heatmap", "row_labels", "colorbar"} <= set(axes)
        dendro = axes["hca_dendrogram"].get_position()
        heat = axes["heatmap"].get_position()
        labels = axes["row_labels"].get_position()
        colorbar = axes["colorbar"].get_position()
        # 左边树 | 热图 | 行标签 | colorbar 依次分离，无水平重叠
        assert dendro.x1 <= heat.x0 + 1e-6
        assert heat.x1 <= labels.x0 + 1e-6
        assert labels.x1 <= colorbar.x0 + 1e-6
        # 行标签完全位于树右侧，不可能压住树枝线
        assert labels.x0 >= dendro.x1
        assert heat.width > 0 and labels.width > 0
    finally:
        scientific_plots.plt.close(fig)


def test_heatmap_group_legend_sits_below_x_tick_labels(tmp_path: Path) -> None:
    """实测几何：底部 Group 图例上沿不得高于任一横轴刻度标签下沿。"""
    _write_heatmap(tmp_path)
    _, fig = _render_capturing_figure("annotated_heatmap", tmp_path, tmp_path / "legend.png", {})
    try:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        fig_height = float(fig.bbox.height)
        heat_ax = _axes_by_gid(fig)["heatmap"]
        tick_bottoms = [
            float(tick.get_window_extent(renderer=renderer).y0) / fig_height
            for tick in heat_ax.get_xticklabels()
            if tick.get_text()
        ]
        assert tick_bottoms, "expected rotated sample tick labels"
        assert fig.legends, "expected a Group legend for multiple groups"
        legend_top = float(fig.legends[-1].get_window_extent(renderer=renderer).y1) / fig_height
        assert legend_top <= min(tick_bottoms) + 1e-6
    finally:
        scientific_plots.plt.close(fig)


def test_heatmap_long_row_labels_wrap_without_losing_content(tmp_path: Path) -> None:
    """超长 feature 名称换行保存，换行仅插入换行符，标签文本不丢失内容。"""
    _write_heatmap(tmp_path)
    result, fig = _render_capturing_figure("annotated_heatmap", tmp_path, tmp_path / "wrap.png", {})
    try:
        label_ax = _axes_by_gid(fig)["row_labels"]
        rendered = [text.get_text() for text in label_ax.texts]
        assert rendered
        expected = result["semantic_audit"]["row_labels"]
        # 换行只在词间空格处发生：折叠空白后必须与审计中的完整标签一致，无内容丢失。
        assert sorted(" ".join(text.split()) for text in rendered) == sorted(
            " ".join(label.split()) for label in expected
        )
        assert any("\n" in text for text in rendered), "long label should wrap"
        assert any(
            "A very long candidate compound name for clipping check" in " ".join(text.split())
            for text in rendered
        )
    finally:
        scientific_plots.plt.close(fig)


def test_heatmap_fifteen_samples_layout_keeps_all_regions_visible(tmp_path: Path) -> None:
    """15 个样本 + 2 组时，热图/标签/colorbar/图例四区均有空间且不互相覆盖。"""
    columns = ["feature_id"] + [f"sample_{index:02d}" for index in range(1, 16)]
    rows = [
        ["F1"] + [float(index) for index in range(15)],
        ["F2"] + [float(14 - index) for index in range(15)],
    ]
    annotations = [
        ["F1", "Compound A", 1.0, "ms2_match", 1],
        ["F2", "Compound B", 2.0, "ms2_match", 1],
    ]
    samples = [[f"sample_{index:02d}", "g1" if index <= 8 else "g2"] for index in range(1, 16)]
    _write_heatmap_files(tmp_path, columns, rows, annotations, samples)
    result, fig = _render_capturing_figure(
        "annotated_heatmap", tmp_path, tmp_path / "fifteen.png", {}
    )
    try:
        axes = _axes_by_gid(fig)
        assert axes["heatmap"].get_position().width > 0
        assert axes["row_labels"].get_position().width > 0
        heat_ax = axes["heatmap"]
        assert len([tick for tick in heat_ax.get_xticklabels() if tick.get_text()]) == 15
        assert result["semantic_audit"]["counts"]["n_samples"] == 15
        checks = result["semantic_audit"]["layout"]["checks"]
        assert checks["dendrogram_left_of_heatmap"] is True
        assert checks["row_labels_right_of_heatmap"] is True
        assert checks["colorbar_right_of_row_labels"] is True
        assert checks["group_legend_below_x_tick_labels"] is True
    finally:
        scientific_plots.plt.close(fig)


# --------------------------------------------------------------------------- AC-Q 导出与质量接线


def test_heatmap_exports_editable_svg_and_pdf_with_layout_manifest(tmp_path: Path) -> None:
    """真实渲染同时产出可编辑 SVG/PDF，并记录实际面板几何供核查。"""
    _write_heatmap(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "out" / "heatmap.png", {}
    )
    assert Path(result["outputs"]["png"]).is_file()
    assert Path(result["outputs"]["svg"]).is_file()
    assert Path(result["outputs"]["pdf"]).is_file()

    svg_text = Path(result["outputs"]["svg"]).read_text(encoding="utf-8")
    assert "<text" in svg_text  # svg.fonttype='none' → 文字保持可编辑

    semantic = result["semantic_audit"]
    assert semantic["svg_fonttype"] == "none"
    # Heatmap is the data panel; labels/dendrogram/colorbar are auxiliary axes.
    assert len(semantic["layout_manifest"]["panels"]) == 1
    assert semantic["layout"]["checks"]["row_labels_right_of_heatmap"]
    panel_report = semantic["panel_alignment"]
    assert panel_report["verdict"] in {
        "PASS", "REVIEW REQUIRED", "FIX BEFORE DELIVERY", "NOT APPLICABLE", "NOT AUDITABLE"
    }
    # 质量门如实记录：有 PDF 则 checked，缺依赖则 unverified，绝不凭空 PASS
    assert result["quality"]["status"] in {"checked", "unverified"}
    if result["quality"]["status"] == "checked":
        assert result["quality"]["verdict"] in {
            "PASS", "REVIEW REQUIRED", "FIX BEFORE DELIVERY", "NOT AUDITABLE"
        }


def test_single_panel_reports_not_applicable_not_fake_pass(tmp_path: Path) -> None:
    """单面板图只能记 NOT APPLICABLE，不能伪称多面板 PASS。"""
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    ax.plot([0, 1], [1, 2])
    manifest, report = scientific_plots._panel_alignment_audit(fig, [ax])
    plt.close(fig)
    assert len(manifest["panels"]) == 1
    assert report["verdict"] == "NOT APPLICABLE"


def test_unknown_only_class_bar_reports_honest_counts(tmp_path: Path) -> None:
    """全 Unknown 数据也必须诚实显示计数，而不是空图或编造命名类别。"""
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [["Unknown", 1169, "none"]],
    )
    result = scientific_plots.render_scientific_plot(
        "chemical_class_bar", tmp_path, tmp_path / "unknown.png", {}
    )
    assert result["semantic_audit"]["counts"]["unknown_class_count"] == 1169
    assert any("Unknown" in fact for fact in result["facts"])
    assert any("All 1169" in fact for fact in result["facts"])


# --------------------------------------------------------------------------- P1 heatmap IDs / pagination


def _write_heatmap_matrix(tmp_path: Path, feature_count: int = 5) -> None:
    columns = ["feature_id", "S1", "S2", "S3"]
    rows = []
    annotations = []
    for index in range(1, feature_count + 1):
        rows.append([f"F{index}", -float(index), 0.0, float(index)])
        annotations.append(
            [f"F{index}", f"Compound {index}", float(feature_count - index + 1), "ms2_match", 1]
        )
    samples = [["S1", "g1"], ["S2", "g1"], ["S3", "g2"]]
    _write_heatmap_files(tmp_path, columns, rows, annotations, samples)


def test_heatmap_row_label_feature_id_only(tmp_path: Path) -> None:
    """显式 row_label=feature_id 时图内只保留 ID，名称/VIP 移入映射表。"""
    _write_heatmap(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "id_only.png", {"row_label": "feature_id"}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["row_label_mode"] == "feature_id"
    assert set(audit["row_labels"]) == {"F1", "F2", "F3"}
    assert all("VIP=" not in label for label in audit["row_labels"])
    assert any("feature_id_annotation_map.csv" in fact for fact in result["facts"])


def test_heatmap_new_config_defaults_to_id_labels(tmp_path: Path) -> None:
    """新显式配置（含 annotation_scope）缺 row_label 时默认 ID 标签；旧配置保持富标签。"""
    _write_heatmap(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "new_default.png",
        {"annotation_scope": "all_selected"},
    )
    _assert_result(result)
    assert result["semantic_audit"]["row_label_mode"] == "feature_id"
    assert all("VIP=" not in label for label in result["semantic_audit"]["row_labels"])
    # 旧配置（无新键）保持既有富标签，避免静默改变历史契约
    legacy = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "legacy.png", {}
    )
    assert legacy["semantic_audit"]["row_label_mode"] == "annotated"
    assert all("VIP=" in label for label in legacy["semantic_audit"]["row_labels"])


def test_heatmap_top_n_and_pagination_share_global_order_and_limits(tmp_path: Path) -> None:
    """Top-N 主图与完整分页共用全局行序与色限，分页覆盖全部 ID。"""
    _write_heatmap_matrix(tmp_path, feature_count=5)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "paged.png",
        {"display_top_n": 2, "page_size": 2, "row_label": "feature_id"},
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    pagination = audit["pagination"]
    all_ids = {f"F{index}" for index in range(1, 6)}
    assert pagination["enabled"] is True
    assert pagination["total_selected_rows"] == 5
    assert pagination["main_page_rows"] == 2
    assert set(pagination["main_page_feature_ids"]) == {"F1", "F2"}  # highest VIP first
    assert set(pagination["global_row_order"]) == all_ids
    assert pagination["n_pages"] == 3
    page_ids = [set(page["feature_ids"]) for page in pagination["pages"]]
    assert set().union(*page_ids) == all_ids
    assert all(len(ids) <= 2 for ids in page_ids)
    for page in pagination["pages"]:
        assert Path(page["outputs"]["png"]).is_file()
        assert Path(page["outputs"]["svg"]).is_file()
    # 色限来自完整矩阵（-5..5），不是只含 2 行的主图范围
    assert audit["matrix"]["vmin"] == pytest.approx(-5.0)
    assert audit["matrix"]["vmax"] == pytest.approx(5.0)
    assert pagination["shared_color_limits"]["vmin"] == pytest.approx(-5.0)
    assert pagination["shared_color_limits"]["vmax"] == pytest.approx(5.0)
    # 主图与分页都是子集：不画会误导的截断树，并沿用全局叶序
    assert audit["row_clustering"]["applied"] is True
    assert audit["row_clustering"]["dendrogram_drawn"] is False
    assert set(audit["row_clustering"]["leaf_order"]) == all_ids
    assert any("truncated dendrogram" in note for note in result["limitations"])
    assert result["outputs"]["pages"] == pagination["pages"]
    # Top-N 主图标题与每页标题显式写出显示/总数与页码行数
    assert "Top 2 of 5" in audit["title"]
    assert pagination["main_page_title"] == audit["title"]
    page_titles = [page["title"] for page in pagination["pages"]]
    assert any("page 1/3, 2 rows" in title for title in page_titles)
    assert any("page 3/3, 1 rows" in title for title in page_titles)


def test_heatmap_single_row_with_pagination(tmp_path: Path) -> None:
    """单行选集在 Top-N/分页配置下仍可渲染，不聚类也不编造树。"""
    _write_heatmap_files(
        tmp_path,
        ["feature_id", "S1", "S2"],
        [["F1", 1.0, 2.0]],
        [["F1", "A", 1.0, "ms2_match", 1]],
        [["S1", "g"], ["S2", "g"]],
    )
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "single.png",
        {"display_top_n": 1, "page_size": 1, "row_label": "feature_id"},
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["counts"]["n_unique_features"] == 1
    assert audit["row_clustering"]["applied"] is False
    assert audit["row_clustering"]["dendrogram_drawn"] is False
    assert audit["pagination"]["n_pages"] == 1
    assert audit["pagination"]["pages"][0]["feature_ids"] == ["F1"]


def test_heatmap_sample_group_bar_axis(tmp_path: Path) -> None:
    """顶部组色条作为独立 axes 绘制，保留在最终布局审计的真实几何中。"""
    _write_heatmap(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_heatmap", tmp_path, tmp_path / "group_bar.png",
        {"sample_group_bar": True, "row_label": "feature_id"},
    )
    try:
        axes = _axes_by_gid(fig)
        assert "sample_group_bar" in axes
        audit = result["semantic_audit"]
        assert audit["pagination"]["sample_group_bar"] is True
        assert audit["layout"]["axes"]["sample_group_bar"] is not None
        assert audit["layout"]["checks"]["sample_group_bar_above_heatmap"] is True
        assert audit["layout"]["checks"]["sample_group_bar_within_figure"] is True
    finally:
        scientific_plots.plt.close(fig)


def test_heatmap_unannotated_zero_candidates_not_inflated(tmp_path: Path) -> None:
    """显式未注释行的 candidate_count=0 必须保留，candidate_rows 不得虚增为 1。"""
    _write_csv(tmp_path / "annotated_abundance.csv", ["feature_id", "S1", "S2"],
               [["F1", 1.0, 2.0], ["F2", 3.0, 4.0]])
    _write_csv(
        tmp_path / "feature_annotations.csv",
        ["feature_id", "compound_name", "VIP", "annotation_source", "candidate_count",
         "annotation_status"],
        [["F1", "Compound A", 2.0, "ms2_match", 2, "annotated"],
         ["F2", "", 1.0, "", 0, "unannotated"]],
    )
    _write_csv(tmp_path / "sample_annotations.csv", ["Sample", "Group"],
               [["S1", "g1"], ["S2", "g1"]])
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "zero_cand.png",
        {"row_label": "feature_id", "sample_group_bar": False},
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["annotations"]["candidate_rows"] == 2
    assert audit["counts"]["n_unannotated_features"] == 1
    assert audit["annotations"]["ambiguous_candidate_counts"] == {"F1": 2}


def _write_heatmap_fifteen(tmp_path: Path, row_count: int = 3) -> None:
    columns = ["feature_id"] + [f"sample_{index:02d}" for index in range(1, 16)]
    rows = []
    annotations = []
    for row in range(1, row_count + 1):
        rows.append([f"F{row}"] + [float((index + row) % 7) for index in range(15)])
        annotations.append([f"F{row}", f"Compound {row}", float(row_count - row + 1), "ms2_match", 1])
    samples = [[f"sample_{index:02d}", "g1" if index <= 8 else "g2"] for index in range(1, 16)]
    _write_heatmap_files(tmp_path, columns, rows, annotations, samples)


def test_heatmap_id_only_publication_sizing(tmp_path: Path) -> None:
    """ID-only 版式满足 15 列发表尺寸：ID>=8pt、ID 区 15-20mm、热图主体 105-120mm。"""
    _write_heatmap_fifteen(tmp_path, row_count=3)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "pub.png", {"row_label": "feature_id"}
    )
    _assert_result(result)
    sizing = result["semantic_audit"]["sizing"]
    assert sizing["layout_mode"] == "id"
    assert sizing["label_fontsize_pt"] >= 8
    assert 14.8 <= sizing["label_width_mm"] <= 20.2
    assert 104.5 <= sizing["heat_width_mm"] <= 120.5


def test_heatmap_id_only_compact_three_rows(tmp_path: Path) -> None:
    """3 行 ID-only 面板使用紧凑行高与画幅，不被拉伸为整页；旧版式保持原尺寸。"""
    _write_heatmap(tmp_path)
    compact = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "compact.png", {"row_label": "feature_id"}
    )
    sizing = compact["semantic_audit"]["sizing"]
    assert sizing["layout_mode"] == "id"
    assert 3.5 <= sizing["row_height_mm"] <= 4.5
    assert sizing["figure_height_in"] < 2.5
    legacy = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "legacy_size.png", {}
    )
    legacy_sizing = legacy["semantic_audit"]["sizing"]
    assert legacy_sizing["layout_mode"] == "annotated"
    assert legacy_sizing["label_fontsize_pt"] == 7
    assert legacy_sizing["figure_height_in"] >= 3.0


def test_heatmap_compact_three_rows_uses_in_page_horizontal_colorbar(tmp_path: Path) -> None:
    """3 行 ID 紧凑热图色标改为页内水平放置：无文字越界、无刻度重叠，标签文本不丢。

    用真实导出的 PDF 几何复核；缺 PyMuPDF 时只跳过 PDF 部分，不伪称已验证。
    """
    _write_heatmap_fifteen(tmp_path, row_count=3)
    result, fig = _render_capturing_figure(
        "annotated_heatmap", tmp_path, tmp_path / "compact_cbar.png", {"row_label": "feature_id"}
    )
    sizing = result["semantic_audit"]["sizing"]
    try:
        assert sizing["colorbar_orientation"] == "horizontal"
        assert sizing["colorbar_tick_count"] >= 2
        assert result["semantic_audit"]["layout"]["checks"]["colorbar_below_heatmap"] is True
        assert result["semantic_audit"]["layout"]["checks"]["colorbar_clears_row_labels"] is True
        # 完整变换标签作为水平标签保留，不被截断或改写。
        colorbar_ax = _axes_by_gid(fig)["colorbar"]
        assert colorbar_ax.get_xlabel() == sizing["colorbar_label"]
        assert sizing["colorbar_tick_labels"]
    finally:
        scientific_plots.plt.close(fig)

    quality = result["quality"]
    if quality.get("status") != "checked":
        pytest.skip("PyMuPDF unavailable; rendered PDF collision audit skipped")
    findings = quality["detail"]["findings"]
    assert [f for f in findings if f["kind"] == "text-page-clipping"] == []
    tick_labels = set(sizing["colorbar_tick_labels"])
    tick_overlaps = [
        f
        for f in findings
        if f["kind"] == "text-text"
        and f["text"] in tick_labels
        and f.get("other_text") in tick_labels
    ]
    assert tick_overlaps == []


def test_heatmap_compact_large_page_keeps_vertical_colorbar(tmp_path: Path) -> None:
    """行数足够时保留已验证的竖直色标（行标签右侧），不误改大分页布局。"""
    _write_heatmap_fifteen(tmp_path, row_count=15)
    result = scientific_plots.render_scientific_plot(
        "annotated_heatmap", tmp_path, tmp_path / "tall_cbar.png", {"row_label": "feature_id"}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    assert audit["sizing"]["colorbar_orientation"] == "vertical"
    assert audit["layout"]["checks"]["colorbar_right_of_row_labels"] is True


def test_heatmap_top_n_title_is_rendered(tmp_path: Path) -> None:
    """Top-N 标题不仅记录在 facts，也真实写到图轴标题上。"""
    _write_heatmap_matrix(tmp_path, feature_count=5)
    result, fig = _render_capturing_figure(
        "annotated_heatmap", tmp_path, tmp_path / "top_title.png",
        {"display_top_n": 2, "row_label": "feature_id", "sample_group_bar": False},
    )
    try:
        title = _axes_by_gid(fig)["heatmap"].get_title()
        assert "Top 2 of 5" in title
        assert title == result["semantic_audit"]["title"]
    finally:
        scientific_plots.plt.close(fig)


# --------------------------------------------------------------------------- network focus / class coverage (Fig.4)


def _write_focus_network(root: Path) -> None:
    """A1/A2/A4 annotated, A3 unannotated Unknown; A2 is the highest-degree hub."""
    _write_csv(
        root / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles",
         "degree", "annotation_status", "vip"],
        [
            ["A1", "Alkaloids", "ms2_match", "Alpha", "CCO", 1, "annotated", 1.0],
            ["A2", "Flavonoids", "ms2_match", "Beta", "c1ccccc1", 1, "annotated", 3.0],
            ["A3", "Unknown", "unclassified", "", "", 0, "unannotated", 0.5],
            ["A4", "Terpenoids", "library_match", "Delta", "", 1, "annotated", 2.0],
        ],
    )
    _write_csv(
        root / "network_edges.csv",
        ["source", "target", "cosine"],
        [["A2", "A1", 0.9], ["A2", "A3", 0.8], ["A2", "A4", 0.7], ["A1", "A4", 0.6]],
    )
    _write_csv(
        root / "network_layout.csv",
        ["node_id", "x", "y"],
        [["A1", 0.0, 0.0], ["A2", 1.0, 0.0], ["A3", 2.0, 0.5], ["A4", 0.5, 1.0]],
    )


def test_network_focus_selection_is_deterministic_and_full_data_preserved(tmp_path: Path) -> None:
    """重点节点由真实字段确定，且完整网络节点/边计数不因版面选择改变。"""
    _write_focus_network(tmp_path)
    config = {"focus_metric": "auto", "focus_top_n": 2, "max_structures": 2}
    first = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "focus1.png", config
    )
    _assert_result(first)
    network = first["semantic_audit"]["network"]
    # Full network preserved.
    assert first["semantic_audit"]["counts"]["n_nodes"] == 4
    assert first["semantic_audit"]["counts"]["n_edges"] == 4
    assert network["node_ids"] == ["A1", "A2", "A3", "A4"]
    assert first["semantic_audit"]["checks"]["all_nodes_drawn"] is True
    # A2 (annotated hub) then A4 (annotated, VIP 2 > A1 VIP 1) — deterministic.

    focus = network["focus"]
    assert focus["metric"] == "auto"
    assert focus["mode"] == "ranking"
    assert focus["feature_ids"] == ["A2", "A4"]
    assert [record["focus_rank"] for record in focus["records"]] == [1, 2]
    assert "annotated first" in focus["sort_key"]
    assert first["semantic_audit"]["checks"]["focus_nodes_in_network"] is True

    second = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "focus2.png", config
    )
    assert second["semantic_audit"]["network"]["focus"]["feature_ids"] == focus["feature_ids"]


def test_network_focus_metric_degree_and_vip_are_documented(tmp_path: Path) -> None:
    """degree 与 vip 排序键可核对；vip 使用真实列值。"""
    _write_focus_network(tmp_path)
    by_degree = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "deg.png",
        {"focus_metric": "degree", "focus_top_n": 2},
    )
    network = by_degree["semantic_audit"]["network"]
    assert network["focus"]["feature_ids"] == ["A2", "A1"]
    assert network["focus"]["sort_key"] == "edge degree desc, then feature_id asc"

    by_vip = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "vip.png",
        {"focus_metric": "vip", "focus_top_n": 1},
    )
    vip_focus = by_vip["semantic_audit"]["network"]["focus"]
    assert vip_focus["metric"] == "vip"
    assert vip_focus["vip_column_available"] is True
    assert vip_focus["feature_ids"] == ["A2"]


def test_network_focus_vip_without_column_falls_back_without_fabricating(tmp_path: Path) -> None:
    """缺 vip 列时退回 auto 并记录限制，不编造 VIP。"""
    _write_network(tmp_path, node_count=4)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "vip_missing.png",
        {"focus_metric": "vip", "focus_top_n": 1},
    )
    _assert_result(result)
    focus = result["semantic_audit"]["network"]["focus"]
    assert focus["metric"] == "auto"
    assert focus["vip_column_available"] is False
    assert any("vip" in note.lower() and "falling back" in note for note in result["limitations"])


def test_network_explicit_focus_nodes_order_and_validation(tmp_path: Path) -> None:
    """显式 focus_nodes 保留给定顺序；未知 ID 显式失败。"""
    _write_focus_network(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "explicit.png",
        {"focus_nodes": ["A4", "A1", "A4"]},
    )
    _assert_result(result)
    focus = result["semantic_audit"]["network"]["focus"]
    assert focus["mode"] == "explicit_focus_nodes"
    assert focus["feature_ids"] == ["A4", "A1"]  # duplicate dropped, order preserved
    with pytest.raises(ValueError, match="absent from the network"):
        scientific_plots.render_scientific_plot(
            "annotated_network", tmp_path, tmp_path / "bad_focus.png",
            {"focus_nodes": ["NOPE"]},
        )


def test_network_invalid_focus_metric_and_top_n_rejected(tmp_path: Path) -> None:
    _write_focus_network(tmp_path)
    with pytest.raises(ValueError, match="Unsupported focus_metric"):
        scientific_plots.render_scientific_plot(
            "annotated_network", tmp_path, tmp_path / "bad_metric.png",
            {"focus_metric": "centrality"},
        )
    with pytest.raises(ValueError, match="focus_top_n"):
        scientific_plots.render_scientific_plot(
            "annotated_network", tmp_path, tmp_path / "bad_topn.png",
            {"focus_top_n": -1},
        )


def test_network_structures_only_for_parseable_focus_nodes(tmp_path: Path) -> None:
    """结构只来自重点节点的真实可解析 SMILES；非法 SMILES 只记录限制。"""
    _write_csv(
        tmp_path / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles",
         "degree", "annotation_status", "vip"],
        [
            ["B1", "Alkaloids", "library_match", "Bad", "not_a_smiles@@", 1, "annotated", 5.0],
            ["B2", "Flavonoids", "ms2_match", "Good", "CCO", 1, "annotated", 4.0],
            ["B3", "Unknown", "unclassified", "", "", 0, "unannotated", 0.1],
        ],
    )
    _write_csv(
        tmp_path / "network_edges.csv",
        ["source", "target", "cosine"],
        [["B1", "B2", 0.9], ["B2", "B3", 0.8], ["B1", "B3", 0.7]],
    )
    _write_csv(
        tmp_path / "network_layout.csv",
        ["node_id", "x", "y"],
        [["B1", 0.0, 0.0], ["B2", 1.0, 0.0], ["B3", 0.5, 1.0]],
    )
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "structures.png",
        {"focus_metric": "degree", "focus_top_n": 2, "max_structures": 2},
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    focus_ids = set(network["focus"]["feature_ids"])
    assert focus_ids == {"B1", "B2"}
    assert network["n_structures"] <= 2
    for structure in network["structures"]:
        assert structure["node_id"] in focus_ids  # no structure for non-focus/unknown B3
        assert structure["smiles"]
    assert result["semantic_audit"]["checks"]["structures_from_focus_nodes"] is True
    if network["rdkit_available"]:
        assert all(structure["node_id"] != "B1" for structure in network["structures"])
        assert network["invalid_smiles"] >= 1
        assert any("could not be parsed" in note for note in result["limitations"])
    else:
        assert network["structures"] == []
        assert any("RDKit" in note for note in result["limitations"])


def test_network_class_distribution_panel_keeps_unknown_explicit(tmp_path: Path) -> None:
    """右侧类别覆盖按唯一 feature 计数，Unknown 独立显示且证据分组可核对。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "class_panel.png",
        {"focus_top_n": 0, "show_class_distribution": True},
    )
    try:
        axes = _axes_by_gid(fig)
        assert "class_distribution" in axes
        network = result["semantic_audit"]["network"]
        panel = network["class_distribution"]
        assert panel["unknown_count"] == 1
        assert "Unknown" in panel["displayed_classes"]
        assert panel["classified_count"] == 3
        assert sum(panel["displayed_counts"]) + panel["aggregated_count"] == 4
        assert result["semantic_audit"]["class_counts"]["Unknown"] == 1
        evidence = network["classification_evidence"]
        assert evidence["counts"]["unknown"] == 1
        assert evidence["counts"]["direct"] == 3  # A1/A2 ms2_match, A4 library_match
        assert evidence["counts"]["inferred"] == 0
        assert evidence["counts"]["unlabeled"] == 0
        assert any("Unknown" in fact for fact in result["facts"])
    finally:
        scientific_plots.plt.close(fig)


def test_network_class_panel_can_be_disabled(tmp_path: Path) -> None:
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "no_panel.png",
        {"focus_top_n": 0, "show_class_distribution": False, "max_structures": 0},
    )
    try:
        assert result["semantic_audit"]["network"]["class_distribution"] is None
        assert "class_distribution" not in _axes_by_gid(fig)
    finally:
        scientific_plots.plt.close(fig)


def test_chemical_class_bar_separates_direct_and_inferred_evidence(tmp_path: Path) -> None:
    """覆盖面板区分直接证据、启发式推断、source 未标注与 Unknown 类别。"""
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [
            ["Alkaloids", 5, "ms2_match"],
            ["Alkaloids", 2, "name_heuristic"],
            ["Flavonoids", 3, "classyfire"],
            ["Terpenoids", 4, "external"],
            ["Unknown", 2, "unclassified"],
        ],
    )
    result = scientific_plots.render_scientific_plot(
        "chemical_class_bar", tmp_path, tmp_path / "evidence.png", {}
    )
    _assert_result(result)
    audit = result["semantic_audit"]
    evidence = audit["classification_evidence"]
    assert evidence["counts"] == {"direct": 9, "inferred": 5, "unlabeled": 0, "unknown": 2}
    assert evidence["classified"] == 14
    assert evidence["unknown_class"] == 2
    assert audit["counts"]["classified_count"] == 14
    assert audit["counts"]["unknown_class_count"] == 2
    assert audit["checks"]["unknown_class_separated"] is True
    joined = " ".join(result["facts"])
    assert "display label from classification_source" in joined
    assert "direct=9" in joined


def test_chemical_class_bar_normalizes_lowercase_unknown(tmp_path: Path) -> None:
    """小写 unknown/unclassified 归一为单一 Unknown，不冒充命名类别。"""
    _write_csv(
        tmp_path / "chemical_class_counts.csv",
        ["chemical_class", "count", "classification_source"],
        [["unknown", 3, "none"], ["Alkaloids", 2, "ms2_match"]],
    )
    result = scientific_plots.render_scientific_plot(
        "chemical_class_bar", tmp_path, tmp_path / "normalized.png", {}
    )
    audit = result["semantic_audit"]
    assert audit["counts"]["unknown_class_count"] == 3
    assert audit["class_counts"]["Unknown"] == 3
    assert audit["counts"]["n_classes"] == 2


# --------------------------------------------------------------------------- P2 compact publication network


def test_network_publication_style_compact_panels_and_counts(tmp_path: Path) -> None:
    """publication_style 使用紧凑画布：全量上下文 + 重点邻域 + 整行类别面板，并披露计数。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "pub.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4,
         "show_class_distribution": True},
    )
    try:
        network = result["semantic_audit"]["network"]
        layout = network["publication_layout"]
        assert layout["enabled"] is True
        assert layout["style"] == "compact_publication"
        width, height = layout["figure_size_in"]
        assert 6.0 <= width <= 8.0
        assert 4.5 <= height <= 6.5
        assert fig.get_figwidth() == pytest.approx(width)
        gids = set(_axes_by_gid(fig))
        assert {"network_context", "network_focus", "class_distribution"} <= gids
        counts = layout["counts"]
        assert counts["full_nodes"] == 4
        assert counts["context_nodes"] == counts["full_nodes"]
        assert counts["focus_nodes"] == 3
        assert counts["background_only_nodes"] == 1
        assert counts["focus_nodes"] + counts["background_only_nodes"] == counts["full_nodes"]
        assert result["semantic_audit"]["checks"]["all_nodes_drawn"] is True
        assert result["semantic_audit"]["checks"]["background_only_nodes_disclosed"] is True
        assert result["semantic_audit"]["checks"]["compact_canvas"] is True
        assert network["node_ids"] == ["A1", "A2", "A3", "A4"]
        assert layout["focus_selection"]["feature_ids"][:1] == ["A2"]
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_style_structure_titles_number_and_id(tmp_path: Path) -> None:
    """结构标题固定为 '#n feature_id'，不放大长化合物名，字号 >=7pt。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "pub_struct.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4},
    )
    try:
        network = result["semantic_audit"]["network"]
        if not network["rdkit_available"]:
            pytest.skip("RDKit unavailable; structure titles not rendered")
        structures = network["structures"]
        assert structures
        axes = _axes_by_gid(fig)
        for index, structure in enumerate(structures, start=1):
            axis = axes[f"structure_{index}"]
            title = axis.get_title()
            assert title == f"#{index} {structure['node_id']}"
            assert axis.title.get_fontsize() >= 7
            if structure["compound_name"] and structure["compound_name"] != structure["node_id"]:
                assert structure["compound_name"] not in title
        assert network["publication_layout"]["structure_title_fontsize_pt"] == 7
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_style_writes_focus_csvs(tmp_path: Path) -> None:
    """重点子集与诱导边导出 CSV，可回查被放大/被背景化的节点。"""
    _write_focus_network(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "pub_csv.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4},
    )
    _assert_result(result)
    layout = result["semantic_audit"]["network"]["publication_layout"]
    nodes_csv = Path(result["outputs"]["focus_nodes_csv"])
    edges_csv = Path(result["outputs"]["focus_edges_csv"])
    assert nodes_csv.is_file() and edges_csv.is_file()
    frame = pd.read_csv(nodes_csv, dtype=str)
    assert set(frame["feature_id"]) == set(layout["focus_selection"]["feature_ids"])
    assert {"focus_rank", "degree", "is_annotated", "vip", "chemical_class",
            "has_structure", "structure_number"} <= set(frame.columns)
    edge_frame = pd.read_csv(edges_csv)
    assert len(edge_frame) == layout["counts"]["focus_edges"]
    assert layout["background_only_feature_ids"] == ["A3"]


def test_network_publication_style_focus_edges_induced_and_unknown_kept(tmp_path: Path) -> None:
    """重点邻域只含真实诱导边；Unknown 计数在紧凑版式中不被隐藏。"""
    _write_focus_network(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "pub_edges.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4,
         "show_class_distribution": True},
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    layout = network["publication_layout"]
    focus_set = set(network["focus_feature_ids"])
    assert layout["counts"]["focus_edges"] == 3
    for edge in layout["focus_edges"]:
        assert edge["source"] in focus_set and edge["target"] in focus_set
    assert result["semantic_audit"]["checks"]["focus_edges_are_induced_subgraph"] is True
    assert result["semantic_audit"]["class_counts"]["Unknown"] == 1
    assert network["class_distribution"]["unknown_count"] == 1
    assert "Unknown" in network["class_distribution"]["displayed_classes"]
    assert any("Unknown class count retained" in fact for fact in result["facts"])


def test_network_publication_style_without_class_panel_keeps_unknown_in_audit(tmp_path: Path) -> None:
    """即使关闭类别面板，Unknown 与证据计数仍留在审计与 facts 中。"""
    _write_focus_network(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "pub_noclass.png",
        {"publication_style": True, "focus_top_n": 2, "show_class_distribution": False,
         "max_structures": 2},
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    assert network["class_distribution"] is None
    assert result["semantic_audit"]["counts"]["n_unknown_class"] == 1
    assert network["publication_layout"]["counts"]["unknown_class"] == 1
    assert any("Unknown class count retained" in fact for fact in result["facts"])


def test_network_legacy_default_keeps_large_canvas(tmp_path: Path) -> None:
    """不传 publication_style 时保持旧的大画布与旧 API，不受紧凑版式影响。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "legacy_canvas.png", {}
    )
    try:
        assert result["semantic_audit"]["network"]["publication_layout"]["enabled"] is False
        assert fig.get_figwidth() > 8.0
        assert "publication_layout" not in result["outputs"]
    finally:
        scientific_plots.plt.close(fig)


def _write_skewed_class_network(root: Path, named_count: int, unknown_count: int) -> None:
    """One small named class plus a much larger Unknown class; no parseable SMILES."""
    total = named_count + unknown_count
    nodes = []
    layout = []
    for index in range(total):
        node_id = f"S{index + 1}"
        if index < named_count:
            nodes.append([node_id, "Alkaloids", "ms2_match", f"Compound {index + 1}", "", index])
        else:
            nodes.append([node_id, "Unknown", "unclassified", "", "", 0])
        layout.append([node_id, float(index), float(index % 5)])
    _write_csv(
        root / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        nodes,
    )
    _write_csv(
        root / "network_edges.csv",
        ["source", "target", "cosine"],
        [[f"S{index + 1}", f"S{index + 2}", 0.5] for index in range(total - 1)],
    )
    _write_csv(root / "network_layout.csv", ["node_id", "x", "y"], layout)


def test_network_publication_style_structure_numbers_are_assigned(tmp_path: Path) -> None:
    """publication 分支为每个结构一次性赋 1-based 编号，图内/审计/CSV 一一对应（防 KeyError）。"""
    _write_focus_network(tmp_path)
    result = scientific_plots.render_scientific_plot(
        "annotated_network", tmp_path, tmp_path / "pub_number.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4},
    )
    _assert_result(result)
    network = result["semantic_audit"]["network"]
    layout = network["publication_layout"]
    structures = network["structures"]
    numbers = [item["number"] for item in structures]
    assert numbers == list(range(1, len(structures) + 1))
    assert [item["number"] for item in layout["structure_labels"]] == numbers
    assert [item["feature_id"] for item in layout["structure_labels"]] == [
        item["node_id"] for item in structures
    ]
    focus_csv = Path(result["outputs"]["focus_nodes_csv"])
    assert focus_csv.is_file()
    frame = pd.read_csv(focus_csv, dtype=str, keep_default_na=False)
    mapped = frame[frame["structure_number"].str.strip() != ""]
    assert set(mapped["feature_id"]) == {item["node_id"] for item in structures}
    if structures:
        assert set(mapped["structure_number"]) == {
            str(item["number"]) for item in structures
        }


def test_network_publication_class_panel_does_not_let_unknown_suppress_known(
    tmp_path: Path,
) -> None:
    """巨大 Unknown 不得压平命名类别：拆为显式标注，命名类别保留可读 x 尺度。"""
    _write_skewed_class_network(tmp_path, named_count=4, unknown_count=40)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "skewed.png",
        {"publication_style": True, "focus_top_n": 3, "show_class_distribution": True,
         "max_structures": 0},
    )
    try:
        panel = result["semantic_audit"]["network"]["class_distribution"]
        assert panel["unknown_count"] == 40
        assert panel["unknown_scale_split"] is True
        # Named classes keep their own scale (max known = 4), not the 40-count Unknown bar.
        assert panel["axis_max"] <= 4 * 1.5
        assert "Unknown" in panel["displayed_classes"]
        assert panel["displayed_counts"][-1] == 40
        assert panel["classified_count"] == 4
        class_ax = _axes_by_gid(fig)["class_distribution"]
        assert any("Unknown 40" in text.get_text() for text in class_ax.texts)
        # The class-display split must not alter the full network audit.
        assert result["semantic_audit"]["counts"]["n_nodes"] == 44
        assert result["semantic_audit"]["checks"]["all_nodes_drawn"] is True
        assert result["semantic_audit"]["class_counts"]["Unknown"] == 40
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_class_row_keeps_full_class_names(tmp_path: Path) -> None:
    """显式类别整行面板在轴刻度上保留完整类别名（换行，不丢内容），完整名称也在审计中。"""
    long_class = "Extremely Long Chemical Class Name That Overflows"
    _write_csv(
        tmp_path / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        [
            ["L1", long_class, "ms2_match", "A", "", 1],
            ["L2", "Alkaloids", "ms2_match", "B", "", 1],
        ],
    )
    _write_csv(tmp_path / "network_edges.csv", ["source", "target", "cosine"], [["L1", "L2", 0.6]])
    _write_csv(tmp_path / "network_layout.csv", ["node_id", "x", "y"], [["L1", 0.0, 0.0], ["L2", 1.0, 1.0]])
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "long_label.png",
        {"publication_style": True, "focus_top_n": 2, "max_structures": 0,
         "show_class_distribution": True},
    )
    try:
        panel = result["semantic_audit"]["network"]["class_distribution"]
        assert long_class in panel["displayed_classes"]
        class_ax = _axes_by_gid(fig)["class_distribution"]
        # 换行只在空格处：折叠空白后完整类别名必须逐字保留，无内容丢失。
        shown = " ".join(" ".join(tick.get_text().split()) for tick in class_ax.get_yticklabels())
        assert long_class in shown
        assert result["semantic_audit"]["class_counts"][long_class] == 1
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_omits_class_row_by_default(tmp_path: Path) -> None:
    """不显式开启时出版图不嵌入类别柱条；独立类别图提供完整计数。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "no_cls.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 0},
    )
    try:
        network = result["semantic_audit"]["network"]
        assert "class_distribution" not in _axes_by_gid(fig)
        assert network["class_distribution"] is None
        assert network["publication_layout"]["class_row"] is None
        assert result["semantic_audit"]["counts"]["n_unknown_class"] == 1
        assert any("omitted from the publication figure by default" in fact for fact in result["facts"])
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_class_row_is_separate_full_width(tmp_path: Path) -> None:
    """显式开启类别时使用独立整行（在 network 行下方、宽度接近满幅），不与焦点并排挤压。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "cls_row.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 0,
         "show_class_distribution": True},
    )
    try:
        axes = _axes_by_gid(fig)
        assert {"network_context", "network_focus", "class_distribution"} <= set(axes)
        cls = axes["class_distribution"].get_position()
        context = axes["network_context"].get_position()
        focus = axes["network_focus"].get_position()
        # 类别面板在 network 行下方，且宽度远大于 context/focus 任一列。
        assert cls.y1 <= min(context.y0, focus.y0) + 1e-6
        assert cls.width >= 0.80
        assert cls.width > context.width + focus.width
        assert result["semantic_audit"]["network"]["publication_layout"]["class_row"] == "separate_full_width"
        assert result["semantic_audit"]["checks"]["class_row_is_separate_full_width"] is True
    finally:
        scientific_plots.plt.close(fig)


def _write_dense_coordinate_network(root: Path, node_count: int = 8) -> None:
    """8 个节点原始坐标全部挤在极小范围内（模拟真实拥挤布局），并给出完全图。"""
    classes = ["Alkaloids", "Flavonoids", "Terpenoids", "Unknown"]
    nodes = []
    layout = []
    for index in range(node_count):
        node_id = f"D{index + 1}"
        nodes.append([node_id, classes[index % len(classes)], "ms2_match", "", "", index])
        layout.append([node_id, 0.01 * index, 0.005 * index])
    _write_csv(
        root / "network_nodes.csv",
        ["feature_id", "chemical_class", "classification_source", "compound_name", "smiles", "degree"],
        nodes,
    )
    _write_csv(
        root / "network_edges.csv",
        ["source", "target", "cosine"],
        [[f"D{i + 1}", f"D{j + 1}", 0.5] for i in range(node_count) for j in range(i + 1, node_count)],
    )
    _write_csv(root / "network_layout.csv", ["node_id", "x", "y"], layout)


@pytest.mark.parametrize("show_class", [False, True])
def test_network_publication_focus_circular_layout_avoids_collisions(
    tmp_path: Path, show_class: bool
) -> None:
    """8 节点拥挤坐标下，焦点用确定性圆形布局展开：不重叠、无浮标压边、真实诱导边保留。"""
    _write_dense_coordinate_network(tmp_path, node_count=8)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "dense.png",
        {"publication_style": True, "focus_top_n": 8, "max_structures": 0,
         "show_class_distribution": show_class},
    )
    try:
        network = result["semantic_audit"]["network"]
        layout = network["publication_layout"]
        assert layout["focus_layout"] == "deterministic circular; not chemical distances"
        assert result["semantic_audit"]["checks"]["focus_layout_is_deterministic_circular"] is True
        assert network["n_nodes"] == 8
        assert layout["counts"]["focus_edges"] == 28  # complete induced subgraph
        # 圆形布局：所有焦点节点到圆心距离一致且两两分开。
        positions = layout["focus_positions"]
        assert set(positions) == set(network["focus_feature_ids"])
        radii = [math.hypot(x, y) for x, y in positions.values()]
        assert all(abs(radius - 1.0) <= 1e-3 for radius in radii)
        ids = list(positions)
        min_gap = min(
            math.hypot(positions[ids[i]][0] - positions[ids[j]][0],
                       positions[ids[i]][1] - positions[ids[j]][1])
            for i in range(len(ids)) for j in range(i + 1, len(ids))
        )
        assert min_gap >= 0.7  # 8 evenly spaced points on the unit circle ~0.765 apart

        axes = _axes_by_gid(fig)
        context_ax = axes["network_context"]
        focus_ax = axes["network_focus"]
        # 全量上下文不再叠加 #n 浮标，避免压边。
        assert len(context_ax.texts) == 0
        assert result["semantic_audit"]["checks"]["context_has_no_overlay_callouts"] is True
        if show_class:
            # 类别整行必须在 network 行下方，不能侵入 focus 区。
            cls = axes["class_distribution"].get_position()
            assert cls.y1 <= min(
                context_ax.get_position().y0, focus_ax.get_position().y0
            ) + 1e-6

        # 焦点 ID 标签实测不重叠（真实渲染几何）。
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        texts = [text for text in focus_ax.texts if text.get_text().strip()]
        boxes = [text.get_window_extent(renderer=renderer) for text in texts]
        assert len(boxes) == 8
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                assert not boxes[i].overlaps(boxes[j]), (
                    f"focus labels overlap: {texts[i].get_text()!r} vs "
                    f"{texts[j].get_text()!r}"
                )
    finally:
        scientific_plots.plt.close(fig)


def test_network_publication_focus_label_has_number_once(tmp_path: Path) -> None:
    """在焦点面板里结构编号只在标签内出现一次（无重复黄色 # 浮标 + ID 冲突）。"""
    _write_focus_network(tmp_path)
    result, fig = _render_capturing_figure(
        "annotated_network", tmp_path, tmp_path / "focus_label.png",
        {"publication_style": True, "focus_top_n": 3, "max_structures": 4},
    )
    try:
        network = result["semantic_audit"]["network"]
        if not network["rdkit_available"] or not network["structures"]:
            pytest.skip("RDKit structures unavailable; focus '#number' label not exercised")
        focus_ax = _axes_by_gid(fig)["network_focus"]
        rendered = {text.get_text() for text in focus_ax.texts}
        for structure in network["structures"]:
            if structure["node_id"] in network["focus_feature_ids"]:
                label = f"#{structure['number']} {structure['node_id']}"
                assert label in rendered
                assert all(text.get_text().count("#") <= 1 for text in focus_ax.texts
                           if text.get_text() == label)
        assert result["semantic_audit"]["network"]["publication_layout"]["focus_node_labels"]
    finally:
        scientific_plots.plt.close(fig)


def test_network_class_panel_compact_mode_truncates_long_labels() -> None:
    """compact 类别面板能力保留：超长标签换行至多两行并加省略号，真实计数不变。"""
    long_class = "Extremely Long Chemical Class Name That Overflows"
    fig, ax = scientific_plots.plt.subplots()
    try:
        panel = scientific_plots._draw_network_class_panel(
            ax,
            {long_class: 3, "Alkaloids": 2},
            {},
            5,
            12,
            {"direct": 5, "inferred": 0, "unlabeled": 0, "unknown": 0},
            compact=True,
        )
        assert long_class in panel["truncated_class_labels"]
        shortened = panel["truncated_class_labels"][long_class]
        assert "\u2026" in shortened
        assert len(shortened.split("\n")) <= 2
        assert panel["displayed_counts"] == [3, 2]
        assert panel["unknown_count"] == 0
    finally:
        scientific_plots.plt.close(fig)
