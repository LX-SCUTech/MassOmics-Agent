"""真差异热图契约：真实联合筛选矩阵 + C 零命中面板。

覆盖两层：

1) step8 `_write_mixomics_differential_table` 必须落盘 ``heatmap_differential_matrix.csv``：
   行=参数化联合筛选命中的 feature_id、列=生物样本、值=log2(x+1)；零命中只写表头，
   不塞假行，也不把 topVIP 当成差异矩阵（既有全量/子集输出保持不变）。

2) agent_c 语义渲染 ``heatmap_vip``：只有同源证据成立的「真零命中」差异矩阵才输出
   可读文字面板；缺文件、坏 schema、证据不一致、普通空 topVIP 仍按错误处理。

R 依赖不在本测试范围；producer 走纯 Python 路径，与 R 官方路径共用同一
`_write_mixomics_differential_table`。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import src.tools.step8_statistical_analysis as s8
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec

EMPTY_MESSAGE = "No features meet the configured selection criteria"


def test_report_narrative_uses_selected_matrix_not_top_vip(tmp_path):
    from agent_c.figure_data_narrative import enrich_figures_data_narrative

    _write_empty_differential_evidence(tmp_path, ["S01", "S02"])
    pd.DataFrame({"S01": [1] * 50, "S02": [2] * 50}).to_csv(tmp_path / "heatmap_top_vip_matrix.csv")
    figures = [{"plot_type": "heatmap_vip", "status": "rendered", "data_dir": str(tmp_path),
                "plot_config_hint": {"source_file": "heatmap_differential_matrix.csv"}}]
    enrich_figures_data_narrative(figures, results_dir=tmp_path)
    narrative = figures[0]["data_narrative"]
    assert narrative["stats"]["n_selected"] == 0
    assert narrative["stats"]["n_samples"] == 2
    assert "heatmap_top_vip_matrix.csv" not in json.dumps(narrative)


def test_web_differential_zero_panel_matches_standalone(tmp_path):
    from web_frontend.backend.semantic_plot_renderer import build_vegalite_spec as web_build

    _write_empty_differential_evidence(tmp_path, ["S01", "S02"])
    config = {"source_file": "heatmap_differential_matrix.csv"}
    standalone = build_vegalite_spec(plot_type="heatmap_vip", data_dir=tmp_path,
                                   metadata_csv=None, plot_config=config)
    web = web_build(plot_type="heatmap_vip", data_dir=tmp_path,
                    metadata_csv=None, plot_config=config)
    assert web["data"]["values"] == standalone["data"]["values"]
    assert EMPTY_MESSAGE in json.dumps(web)


# ===================== 构造 helpers =====================

def _write_inputs(tmp_path: Path, X: np.ndarray, groups: list[str]) -> list[str]:
    """写 feature_table_filtered_imputed.csv + metadata.csv，返回样本列名。"""
    n_feat, n_samp = X.shape
    samples = [f"S{i + 1:02d}" for i in range(n_samp)]
    frame = pd.DataFrame({
        "feature_id": [f"F{i + 1:03d}" for i in range(n_feat)],
        "mz": [100.0 + i for i in range(n_feat)],
        "rt_med": [5.0 + 0.1 * i for i in range(n_feat)],
    })
    for j, sample in enumerate(samples):
        frame[sample] = X[:, j]
    frame.to_csv(tmp_path / "feature_table_filtered_imputed.csv", index=False)
    pd.DataFrame({"Sample": samples, "Group": groups}).to_csv(
        tmp_path / "metadata.csv", index=False
    )
    return samples


def _write_vip(output_dir: Path, vip_values: list[float]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({
        "Feature": [f"F{i + 1:03d}" for i in range(len(vip_values))],
        "VIP": vip_values,
    }).to_csv(output_dir / "vip_scores.csv", index=False)


def _run_producer(tmp_path: Path, out_dir: Path, X, groups, vip_values, vip_threshold=1.2):
    samples = _write_inputs(tmp_path, X, groups)
    _write_vip(out_dir, vip_values)
    s8._write_mixomics_differential_table(
        str(tmp_path), str(tmp_path / "metadata.csv"), str(out_dir),
        vip_threshold, 0.05, 0.05, 0.58, True,
    )
    return samples


def _full_table_columns() -> list[str]:
    return ["feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj",
            "log2fc", "significant"]


def _write_full_table(out_dir: Path, n_rows: int = 3) -> None:
    pd.DataFrame({
        "feature_id": [f"G{i + 1:03d}" for i in range(n_rows)],
        "mz": np.arange(n_rows) + 200.0,
        "rt_med": np.arange(n_rows) + 1.0,
        "vip": np.linspace(0.1, 0.2, n_rows),
        "statistic": np.zeros(n_rows),
        "pvalue": np.linspace(0.4, 0.6, n_rows),
        "padj": np.linspace(0.5, 0.7, n_rows),
        "log2fc": np.zeros(n_rows),
        "significant": [False] * n_rows,
    }).to_csv(out_dir / "differential_feature_table.csv", index=False)


def _write_summary(out_dir: Path, *, selected: int, subset_file: str, name: str) -> None:
    (out_dir / "statistical_analysis_mixomics_summary.txt").write_text(
        "\n".join([
            "mixOmics differential selection summary",
            "n_features: 3",
            "n_samples: 8",
            "n_groups: 3",
            "significance features: 0" if selected == 0 else "significant features: 3",
            f"selected features: {selected}",
            f"subset_file: {subset_file}",
            f"heatmap_matrix_file: {name}",
            f"heatmap_matrix_features: {selected}",
            "heatmap_matrix_samples: 8",
            "heatmap_matrix_transform: log2(x+1)",
            "selection_rule: significant AND finite(vip) AND vip >= 1.2",
        ]) + "\n",
        encoding="utf-8",
    )


def _write_empty_differential_evidence(
    out_dir: Path, samples: list[str], *, mismatch: bool = False
) -> None:
    """同源「真零命中」证据：空矩阵 + 空子集 + 非空全量表 + summary。"""
    subset_name = "statistical_analysis_mixomics_differential.csv"
    pd.DataFrame(columns=samples).rename_axis("feature_id").to_csv(
        out_dir / "heatmap_differential_matrix.csv"
    )
    pd.DataFrame(columns=_full_table_columns()).to_csv(out_dir / subset_name, index=False)
    if mismatch:
        # 列合法但非空 → 与空矩阵矛盾
        pd.DataFrame({column: ["x"] for column in _full_table_columns()}).to_csv(
            out_dir / subset_name, index=False
        )
    _write_full_table(out_dir)
    _write_summary(out_dir, selected=0, subset_file=subset_name, name="heatmap_differential_matrix.csv")


def _build_heatmap(data_dir: Path, source_file: str) -> dict:
    return build_vegalite_spec(
        plot_type="heatmap_vip",
        data_dir=data_dir,
        metadata_csv=None,
        plot_config={"source_file": source_file},
    )


# ===================== 1. producer：真实联合筛选矩阵 =====================

def test_differential_matrix_matches_joint_selection_and_transform(tmp_path):
    """正例：矩阵行=联合筛选 ID、列=生物样本、值=log2(x+1)，索引名 feature_id。"""
    X = np.array([
        [100.0, 102.0, 98.0, 101.0, 10.0, 11.0, 9.0, 10.0],   # F001 强差异
        [10.0, 11.0, 9.0, 10.0, 100.0, 102.0, 98.0, 101.0],   # F002 强差异
        [50.0, 52.0, 49.0, 51.0, 50.0, 51.0, 50.0, 49.0],     # F003 无差异
        [20.0, 21.0, 19.0, 20.0, 20.0, 19.0, 21.0, 20.0],     # F004 无差异
    ])
    groups = ["A"] * 4 + ["B"] * 4
    out = tmp_path / "out"
    samples = _run_producer(tmp_path, out, X, groups, [2.0, 1.5, 0.5, 0.5])

    full = pd.read_csv(out / "differential_feature_table.csv", dtype={"feature_id": str})
    selected_ids = full.loc[full["significant"].astype(bool) & (full["vip"] >= 1.2),
                            "feature_id"].astype(str).tolist()
    assert selected_ids == ["F001", "F002"]  # 只有联合条件命中

    matrix = pd.read_csv(out / "heatmap_differential_matrix.csv", index_col=0)
    assert matrix.index.name == "feature_id"
    assert list(matrix.index.astype(str)) == selected_ids
    assert list(matrix.columns) == samples  # 生物样本列，顺序与统计输入一致
    expected = np.log2(X[[0, 1], :] + 1.0)
    np.testing.assert_allclose(matrix.to_numpy(dtype=float), expected, rtol=1e-12)

    # 既有输出保持：全量表字段契约 + 子集与联合筛选一一对应
    assert list(full.columns) == _full_table_columns()
    subset = pd.read_csv(out / "differential_metabolites.csv", dtype={"Feature": str})
    assert set(subset["Feature"]) == set(selected_ids)
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "heatmap_matrix_file: heatmap_differential_matrix.csv" in summary
    assert "selected features: 2" in summary


def test_differential_matrix_zero_selection_is_header_only(tmp_path):
    """零命中：矩阵只写表头（0 行、样本列仍在），不塞假行；全量统计仍非空。"""
    X = np.array([
        [100.0, 102.0, 98.0, 101.0, 10.0, 11.0, 9.0, 10.0],
        [10.0, 11.0, 9.0, 10.0, 100.0, 102.0, 98.0, 101.0],
        [50.0, 52.0, 49.0, 51.0, 50.0, 51.0, 50.0, 49.0],
    ])
    groups = ["A"] * 4 + ["B"] * 4
    out = tmp_path / "out"
    samples = _run_producer(tmp_path, out, X, groups, [0.5, 0.6, 0.4], vip_threshold=1.2)

    matrix = pd.read_csv(out / "heatmap_differential_matrix.csv", index_col=0)
    assert matrix.empty and len(matrix) == 0
    assert list(matrix.columns) == samples
    assert matrix.index.name == "feature_id"

    full = pd.read_csv(out / "differential_feature_table.csv")
    assert len(full) == 3 and full["pvalue"].notna().all()  # 全量统计非空且有效
    subset = pd.read_csv(out / "differential_metabolites.csv")
    assert len(subset) == 0
    summary = (out / "statistical_analysis_mixomics_summary.txt").read_text(encoding="utf-8")
    assert "selected features: 0" in summary
    assert "heatmap_matrix_features: 0" in summary


def test_differential_matrix_multigroup_zero_selection(tmp_path):
    """多组（5 组）零命中：矩阵只写表头，log2fc 全 NA 的全量表仍在。"""
    rng = np.random.default_rng(7)
    X = rng.lognormal(mean=6.0, sigma=0.2, size=(5, 10))
    groups = ["G1"] * 2 + ["G2"] * 2 + ["G3"] * 2 + ["G4"] * 2 + ["G5"] * 2
    out = tmp_path / "out"
    # VIP 全部低于阈值 → 联合筛选 0；全量 ANOVA 表仍生成
    samples = _run_producer(tmp_path, out, X, groups, [0.1, 0.2, 0.3, 0.4, 0.5], vip_threshold=1.2)

    matrix = pd.read_csv(out / "heatmap_differential_matrix.csv", index_col=0)
    assert matrix.empty and list(matrix.columns) == samples
    full = pd.read_csv(out / "differential_feature_table.csv")
    assert len(full) == 5 and full["log2fc"].isna().all()
    subset = pd.read_csv(out / "statistical_analysis_mixomics_differential.csv")
    assert len(subset) == 0
    assert list(subset.columns) == _full_table_columns()


# ===================== 2. C 渲染：零命中面板与拒绝条件 =====================

def test_renderer_validated_empty_differential_panel(tmp_path):
    """同源证据成立的零命中差异矩阵 → 可读文字面板 + 零计数 + 真实阈值。"""
    samples = ["S01", "S02", "S03", "S04"]
    _write_empty_differential_evidence(tmp_path, samples)
    spec = _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")

    assert spec["layer"][0]["mark"]["type"] == "text"
    labels = [value["label"] for value in spec["data"]["values"]]
    assert any(EMPTY_MESSAGE in label for label in labels)
    assert any("Selected features: 0" in label for label in labels)
    assert all(value["count"] == 0 for value in spec["data"]["values"])
    assert any("vip >= 1.2" in label for label in labels)  # 阈值来自 summary，不臆造
    assert "No features meet the configured selection criteria" in EMPTY_MESSAGE
    json.dumps(spec, allow_nan=False)  # 与 write_semantic_outputs 的导出约束一致


def test_renderer_empty_differential_without_evidence_fails(tmp_path):
    """空差异矩阵但缺 summary（无同源证据）→ 仍失败，不静默出空图/假面板。"""
    samples = ["S01", "S02"]
    pd.DataFrame(columns=samples).rename_axis("feature_id").to_csv(
        tmp_path / "heatmap_differential_matrix.csv"
    )
    with pytest.raises(ValueError, match="summary|零命中|证据"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_empty_differential_mismatch_fails(tmp_path):
    """证据不一致（子集非空）→ 失败，不能把坏情况当合法零命中。"""
    samples = ["S01", "S02"]
    _write_empty_differential_evidence(tmp_path, samples, mismatch=True)
    with pytest.raises(ValueError, match="非空|不一致"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_empty_differential_missing_full_stats_fails(tmp_path):
    """同源 summary 存在但全量统计表缺失 → 失败。"""
    samples = ["S01", "S02"]
    _write_empty_differential_evidence(tmp_path, samples)
    (tmp_path / "differential_feature_table.csv").unlink()
    with pytest.raises(ValueError, match="differential_feature_table|零命中"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_missing_differential_source_fails(tmp_path):
    """缺文件必须失败。"""
    with pytest.raises((FileNotFoundError, ValueError)):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_bad_differential_schema_fails(tmp_path):
    """schema 坏（索引名不是 feature_id）→ 失败。"""
    frame = pd.DataFrame(
        {"S01": [1.0], "S02": [2.0]}, index=pd.Index(["F001"], name="Feature")
    )
    frame.to_csv(tmp_path / "heatmap_differential_matrix.csv")
    with pytest.raises(ValueError, match="feature_id"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_empty_top_vip_still_fails(tmp_path):
    """普通（非差异）热图源为空时仍然失败，不放行。"""
    pd.DataFrame(columns=["S01", "S02"]).to_csv(
        tmp_path / "heatmap_top_vip_matrix.csv"
    )
    with pytest.raises(ValueError, match="no selected features"):
        _build_heatmap(tmp_path, "heatmap_top_vip_matrix.csv")


def test_renderer_nonempty_differential_uses_true_values(tmp_path):
    """非空差异矩阵渲染真实值（不套用零命中面板），并标注 log2(x+1) 变换。"""
    frame = pd.DataFrame(
        {"S01": [1.5, 0.5], "S02": [2.5, 1.5]},
        index=pd.Index(["F001", "F002"], name="feature_id"),
    )
    frame.to_csv(tmp_path / "heatmap_differential_matrix.csv")
    spec = _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")
    assert spec["mark"] == "rect"
    values = spec["data"]["values"]
    assert {(v["feature"], v["sample"]): v["value"] for v in values} == {
        ("F001", "S01"): 1.5, ("F001", "S02"): 2.5,
        ("F002", "S01"): 0.5, ("F002", "S02"): 1.5,
    }
    assert spec["encoding"]["color"]["legend"]["title"] == "log2(x+1)"


def test_loader_preserves_leading_zero_feature_ids(tmp_path):
    """CSV 里 `001`/`002` 必须按字符串读入，不能被 pandas 推断成 1/2。"""
    from agent_c.plotting.volcano_data import load_heatmap_frame

    (tmp_path / "heatmap_differential_matrix.csv").write_text(
        "feature_id,S1,S2\n001,1,2\n002,3,4\n", encoding="utf-8"
    )
    frame = load_heatmap_frame(tmp_path, {"source_file": "heatmap_differential_matrix.csv"})
    assert list(frame.index) == ["001", "002"]
    assert all(isinstance(value, str) for value in frame.index)


def test_renderer_preserves_leading_zero_feature_ids(tmp_path):
    """渲染值里的 feature 必须是原始 ID 字符串，不是数值化后的 '1'/'2'。"""
    pd.DataFrame(
        {"S1": [1.0, 3.0], "S2": [2.0, 4.0]},
        index=pd.Index(["001", "002"], name="feature_id"),
    ).to_csv(tmp_path / "heatmap_differential_matrix.csv")
    spec = _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")
    assert {value["feature"] for value in spec["data"]["values"]} == {"001", "002"}


def test_renderer_fractional_zero_counter_is_rejected(tmp_path):
    """`selected features: 0.5` 不能被 int(float(...)) 取整成合法 0。"""
    samples = ["S01", "S02"]
    _write_empty_differential_evidence(tmp_path, samples)
    summary_path = tmp_path / "statistical_analysis_mixomics_summary.txt"
    summary_path.write_text(
        summary_path.read_text(encoding="utf-8").replace(
            "selected features: 0", "selected features: 0.5"
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="精确非负整数"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_one_column_subset_is_rejected(tmp_path):
    """零命中证据的子集必须带真实统计列，单列垃圾文件不算证据。"""
    samples = ["S01", "S02"]
    _write_empty_differential_evidence(tmp_path, samples)
    pd.DataFrame(columns=["junk"]).to_csv(
        tmp_path / "statistical_analysis_mixomics_differential.csv", index=False
    )
    with pytest.raises(ValueError, match="必要列"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_one_column_full_table_is_rejected(tmp_path):
    """全量统计表也必须带真实 feature+统计列，单列文件不算证据。"""
    samples = ["S01", "S02"]
    _write_empty_differential_evidence(tmp_path, samples)
    pd.DataFrame({"feature_id": ["G001"]}).to_csv(
        tmp_path / "differential_feature_table.csv", index=False
    )
    with pytest.raises(ValueError, match="必要列"):
        _build_heatmap(tmp_path, "heatmap_differential_matrix.csv")


def test_renderer_top_vip_matrix_unchanged(tmp_path):
    """topVIP 热图行为保持：矩形热图、数值原样、默认 Intensity 图例。"""
    frame = pd.DataFrame(
        {"S01": [3.0], "S02": [4.0]}, index=pd.Index(["V001"])
    )
    frame.to_csv(tmp_path / "heatmap_top_vip_matrix.csv")
    spec = _build_heatmap(tmp_path, "heatmap_top_vip_matrix.csv")
    assert spec["mark"] == "rect"
    assert spec["data"]["values"] == [
        {"feature": "V001", "sample": "S01", "value": 3.0},
        {"feature": "V001", "sample": "S02", "value": 4.0},
    ]
    assert spec["encoding"]["color"]["legend"]["title"] == "Intensity"
