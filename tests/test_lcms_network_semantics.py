"""LC-MS 分子网络语义专项测试（交接 3.5 / 阶段二 5）。

覆盖：
  1. modified cosine 的联合 greedy：直接匹配与「前体位移」匹配放在同一候选池，
     唯一峰匹配、计数不重复；
  2. 独立参数 ``max_precursor_shift`` 控制候选谱对的最大前体质量差；
  3. 历史 PIMT 参数 ``precursor_tol_da`` 不再限制网络边；
  4. 谱库匹配的严格前体筛选保持独立、不被网络共享 helper 改动波及；
  5. 去噪语义审计（raw 强度过滤 → 前体窗口过滤 → 重归一化）；
  6. FBMN 端到端：不同前体但位移匹配的谱图能成边，旧调用签名兼容。

注意：``precursor_tol_da`` 语义修正是有意的破坏性变更；旧测试
``tests/test_gnps.py`` 与 ``tests/test_network_shifted_matching.py`` 中
仍断言旧行为的用例需由主 Agent 同步更新。
"""

import inspect

import numpy as np
import pandas as pd
import pytest

from src.tools import step12_molecular_networking as fbmn
from src.tools._shared import (
    _compute_all_vs_all_similarity,
    _compute_cosine_greedy,
    _greedy_match_candidates,
    _parse_mgf,
)
from src.tools.step10_library_matching import _precursor_filtered, _Spectrum
from src.tools.step12_molecular_networking import _apply_precursor_window_filter


# ─────────────────────────────────────────────────────────────────────────────
# 合成数据辅助
# ─────────────────────────────────────────────────────────────────────────────

def _spectrum(feature_id, precursor, masses, intensities=None):
    """构造 _parse_mgf 形状的谱图（sqrt + L2 归一化后的强度）。"""
    intensities = (
        np.ones(len(masses), dtype=float)
        if intensities is None
        else np.asarray(intensities, dtype=float)
    )
    norm = float(np.linalg.norm(intensities))
    return {
        "feature_id": feature_id,
        "precursor_mz": precursor,
        "rt": 100.0,
        "charge": "1+",
        "mz_array": np.asarray(masses, dtype=float),
        "intensity_array": intensities / norm if norm else intensities,
    }


def _write_mgf(path, spectra):
    """spectra: [(feature_id, precursor_mz, [(mz, intensity), ...]), ...]"""
    with open(path, "w", encoding="utf-8") as fh:
        for feature_id, precursor, peaks in spectra:
            fh.write("BEGIN IONS\n")
            fh.write(f"TITLE={feature_id}\n")
            fh.write(f"PEPMASS={precursor}\n")
            fh.write("RTINSECONDS=100.0\n")
            fh.write("CHARGE=1+\n")
            for mz, intensity in peaks:
                fh.write(f"{mz} {intensity}\n")
            fh.write("END IONS\n")


# ─────────────────────────────────────────────────────────────────────────────
# 1. 联合 direct + shifted greedy modified cosine
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("reverse", [False, True])
def test_direct_and_shifted_candidates_are_matched_together(reverse):
    """A[40,70]@100 与 B[41,71]@101：两个峰都靠前体位移匹配，余弦=1、匹配数=2。"""
    spectra = [_spectrum("A", 100.0, [40.0, 70.0]), _spectrum("B", 101.0, [41.0, 71.0])]
    if reverse:
        spectra.reverse()
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == 2
    assert edge["cosine"] == 1.0


def test_mixed_direct_and_shifted_peaks_form_one_edge():
    """同一谱对里 1 个峰直接匹配 + 2 个峰位移匹配 → 联合 greedy 计 3 个唯一峰。"""
    spectra = [
        _spectrum("A", 100.0, [40.0, 70.0, 120.0]),
        _spectrum("B", 101.0, [40.0, 71.0, 121.0]),
    ]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == 3
    assert edge["cosine"] == 1.0


def test_shift_disabled_uses_direct_matching_only():
    """关闭位移开关时，只有直接匹配计入：A[40,70]@100 vs B[40,71]@101 → 1 个匹配。"""
    spectra = [_spectrum("A", 100.0, [40.0, 70.0]), _spectrum("B", 101.0, [40.0, 71.0])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=False,
    )[0]
    assert edge["matched_peaks"] == 1
    assert edge["cosine"] == 0.5


