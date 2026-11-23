"""step12 分子网络三工具（FBMN / MS2LDA / MolNetEnhancer）单元测试。

由三个子 Agent 分别交付、主 Agent 统一合并（import 已指向正式 src 模块）：
- FBMN: 13 用例（MUTUAL TopK / max_connected_size / PIMT / 前体窗口 /
  min_fragment_intensity / 签名向后兼容 / 输出契约）
- MS2LDA: 19 用例（中性丢失特征 / 最小峰数过滤 / 强度过滤 / 注释 /
  签名向后兼容 / 输出字段）
- MolNetEnhancer: 17 用例（层级字段 / SMILES 后备 / 注释传播 /
  MS2LDA 集成 / ID 桥接 / 签名向后兼容）
出处/temporary_script/step12_improve/ 各 *_unit_tests.py（官方依据见
对应 *_plan.md）。
"""
import inspect
import os
import sys
import tempfile
import traceback

import networkx as nx
import numpy as np
import pandas as pd
import pytest

# 确保能 import 到 fbmn_impl（本目录）与 src.tools._shared（仓库根）
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
_REPO = os.path.join(_THIS_DIR, "..", "..")
if os.path.isdir(os.path.join(_REPO, "src", "tools")) and _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from src.tools._shared import _parse_mgf  # noqa: E402
from src.tools.step12_molecular_networking import (  # noqa: E402
    _apply_precursor_window_filter,
    _apply_topk,
    _classify_compound,
    _compute_layout_positions,
    _enforce_max_connected_size,
    _filter_edges_by_precursor_tol,
    molecular_networking_fbmn_impl,
)

# ──────────────────────────────────────────────
# 合成数据构造
# ──────────────────────────────────────────────

def _libspectrum(fid, precursor, peaks, rt=100.0):
    """构造 _parse_mgf 输出形状的谱图 dict（sqrt+L2 预处理后）。"""
    peaks = [(float(mz), float(i)) for mz, i in peaks if mz > 0 and i > 0]
    mz = np.array([p[0] for p in peaks])
    inten = np.sqrt(np.maximum(np.array([p[1] for p in peaks]), 0.0))
    norm = np.linalg.norm(inten)
    if norm > 0:
        inten = inten / norm
    return {
        "feature_id": fid,
        "precursor_mz": float(precursor),
        "rt": rt,
        "charge": "1+",
        "mz_array": mz,
        "intensity_array": inten,
    }


def _write_mgf(peaksets, path):
    """peaksets: [(fid, precursor, [(mz,int),...]), ...] → 写出 MGF 文件。"""
    with open(path, "w") as f:
        for fid, precursor, peaks in peaksets:
            f.write("BEGIN IONS\n")
            f.write(f"TITLE={fid}\n")
            f.write(f"PEPMASS={precursor}\n")
            f.write("RTINSECONDS=100.0\n")
            f.write("CHARGE=1+\n")
            for mz, i in peaks:
                f.write(f"{mz} {i}\n")
            f.write("END IONS\n")


def _write_feature_table(path, n_samples=6):
    """4 特征 × n_samples 定量表（feature_id, mz, rt_med, S1..Sn）。"""
    rows = [
        # fid,  mz,     rt,    强度轮廓
        ("F1", 300.0, 100.0, [10000, 8000, 12000, 5000, 6000, 7000]),
        ("F2", 300.0, 100.5, [9000, 7000, 11000, 5400, 6100, 7100]),
        ("F3", 300.0, 102.0, [2000, 2500, 2100, 2200, 2300, 2400]),
        ("F4", 300.0, 99.8,  [8800, 6900, 10800, 5300, 6000, 7000]),
    ]
    cols = ["feature_id", "mz", "rt_med"] + [f"S{i}" for i in range(1, n_samples + 1)]
    df = pd.DataFrame(
        [list(r[:3]) + list(r[3]) for r in rows], columns=cols
    )
    df.to_csv(path, index=False)


def _tiny_dataset(tmpdir):
    """构造 4 谱 MGF + 特征表，返回 (mgf_path, feat_path)。"""
    mgf = os.path.join(tmpdir, "tiny.mgf")
    feat = os.path.join(tmpdir, "features.csv")
    peaksets = [
        ("F1", 300.0, [(100.0, 1000), (150.0, 500), (200.0, 300), (280.0, 100)]),
        ("F2", 300.0, [(100.0, 900), (150.0, 450), (200.0, 320), (280.0, 90), (250.0, 60)]),
        ("F3", 300.0, [(120.0, 800), (160.0, 400), (220.0, 200)]),
        ("F4", 300.0, [(100.0, 950), (150.0, 480), (200.0, 310), (280.0, 95)]),
    ]
    _write_mgf(peaksets, mgf)
    _write_feature_table(feat)
    return mgf, feat