def test_overlapping_direct_and_shifted_candidates_count_once():
    """直接与位移命中同一对峰时只计一次（唯一峰匹配）。"""
    spectra = [_spectrum("A", 100.0, [50.0]), _spectrum("B", 100.005, [50.0])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.02, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == 1
    assert edge["cosine"] == 1.0


def test_greedy_follows_peak_product_order():
    """前体位移候选(A50-B51)与直接候选(A51-B51)竞争时，按强度积取高者。"""
    spectra = [
        _spectrum("A", 100.0, [50.0, 51.0], [0.6, 0.8]),
        _spectrum("B", 101.0, [51.0]),
    ]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == 1
    assert edge["cosine"] == 0.8


@pytest.mark.parametrize("precursor", [None, 0.0, -1.0, float("nan"), float("inf")])
def test_unusable_precursor_falls_back_to_direct_only(precursor):
    spectra = [_spectrum("A", 100.0, [40.0, 70.0]), _spectrum("B", precursor, [40.0, 71.0])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == 1
    assert edge["cosine"] == 0.5


@pytest.mark.parametrize("offset, matched", [(0.005, 1), (0.04, 0)])
def test_shifted_match_still_requires_fragment_tolerance(offset, matched):
    spectra = [_spectrum("A", 100.0, [50.0]), _spectrum("B", 101.0, [51.0 + offset])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == matched
    assert edge["cosine"] == float(matched)


def test_greedy_helper_handles_empty_peak_arrays():
    empty = np.array([], dtype=float)
    score, matched = _greedy_match_candidates(
        empty, empty, np.array([51.0]), np.array([1.0]), 0.01, precursor_shift=-1.0,
    )
    assert (score, matched) == (0.0, 0)


def test_compute_cosine_greedy_compat_wrapper_keeps_shift_signature():
    mz = np.array([1.0, 1.0]) / np.sqrt(2)
    score, matched = _compute_cosine_greedy(
        np.array([40.0, 70.0]), mz, np.array([41.0, 71.0]), mz, 0.01, mz2_shift=1.0,
    )
    assert matched == 2
    assert score == pytest.approx(1.0, abs=1e-12)


# ─────────────────────────────────────────────────────────────────────────────
# 2. 独立 max_precursor_shift 候选上限 / precursor_tol_da 不限制网络
# ─────────────────────────────────────────────────────────────────────────────

def test_max_precursor_shift_caps_candidate_pairs():
    spectra = [
        _spectrum("A", 300.0, [100.0, 200.0]),
        _spectrum("B", 701.0, [100.0, 200.0]),
    ]
    allowed = _compute_all_vs_all_similarity(
        spectra, 0.02, 5, max_precursor_shift=500.0,
    )
    blocked = _compute_all_vs_all_similarity(
        spectra, 0.02, 5, max_precursor_shift=50.0,
    )
    assert len(allowed) == 1 and allowed[0]["matched_peaks"] == 2
    assert blocked == []


def test_zero_or_none_max_precursor_shift_means_unlimited():
    spectra = [
        _spectrum("A", 300.0, [100.0, 200.0]),
        _spectrum("B", 900.0, [100.0, 200.0]),
    ]
    for cap in (None, 0.0):
        edges = _compute_all_vs_all_similarity(spectra, 0.02, 5, max_precursor_shift=cap)
        assert len(edges) == 1, cap


def test_precursor_tol_da_does_not_limit_candidates_or_shift():
    """前体差 10 Da、precursor_tol_da=0.001，仍应通过位移匹配成边。"""
    spectra = [
        _spectrum("A", 300.0, [100.0, 200.0, 250.0]),
        _spectrum("B", 310.0, [110.0, 210.0, 260.0]),
    ]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.02, 5,
        precursor_tol_da=0.001,
        allow_shifted_fragment_matching=True,
        max_precursor_shift=500.0,
    )[0]
    assert edge["matched_peaks"] == 3
    assert edge["cosine"] == 1.0
    # 不显式给 max_precursor_shift 时 precursor_tol_da 同样不限制
    unlimited = _compute_all_vs_all_similarity(
        spectra, 0.02, 5, precursor_tol_da=0.001,
        allow_shifted_fragment_matching=True,
    )
    assert len(unlimited) == 1


# ─────────────────────────────────────────────────────────────────────────────
# 3. FBMN 端到端
# ─────────────────────────────────────────────────────────────────────────────

def _run_fbmn(tmp_path, monkeypatch, **overrides):
    """A@300 [100,180,200,250] 与 B@310 [110,180,210,260]：
    180 直接匹配，其余 3 个峰靠 10 Da 前体位移匹配。"""
    monkeypatch.setattr(fbmn, "generate_network_figures", lambda **kwargs: None)
    mgf = tmp_path / "net.mgf"
    _write_mgf(mgf, [
        ("A", 300.0, [(100.0, 1000), (180.0, 1000), (200.0, 1000), (250.0, 1000)]),
        ("B", 310.0, [(110.0, 1000), (180.0, 1000), (210.0, 1000), (260.0, 1000)]),
    ])
    table = tmp_path / "features.csv"
    pd.DataFrame({
        "feature_id": ["A", "B"],
        "S1": [1.0, 2.0], "S2": [2.0, 4.0], "S3": [3.0, 6.0],
    }).to_csv(table, index=False)
    output_dir = tmp_path / "out"
    params = {
        "input_mgf": str(mgf), "input_feature_table": str(table),
        "output_dir": str(output_dir), "min_cosine": 0.9, "min_matched_peaks": 3,
    }
    params.update(overrides)
    fbmn.molecular_networking_fbmn_impl(**params)
    return pd.read_csv(output_dir / "fbmn_edges.csv"), output_dir


@pytest.mark.parametrize("overrides, expected_edges", [
    # 不同前体靠位移匹配成边；precursor_tol_da 很小也不限制
    ({"allow_shifted_fragment_matching": True, "max_precursor_shift": 500.0,
      "precursor_tol_da": 0.001}, 1),
    # 关闭位移 → 无直接匹配
    ({"allow_shifted_fragment_matching": False, "max_precursor_shift": 500.0}, 0),
    # 独立上限小于 10 Da 前体差 → 候选被排除
    ({"allow_shifted_fragment_matching": True, "max_precursor_shift": 5.0}, 0),
])
def test_fbmn_joint_matching_and_independent_mass_cap(
    tmp_path, monkeypatch, overrides, expected_edges,
):
    edges, _ = _run_fbmn(tmp_path, monkeypatch, **overrides)
    assert len(edges) == expected_edges
    if expected_edges:
        assert edges.iloc[0]["matched_peaks"] == 4
        assert edges.iloc[0]["cosine"] == 1.0


def test_fbmn_summary_audits_network_parameters(tmp_path, monkeypatch):
    _, output_dir = _run_fbmn(
        tmp_path, monkeypatch,
        allow_shifted_fragment_matching=True, max_precursor_shift=400.0,
    )
    summary = (output_dir / "fbmn_summary.txt").read_text(encoding="utf-8")
    assert "max_precursor_shift=400.0 Da" in summary
    assert "precursor_tol_da=0.02 Da (legacy PIMT, 不限制网络)" in summary
    assert "allow_shifted_fragment_matching=True" in summary


def test_fbmn_old_signature_and_call_still_work(tmp_path, monkeypatch):
    signature = inspect.signature(fbmn.molecular_networking_fbmn_impl)
    old_names = [
        "input_mgf", "input_feature_table", "output_dir", "metadata_csv",
        "min_cosine", "min_matched_peaks", "fragment_tol", "top_k",
        "min_correlation",
    ]
    assert list(signature.parameters)[:len(old_names)] == old_names
    assert signature.parameters["precursor_tol_da"].default == 0.02
    assert signature.parameters["allow_shifted_fragment_matching"].default is False
    assert signature.parameters["max_precursor_shift"].default == 500.0

    _, output_dir = _run_fbmn(tmp_path, monkeypatch)  # 不传任何新参数
    for name in ("fbmn_network.graphml", "fbmn_edges.csv", "fbmn_nodes.csv",
                 "fbmn_clusters.csv", "fbmn_summary.txt"):
        assert (output_dir / name).is_file()


# ─────────────────────────────────────────────────────────────────────────────
# 4. 谱库严格前体匹配保持独立
# ─────────────────────────────────────────────────────────────────────────────

def test_library_strict_precursor_filter_is_unchanged():
    query = _Spectrum("query", 300.0, [(100.0, 1.0)])
    within = _Spectrum("within", 300.01, [(100.0, 1.0)])
    beyond = _Spectrum("beyond", 300.5, [(100.0, 1.0)])
    missing = _Spectrum("missing", None, [(100.0, 1.0)])

    assert not _precursor_filtered(query, within, 0.02)
    assert _precursor_filtered(query, beyond, 0.02)
    assert _precursor_filtered(query, missing, 0.02)
    assert not _precursor_filtered(query, beyond, None)


def test_library_module_does_not_use_network_shared_helper():
    """网络共享 helper 的语义变更不得波及谱库匹配模块。"""
    import src.tools.step10_library_matching as library_matching

    assert not hasattr(library_matching, "_compute_all_vs_all_similarity")
    assert not hasattr(library_matching, "_greedy_match_candidates")


# ─────────────────────────────────────────────────────────────────────────────
# 5. 去噪语义审计
# ─────────────────────────────────────────────────────────────────────────────

def test_denoising_order_raw_filter_then_precursor_window(tmp_path):
    """raw 绝对强度过滤（sqrt 前）→ 前体 ±17 Da 窗口过滤 → 剩余峰重归一化。"""
    mgf = tmp_path / "denoise.mgf"
    _write_mgf(mgf, [("D", 300.0, [(50.0, 5), (299.0, 500), (301.0, 400), (400.0, 2000)])])

    spectra = _parse_mgf(str(mgf), min_intensity=10.0)
    assert list(spectra[0]["mz_array"]) == [299.0, 301.0, 400.0]

    removed = _apply_precursor_window_filter(spectra, window_da=17.0)
    assert removed == 2
    assert list(spectra[0]["mz_array"]) == [400.0]
    assert np.isclose(np.linalg.norm(spectra[0]["intensity_array"]), 1.0)