def test_fbmn_retains_only_quantified_spectra_and_biological_groups(tmp_path, monkeypatch):
    monkeypatch.setattr("src.tools.step12_molecular_networking.generate_network_figures", lambda **kwargs: None)
    mgf, feat = _tiny_dataset(str(tmp_path))
    pd.read_csv(feat).iloc[:2].to_csv(feat, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({
        "Sample": ["S1.raw", "S2.raw", "S3.raw", "S4.raw", "S5.raw", "S6.raw", "absent.raw"],
        "Group": ["A", "A", "B", "B", "QC", "QC", "Blank"],
        "SampleType": ["sample", "sample", "sample", "sample", "qc", "qc", "blank"],
    }).to_csv(metadata, index=False)
    out = tmp_path / "out"
    molecular_networking_fbmn_impl(mgf, feat, str(out), metadata_csv=str(metadata))
    nodes = pd.read_csv(out / "fbmn_nodes.csv")
    assert set(nodes.feature_id) == {"F1", "F2"}
    assert "mean_QC" not in nodes and "mean_Blank" not in nodes
    assert nodes.loc[nodes.feature_id == "F1", "mean_A"].iloc[0] == 9000
    assert nodes.log2FC.notna().all()
    summary = (out / "fbmn_summary.txt").read_text()
    assert "MGF 输入谱图: 4" in summary
    assert "缺少定量记录而排除: 2" in summary


def test_fbmn_disjoint_spectra_and_quantification_rejected(tmp_path):
    mgf, feat = _tiny_dataset(str(tmp_path))
    table = pd.read_csv(feat)
    table.feature_id = ["other_" + fid for fid in table.feature_id]
    table.to_csv(feat, index=False)
    with pytest.raises(ValueError, match="无交集"):
        molecular_networking_fbmn_impl(mgf, feat, str(tmp_path / "out"))


# ──────────────────────────────────────────────
# 1. MUTUAL TopK 语义
# ──────────────────────────────────────────────

def test_topk_mutual_vs_or():
    """官方 MUTUAL（AND）vs 旧实现 or（OR）的确定性区分。"""
    df = pd.DataFrame({
        "source": ["A", "A", "B"],
        "target": ["B", "C", "C"],
        "cosine": [0.90, 0.85, 0.50],
    })
    # top_k=1: A-B(0.9) 是 A/B 各自 Top1；A-C(0.85) 是 C 的 Top1 但 A 侧 rank2；
    #          B-C(0.5) 两侧均非 Top1。
    mutual = _apply_topk(df, top_k=1, mode="mutual")
    or_mode = _apply_topk(df, top_k=1, mode="or")
    # MUTUAL：A-C 的 A 侧 rank2 → 丢弃；B-C 的 C 侧 rank2 → 丢弃
    assert set(zip(mutual["source"], mutual["target"])) == {("A", "B")}, mutual
    assert set(zip(or_mode["source"], or_mode["target"])) == {("A", "B"), ("A", "C")}, or_mode
    # "and" 是 "mutual" 的别名
    and_mode = _apply_topk(df, top_k=1, mode="and")
    assert set(zip(and_mode["source"], and_mode["target"])) == {("A", "B")}


def test_topk_zero_disables():
    """top_k<=0 表示不限（官方 0 = unlimited 语义变体）。"""
    df = pd.DataFrame({
        "source": ["A", "A"], "target": ["B", "C"], "cosine": [0.9, 0.85],
    })
    out = _apply_topk(df, top_k=0, mode="mutual")
    assert len(out) == 2


# ──────────────────────────────────────────────
# 2. max_connected_size
# ──────────────────────────────────────────────

def test_max_connected_size_splits_largest_by_lowest_cosine():
    """路径图 A-B-C-D：cosine 0.9/0.8/0.7，上限 2 时迭代移除最低余弦边。"""
    G = nx.Graph()
    for e in [("A", "B", 0.9), ("B", "C", 0.8), ("C", "D", 0.7)]:
        G.add_edge(e[0], e[1], cosine=e[2])
    removed = _enforce_max_connected_size(G, max_connected_size=2)
    # 迭代 1：{A,B,C,D} 超限 → 移除最低余弦 (C-D, 0.7) → {A,B,C}+{D}
    # 迭代 2：{A,B,C} 仍超限 → 移除最低余弦 (B-C, 0.8) → {A,B}+{C}+{D}
    assert removed == 2
    comps = sorted([len(c) for c in nx.connected_components(G)])
    assert comps == [1, 1, 2]
    assert not G.has_edge("C", "D")  # 0.7 那条先被移除
    assert not G.has_edge("B", "C")  # 0.8 那条随后被移除


def test_max_connected_size_zero_unlimited():
    G = nx.Graph()
    for e in [("A", "B", 0.9), ("B", "C", 0.8), ("C", "D", 0.7), ("D", "E", 0.6)]:
        G.add_edge(e[0], e[1], cosine=e[2])
    removed = _enforce_max_connected_size(G, max_connected_size=0)
    assert removed == 0
    assert G.number_of_nodes() == 5


def test_max_connected_size_iterative_breaks_chain():
    """迭代：先拆 5 节点链，再拆剩余 4 节点段，直到全部 ≤3。"""
    G = nx.Graph()
    for e in [("A", "B", 0.9), ("B", "C", 0.8), ("C", "D", 0.7),
              ("D", "E", 0.6), ("F", "G", 0.9), ("G", "H", 0.5)]:
        G.add_edge(e[0], e[1], cosine=e[2])
    removed = _enforce_max_connected_size(G, max_connected_size=3)
    assert removed == 2  # 两条链各移除 1 条最低边，全部分量 ≤3
    assert all(len(c) <= 3 for c in nx.connected_components(G))


# ──────────────────────────────────────────────
# 3. PIMT 过滤
# ──────────────────────────────────────────────

def test_pimt_filter_edges_by_precursor_delta():
    df = pd.DataFrame({
        "source": ["A", "C"],
        "target": ["B", "D"],
        "cosine": [0.95, 0.90],
        "matched_peaks": [6, 6],
    })
    prec = {"A": 100.00, "B": 100.01, "C": 200.00, "D": 200.05}
    out = _filter_edges_by_precursor_tol(df, prec, precursor_tol_da=0.02)
    assert set(zip(out["source"], out["target"])) == {("A", "B")}  # 0.01 ≤ 0.02 保留
    assert "precursor_delta_da" in out.columns
    assert float(out.iloc[0]["precursor_delta_da"]) == 0.01


def test_pimt_zero_disables():
    df = pd.DataFrame({
        "source": ["A", "C"], "target": ["B", "D"],
        "cosine": [0.95, 0.90], "matched_peaks": [6, 6],
    })
    prec = {"A": 100.00, "B": 100.01, "C": 200.00, "D": 200.05}
    out = _filter_edges_by_precursor_tol(df, prec, precursor_tol_da=0.0)
    assert len(out) == 2  # 禁用时不丢任何边


# ──────────────────────────────────────────────
# 4. 前体窗口过滤（±17 Da）
# ──────────────────────────────────────────────

def test_precursor_window_filter_removes_and_renormalizes():
    sp = _libspectrum("F1", 100.0, [(50.0, 1.0), (99.0, 2.0), (100.5, 9.0),
                                    (130.0, 3.0), (150.0, 4.0)])
    removed = _apply_precursor_window_filter([sp], window_da=17.0)
    assert removed == 2  # 99.0 与 100.5 落在 [83,117] 内
    assert list(sp["mz_array"]) == [50.0, 130.0, 150.0]
    assert np.isclose(np.linalg.norm(sp["intensity_array"]), 1.0)  # 重归一化


def test_precursor_window_missing_precursor_skipped():
    sp = _libspectrum("F1", 0.0, [(50.0, 1.0), (60.0, 2.0)])
    removed = _apply_precursor_window_filter([sp], window_da=17.0)
    assert removed == 0
    assert len(sp["mz_array"]) == 2


# ──────────────────────────────────────────────
# 5. min_fragment_intensity（raw 强度，sqrt 前剔除）
# ──────────────────────────────────────────────

def test_min_fragment_intensity_via_parse_mgf():
    with tempfile.TemporaryDirectory() as d:
        mgf = os.path.join(d, "m.mgf")
        _write_mgf([("F1", 200.0, [(50.0, 100.0), (80.0, 30.0), (120.0, 5.0)])], mgf)
        raw = _parse_mgf(mgf, min_intensity=0.0)
        assert len(raw[0]["mz_array"]) == 3
        filtered = _parse_mgf(mgf, min_intensity=20.0)
        assert list(filtered[0]["mz_array"]) == [50.0, 80.0]  # 5.0 < 20 被剔除
        assert len(filtered) == 1


# ──────────────────────────────────────────────
# 6. 签名向后兼容 + 输出契约（端到端）
# ──────────────────────────────────────────────

def test_signature_appends_only_new_params():
    params = list(inspect.signature(molecular_networking_fbmn_impl).parameters)
    old = ["input_mgf", "input_feature_table", "output_dir", "metadata_csv",
           "min_cosine", "min_matched_peaks", "fragment_tol", "top_k",
           "min_correlation"]
    new = ["top_k_mode", "max_connected_size", "filter_precursor_window",
           "min_fragment_intensity", "precursor_tol_da",
           "allow_shifted_fragment_matching", "max_precursor_shift",
           "layout_method"]
    assert params[: len(old)] == old, params
    assert params[len(old):] == new, params
    sig = inspect.signature(molecular_networking_fbmn_impl)
    assert sig.parameters["top_k_mode"].default == "mutual"
    assert sig.parameters["max_connected_size"].default == 100
    assert sig.parameters["filter_precursor_window"].default is True
    assert sig.parameters["min_fragment_intensity"].default == 0.0
    assert sig.parameters["precursor_tol_da"].default == 0.02
    assert sig.parameters["allow_shifted_fragment_matching"].default is False
    assert sig.parameters["layout_method"].default == "auto"


def test_e2e_default_params_and_output_contract():
    """旧参数（9 个）调用不报错；默认新参数下五件套齐全、字段只增不减。"""
    with tempfile.TemporaryDirectory() as d:
        mgf, feat = _tiny_dataset(d)
        out = os.path.join(d, "out")
        old_args = dict(
            input_mgf=mgf, input_feature_table=feat, output_dir=out,
            metadata_csv=None, min_cosine=0.7, min_matched_peaks=4,
            fragment_tol=0.02, top_k=10, min_correlation=0.0,
        )
        molecular_networking_fbmn_impl(**old_args)  # 不传任何新参数 → 兼容

        for name in ["fbmn_network.graphml", "fbmn_edges.csv", "fbmn_nodes.csv",
                     "fbmn_clusters.csv", "fbmn_summary.txt"]:
            assert os.path.isfile(os.path.join(out, name)), name

        edges = pd.read_csv(os.path.join(out, "fbmn_edges.csv"))
        old_cols = ["source", "target", "cosine", "matched_peaks",
                    "precursor_delta_ppm", "pearson_r"]
        for c in old_cols:
            assert c in edges.columns, c          # 老列一个不少
        assert "precursor_delta_da" in edges.columns  # 新列只增不减
        if len(edges) > 0:
            assert (edges["cosine"] >= 0.7).all()
            assert (edges["matched_peaks"] >= 4).all()
            assert (edges["precursor_delta_da"] <= 0.02 + 1e-9).all()  # PIMT 生效

        nodes = pd.read_csv(os.path.join(out, "fbmn_nodes.csv"))
        for c in ["feature_id", "precursor_mz", "rt", "charge", "num_peaks",
                  "degree", "molecular_family"]:
            assert c in nodes.columns, c

        graphml = open(os.path.join(out, "fbmn_network.graphml")).read()
        assert graphml.lstrip().startswith("<")  # 合法 GraphML（非空且非异常）


def test_e2e_writes_network_layout_coordinates():
    """FBMN 额外落盘 network_layout.csv（node_id/x/y），供 Agent C 拓扑图直接消费。"""
    with tempfile.TemporaryDirectory() as d:
        mgf, feat = _tiny_dataset(d)
        out = os.path.join(d, "out_layout")
        molecular_networking_fbmn_impl(
            input_mgf=mgf, input_feature_table=feat, output_dir=out,
            metadata_csv=None, min_cosine=0.7, min_matched_peaks=4,
            fragment_tol=0.02, top_k=10, min_correlation=0.0,
        )

        layout_path = os.path.join(out, "network_layout.csv")
        assert os.path.isfile(layout_path)
        layout = pd.read_csv(layout_path)
        assert list(layout.columns) == ["node_id", "x", "y"]
        assert layout["x"].notna().all() and layout["y"].notna().all()

        nodes = pd.read_csv(os.path.join(out, "fbmn_nodes.csv"))
        assert sorted(layout["node_id"].astype(str)) == sorted(nodes["feature_id"].astype(str))
        assert layout["x"].max() - layout["x"].min() > 0  # 坐标不是一个点


def test_e2e_new_params_take_effect():
    """显式传新参数（关闭窗口过滤、放宽 PIMT、MUTUAL 换 or）不报错且行为可观测。"""
    with tempfile.TemporaryDirectory() as d:
        mgf, feat = _tiny_dataset(d)
        out = os.path.join(d, "out2")
        args = dict(
            input_mgf=mgf, input_feature_table=feat, output_dir=out,
            metadata_csv=None, min_cosine=0.7, min_matched_peaks=4,
            fragment_tol=0.02, top_k=10, min_correlation=0.0,
            top_k_mode="or", max_connected_size=50,
            filter_precursor_window=False, min_fragment_intensity=0.0,
            precursor_tol_da=2.0,
        )
        molecular_networking_fbmn_impl(**args)
        assert os.path.isfile(os.path.join(out, "fbmn_edges.csv"))
        assert os.path.isfile(os.path.join(out, "fbmn_summary.txt"))
        summary = open(os.path.join(out, "fbmn_summary.txt")).read()
        assert "top_k=10 (or)" in summary
        assert "filter_precursor_window=False (±17 Da)" in summary


# ──────────────────────────────────────────────
# 直接运行入口（不依赖 pytest）
# ──────────────────────────────────────────────

if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in fns:
        try:
            fn()
            print(f"  ✅ {fn.__name__}")
            passed += 1
        except Exception:
            print(f"  ❌ {fn.__name__}")
            traceback.print_exc()
    print(f"\n{passed}/{len(fns)} 通过")
    sys.exit(0 if passed == len(fns) else 1)
# -*- coding: utf-8 -*-
"""
MS2LDA 新版实现 — pytest 单元测试（合成小数据）
================================================
覆盖:
  1. 中性丢失特征生成（已知 precursor/fragment 断言 loss 值）
  2. 每谱最小峰数过滤（min_peaks_per_spectrum）
  3. 相对强度过滤（min_fragment_intensity）
  4. 签名向后兼容（原有 7 参调用行为不变；仅碎片模式等价旧实现）
  5. 输出文件字段（旧列保留 + 新列存在；motif_fragment_distribution 语义）
  6. 常见中性丢失注释（162.0528 ≈ 己糖等）

运行（仓库根目录，或本目录）:
    cd <project-root> && .venv/bin/python -m pytest \
        temporary_script/step12_improve/ms2lda_unit_tests.py -q
"""


import src.tools.step12_molecular_networking as m2l  # noqa: E402

# ─────────────────────────────────────────────────────────────────────────────
# 合成谱图构建辅助
# ─────────────────────────────────────────────────────────────────────────────

def make_spectrum(feature_id: str, precursor_mz: float,
                  peaks: list[tuple[float, float]]) -> dict:
    """构造一条原始强度谱图（与 _parse_mgf_raw 输出结构一致）。"""
    return {
        "feature_id": feature_id,
        "precursor_mz": precursor_mz,
        "rt": 10.0,
        "charge": "1+",
        "mz_array": np.array([p[0] for p in peaks], dtype=np.float64),
        "intensity_array": np.array([p[1] for p in peaks], dtype=np.float64),
    }


def _loss_bins(fm: dict) -> list[float]:
    return [round(float(b), 3)
            for t, b in zip(fm["feature_types"], fm["feature_bins"])
            if t == "neutral_loss"]


def _frag_bins(fm: dict) -> list[float]:
    return [round(float(b), 3)
            for t, b in zip(fm["feature_types"], fm["feature_bins"])
            if t == "fragment"]


# ─────────────────────────────────────────────────────────────────────────────
# 1. 中性丢失特征生成
# ─────────────────────────────────────────────────────────────────────────────

class TestNeutralLossFeatures:
    def test_known_loss_values(self):
        """已知 precursor 与 fragment 时，断言生成精确的丢失词。"""
        # S1: precursor 300.0, 碎片 137.9472 -> loss 162.0528（己糖, C6H10O5）
        #      碎片 281.9894 -> loss 18.0106（水）
        spectra = [
            make_spectrum("S1", 300.0, [
                (137.9472, 1000.0), (281.9894, 500.0), (100.0, 300.0),
                (50.0, 200.0), (250.0, 150.0),
            ]),
            make_spectrum("S2", 300.0, [
                (137.9472, 900.0), (281.9894, 400.0), (120.0, 250.0),
                (80.0, 180.0), (240.0, 120.0),
            ]),
        ]
        fm = m2l._build_feature_matrix(spectra, fragment_tol=0.005,
                                       min_peaks_per_spectrum=1)
        losses = _loss_bins(fm)
        # 162.0528 分箱到 3 位小数 -> 162.053
        assert any(abs(_l - 162.053) < 0.002 for _l in losses), \
            f"缺失 162.053 丢失词 (己糖); 实际丢失: {sorted(losses)}"
        # 18.0106 -> 18.011
        assert any(abs(_l - 18.011) < 0.002 for _l in losses), \
            f"缺失 18.011 丢失词 (水); 实际丢失: {sorted(losses)}"

    def test_loss_equals_precursor_minus_fragment(self):
        """断言 loss 分箱值严格等于 precursor − fragment 的分箱结果。"""
        precursor = 500.0
        fragments = [475.0, 420.0, 300.0]  # -> losses 25, 80, 200
        peaks = [(m, 100.0) for m in fragments] + [(50.0, 80.0), (90.0, 60.0)]
        spectra = [make_spectrum("T1", precursor, peaks)]
        fm = m2l._build_feature_matrix(spectra, fragment_tol=0.01,
                                       min_peaks_per_spectrum=1)
        losses = _loss_bins(fm)
        expected = {round(precursor - m, 2) for m in fragments}
        assert expected.issubset(set(round(_l, 2) for _l in losses)), \
            f"期望丢失 {expected}, 实际 {sorted(losses)}"

    def test_fragment_at_or_above_precursor_no_loss(self):
        """fragment >= precursor 不产生丢失词（官方仅正向丢失）。"""
        spectra = [
            make_spectrum("T2", 200.0, [
                (100.0, 500.0), (200.0, 400.0), (230.0, 300.0),
                (50.0, 200.0), (150.0, 100.0),
            ]),
        ]
        fm = m2l._build_feature_matrix(spectra, fragment_tol=0.01,
                                       min_peaks_per_spectrum=1)
        losses = _loss_bins(fm)
        # 100 -> 100; 200 -> 0(剔除); 230/150 处 ... 230(丢弃, >=precursor 无丢失词)
        assert any(abs(_l - 100.0) < 0.01 for _l in losses)
        assert not any(abs(_l - 0.0) < 0.01 for _l in losses), "不应有 0.0 丢失词"

    def test_no_losses_when_disabled(self):
        """use_neutral_losses=False 时词汇表只有碎片（与旧实现等价）。"""
        spectra = [make_spectrum("T3", 300.0, [
            (137.9472, 1000.0), (100.0, 500.0), (50.0, 300.0),
            (200.0, 200.0), (250.0, 100.0),
        ])]
        fm = m2l._build_feature_matrix(spectra, use_neutral_losses=False,
                                       min_peaks_per_spectrum=1)
        assert fm["loss_bin_count"] == 0
        assert set(fm["feature_types"]) == {"fragment"}


# ─────────────────────────────────────────────────────────────────────────────
# 2. 每谱最小峰数过滤
# ─────────────────────────────────────────────────────────────────────────────

class TestMinPeaksFilter:
    def test_spectrum_with_few_peaks_dropped(self):
        """过滤+截断后峰数 < min_peaks_per_spectrum 的谱图被丢弃。"""
        spectra = [
            make_spectrum("GOOD", 300.0, [
                (100.0, 900.0), (120.0, 800.0), (140.0, 700.0),
                (160.0, 600.0), (180.0, 500.0),
            ]),
            make_spectrum("BAD", 200.0, [(50.0, 900.0), (70.0, 800.0)]),
            make_spectrum("OK", 200.0, [
                (60.0, 900.0), (80.0, 800.0), (90.0, 700.0),
                (100.0, 600.0), (110.0, 500.0),
            ]),
        ]
        fm = m2l._build_feature_matrix(spectra, min_peaks_per_spectrum=3)
        assert "BAD" in fm["dropped_spectra"]
        assert "GOOD" not in fm["dropped_spectra"]
        assert fm["feature_ids"] == ["GOOD", "OK"]

    def test_min_peaks_counted_after_filtering(self):
        """最小峰数按过滤**后**的峰数计（官方流水线顺序）。"""
        # 相对强度过滤后仅剩 2 个峰 -> 即使原始有 5 峰也应被丢弃；
        # 并另加一条合格谱保证词汇表大小 > 5（模块下限）
        spectra = [
            make_spectrum("WEAK", 300.0, [
                (100.0, 1000.0), (120.0, 900.0),   # 相对强度高
                (200.0, 5.0), (250.0, 4.0), (280.0, 3.0),  # 相对 < 0.01*1000
            ]),
            make_spectrum("GOOD", 300.0, [
                (100.0, 1000.0), (120.0, 900.0), (140.0, 800.0),
                (160.0, 700.0), (180.0, 600.0),
            ]),
        ]
        fm = m2l._build_feature_matrix(spectra, min_fragment_intensity=0.01,
                                       min_peaks_per_spectrum=3)
        assert "WEAK" in fm["dropped_spectra"]
        assert "GOOD" not in fm["dropped_spectra"]
        assert fm["feature_ids"] == ["GOOD"]

    def test_all_dropped_raises(self):
        """全部谱图被丢弃 -> 词汇表过小 ValueError（与硬下限联动）。"""
        spectra = [
            make_spectrum("D1", 200.0, [(50.0, 100.0), (60.0, 90.0)]),
            make_spectrum("D2", 200.0, [(70.0, 100.0), (80.0, 90.0)]),
        ]
        with pytest.raises(ValueError):
            m2l._build_feature_matrix(spectra, min_peaks_per_spectrum=3)


# ─────────────────────────────────────────────────────────────────────────────
# 3. 相对强度过滤
# ─────────────────────────────────────────────────────────────────────────────

class TestRelativeIntensityFilter:
    def test_low_relative_intensity_removed(self):
        """低于 min_fragment_intensity × max 的峰不作为特征。"""
        spectra = [make_spectrum("R1", 500.0, [
            (100.0, 1000.0), (200.0, 100.0), (300.0, 5.0),
            (400.0, 50.0), (450.0, 30.0),
        ])]
        fm = m2l._build_feature_matrix(spectra, min_fragment_intensity=0.05,
                                       min_peaks_per_spectrum=1)
        frags = _frag_bins(fm)
        # 阈值 = 0.05*1000 = 50 -> 碎片 100/200/400 保留, 300(5) 剔除
        assert sorted(frags) == [100.0, 200.0, 400.0], sorted(frags)

    def test_relative_threshold_scale_free(self):
        """相对强度过滤与绝对强度无关（10x 缩放结果一致）。"""
        def run(scale):
            spectra = [make_spectrum("S", 500.0, [
                (100.0, 1000.0 * scale), (200.0, 100.0 * scale),
                (300.0, 5.0 * scale), (400.0, 50.0 * scale),
                (500.0, 30.0 * scale),
            ])]
            fm = m2l._build_feature_matrix(spectra, min_fragment_intensity=0.05,
                                           min_peaks_per_spectrum=1)
            return sorted(_frag_bins(fm))
        assert run(1.0) == run(10.0) == [100.0, 200.0, 400.0]

    def test_max_peaks_truncation(self):
        """按强度 top-N 截断（max_peaks_per_spectrum）。"""
        # 3 条谱各 4 峰，截断到 top-2；碎片 m/z 互不重叠保证断言清晰
        spectra = [
            make_spectrum("S1", 500.0, [
                (100.0, 10.0), (110.0, 20.0), (120.0, 30.0), (130.0, 40.0),
            ]),
            make_spectrum("S2", 500.0, [
                (200.0, 10.0), (210.0, 20.0), (220.0, 30.0), (230.0, 40.0),
            ]),
            make_spectrum("S3", 500.0, [
                (300.0, 10.0), (310.0, 20.0), (320.0, 30.0), (330.0, 40.0),
            ]),
        ]
        fm = m2l._build_feature_matrix(spectra, max_peaks_per_spectrum=2,
                                       min_peaks_per_spectrum=1)
        frags = sorted(_frag_bins(fm))
        # 每条谱保留强度最高两峰
        assert frags == [120.0, 130.0, 220.0, 230.0, 320.0, 330.0], frags
        # top-2 之外的峰不作为碎片特征
        assert 100.0 not in frags and 210.0 not in frags and 300.0 not in frags


# ─────────────────────────────────────────────────────────────────────────────
# 4. 签名向后兼容 & 端到端输出
# ─────────────────────────────────────────────────────────────────────────────

def _write_synthetic_mgf(path: str, n_spectra: int = 30) -> None:
    """写一个 30 谱的合成 MGF（5 峰/谱，含共享碎片与共享丢失模式）。"""
    lines = []
    # 共享 motif 模式: 碎片 137.9472 + precursor 300.0 -> loss 162.0528
    for i in range(n_spectra):
        pmz = 300.0 + (i % 5) * 2.0
        lines.append("BEGIN IONS")
        lines.append(f"TITLE=FT{i:04d}")
        lines.append(f"PEPMASS={pmz:.6f}")
        lines.append("RTINSECONDS=10.0")
        lines.append("CHARGE=1+")
        base = [(137.9472, 1000.0), (281.9894, 500.0),
                (100.0, 300.0), (50.0, 200.0), (250.0, 150.0)]
        for mz, it in base:
            lines.append(f"{mz} {it}")
        lines.append("END IONS")
    with open(path, "w") as f:
        f.write("\n".join(lines))


class TestMainFunction:
    def test_original_7_positional_args_still_work(self):
        """仅传原有 7 个位置参数（keyword-only 新参不传）可完整运行。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "syn.mgf")
            out = os.path.join(tmp, "out7")
            _write_synthetic_mgf(mgf)
            m2l.molecular_networking_ms2lda_impl(
                mgf, out, 5, 0.005, 0.01, 50, 7)  # 纯位置参数
            for name in ["mass2motifs.csv", "spectra_motif_scores.csv",
                         "motif_fragment_distribution.csv", "ms2lda_summary.txt"]:
                assert os.path.isfile(os.path.join(out, name)), name

    def test_output_fields_backward_compatible(self):
        """旧列保留 + 新列存在（G3/G4）。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "syn.mgf")
            out = os.path.join(tmp, "outf")
            _write_synthetic_mgf(mgf)
            m2l.molecular_networking_ms2lda_impl(
                input_mgf=mgf, output_dir=out, n_motifs=5, n_iterations=30,
                random_seed=1)
            motifs = pd.read_csv(os.path.join(out, "mass2motifs.csv"))
            old = {"motif_id", "total_load", "n_top_spectra", "top_spectra",
                   "top_fragments", "top_frag_mz"}
            new = {"top_losses", "top_loss_mz", "n_frag_features",
                   "n_loss_features", "motif_annotation"}
            assert old.issubset(set(motifs.columns))
            assert new.issubset(set(motifs.columns))

    def test_motif_fragment_distribution_has_feature_types(self):
        """motif_fragment_distribution.csv 保留 fragment_mz 且区分特征类型。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "syn.mgf")
            out = os.path.join(tmp, "outd")
            _write_synthetic_mgf(mgf)
            m2l.molecular_networking_ms2lda_impl(
                input_mgf=mgf, output_dir=out, n_motifs=5, n_iterations=30,
                random_seed=1)
            mfd = pd.read_csv(os.path.join(out, "motif_fragment_distribution.csv"))
            assert "fragment_mz" in mfd.columns
            assert "feature_type" in mfd.columns
            assert "loss_mz" in mfd.columns
            types = set(mfd["feature_type"])
            assert "fragment" in types
            # 该合成数据有正向丢失，预期出现 neutral_loss 行
            assert "neutral_loss" in types
            # 碎片行为 fragment_mz 非空；丢失行 loss_mz 非空
            d = mfd.fillna(-1)
            frag_rows = d["feature_type"] == "fragment"
            loss_rows = d["feature_type"] == "neutral_loss"
            assert (d.loc[frag_rows, "fragment_mz"] > 0).all()
            assert (d.loc[loss_rows, "loss_mz"] > 0).all()

    def test_spectra_motif_scores_without_dropped_spectra(self):
        """spectra_motif_scores.csv 行数 = 过滤后谱图数（不含被丢弃谱）。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "syn.mgf")
            out = os.path.join(tmp, "outs")
            _write_synthetic_mgf(mgf)
            m2l.molecular_networking_ms2lda_impl(
                input_mgf=mgf, output_dir=out, n_motifs=5, n_iterations=30,
                random_seed=1)
            sm = pd.read_csv(os.path.join(out, "spectra_motif_scores.csv"))
            assert sm.shape[1] == 6  # feature_id + 5 个 motif 列
            assert sm.shape[0] == 30  # 合成谱全部满足最小峰数

    def test_too_few_spectra_hard_limit(self):
        """谱图数 < min_spectra_hard_limit 抛 ValueError（保留原行为）。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "tiny.mgf")
            lines = []
            for i in range(5):
                lines += ["BEGIN IONS", f"TITLE=F{i}", "PEPMASS=300.0",
                          "RTINSECONDS=1.0", "CHARGE=1+",
                          "100.0 1000.0", "120.0 800.0", "140.0 600.0",
                          "160.0 400.0", "180.0 200.0", "END IONS"]
            with open(mgf, "w") as f:
                f.write("\n".join(lines))
            with pytest.raises(ValueError):
                m2l.molecular_networking_ms2lda_impl(
                    input_mgf=mgf, output_dir=os.path.join(tmp, "o"),
                    n_motifs=3, n_iterations=10)


# ─────────────────────────────────────────────────────────────────────────────
# 5. 常见中性丢失注释
# ─────────────────────────────────────────────────────────────────────────────

class TestNeutralLossAnnotation:
    def test_hexose_annotation(self):
        ann = m2l._annotate_neutral_losses([162.0528])
        assert "hexose" in ann and "C6H10O5" in ann

    def test_multiple_annotations_joined(self):
        ann = m2l._annotate_neutral_losses([162.0528, 18.0106, 44.9977])
        assert "hexose" in ann and "water" in ann and "carbon dioxide" in ann

    def test_no_match_empty_string(self):
        assert m2l._annotate_neutral_losses([123.4567]) == ""

    def test_associative_loss_in_motif_output(self):
        """端到端：含 162.0528 丢失的谱应产生带 hexose 注释的 motif。"""
        with tempfile.TemporaryDirectory() as tmp:
            mgf = os.path.join(tmp, "syn2.mgf")
            out = os.path.join(tmp, "outa")
            _write_synthetic_mgf(mgf)
            m2l.molecular_networking_ms2lda_impl(
                input_mgf=mgf, output_dir=out, n_motifs=5, n_iterations=50,
                random_seed=3)
            motifs = pd.read_csv(os.path.join(out, "mass2motifs.csv"))
            ann = motifs["motif_annotation"].fillna("")
            # 至少一个 motif 命中己糖注释（共享 162.0528 丢失模式）
            assert (ann.str.contains("hexose")).any()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
# -*- coding: utf-8 -*-
"""
molnetenhancer_unit_tests.py — MolNetEnhancer V2 新版实现单元测试（合成小数据）

运行方式:
    cd <project-root>
    .venv/bin/python -m pytest temporary_script/step12_improve/molnetenhancer_unit_tests.py -q

覆盖点（对应任务要求）:
  1. 层级字段生成 —— 已知名称 → 期望 kingdom/superclass/class/subclass
  2. SMILES 后备分类（名称解析失败 → SMILES 子结构命中；含无机兜底）
  3. 注释传播（家族共识类别传播到未注释节点，含层级字段与日志）
  4. MS2LDA 集成可选输入（节点 motif 属性 + motif_node_annotations.csv；
     缺省 None 时无 motif 输出）
  5. ID 桥接（id_mapping_csv：C0xxx 注释 ID ↔ FT 网络节点 ID）
  6. 签名向后兼容（仅传旧版 6 参数可运行，旧字段不消失）
  7. 家族层级共识分数（family_classification.csv，官方 CF_*_score 语义）
"""

from src.tools.step12_molecular_networking import (  # noqa: E402
    CLASSYFIRE_LEVELS,
    LEVEL_COLUMNS,
    _classify_by_smiles,
    _parse_compound_name,
    molecular_networking_molnetenhancer_impl,
)


# ─────────────────────────────────────────────────────────────────────────────
# 工具：构造合成小网络（tmp_path 下写 edges/nodes CSV）
# ─────────────────────────────────────────────────────────────────────────────
def _write_network(tmp_path, nodes=None, edges=None):
    """默认: 6 个节点两条边 → 家族 {A,B} 与 4 个孤立节点。"""
    if nodes is None:
        nodes = [
            {"feature_id": "FT0001", "precursor_mz": 100.0, "rt": 1.0},
            {"feature_id": "FT0002", "precursor_mz": 200.0, "rt": 2.0},
            {"feature_id": "FT0003", "precursor_mz": 300.0, "rt": 3.0},
            {"feature_id": "FT0004", "precursor_mz": 400.0, "rt": 4.0},
            {"feature_id": "FT0005", "precursor_mz": 500.0, "rt": 5.0},
            {"feature_id": "FT0006", "precursor_mz": 600.0, "rt": 6.0},
        ]
    if edges is None:
        edges = [
            {"source": "FT0001", "target": "FT0002", "cosine": 0.9},
            {"source": "FT0002", "target": "FT0003", "cosine": 0.8},
        ]
    e_path = os.path.join(tmp_path, "edges.csv")
    n_path = os.path.join(tmp_path, "nodes.csv")
    pd.DataFrame(edges).to_csv(e_path, index=False)
    pd.DataFrame(nodes).to_csv(n_path, index=False)
    return e_path, n_path


def _write_annotation(tmp_path, rows):
    a_path = os.path.join(tmp_path, "annotation.csv")
    pd.DataFrame(rows).to_csv(a_path, index=False)
    return a_path


# ─────────────────────────────────────────────────────────────────────────────
# 1. 层级字段生成（已知名称 → 期望 kingdom/class）
# ─────────────────────────────────────────────────────────────────────────────
class TestHierarchyFields:
    def test_flavonoid_name_gives_full_levels(self):
        rec = _parse_compound_name("Quercetin")
        assert rec["category"] == "Flavonoids"
        assert rec["kingdom"] == "Organic compounds"
        assert rec["superclass"] == "Phenylpropanoids and polyketides"
        assert rec["class"] == "Flavonoids"

    def test_carbohydrate_name_gives_subclass(self):
        rec = _parse_compound_name("Glucose")
        assert rec["category"] == "Carbohydrates and carbohydrate conjugates"
        assert rec["kingdom"] == "Organic compounds"
        assert rec["superclass"] == "Organic oxygen compounds"
        assert rec["class"] == "Organooxygen compounds"
        assert rec["subclass"] == "Carbohydrates and carbohydrate conjugates"

    def test_lipid_name_kingdom_superclass(self):
        rec = _parse_compound_name("Palmitic acid")
        assert rec["category"] == "Lipids and lipid-like molecules"
        assert rec["kingdom"] == "Organic compounds"
        assert rec["superclass"] == "Lipids and lipid-like molecules"

    def test_unknown_name_all_levels_unknown(self):
        rec = _parse_compound_name("SPECTRAVERSE0000442240")
        assert rec["category"] == "unknown"
        for lvl in CLASSYFIRE_LEVELS:
            assert rec[lvl] == "unknown"

    def test_level_columns_exist(self):
        """输出列命名约定：chemical_kingdom … chemical_direct_parent。"""
        assert LEVEL_COLUMNS["kingdom"] == "chemical_kingdom"
        assert LEVEL_COLUMNS["direct_parent"] == "chemical_direct_parent"
        assert len(CLASSYFIRE_LEVELS) == 5


# ─────────────────────────────────────────────────────────────────────────────
# 2. SMILES 后备分类
# ─────────────────────────────────────────────────────────────────────────────
class TestSmilesFallback:
    def test_smiles_cinnamic_acid(self):
        rec = _classify_by_smiles("O=C(O)C=Cc1ccc(O)cc1")
        assert rec["category"] == "Phenylpropanoids and polyketides"
        assert rec["kingdom"] == "Organic compounds"

    def test_smiles_long_chain_lipid(self):
        rec = _classify_by_smiles("CCCCCCCCCCCC(=O)O")
        assert rec["category"] == "Lipids and lipid-like molecules"
        assert rec["superclass"] == "Lipids and lipid-like molecules"

    def test_smiles_no_carbon_inorganic(self):
        rec = _classify_by_smiles("[Na+].[Cl-]")
        assert rec["category"] == "Inorganic compounds"
        # A molecular formula is not valid SMILES: preserve invalid-input rejection.
        assert _classify_by_smiles("NaCl")["category"] == "unknown"
        assert rec["kingdom"] == "Inorganic compounds"

    def test_smiles_chlorine_not_carbon(self):
        # "Cl" 中的 C 是氯元素符号，不是碳原子 → 判为无机
        rec = _classify_by_smiles("[Na+].[Cl-]")
        assert rec["category"] == "Inorganic compounds"

    def test_smiles_carbon_but_unmatched_keeps_organic_kingdom(self):
        rec = _classify_by_smiles("CCOP(=O)(OCC)OCC")
        assert rec["category"] == "unknown"          # 无更具体模式，不臆造类别
        assert rec["kingdom"] == "Organic compounds"  # 但 kingdom 可判


# ─────────────────────────────────────────────────────────────────────────────
# 3. 注释传播（家族共识 → 未注释节点，含层级字段与日志）
# ─────────────────────────────────────────────────────────────────────────────
class TestPropagation:
    def test_propagation_full_run(self, tmp_path):
        e_path, n_path = _write_network(tmp_path)
        a_path = _write_annotation(tmp_path, [
            {"feature_id": "FT0001", "compound_name": "Quercetin"},
        ])
        out = os.path.join(tmp_path, "out")
        molecular_networking_molnetenhancer_impl(
            network_edges_csv=e_path,
            network_nodes_csv=n_path,
            annotation_csv=a_path,
            output_dir=out,
        )
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        by_id = dict(zip(enh["feature_id"].astype(str), enh.to_dict("records")))

        # FT0002 / FT0003 与 FT0001 同家族 → 传播为 Flavonoids
        for fid in ("FT0002", "FT0003"):
            row = by_id[fid]
            assert row["chemical_category"] == "Flavonoids"
            assert row["category_confidence"] == "propagated"
            assert row["chemical_classification_source"] == "propagated"
            assert row["chemical_kingdom"] == "Organic compounds"
            assert row["chemical_class"] == "Flavonoids"

        # 直接注释节点: has_direct_annotation=True, source=name
        r1 = by_id["FT0001"]
        assert r1["has_direct_annotation"] is True
        assert r1["chemical_classification_source"] == "name"

        # 传播日志齐全（旧列 + 新层级列）
        log = pd.read_csv(os.path.join(out, "annotation_propagation_log.csv"))
        assert len(log) == 2
        assert "inferred_category" in log.columns
        assert "chemical_kingdom" in log.columns
        assert set(log["feature_id"]) == {"FT0002", "FT0003"}


# ─────────────────────────────────────────────────────────────────────────────
# 4. MS2LDA 集成可选输入
# ─────────────────────────────────────────────────────────────────────────────
class TestMs2LdaIntegration:
    def _run_with_ms2lda(self, tmp_path, provide_ms2lda=True):
        e_path, n_path = _write_network(tmp_path)
        out = os.path.join(tmp_path, "out")
        ms2lda_dir = None
        if provide_ms2lda:
            ms2lda_dir = os.path.join(tmp_path, "ms2lda")
            os.makedirs(ms2lda_dir, exist_ok=True)
            pd.DataFrame({
                "feature_id": ["FT0001", "FT0002", "FT0009"],  # FT0009 不在网络
                "Motif_0001": [0.8, 0.05, 0.9],
                "Motif_0002": [0.1, 0.7, 0.1],
                "Motif_0003": [0.6, 0.2, 0.2],
            }).to_csv(os.path.join(ms2lda_dir, "spectra_motif_scores.csv"), index=False)
            pd.DataFrame({
                "motif_id": ["Motif_0001", "Motif_0002", "Motif_0003"],
                "total_load": [90.7, 16.8, 14.2],
                "top_spectra": ["FT0001|FT0009", "FT0002", ""],
                "top_fragments": ["[{""mz"": 153}]", "[]", "[]"],
                "top_frag_mz": ["153.0", "", ""],
            }).to_csv(os.path.join(ms2lda_dir, "mass2motifs.csv"), index=False)

        molecular_networking_molnetenhancer_impl(
            network_edges_csv=e_path,
            network_nodes_csv=n_path,
            annotation_csv=None,
            output_dir=out,
            ms2lda_dir=ms2lda_dir,
            top_motifs_per_node=2,
            motif_overlap_threshold=0.3,
        )
        return out

    def test_ms2lda_attaches_motif_fields(self, tmp_path):
        out = self._run_with_ms2lda(tmp_path)
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        by_id = dict(zip(enh["feature_id"].astype(str), enh.to_dict("records")))

        # FT0001: Motif_0001(0.8) 与 Motif_0003(0.6) 超过阈值 0.3
        r1 = by_id["FT0001"]
        assert r1["has_motif_annotation"] is True
        assert r1["motif_top1_id"] == "Motif_0001"
        assert r1["motif_top1_score"] == pytest.approx(0.8)
        assert r1["motif_top2_id"] == "Motif_0003"
        assert r1["motif_n_above_threshold"] == 2

        # FT0002: 仅 Motif_0002(0.7) 命中
        r2 = by_id["FT0002"]
        assert r2["has_motif_annotation"] is True
        assert r2["motif_top1_id"] == "Motif_0002"

        # FT0003: 无谱图数据 → 无 motif 注释
        assert by_id["FT0003"]["has_motif_annotation"] is False

        # motif 节点-家族汇总表存在，且只含网络内节点
        mdf = pd.read_csv(os.path.join(out, "motif_node_annotations.csv"))
        assert len(mdf) > 0
        assert set(mdf["feature_id"]) <= {"FT0001", "FT0002"}
        assert "overlap_score" in mdf.columns
        assert "motif_total_load" in mdf.columns

    def test_ms2lda_absent_no_motif_output(self, tmp_path):
        out = self._run_with_ms2lda(tmp_path, provide_ms2lda=False)
        assert not os.path.exists(os.path.join(out, "motif_node_annotations.csv"))
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        assert "has_motif_annotation" not in enh.columns


# ─────────────────────────────────────────────────────────────────────────────
# 5. ID 桥接（id_mapping_csv）
# ─────────────────────────────────────────────────────────────────────────────
class TestIdBridging:
    def test_bridge_with_mapping(self, tmp_path):
        e_path, n_path = _write_network(tmp_path)
        # 注释表用 RAMClust 风格 C0xxx ID（与网络 FT 不匹配）
        a_path = _write_annotation(tmp_path, [
            {"Feature": "C0001", "compound_name": "Quercetin"},
            {"Feature": "C0004", "compound_name": "SPECTRAVERSE0000442240",
             "smiles": "CCCCCCCCCCCC(=O)O"},
        ])
        # 桥接映射: FT0001 → cluster 1 → C0001（对齐上表 Feature）
        m_path = os.path.join(tmp_path, "id_mapping.csv")
        pd.DataFrame([
            {"feature_id": "FT0001", "cluster": 1},
            {"feature_id": "FT0004", "cluster": 4},
        ]).to_csv(m_path, index=False)

        out = os.path.join(tmp_path, "out")
        result = molecular_networking_molnetenhancer_impl(
            network_edges_csv=e_path,
            network_nodes_csv=n_path,
            annotation_csv=a_path,
            output_dir=out,
            id_mapping_csv=m_path,
        )
        # 两条注释都经桥接命中（C0001→FT0001, C0004→FT0004）
        assert result["n_bridged"] == 2
        assert result["n_skipped"] == 0
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        by_id = dict(zip(enh["feature_id"].astype(str), enh.to_dict("records")))
        assert by_id["FT0001"]["chemical_category"] == "Flavonoids"
        assert by_id["FT0001"]["has_direct_annotation"] is True
        # FT0004 名称无法解析 → SMILES 后备 → 脂质
        assert by_id["FT0004"]["chemical_category"] == "Lipids and lipid-like molecules"
        assert by_id["FT0004"]["chemical_classification_source"] == "smiles"

    def test_no_mapping_fails_with_bridge_guidance(self, tmp_path):
        e_path, n_path = _write_network(tmp_path)
        a_path = _write_annotation(tmp_path, [
            {"Feature": "C0001", "compound_name": "Quercetin"},
        ])
        # A supplied annotation source with zero matching IDs must not look successful.
        with pytest.raises(ValueError, match="id_mapping_csv"):
            molecular_networking_molnetenhancer_impl(
                network_edges_csv=e_path,
                network_nodes_csv=n_path,
                annotation_csv=a_path,
                output_dir=os.path.join(tmp_path, "out"),
            )


# ─────────────────────────────────────────────────────────────────────────────
# 6. 签名向后兼容 + 家族层级共识分数
# ─────────────────────────────────────────────────────────────────────────────
class TestBackwardCompatAndConsensus:
    def test_legacy_signature_only(self, tmp_path):
        """只传旧版 6 参数（annotation_csv=None 等）→ 正常跑通、旧字段保留。"""
        e_path, n_path = _write_network(tmp_path)
        out = os.path.join(tmp_path, "out")
        result = molecular_networking_molnetenhancer_impl(
            network_edges_csv=e_path,
            network_nodes_csv=n_path,
            annotation_csv=None,
            output_dir=out,
            annotation_col="compound_name",
            id_mapping_csv=None,
        )
        assert isinstance(result, dict)
        for f in ["enhanced_network.graphml", "enhanced_nodes.csv",
                  "chemical_class_distribution.csv", "family_classification.csv",
                  "molnetenhancer_summary.txt"]:
            assert os.path.exists(os.path.join(out, f)), f"缺少 {f}"
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        # 旧字段必须保留
        for col in ["chemical_category", "category_confidence",
                    "has_direct_annotation"]:
            assert col in enh.columns
        # 新字段必须出现
        for col in [LEVEL_COLUMNS[_l] for _l in CLASSYFIRE_LEVELS] + \
                   ["chemical_classification_source"]:
            assert col in enh.columns
        # 未提供 MS2LDA → 无 motif 列
        assert "has_motif_annotation" not in enh.columns
        # graphml 可读
        import networkx as nx
        G = nx.read_graphml(os.path.join(out, "enhanced_network.graphml"))
        assert G.number_of_nodes() == 6

    def test_family_consensus_score(self, tmp_path):
        """官方 CF_*_score 语义：家族共识分数 = 该类别节点数 / 家族大小。"""
        e_path, n_path = _write_network(tmp_path, edges=[
            {"source": "FT0001", "target": "FT0002", "cosine": 0.9},
            {"source": "FT0001", "target": "FT0003", "cosine": 0.8},
        ])  # 家族 {FT0001, FT0002, FT0003} 大小 3
        a_path = _write_annotation(tmp_path, [
            {"feature_id": "FT0001", "compound_name": "Quercetin"},   # Flavonoids
            {"feature_id": "FT0002", "compound_name": "Kaempferol"},  # Flavonoids
        ])
        out = os.path.join(tmp_path, "out")
        molecular_networking_molnetenhancer_impl(
            network_edges_csv=e_path,
            network_nodes_csv=n_path,
            annotation_csv=a_path,
            output_dir=out,
        )
        fam = pd.read_csv(os.path.join(out, "family_classification.csv"))
        cls_row = fam[(fam["molecular_family"] == "MF_0001") &
                      (fam["taxonomy_level"] == "class")]
        assert len(cls_row) == 1
        assert cls_row.iloc[0]["consensus_class"] == "Flavonoids"
        assert cls_row.iloc[0]["consensus_score"] == pytest.approx(2 / 3, abs=1e-3)
        assert cls_row.iloc[0]["n_classified_at_level"] == 2
        assert cls_row.iloc[0]["family_size"] == 3

        # 节点携带家族共识属性（官方 CF_*_score 对应）
        enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
        by_id = dict(zip(enh["feature_id"].astype(str), enh.to_dict("records")))
        # 传播后的 FT0003 拥有家族 class 共识
        assert by_id["FT0003"]["family_chemical_class"] == "Flavonoids"
        assert by_id["FT0003"]["family_class_consensus_score"] == pytest.approx(2 / 3, abs=1e-3)
        # 层级覆盖：kingdom 层基于直接注释（2 节点）→ 2/3
        krow = fam[(fam["molecular_family"] == "MF_0001") &
                   (fam["taxonomy_level"] == "kingdom")]
        assert krow.iloc[0]["consensus_class"] == "Organic compounds"
        assert krow.iloc[0]["consensus_score"] == pytest.approx(2 / 3, abs=1e-3)


# ─────────────────────────────────────────────────────────────────────────────
# 7. T4 通用结构分类（RDKit 分子图；非茶叶/DY/feature-ID 专用）
# ─────────────────────────────────────────────────────────────────────────────

def test_structure_classification_positives():
    """黄烷醇/黄酮醇/黄酮/酚酸/氨基酸/生物碱/脂质按分子图识别。"""
    cases = [
        ("O1c2ccccc2CC(O)C1c1ccccc1", "Flavonoids", "flavonoid:flavan-3-ol"),
        ("O=c1c(O)c(-c2ccccc2)oc2ccccc12", "Flavonoids", "flavonoid:flavonol"),
        ("O=c1cc(-c2ccccc2)oc2ccccc12", "Flavonoids", "flavonoid:flavone"),
        ("O=C(O)C=Cc1ccc(O)c(O)c1", "Phenylpropanoids and polyketides",
         "phenolic_acid:hydroxycinnamic"),
        ("O=C(O)c1cc(O)c(O)c(O)c1", "Benzenoids", "phenolic_acid:hydroxybenzoic"),
        ("C[C@@H](N)C(=O)O", "Amino acids, peptides, and analogues", "amino_acid:alpha"),
        ("Cn1c(=O)c2c(ncn2C)n(C)c1=O", "Alkaloids and derivatives",
         "alkaloid:ring_nitrogen"),
        ("CCCCCCCCCCCC(=O)O", "Lipids and lipid-like molecules", "lipid:long_chain"),
    ]
    for smiles, category, rule in cases:
        rec = _classify_by_smiles(smiles)
        assert rec["category"] == category, (smiles, rec)
        assert rec["rule_id"].startswith(rule), (smiles, rec["rule_id"])
        assert rec["smiles_valid"] is True, (smiles, rec)


def test_structure_flavonoid_glycoside_not_sugar():
    """黄酮糖苷保留 Flavonoids 并标记糖苷，不因糖环被判为 Carbohydrates。"""
    smiles = "O=c1c(OC2OC(CO)C(O)C(O)C2O)c(-c2ccccc2)oc2ccccc12"
    rec = _classify_by_smiles(smiles)
    assert rec["category"] == "Flavonoids", rec
    assert rec["rule_id"].startswith("flavonoid:flavonol")
    assert "glycoside" in rec["rule_id"]
    assert bool(rec["is_glycoside"]) is True


def test_structure_negatives_broad_or_unknown():
    """脂质/纯糖/普通苯环/无 B 环色满/仅含氧环保留正确类别；无效 SMILES 保留 Unknown。"""
    lipid = _classify_by_smiles("CCCCCCCCCCCC(=O)O")
    assert lipid["category"] == "Lipids and lipid-like molecules"

    sugar = _classify_by_smiles("OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O")
    assert sugar["category"] == "Carbohydrates and carbohydrate conjugates"
    assert bool(sugar["is_glycoside"]) is False

    benzene = _classify_by_smiles("Cc1ccccc1")
    assert benzene["category"] == "Benzenoids"
    assert benzene["category"] != "Flavonoids"

    invalid = _classify_by_smiles("not_a_smiles")
    assert invalid["category"] == "unknown"
    assert invalid["smiles_valid"] is False
    assert invalid["confidence"] == "low"
    assert invalid["rule_id"] == "invalid_smiles"


def test_flavan_3_ol_requires_b_ring():
    """chroman-3-醇没有 2-位 B 芳环，不能判黄酮；flavan-3-醇有 B 环才判。"""
    chroman = _classify_by_smiles("O1c2ccccc2CC(O)C1")
    assert chroman["category"] != "Flavonoids", chroman
    flavanol = _classify_by_smiles("O1c2ccccc2CC(O)C1c1ccccc1")
    assert flavanol["category"] == "Flavonoids"
    assert flavanol["rule_id"].startswith("flavonoid:flavan-3-ol")


def test_sugar_requires_oxygen_substitution():
    """仅一个含氧环（四氢吡喃）证据不足，不判糖；带多个羟基的糖环才判。"""
    thp = _classify_by_smiles("O1CCCCC1")
    assert thp["category"] != "Carbohydrates and carbohydrate conjugates", thp
    glucose = _classify_by_smiles("OC[C@H]1O[C@@H](O)[C@H](O)[C@@H](O)[C@@H]1O")
    assert glucose["category"] == "Carbohydrates and carbohydrate conjugates"
    assert glucose["rule_id"].startswith("carbohydrate:sugar_ring")


def test_alkaloid_ring_nitrogen_is_low_confidence():
    """只凭含氮环判生物碱时降为 low，不冒充高置信鉴定。"""
    rec = _classify_by_smiles("Cn1c(=O)c2c(ncn2C)n(C)c1=O")
    assert rec["category"] == "Alkaloids and derivatives"
    assert rec["confidence"] == "low"
    assert rec["rule_id"] == "alkaloid:ring_nitrogen"


def test_structure_equivalent_smiles_consistent():
    """环编号/原子顺序不同但等价的 SMILES 得到相同类别与规则。"""
    pairs = [
        ("O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12",
         "O=c3c(O)c(-c4ccc(O)c(O)c4)oc4cc(O)cc(O)c34"),
        ("O=C(O)/C=C/c1ccc(O)c(O)c1", "OC(=O)/C=C/c1ccc(O)c(O)c1"),
    ]
    for first, second in pairs:
        rec_a, rec_b = _classify_by_smiles(first), _classify_by_smiles(second)
        assert rec_a["category"] == rec_b["category"], (first, second, rec_a, rec_b)
        assert rec_a["rule_id"] == rec_b["rule_id"], (first, second, rec_a, rec_b)


def test_name_aglycone_precedes_sugar_token():
    """名称候选先判苷元再判糖修饰；纯糖仍归糖。"""
    rec = _parse_compound_name("Quercetin-3-O-glucoside")
    assert rec["category"] == "Flavonoids"
    assert bool(rec["is_glycoside"]) is True
    glucose = _parse_compound_name("Glucose")
    assert glucose["category"] == "Carbohydrates and carbohydrate conjugates"
    assert bool(glucose["is_glycoside"]) is False


def test_classify_compound_structure_beats_broad_name():
    """结构特异骨架优先于宽泛苯环名称兜底。"""
    rec, source, conflict = _classify_compound(
        name="Phenylbenzene", smiles="O1c2ccccc2CC(O)C1c1ccccc1")
    assert rec["category"] == "Flavonoids", rec
    assert source == "smiles"
    assert conflict is False


def test_classify_compound_external_class_preserved_with_conflict():
    """可靠外部类别保留来源；与名称/结构推断冲突时保留双方。"""
    rec, source, conflict = _classify_compound(name="Caffeine", external_class="Flavonoids")
    assert rec["category"] == "Flavonoids"
    assert source == "external"
    assert conflict is True
    assert "Alkaloids and derivatives" in rec["alternative_categories"]


def test_molnetenhancer_structure_first_and_audit_columns(tmp_path):
    """MolNetEnhancer 输出结构优先分类与新审计列，糖苷不被糖化。"""
    e_path, n_path = _write_network(tmp_path)
    a_path = _write_annotation(tmp_path, [
        {"feature_id": "FT0001", "compound_name": "Phenyl compound",
         "smiles": "O1c2ccccc2CC(O)C1c1ccccc1"},
        {"feature_id": "FT0002", "compound_name": "Quercetin-3-O-glucoside"},
        {"feature_id": "FT0003", "compound_name": "Glucose"},
    ])
    out = os.path.join(tmp_path, "out_t4")
    molecular_networking_molnetenhancer_impl(
        network_edges_csv=e_path, network_nodes_csv=n_path,
        annotation_csv=a_path, output_dir=out)
    enh = pd.read_csv(os.path.join(out, "enhanced_nodes.csv"))
    for column in ["classification_rule", "classification_confidence", "is_glycoside",
                   "classification_ambiguous", "classification_alternatives",
                   "classification_external_conflict", "structure_evidence", "smiles_valid"]:
        assert column in enh.columns, column
    by_id = dict(zip(enh["feature_id"].astype(str), enh.to_dict("records")))
    assert by_id["FT0001"]["chemical_category"] == "Flavonoids"
    assert by_id["FT0001"]["chemical_classification_source"] == "smiles"
    assert str(by_id["FT0001"]["classification_rule"]).startswith("flavonoid:flavan-3-ol")
    assert by_id["FT0002"]["chemical_category"] == "Flavonoids"
    assert bool(by_id["FT0002"]["is_glycoside"]) is True
    assert by_id["FT0003"]["chemical_category"] == "Carbohydrates and carbohydrate conjugates"


# ─────────────────────────────────────────────────────────────────────────────
# 8. T6 连通分量布局（确定性、孤点独立区域、不改变节点/边）
# ─────────────────────────────────────────────────────────────────────────────

def test_component_layout_isolated_region_and_determinism():
    G = nx.Graph()
    G.add_edges_from([("A", "B"), ("B", "C")])
    G.add_edges_from([("D", "E")])
    G.add_nodes_from(["X", "Y", "Z"])
    pos, meta = _compute_layout_positions(G, "component")
    assert set(pos) == set(G.nodes())
    assert meta["method"] == "component"
    assert meta["seed"] == 42
    pos_again, _ = _compute_layout_positions(G, "component")
    assert pos == pos_again  # 同输入同坐标
    multi_y = [pos[n][1] for n in ("A", "B", "C", "D", "E")]
    single_y = [pos[n][1] for n in ("X", "Y", "Z")]
    assert max(single_y) < min(multi_y)

    def bbox(nodes):
        xs = [pos[n][0] for n in nodes]
        ys = [pos[n][1] for n in nodes]
        return min(xs), max(xs), min(ys), max(ys)

    x1a, x1b, y1a, y1b = bbox(["A", "B", "C"])
    x2a, x2b, y2a, y2b = bbox(["D", "E"])
    assert x1b < x2a or x2b < x1a or y1b < y2a or y2b < y1a


def test_component_layout_independent_of_insertion_order():
    """相同节点/边集合，插入顺序不同也得到相同分量坐标（sorted 子图重建）。"""
    def build(nodes, edges):
        G = nx.Graph()
        for node in nodes:
            G.add_node(node)
        for u, v in edges:
            G.add_edge(u, v)
        return G

    nodes = ["A", "B", "C", "D", "E", "X", "Y"]
    edges = [("A", "B"), ("B", "C"), ("D", "E")]
    pos_forward, _ = _compute_layout_positions(build(nodes, edges), "component")
    pos_reverse, _ = _compute_layout_positions(
        build(list(reversed(nodes)), list(reversed(edges))), "component")
    assert pos_forward == pos_reverse


def test_layout_auto_preserved_and_invalid_rejected():
    G = nx.path_graph(5)
    pos, meta = _compute_layout_positions(G, "auto")
    assert meta["method"] == "auto"
    assert set(pos) == set(G.nodes())
    with pytest.raises(ValueError, match="layout_method"):
        _compute_layout_positions(G, "bogus")


def test_e2e_component_layout_keeps_topology_and_is_deterministic(tmp_path):
    mgf, feat = _tiny_dataset(str(tmp_path))
    common = dict(
        input_mgf=mgf, input_feature_table=feat, metadata_csv=None,
        min_cosine=0.7, min_matched_peaks=4, fragment_tol=0.02,
        top_k=10, min_correlation=0.0,
    )
    out_auto = tmp_path / "out_auto"
    out_comp = tmp_path / "out_comp"
    molecular_networking_fbmn_impl(output_dir=str(out_auto), **common)
    molecular_networking_fbmn_impl(output_dir=str(out_comp), layout_method="component", **common)

    nodes_auto = pd.read_csv(out_auto / "fbmn_nodes.csv")
    nodes_comp = pd.read_csv(out_comp / "fbmn_nodes.csv")
    edges_auto = pd.read_csv(out_auto / "fbmn_edges.csv")
    edges_comp = pd.read_csv(out_comp / "fbmn_edges.csv")
    assert set(nodes_auto["feature_id"]) == set(nodes_comp["feature_id"])
    assert (set(zip(edges_auto["source"], edges_auto["target"]))
            == set(zip(edges_comp["source"], edges_comp["target"])))

    layout = pd.read_csv(out_comp / "network_layout.csv")
    assert set(layout["node_id"].astype(str)) == set(nodes_comp["feature_id"].astype(str))
    assert layout["x"].notna().all() and layout["y"].notna().all()

    out_comp2 = tmp_path / "out_comp2"
    molecular_networking_fbmn_impl(output_dir=str(out_comp2), layout_method="component", **common)
    layout2 = pd.read_csv(out_comp2 / "network_layout.csv")
    sort_cols = ["node_id"]
    pd.testing.assert_frame_equal(
        layout.sort_values(sort_cols).reset_index(drop=True),
        layout2.sort_values(sort_cols).reset_index(drop=True),
    )
