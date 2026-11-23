"""step10 谱库匹配工具单元测试（离线、合成数据，参照 tests/test_gnps.py 风格）。

被测对象：src/tools/step10_library_matching.py（按官方规范审计修订版）。
全部用例离线可跑：tmp_path 合成 MGF/MSP，相似度函数为纯 Python；
深度学习/查库权重相关仅测「缺失 → 回退」逻辑（monkeypatch 不存在的路径 /
_first_existing 返回 None），不依赖真实权重与网络。

覆盖（对应官方审计编号）：
A. 匹配内核（CS2/CS5/JS4）：容差窗口正确性、tol+1e-6 边界、贪心一对一、shift 方向
B. cosine（CS1-8）：相同谱=1、×1000 标度不变、intensity_power 0.5 vs 1.0、匹配后不二次归一化、前体位移
C. jaccard（JS1-3/6）：J=m/(nA+nB−m) 数值、强度/幂不敏感
D. spectral entropy（SE1-9）：相同谱=1（含 ×1000）、完全不重叠≈0、去噪、weighted 差异、质心合并
E. matchms 桥接（真机可选，skipif 保护）：_to_matchms_spectrum 归一化/clip、spec2vec pair 不抛断言
F. 权重回退（离线必须）：spec2vec/ms2deepscore/msbert/blink 缺失或不兼容 → fallback 模式 + reason
G. _run_library_match 端到端：5 查询 + MSP 参考库，CSV/mode.txt/top1/min_match_peaks
H. 参数默认值（inspect.signature）
"""

import inspect
import math
import os
import re
import sys
import types

import numpy as np
import pandas as pd
import pytest

import src.tools.step10_library_matching as step10
from src.tools.step10_library_matching import (
    BLINK_MASS_DIFFS,
    _Spectrum,
    _clean_spectrum_peaks,
    _cosine_similarity,
    _count_matching_peaks,
    _find_matching_peak_pairs,
    _greedy_one_to_one,
    _jaccard_similarity,
    _load_blink,
    _load_ms2deepscore,
    _load_msbert,
    _load_spec2vec,
    _msbert_checkpoint_complete,
    _spectral_entropy_similarity,
    _to_matchms_spectrum,
    library_match_blink_impl,
    library_match_cosine_impl,
    library_match_jaccard_impl,
    library_match_ms2deepscore_impl,
    library_match_msbert_impl,
    library_match_spec2vec_impl,
    library_match_spectral_entropy_impl,
)

# ============================= 真机依赖探测（skipif 条件） =============================
# 注：官方 pytest 命令已 export NUMBA_CACHE_DIR=/tmp/numba_cache；这里 setdefault
# 兜底，保证在任何离线环境 import matchms/spec2vec 时不写用户家目录缓存。
os.environ.setdefault("NUMBA_CACHE_DIR", "/tmp/numba_cache")

try:
    import matchms  # noqa: F401
    MATCHMS_AVAILABLE = True
except Exception:
    MATCHMS_AVAILABLE = False

try:
    import gensim  # noqa: F401
    from spec2vec import Spec2Vec  # noqa: F401
    SPEC2VEC_AVAILABLE = True
except Exception:
    SPEC2VEC_AVAILABLE = False

NEEDS_MATCHMS = pytest.mark.skipif(
    not MATCHMS_AVAILABLE, reason="matchms 不可用（离线环境），跳过 matchms 桥接用例"
)
NEEDS_SPEC2VEC = pytest.mark.skipif(
    not (MATCHMS_AVAILABLE and SPEC2VEC_AVAILABLE),
    reason="matchms/spec2vec/gensim 不可用，跳过 spec2vec 真机用例",
)

# ============================= 合成数据 helper（同 test_gnps 风格） =============================


def _mgf_block(feature_id: str, precursor_mz: float, peaks, rt: float = 100.0) -> str:
    """构造一张 MGF 谱图块（TITLE/PEPMASS/峰对）。"""
    lines = [
        "BEGIN IONS",
        f"TITLE={feature_id}",
        f"PEPMASS={precursor_mz}",
        f"RTINSECONDS={rt}",
        "CHARGE=1+",
    ]
    for mz, intensity in peaks:
        lines.append(f"{mz} {intensity}")
    lines.append("END IONS")
    return "\n".join(lines)


def _write_query_mgf(path, spectra) -> str:
    """把 spectra（list of dict: id/precursor/peaks）写入查询 MGF 文件。"""
    content = "\n".join(
        _mgf_block(sp["id"], sp["precursor"], sp["peaks"]) for sp in spectra
    )
    path.write_text(content, encoding="utf-8")
    return str(path)


def _write_feature_csv(path, entries: dict[str, float]) -> str:
    """写最小 differential_feature_table.csv（仅需存在；内容不参与匹配）。"""
    rows = ["Feature,mz"] + [f"{qid},{pm}" for qid, pm in entries.items()]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return str(path)


def _msp_block(s: _Spectrum) -> str:
    """构造一条 MSP 谱图块（Name/Precursormz/Num Peaks/峰对）。"""
    lines = [
        f"Name: {s.feature_id}",
        f"Precursormz: {s.precursor_mz}",
        f"Num Peaks: {len(s.peaks)}",
    ]
    for mz, intensity in s.peaks:
        lines.append(f"{mz} {intensity}")
    return "\n".join(lines)


def _write_msp_library(path, refs: list[_Spectrum]) -> str:
    """把参考谱列表写入 MSP 文件。"""
    content = "\n\n".join(_msp_block(s) for s in refs)
    path.write_text(content + "\n", encoding="utf-8")
    return str(path)


# ============================= A. 匹配内核 =============================


def test_match_window_within_tol_matches_over_tol_not():
    """验证点：Δmz≤tol 的峰对匹配，>tol 不匹配。"""
    # Δ=0.005 ≤ 0.02 → 匹配
    assert _find_matching_peak_pairs([(100.000, 1.0)], [(100.005, 1.0)], 0.02) == [(0, 0)]
    # Δ=0.05 > 0.02 → 不匹配
    assert _find_matching_peak_pairs([(100.000, 1.0)], [(100.050, 1.0)], 0.02) == []
    # 双侧边界内的多点窗口：100 ↔ 100.01（Δ0.01）、200 ↔ 200.015（Δ0.015）命中；
    # 300 侧无候选（400 与 300 差 100 Da > tol）
    pairs = _find_matching_peak_pairs(
        [(100.0, 1.0), (200.0, 1.0), (300.0, 1.0)],
        [(100.01, 1.0), (200.015, 1.0), (400.0, 1.0)],
        0.02,
    )
    assert sorted(pairs) == [(0, 0), (1, 1)]


def test_match_window_boundary_1e6():
    """验证点：边界含 tol+1e-6（CS5 的 adj_tolerance）——恰好 tol 处匹配，
    超出 tol+1e-6 不匹配（浮点边界规避语义）。"""
    # Δ=0.02 恰好在 tol 上：0.02 ≤ 0.02+1e-6 → 匹配
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(100.02, 1.0)], 0.02) == [(0, 0)]
    # Δ=0.020002 > tol+1e-6（0.020001）→ 不匹配
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(100.020002, 1.0)], 0.02) == []
    # 负向边界对称
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(99.98, 1.0)], 0.02) == [(0, 0)]
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(99.979998, 1.0)], 0.02) == []


def test_match_greedy_one_to_one_no_reuse():
    """验证点：贪心一对一——同一峰不重复使用（一个 b 峰被两个 a 峰命中时只取一次）。"""
    # q 两峰(100, 100.01) 都落在 r 单峰(100.005) 的容差窗口内 → 只允许 1 对
    pairs = _find_matching_peak_pairs([(100.0, 1.0), (100.01, 1.0)], [(100.005, 1.0)], 0.02)
    assert len(pairs) == 1
    # 密度谱：交叉候选全部唯一使用
    pairs = _find_matching_peak_pairs(
        [(100.0, 1.0), (100.015, 1.0)],
        [(100.008, 1.0), (100.028, 1.0)],
        0.02,
    )
    assert sorted(pairs) == [(0, 0), (1, 1)]
    used_a = [i for i, _j in pairs]
    used_b = [j for _i, j in pairs]
    assert len(set(used_a)) == len(used_a), "a 侧峰重复匹配"
    assert len(set(used_b)) == len(used_b), "b 侧峰重复匹配"


def test_match_shift_direction():
    """验证点：内核 shift 作用于 b（ref）侧——shift=s 时 b 峰位置 ≈ mz_a − s。"""
    # shift=+5：b 峰在 mz_a−5 处命中
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(95.0, 1.0)], 0.02, shift=5.0) == [(0, 0)]
    # shift=+5：b 峰在 mz_a+5 处不命中（方向相反）
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(105.0, 1.0)], 0.02, shift=5.0) == []
    # shift=−5：b 峰在 mz_a+5 处命中
    assert _find_matching_peak_pairs([(100.0, 1.0)], [(105.0, 1.0)], 0.02, shift=-5.0) == [(0, 0)]


def test_count_matching_peaks_binary_one_to_one():
    """验证点：_count_matching_peaks 与贪心内核同一口径（一对一匹配峰数）。"""
    q = [(100.0, 1.0), (200.0, 1.0), (300.0, 1.0)]
    r = [(100.01, 1.0), (200.0, 1.0), (500.0, 1.0)]
    assert _count_matching_peaks(q, r, 0.02) == 2
    assert _count_matching_peaks(q, [(110.0, 1.0), (210.0, 1.0)], 0.02) == 0
    assert _count_matching_peaks(q, q, 0.02) == 3


# ============================= B. cosine =============================


def test_cosine_identical_spectrum_is_one():
    """验证点：相同谱 → 1.0（全匹配 + L2 归一化权重点积）。"""
    q = [(100.0, 500), (150.0, 1000), (200.0, 2000), (250.0, 1500), (300.0, 700)]
    score = _cosine_similarity(q, q, 0.02)
    assert score == pytest.approx(1.0, abs=1e-9)


def test_cosine_scale_invariance_x1000():
    """验证点：强度标度 ×1000 不变（sqrt+L2 的标度不变性）——部分匹配亦不变。"""
    q = [(100.0, 3), (200.0, 5), (300.0, 7), (400.0, 9), (500.0, 11)]
    r = [(100.0, 7), (300.0, 13)]  # 部分匹配 {100, 300}
    s1 = _cosine_similarity(q, r, 0.02)
    s2 = _cosine_similarity([(mz, i * 1000) for mz, i in q], [(mz, i * 1000) for mz, i in r], 0.02)
    assert s1 == pytest.approx(s2, abs=1e-12)
    assert 0.0 < s1 < 1.0  # 部分匹配介于 0~1 之间
    # 相同谱 ×1000 仍为 1.0
    assert _cosine_similarity(q, [(mz, i * 1000) for mz, i in q], 0.02) == pytest.approx(1.0, abs=1e-9)


def test_cosine_intensity_power_sqrt_differs_from_linear():
    """验证点：intensity_power=0.5（sqrt）与 1.0（线性）在强度不均衡谱上给出不同分数，
    且 sqrt 弱化最强峰主导 → 分数更高（modified-cosine 语义）。"""
    a = [(100.0, 1), (150.0, 2)]
    b = [(100.0, 2), (150.0, 1)]
    s_sqrt = _cosine_similarity(a, b, 0.02, intensity_power=0.5)
    s_linear = _cosine_similarity(a, b, 0.02, intensity_power=1.0)
    assert abs(s_sqrt - s_linear) > 1e-3
    assert s_sqrt > s_linear


def test_cosine_no_second_normalization_after_match():
    """验证点：匹配后不二次归一化——部分匹配分数低于全匹配（否则会被重标到 1.0）。"""
    q = [(100.0, 5), (200.0, 5), (300.0, 5), (400.0, 5), (500.0, 5)]
    r = q[:3]  # 只有 3 个峰与 q 匹配
    full = _cosine_similarity(q, q, 0.02)
    partial = _cosine_similarity(q, r, 0.02)
    assert full == pytest.approx(1.0, abs=1e-9)
    assert partial < full - 1e-6
    assert partial == pytest.approx(3.0 / math.sqrt(15.0), abs=1e-9)  # 3/(√5·√3)


def test_cosine_precursor_shift():
    """验证点：use_precursor_shift 开启时两谱仅差前体位移（峰 m/z 整体平移 50 Da）得非零分；
    关闭时 ≈0。"""
    q = [(100.0, 5), (160.0, 10), (220.0, 20), (280.0, 15), (340.0, 7)]
    r = [(150.0, 5), (210.0, 10), (270.0, 20), (330.0, 15), (390.0, 7)]  # 整体 +50 Da
    off = _cosine_similarity(
        q, r, 0.02, use_precursor_shift=False, precursor_mz_q=1000.0, precursor_mz_r=1050.0
    )
    on = _cosine_similarity(
        q, r, 0.02, use_precursor_shift=True, precursor_mz_q=1000.0, precursor_mz_r=1050.0
    )
    assert off < 1e-9  # 未开位移：没有窗口内峰对
    assert on == pytest.approx(1.0, abs=1e-9)  # 位移 50 Da 全匹配


# ============================= C. jaccard =============================


def test_jaccard_numeric_3_of_10():
    """验证点：J = m/(nA+nB−m)——3 共峰 / (5+5) → 3/7。"""
    a = [(100.0, 1), (150.0, 1), (200.0, 1), (700.0, 1), (800.0, 1)]
    b = [(100.0, 1), (150.0, 1), (200.0, 1), (900.0, 1), (1000.0, 1)]
    assert _jaccard_similarity(a, b, 0.02) == pytest.approx(3.0 / 7.0, abs=1e-12)
    # 4 共峰 → 4/(5+5−4)=2/3
    b4 = [(100.0, 1), (150.0, 1), (200.0, 1), (900.0, 1), (700.0, 1)]
    assert _jaccard_similarity(a, b4, 0.02) == pytest.approx(2.0 / 3.0, abs=1e-12)
    # 相同谱 → 1.0；完全不重叠 → 0.0
    assert _jaccard_similarity(a, a, 0.02) == pytest.approx(1.0, abs=1e-12)
    assert _jaccard_similarity(a, [(110.0, 1), (160.0, 1)], 0.02) == 0.0


def test_jaccard_intensity_and_power_invariant():
    """验证点：二元集合语义——强度大小与 intensity_power 不影响结果（JS3）。"""
    a = [(100.0, 1), (200.0, 100000), (300.0, 1)]
    b_weak = [(100.0, 2), (200.0, 3), (500.0, 1)]
    b_strong = [(100.0, 9000), (200.0, 7000), (500.0, 8000)]
    assert _jaccard_similarity(a, b_weak, 0.02) == pytest.approx(2.0 / 4.0, abs=1e-12)
    assert _jaccard_similarity(a, b_strong, 0.02) == pytest.approx(2.0 / 4.0, abs=1e-12)
    assert _jaccard_similarity(a, b_weak, 0.02, intensity_power=0.5) == pytest.approx(
        _jaccard_similarity(a, b_weak, 0.02, intensity_power=1.0), abs=1e-12
    )


# ============================= D. spectral entropy =============================


def test_se_identical_one_incl_scale():
    """验证点：相同谱 → 1.0，含强度标度 ×1000 仍 1.0（SE2 等权混合 ΣI=1 的标度不变性）。"""
    q = [(100.0, 10), (200.0, 1000), (300.0, 500), (400.0, 2), (500.0, 1)]
    assert _spectral_entropy_similarity(q, q, 0.02) == pytest.approx(1.0, abs=1e-6)
    scaled = [(mz, i * 1000) for mz, i in q]
    assert _spectral_entropy_similarity(q, scaled, 0.02) == pytest.approx(1.0, abs=1e-6)


def test_se_disjoint_near_zero():
    """验证点：完全不重叠（峰 m/z 平移 500 Da）→ 0.0。"""
    q = [(100.0, 10), (200.0, 1000), (300.0, 500), (400.0, 2), (500.0, 1)]
    disjoint = [(mz + 500.0, i) for mz, i in q]
    assert _spectral_entropy_similarity(q, disjoint, 0.02) == pytest.approx(0.0, abs=1e-9)


def test_se_denoise_noise_threshold():
    """验证点：去噪生效——noise_threshold=0.01 时加低强度噪声峰分数不变；
    noise_threshold=0（禁用去噪）时分数变化。"""
    q = [(100.0, 10), (200.0, 1000), (300.0, 500), (400.0, 2), (500.0, 1)]
    qn = q + [(600.0, 0.5)]  # 0.5 < 0.01 * max(1000) = 10 → 应被去噪
    s_base = _spectral_entropy_similarity(q, q, 0.02, noise_threshold=0.01)
    s_noised = _spectral_entropy_similarity(q, qn, 0.02, noise_threshold=0.01)
    assert s_noised == pytest.approx(s_base, abs=1e-9)  # 噪声峰被剔除，与不噪声完全相同
    s_raw = _spectral_entropy_similarity(q, qn, 0.02, noise_threshold=0.0)
    assert abs(s_raw - s_base) > 1e-4  # 去噪关闭后噪声峰改变混合权重 → 分数变化


def test_se_weighted_default_differs_from_unweighted():
    """验证点：weighted=True（默认 SE6 加权变体）与 False 分数不同（部分重叠 + 强度偏斜谱）。"""
    q = [(100.0, 1), (200.0, 900), (300.0, 800), (400.0, 700), (500.0, 600), (600.0, 500)]
    r = [(100.0, 2), (200.0, 950), (300.0, 850), (700.0, 800), (800.0, 750), (900.0, 700)]
    s_w = _spectral_entropy_similarity(q, r, 0.02, weighted=True)
    s_u = _spectral_entropy_similarity(q, r, 0.02, weighted=False)
    assert abs(s_w - s_u) > 1e-4


def test_se_centroid_merge_weighted_mz():
    """验证点：质心合并（SE4）——2×tol 窗内的相邻峰合并为强度加权平均 m/z 与强度求和。"""
    merged = _clean_spectrum_peaks([(100.000, 100.0), (100.010, 300.0)], 0.02, noise_threshold=0.0)
    assert len(merged) == 1
    assert merged[0][0] == pytest.approx((100.000 * 100 + 100.010 * 300) / 400.0, abs=1e-6)
    assert merged[0][1] == pytest.approx(1.0, abs=1e-9)  # ΣI=1 归一化
    # 间距 > 2×tol 的峰不合并
    separate = _clean_spectrum_peaks([(100.0, 1.0), (100.05, 1.0)], 0.02, noise_threshold=0.0)
    assert len(separate) == 2


# ============================= E. matchms 桥接（真机可选，skipif 保护） =============================


@NEEDS_MATCHMS
def test_to_matchms_spectrum_normalizes_and_clips():
    """验证点：_to_matchms_spectrum 输出非 None，强度已归一化（max≤1）、m/z≤1000、
    峰数 ≥5（官方预处理链 S2V-1/2 语义）。"""
    raw = _Spectrum(
        "Q1", 500.0,
        [(100.5, 50000), (150.2, 30000), (200.8, 20000), (250.1, 10000), (300.4, 5000)],
    )
    ms = _to_matchms_spectrum(raw)
    assert ms is not None
    assert float(ms.intensities.max()) <= 1.0 + 1e-9  # normalize_intensities: 最大峰=1.0
    assert float(ms.peaks.mz.max()) < 1000.0  # select_by_mz [0, 1000) 上界
    assert len(ms.peaks.mz) >= 5  # require_minimum_number_of_peaks(5)


@NEEDS_SPEC2VEC
def test_spec2vec_pair_preprocessed_no_assertion_error():
    """验证点：未归一化（标度相当于万级）谱经官方预处理转换后，spec2vec pair
    不抛 AssertionError，分数有限且 ≥0（相同谱 ≈1.0）。（用离线训练的极小
    Word2Vec 构造真实 Spec2Vec scorer，不 mock spec2vec。）"""
    from gensim.models import Word2Vec
    from spec2vec import Spec2Vec

    mz_set = (100.5, 150.2, 200.8, 250.1, 300.4)
    peaks_q = [(mz, 50000 - 10000 * i) for i, mz in enumerate(mz_set)]
    peaks_r_diff = [(101.0, 1), (151.0, 2), (201.0, 3), (251.0, 4), (301.0, 5)]

    tokens = [f"peak@{mz:.2f}" for mz in mz_set] + [
        f"peak@{mz:.2f}" for mz, _i in peaks_r_diff
    ]
    rng = np.random.default_rng(0)
    docs = [rng.permutation(tokens).tolist() for _ in range(30)]
    w2v = Word2Vec(docs, vector_size=16, window=4, min_count=1, workers=1, epochs=20, seed=1, sg=1)
    scorer = Spec2Vec(w2v, intensity_weighting_power=0.5, allowed_missing_percentage=10.0, progress_bar=False)

    q = _Spectrum("Q1", 500.0, peaks_q)
    r_ident = _Spectrum("R1", 500.0, peaks_q)
    r_diff = _Spectrum("R2", 500.0, peaks_r_diff)
    ms_q = _to_matchms_spectrum(q)
    ms_ident = _to_matchms_spectrum(r_ident)
    ms_diff = _to_matchms_spectrum(r_diff)
    assert ms_q is not None and ms_ident is not None and ms_diff is not None

    s_ident = scorer.pair(ms_ident, ms_q)  # 不得抛 AssertionError
    s_diff = scorer.pair(ms_diff, ms_q)
    assert math.isfinite(float(s_ident)) and float(s_ident) >= 0.0
    assert float(s_ident) >= 0.99  # 相同谱 → ≈1.0
    assert math.isfinite(float(s_diff)) and float(s_diff) >= 0.0


# ============================= F. 权重回退逻辑（离线必须） =============================


def test_load_spec2vec_fallback_on_missing_weights(monkeypatch):
    """验证点：权重缺失（显式路径不存在 + 候选探测全空）→ fallback 模式 +
    非空 reason（不抛异常、不加载真实权重）。"""
    monkeypatch.setattr(step10, "_first_existing", lambda paths: None)
    scorer, mode, reason = _load_spec2vec("/nonexistent/spec2vec.model", 0.5, 7.0)
    assert scorer is None
    assert mode == "spec2vec_fallback_cosine"
    assert reason  # 明确说明缺失原因，非静默降级
    assert "spec2vec" in reason.lower()


def test_load_ms2deepscore_fallback_on_missing_weights(monkeypatch):
    """验证点：ms2deepscore 权重缺失 → fallback 模式 + 非空 reason。"""
    monkeypatch.setattr(step10, "_first_existing", lambda paths: None)
    scorer, mode, reason = _load_ms2deepscore("/nonexistent/ms2deepscore_model.pt", "positive")
    assert scorer is None
    assert mode == "ms2deepscore_fallback_spectral_entropy"
    assert reason
    # 显式路径不存在的分支同样回退
    scorer2, mode2, _reason2 = _load_ms2deepscore("/nonexistent/ms2deepscore_model.pt", "negative")
    assert scorer2 is None and mode2 == "ms2deepscore_fallback_spectral_entropy"


def test_load_msbert_fallback_on_missing_dir(monkeypatch, tmp_path):
    """验证点：MS-BERT checkpoint 目录缺失 → fallback 模式 + 受限原因（MSB-2/3/5）。"""
    monkeypatch.setattr(step10, "_repo_root", lambda: str(tmp_path / "no_models"))
    resource, mode, reason = _load_msbert(None)
    assert resource is None
    assert mode == "msbert_fallback_spectral_entropy"
    assert "MS-BERT" in reason
    # 显式指定不存在的目录同样回退
    resource2, mode2, _reason2 = _load_msbert(str(tmp_path / "nope"))
    assert resource2 is None and mode2 == "msbert_fallback_spectral_entropy"


def test_msbert_checkpoint_complete_scenarios(tmp_path):
    """验证点：目录完整性校验（MSB-5）三种场景——完整 / 缺 tokenizer / 只有 config.json。"""
    full = tmp_path / "full"
    full.mkdir()
    (full / "config.json").write_text("{}", encoding="utf-8")
    (full / "model.safetensors").write_text("w", encoding="utf-8")
    (full / "tokenizer.json").write_text("{}", encoding="utf-8")
    ok, why = _msbert_checkpoint_complete(str(full))
    assert ok is True and why == ""

    no_tok = tmp_path / "no_tokenizer"
    no_tok.mkdir()
    (no_tok / "config.json").write_text("{}", encoding="utf-8")
    (no_tok / "model.safetensors").write_text("w", encoding="utf-8")
    ok, why = _msbert_checkpoint_complete(str(no_tok))
    assert ok is False and "tokenizer" in why

    only_cfg = tmp_path / "only_config"
    only_cfg.mkdir()
    (only_cfg / "config.json").write_text("{}", encoding="utf-8")
    ok, why = _msbert_checkpoint_complete(str(only_cfg))
    assert ok is False and "权重" in why

    empty = tmp_path / "empty"
    empty.mkdir()
    ok, why = _msbert_checkpoint_complete(str(empty))
    assert ok is False and "config.json" in why


def test_load_blink_pickle_failure_reports_sklearn(monkeypatch, tmp_path):
    """验证点：pickle 加载失败时 reason 含「sklearn」字样与版本号（BLK-1）。

    确定性构造：写入非法字节的「坏权重文件」（pickle.load 必然抛异常），与真实官方
    权重在 sklearn 版本不兼容时的失败分支一致；blink 包用 sys.modules 桩保证离线
    确定性（不依赖 blink 是否安装）。
    """
    monkeypatch.setitem(sys.modules, "blink", types.ModuleType("blink"))
    bad = tmp_path / "bad_model.pickle"
    bad.write_bytes(b"this is not a valid pickle payload")
    resource, mode, reason = _load_blink(str(bad), str(bad), "positive")
    assert resource is None
    assert mode == "blink_fallback_cosine"
    assert "加载失败" in reason
    assert "sklearn" in reason, f"reason 应含 sklearn 字样: {reason}"
    assert re.search(r"\d+\.\d+(\.\d+)?", reason), f"reason 应含 sklearn 版本号: {reason}"
    assert "1.0.2" in reason  # 官方环境固定 scikit-learn=1.0.2 的提示也在


@pytest.mark.integration
def test_load_blink_current_env_incompatibility():
    """验证点：当前环境实测官方 BLINK pickle（scikit-learn 1.0.2 训练）——若
    pickle.load 失败则回退且 reason 含 sklearn 版本；若环境实际可加载则 skip
    （说明不兼容分支未触发，属于环境变化而非被测代码问题）。"""
    resource, mode, reason = _load_blink(None, None, "positive")
    if mode == "blink_pretrained":
        pytest.skip("当前环境可加载官方 BLINK 权重，sklearn 不兼容分支未触发")
    assert mode == "blink_fallback_cosine"
    if "sklearn" in reason:
        assert re.search(r"\d+\.\d+(\.\d+)?", reason), f"reason 缺少 sklearn 版本号: {reason}"
    else:
        assert "不存在" in reason or "不可用" in reason, f"非预期 reason: {reason}"


def test_blink_mass_diffs_constant():
    """验证点：BLINK_MASS_DIFFS 为官方 16 值序列（与官方 README Training Lists 一致）。"""
    assert len(BLINK_MASS_DIFFS) == 16
    assert BLINK_MASS_DIFFS[0] == 0.0
    assert BLINK_MASS_DIFFS[1] == pytest.approx(14.0157, abs=1e-6)


# ============================= G. _run_library_match 端到端（合成数据） =============================

_E2E_QUERIES = [
    {"id": "Q1", "precursor": 500.5,
     "peaks": [(100.0, 500), (110.0, 400), (120.0, 300), (130.0, 200), (140.0, 100)]},
    {"id": "Q2", "precursor": 600.5,
     "peaks": [(200.0, 100), (210.0, 200), (220.0, 300), (230.0, 400), (240.0, 500)]},
    {"id": "Q3", "precursor": 700.5,
     "peaks": [(300.0, 500), (310.0, 100), (320.0, 200), (330.0, 300), (340.0, 400)]},
    {"id": "Q4", "precursor": 800.5,
     "peaks": [(400.0, 400), (410.0, 300), (420.0, 200), (430.0, 100), (440.0, 500)]},
    {"id": "Q5", "precursor": 900.5,
     "peaks": [(500.0, 300), (510.0, 400), (520.0, 500), (530.0, 200), (540.0, 100)]},
]

_E2E_REFS = [
    *[
        _Spectrum(f"ref_{q['id']}", q["precursor"], q["peaks"])  # 1:1 复制查询谱
        for q in _E2E_QUERIES
    ],
    _Spectrum("ref_D1", 650.0, [(650.0, 500), (660.0, 300), (670.0, 200), (680.0, 400), (690.0, 100)]),
    _Spectrum("ref_D2", 950.0, [(950.0, 100), (960.0, 200), (970.0, 300), (980.0, 400), (990.0, 500)]),
]

_REQUIRED_COLUMNS = ["feature_id", "match", "ref_id", "score", "n_matched_peaks", "mode"]


def _e2e_input(tmp_path) -> tuple[str, str]:
    """构造 E2E 输入目录：differential_spectra.mgf + feature_table.csv + 参考 MSP 库。

    返回 (输入目录, 参考谱库路径)。
    """
    _write_query_mgf(tmp_path / "differential_spectra.mgf", _E2E_QUERIES)
    _write_feature_csv(
        tmp_path / "differential_feature_table.csv",
        {q["id"]: q["precursor"] for q in _E2E_QUERIES},
    )
    ref_path = _write_msp_library(tmp_path / "reference_library.msp", _E2E_REFS)
    return str(tmp_path), ref_path


@pytest.mark.parametrize(
    "tool_name,mode",
    [
        ("library_match_cosine", "cosine"),
        ("library_match_jaccard", "jaccard"),
        ("library_match_spectral_entropy", "spectral_entropy"),
    ],
    ids=["cosine", "jaccard", "spectral_entropy"],
)
def test_library_match_end_to_end(tmp_path, tool_name: str, mode: str):
    """验证点（3 个纯算法工具共用）：输出 CSV 存在且列齐全、相同谱 top1 命中、
    mode.txt 实际模式写对。"""
    input_dir, ref_path = _e2e_input(tmp_path)
    out = tmp_path / "out"
    params = {
        "input_dir": str(input_dir),
        "output_dir": str(out),
        "reference_path": ref_path,
        "top_k": 3,
    }
    if tool_name == "library_match_cosine":
        library_match_cosine_impl(**params)
    elif tool_name == "library_match_jaccard":
        library_match_jaccard_impl(**params)
    else:
        library_match_spectral_entropy_impl(**params)

    out_csv = out / f"{tool_name}_result.csv"
    out_mode = out / f"{tool_name}_mode.txt"
    assert out_csv.exists(), f"缺失结果 CSV: {out_csv}"
    assert out_mode.exists(), f"缺失模式文件: {out_mode}"

    df = pd.read_csv(out_csv)
    missing_cols = [c for c in _REQUIRED_COLUMNS if c not in df.columns]
    assert not missing_cols, f"结果 CSV 缺列: {missing_cols}"
    assert df["mode"].tolist() == [mode] * len(df), "mode 列与工具实际模式不一致"

    # 相同谱 top1 命中：每个查询的分数最高行为其 1:1 复制条目
    for q in _E2E_QUERIES:
        qid = q["id"]
        group = df[df["feature_id"] == qid]
        assert len(group) >= 1, f"{qid} 无匹配行"
        top = group.loc[group["score"].idxmax()]
        assert top["ref_id"] == f"ref_{qid}", f"{qid} top1 应为 ref_{qid}，实际 {top['ref_id']}"
        assert top["score"] == pytest.approx(1.0, abs=1e-6), f"{qid} top1 分数应≈1.0"
        assert int(top["n_matched_peaks"]) == 5, f"{qid} 一对一匹配峰数应为 5"

    mode_txt = out_mode.read_text(encoding="utf-8")
    assert f"tool={tool_name}" in mode_txt
    assert f"actual_mode={mode}" in mode_txt
    assert "reference_source=" in mode_txt and "reference_library.msp" in mode_txt


def test_min_match_peaks_default_vs_zero(tmp_path):
    """验证点：min_match_peaks 过滤口径——默认 3：只保留 ≥3 个一对一匹配峰的条目；
    min_match_peaks=0：2 个匹配峰的弱匹配也保留（cosine 工具）。"""
    queries = [{"id": "QX", "precursor": 500.0, "peaks": [(100.0, 1), (200.0, 1), (300.0, 1)]}]
    refs = [
        _Spectrum("ref_full", 500.0, [(100.0, 1), (200.0, 1), (300.0, 1)]),  # 3/3 匹配
        _Spectrum("ref_partial", 500.0, [(100.0, 1), (200.0, 1), (400.0, 1)]),  # 仅 2/3 匹配
    ]
    mgf = _write_query_mgf(tmp_path / "differential_spectra.mgf", queries)
    _write_feature_csv(tmp_path / "differential_feature_table.csv", {"QX": 500.0})
    ref_path = _write_msp_library(tmp_path / "reference_library.msp", refs)

    def _run(min_match_peaks: int, out_sub: str) -> pd.DataFrame:
        out = tmp_path / out_sub
        library_match_cosine_impl(
            input_dir=str(tmp_path),
            output_dir=str(out),
            reference_path=ref_path,
            min_score=0.1,
            top_k=3,
            min_match_peaks=min_match_peaks,
        )
        return pd.read_csv(out / "library_match_cosine_result.csv")

    df_default = _run(3, "out_default")
    df_zero = _run(0, "out_zero")

    # 默认 3：ref_partial（n=2 < 3）被剔除，只保留 ref_full
    assert (df_default["ref_id"] == "ref_partial").sum() == 0, "min_match_peaks=3 不应保留 2 峰匹配"
    assert (df_default["ref_id"] == "ref_full").sum() == 1
    # min_match_peaks=0：ref_partial 保留，且 score=2/3、n_matched_peaks=2
    row = df_zero[df_zero["ref_id"] == "ref_partial"]
    assert len(row) == 1, "min_match_peaks=0 应保留 2 峰匹配条目"
    assert float(row["score"].iloc[0]) == pytest.approx(2.0 / 3.0, abs=1e-6)
    assert int(row["n_matched_peaks"].iloc[0]) == 2


@pytest.mark.parametrize("precursor_options,expected", [
    ({}, {"near"}),
    ({"precursor_mz_tol_da": None}, {"near", "analog"}),
])
def test_cosine_default_excludes_mass_mismatches_but_allows_explicit_analog_search(
    tmp_path, precursor_options, expected
):
    peaks = [(50.0, 100), (75.0, 50), (100.0, 25)]
    _write_query_mgf(tmp_path / "differential_spectra.mgf", [
        {"id": "query", "precursor": 200.0, "peaks": peaks},
    ])
    _write_feature_csv(tmp_path / "differential_feature_table.csv", {"query": 200.0})
    reference = _write_msp_library(tmp_path / "library.msp", [
        _Spectrum("near", 200.01, peaks),
        _Spectrum("analog", 300.0, peaks),
    ])
    out = tmp_path / "out"

    library_match_cosine_impl(str(tmp_path), str(out), reference_path=reference, **precursor_options)

    results = pd.read_csv(out / "library_match_cosine_result.csv")
    assert set(results["ref_id"]) == expected


# ============================= H. 参数默认值（inspect.signature） =============================


def test_impl_defaults_mz_tol_da():
    """验证点：7 个 impl 的 mz_tol_da 默认值。

    注意（发现项）：官方审计将 classic 三工具统一为 0.02 Da；matchms 生态四工具
    （spec2vec/ms2deepscore/blink/msbert）按各自官方默认保持 0.01 Da——与「7 个
    全 0.02」的直观预期有出入，断言按实际代码逐一记录。
    """
    sig = inspect.signature
    assert sig(library_match_cosine_impl).parameters["mz_tol_da"].default == 0.02
    assert sig(library_match_jaccard_impl).parameters["mz_tol_da"].default == 0.02
    assert sig(library_match_spectral_entropy_impl).parameters["mz_tol_da"].default == 0.02
    assert sig(library_match_spec2vec_impl).parameters["mz_tol_da"].default == 0.01
    assert sig(library_match_ms2deepscore_impl).parameters["mz_tol_da"].default == 0.01
    assert sig(library_match_blink_impl).parameters["mz_tol_da"].default == 0.01
    assert sig(library_match_msbert_impl).parameters["mz_tol_da"].default == 0.01


def test_impl_defaults_key_params():
    """验证点：cosine intensity_power 默认 0.5（sqrt）、entropy weighted 默认 True、
    spec2vec allowed_missing_percentage 默认 10。"""
    sig = inspect.signature
    assert sig(library_match_cosine_impl).parameters["intensity_power"].default == 0.5
    assert sig(library_match_spectral_entropy_impl).parameters["weighted"].default is True
    assert sig(library_match_spec2vec_impl).parameters["allowed_missing_percentage"].default == 10.0
    # JS3：jaccard 保留 intensity_power 签名（默认 1.0）不再生效
    assert sig(library_match_jaccard_impl).parameters["intensity_power"].default == 1.0

# ============================= I. 参考库元数据解析 + 结果列扩展 =============================


def _write_msp(path, blocks: list[str]) -> str:
    """把 msp 块（含头字段与峰行）写入临时文件。"""
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return str(path)


def test_msp_metadata_parsing_gnps_and_mona(tmp_path):
    """验证点：MSP 参考库化合物元数据解析（GNPS 大写方言 + MoNA 标题方言 + ionmode 归一化）。

    GNPS 库头：INCHIKEY/SMILES/FORMULA/IONMODE: Positive
    MoNA 库头：InChIKey/Ion_mode: P/Formula（无 SMILES）
    """
    from src.tools.step10_library_matching import _parse_msp

    gnps = _write_msp(tmp_path / "gnps.msp", [
        "NAME: CmpdA\nPRECURSORMZ: 313.09\nFORMULA: C14H16O8\nINCHIKEY: RUEPXZDDWQCITK-HWKANZROSA-N\n"
        "SMILES: CC(O)C\nIONMODE: Positive\nNum Peaks: 2\n100.0 10\n200.0 20",
        "NAME: CmpdB\nPRECURSORMZ: 100.0\nFormula: C5H5N5\nInChIKey: ABCDEF-UHFFFAOYSA-N\n"
        "SMILES: C1=C2NC=NC2=NC=N1\nIon_mode: N\nNum Peaks: 1\n50.0 5",
    ])
    mona = _write_msp(tmp_path / "mona.msp", [
        "Name: CmpdC\nPrecursorMZ: 247.9\nFormula: C12H10ClN3O\nInChIKey: GPXLRLUVLMHHIK-UHFFFAOYSA-N\n"
        "Ion_mode: P\nCollision_energy: 40 V\nNum Peaks: 1\n66.0 30",
    ])
    specs = _parse_msp(gnps)
    assert len(specs) == 2
    a, b = specs
    assert a.inchi_key == "RUEPXZDDWQCITK-HWKANZROSA-N"
    assert a.smiles == "CC(O)C"
    assert a.formula == "C14H16O8"
    assert a.ionmode == "positive"  # Positive → positive
    assert b.ionmode == "negative"  # Ion_mode: N → negative
    assert b.formula == "C5H5N5" and b.smiles == "C1=C2NC=NC2=NC=N1"
    m = _parse_msp(mona)
    assert m[0].inchi_key == "GPXLRLUVLMHHIK-UHFFFAOYSA-N"
    assert m[0].formula == "C12H10ClN3O"
    assert m[0].ionmode == "positive"  # Ion_mode: P → positive
    assert m[0].smiles == ""  # MoNA 库无 SMILES 头，保持空串


def test_result_csv_has_metadata_and_rem_columns(tmp_path):
    """验证点：端到端结果 CSV 16 列（基础 8 列 + 库元数据 4 列 + BLINK rem_* 4 列）。

    用带 SMILES/InChIKey 的合成 MSP 参考库跑 cosine impl，验证：
      - ref_smiles/ref_inchikey/ref_formula/ref_ionmode 有解析值；
      - rem_* 四列存在且为空（非 BLINK 路径）。
    """
    from src.tools.step10_library_matching import (
        _make_row,
        _parse_msp,
        _write_result_csv,
        library_match_cosine_impl,
    )

    msp = _write_msp(tmp_path / "ref.msp", [
        "NAME: RefA\nPRECURSORMZ: 110.07\nFORMULA: C6H12O2\nINCHIKEY: ABCDEFGHIJKLMNOPQRSTUVWXYZ-UHFFFAOYSA-N\n"
        "SMILES: CCCCCC(=O)O\nIONMODE: Positive\nNum Peaks: 3\n56.05 30\n72.08 100\n110.07 20",
    ])
    mgf = tmp_path / "q.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=F1\nPEPMASS=110.07\n56.05 30\n72.08 100\n110.07 20\nEND IONS\n",
        encoding="utf-8",
    )
    (tmp_path / "differential_spectra.mgf").write_text(mgf.read_text(), encoding="utf-8")
    (tmp_path / "differential_feature_table.csv").write_text("Feature,mz\nF1,110.07\n", encoding="utf-8")

    out = tmp_path / "out"
    library_match_cosine_impl(
        input_dir=str(tmp_path),
        output_dir=str(out),
        reference_path=msp,
        min_score=0.01,
        min_match_peaks=1,
    )
    csv_path = out / "library_match_cosine_result.csv"
    df = pd.read_csv(csv_path)
    expected_cols = [
        "feature_id", "query_precursor_mz", "match", "ref_id", "ref_precursor_mz",
        "score", "n_matched_peaks", "mode",
        "ref_smiles", "ref_inchikey", "ref_formula", "ref_ionmode",
        "rem_neutral_loss_score", "rem_neutral_loss_matches",
        "rem_massdiff_scores_json", "rem_massdiff_matches_json",
    ]
    assert list(df.columns) == expected_cols, list(df.columns)
    row = df.iloc[0]
    assert row["ref_smiles"] == "CCCCCC(=O)O"
    assert row["ref_inchikey"] == "ABCDEFGHIJKLMNOPQRSTUVWXYZ-UHFFFAOYSA-N"
    assert row["ref_formula"] == "C6H12O2"
    assert row["ref_ionmode"] == "positive"
    for col in ("rem_neutral_loss_score", "rem_neutral_loss_matches",
                "rem_massdiff_scores_json", "rem_massdiff_matches_json"):
        assert pd.isna(row[col]), col  # 非 BLINK 路径留空

    # _make_row extra 路径：BLINK 维度分数落入行
    q = _parse_msp(msp)[0]
    extra = {
        "rem_neutral_loss_score": 0.123,
        "rem_neutral_loss_matches": 7,
        "rem_massdiff_scores_json": '{"0.0": 0.5, "14.0157": 0.2}',
        "rem_massdiff_matches_json": '{"0.0": 5, "14.0157": 3}',
    }
    row2 = _make_row(q, q, 0.9, 3, "blink_pretrained", extra)
    assert row2["rem_neutral_loss_score"] == 0.123
    assert row2["rem_massdiff_scores_json"] == '{"0.0": 0.5, "14.0157": 0.2}'
    # 空结果时列集仍完整
    _write_result_csv(str(tmp_path / "empty.csv"), [])
    assert list(pd.read_csv(tmp_path / "empty.csv").columns) == expected_cols


# ============================= J. 理论质量政策（D5 §9.1/§9.2） =============================

# 5 个等价查询峰；正例参考谱给同一组峰 → cosine=1.0。
_THEORY_PEAKS = [(50.0, 100), (75.0, 50), (100.0, 25), (125.0, 20), (150.0, 10)]


def _chem_msp_block(name, precursor, formula, adduct="[M+H]+", ionmode="Positive", peaks=None):
    peaks = _THEORY_PEAKS if peaks is None else peaks
    lines = [
        f"Name: {name}",
        f"PrecursorMZ: {precursor}",
        f"IONMODE: {ionmode}",
        f"FORMULA: {formula}",
        f"PRECURSORTYPE: {adduct}",
        f"INCHIKEY: {name.upper()}KEY",
        "SMILES: CC",
        f"Num Peaks: {len(peaks)}",
    ]
    lines += [f"{mz} {intensity}" for mz, intensity in peaks]
    return "\n".join(lines)


def _write_chem_library(path, blocks) -> str:
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return str(path)


def _theory_query(tmp_path, feature_id, precursor, peaks=None):
    """写查询 MGF + feature table，返回输入目录。"""
    peaks = _THEORY_PEAKS if peaks is None else peaks
    _write_query_mgf(tmp_path / "differential_spectra.mgf", [
        {"id": feature_id, "precursor": precursor, "peaks": peaks},
    ])
    _write_feature_csv(tmp_path / "differential_feature_table.csv", {feature_id: precursor})
    return str(tmp_path)


def _run_theory(tmp_path, reference, *, ppm=10.0, sub="out", top_k=3, **kwargs):
    out = tmp_path / sub
    library_match_cosine_impl(
        input_dir=str(tmp_path),
        output_dir=str(out),
        reference_path=reference,
        precursor_mass_policy="theoretical",
        precursor_ppm_tolerance=ppm,
        top_k=top_k,
        **kwargs,
    )
    return out


def test_theoretical_mode_keeps_library_rounding_positive_myricetin(tmp_path):
    """Myricetin：库记录 319.0（舍入）、理论 319.0448437、query 319.04478 必须保留。"""
    _theory_query(tmp_path, "Q1", 319.04478)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Myricetin", 319.0, "C15H10O8", "[M+H]+"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    assert frame["match"].tolist() == ["Myricetin"]
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    row = audit.iloc[0]
    assert row["theoretical_mz"] == pytest.approx(319.0448437, abs=1e-4)
    assert row["theoretical_delta_ppm"] == pytest.approx(-0.2, abs=0.5)
    assert row["mass_status"] == "theoretical_pass"
    assert row["evidence_type"] == "theoretical_mass_verified_candidate"
    # 库值粗筛（319.0 vs 319.04478, Δ=0.0448>0.02）会丢掉正例；理论索引必须保留
    assert abs(row["library_delta_da"]) > 0.02


def test_theoretical_mode_rejects_serine_mass_conflict(tmp_path):
    """Serine：理论 106.04987 vs query 106.06557（~148 ppm）高谱分也必须排除。"""
    _theory_query(tmp_path, "Q1", 106.06557)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Serine", 106.05, "C3H7NO3", "[M+H]+"),
    ])
    out = _run_theory(tmp_path, ref)
    assert len(pd.read_csv(out / "library_match_cosine_result.csv")) == 0
    rejections = pd.read_csv(out / "library_match_cosine_candidate_rejections.csv")
    assert rejections["reason"].tolist() == ["theoretical_ppm_exceeds_tolerance"]
    assert rejections.iloc[0]["score"] == pytest.approx(1.0, abs=1e-6)
    query_audit = pd.read_csv(out / "library_match_cosine_query_audit.csv")
    assert query_audit.iloc[0]["status"] == "rejected_all"


def test_theoretical_mode_keeps_phenylalanine_positive(tmp_path):
    _theory_query(tmp_path, "Q1", 166.08635)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Phenylalanine", 166.0863, "C9H11NO2", "[M+H]+"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    assert frame["match"].tolist() == ["Phenylalanine"]
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    assert abs(audit.iloc[0]["theoretical_delta_ppm"]) < 2.0


def test_theoretical_top_k_skips_conflict_and_selects_next_pass(tmp_path):
    """top_k=1：最高分冲突被排除后自然选入下一条合格候选，并保留冲突证据。"""
    _theory_query(tmp_path, "Q1", 106.06557)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Serine", 106.05, "C3H7NO3", "[M+H]+"),
        _chem_msp_block(
            "Benzylamine", 106.0651, "C7H7N", "[M+H]+", peaks=_THEORY_PEAKS[:4]
        ),
    ])
    out = _run_theory(tmp_path, ref, top_k=1)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    assert frame["match"].tolist() == ["Benzylamine"]
    rejections = pd.read_csv(out / "library_match_cosine_candidate_rejections.csv")
    assert "Serine" in rejections["ref_id"].tolist()
    assert set(rejections["reason"]) == {"theoretical_ppm_exceeds_tolerance"}


def test_theoretical_negative_and_multicharge_are_verified(tmp_path):
    _write_query_mgf(tmp_path / "differential_spectra.mgf", [
        {"id": "NEG", "precursor": 179.05611, "peaks": _THEORY_PEAKS},
        {"id": "MULTI", "precursor": 91.03897, "peaks": _THEORY_PEAKS},
    ])
    _write_feature_csv(tmp_path / "differential_feature_table.csv", {"NEG": 179.05611, "MULTI": 91.03897})
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Glucose_neg", 179.056, "C6H12O6", "[M-H]-", ionmode="Negative"),
        _chem_msp_block("Glucose_2plus", 91.039, "C6H12O6", "[M+2H]2+"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    matched = dict(zip(frame["feature_id"], frame["match"]))
    assert matched == {"NEG": "Glucose_neg", "MULTI": "Glucose_2plus"}


def test_theoretical_unknown_chemistry_is_unverified_not_in_top_k(tmp_path):
    """不可解析记录只在 unverified 单列，不占 pass top_k，也不误确证。"""
    _theory_query(tmp_path, "Q1", 123.0)
    block = "\n".join([
        "Name: Unknown",
        "PrecursorMZ: 123.0",
        "IONMODE: Positive",
        "INCHIKEY: UNKNOWNKEY",
        "Num Peaks: 5",
    ] + [f"{mz} {intensity}" for mz, intensity in _THEORY_PEAKS])
    ref = _write_chem_library(tmp_path / "lib.msp", [block])
    out = _run_theory(tmp_path, ref)
    assert len(pd.read_csv(out / "library_match_cosine_result.csv")) == 0
    unverified = pd.read_csv(out / "library_match_cosine_candidate_unverified.csv")
    assert unverified["ref_id"].tolist() == ["Unknown"]
    assert unverified.iloc[0]["mass_status"] == "unverified_chemistry"
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    assert len(audit) == 0
    query_audit = pd.read_csv(out / "library_match_cosine_query_audit.csv")
    assert query_audit.iloc[0]["status"] == "unverified_only"


def test_theoretical_mode_keeps_result_columns_and_writes_method_audit(tmp_path):
    _theory_query(tmp_path, "Q1", 319.04478)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Myricetin", 319.0, "C15H10O8", "[M+H]+"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv")
    assert list(frame.columns) == [
        "feature_id", "query_precursor_mz", "match", "ref_id", "ref_precursor_mz",
        "score", "n_matched_peaks", "mode",
        "ref_smiles", "ref_inchikey", "ref_formula", "ref_ionmode",
        "rem_neutral_loss_score", "rem_neutral_loss_matches",
        "rem_massdiff_scores_json", "rem_massdiff_matches_json",
    ]
    import json

    method_audit = json.loads((out / "library_match_cosine_method_audit.json").read_text())
    assert method_audit["mass_policy"] == "theoretical"
    assert method_audit["precursor_ppm_tolerance"] == pytest.approx(10.0)
    assert method_audit["top_k"] == 3
    assert method_audit["min_match_peaks"] == 3
    assert method_audit["fragment_mz_tol_da"] == pytest.approx(0.02)


def test_mgf_parser_reads_ionmode_charge_and_adduct_without_guessing(tmp_path):
    from src.tools.step10_library_matching import _parse_mgf

    mgf = tmp_path / "q.mgf"
    mgf.write_text(
        "BEGIN IONS\nTITLE=F1\nPEPMASS=319.04478\nIONMODE=Positive\nCHARGE=1+\n"
        "50 100\n75 50\nEND IONS\n",
        encoding="utf-8",
    )
    spectrum = _parse_mgf(str(mgf))[0]
    assert spectrum.ionmode == "positive"
    assert spectrum.charge == "1+"
    assert spectrum.adduct == ""  # CHARGE 不当作完整 adduct
    assert spectrum.precursor_mz_text == "319.04478"


def test_theoretical_mode_native_msp_dialect_phenylalanine(tmp_path):
    """真实库声明式 ``M+H``（无方括号）在 IONMODE 明确时必须可解释并保留正例。"""
    _theory_query(tmp_path, "Q1", 166.08635)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Phenylalanine", 166.0863, "C9H11NO2", "M+H"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    assert frame["match"].tolist() == ["Phenylalanine"]
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    row = audit.iloc[0]
    assert row["adduct"] == "M+H"                 # 原文本保留
    assert row["adduct_normalized"] == "[M+H]+"   # 规范化记录
    assert row["mass_status"] == "theoretical_pass"
    assert abs(row["theoretical_delta_ppm"]) < 2.0


def test_theoretical_mode_keeps_myricetin_bracket_without_charge(tmp_path):
    """真实库 ``[M+H]`` 缺末尾电荷 + positive IONMODE：保留 Myricetin 舍入正例。"""
    _theory_query(tmp_path, "Q1", 319.04478)
    ref = _write_chem_library(tmp_path / "lib.msp", [
        _chem_msp_block("Myricetin", 319.0, "C15H10O8", "[M+H]"),
    ])
    out = _run_theory(tmp_path, ref)
    frame = pd.read_csv(out / "library_match_cosine_result.csv", dtype={"feature_id": str})
    assert frame["match"].tolist() == ["Myricetin"]
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    assert audit.iloc[0]["adduct"] == "[M+H]"
    assert audit.iloc[0]["adduct_normalized"] == "[M+H]+"


def test_theoretical_mode_dialect_without_mode_is_unverified(tmp_path):
    """库 IONMODE 缺失时裸方言不虚构极性 → unknown，不进 pass top_k。"""
    _theory_query(tmp_path, "Q1", 166.08635)
    block = "\n".join([
        "Name: Phenylalanine",
        "PrecursorMZ: 166.0863",
        "FORMULA: C9H11NO2",
        "PRECURSORTYPE: M+H",
        "INCHIKEY: PHEKEY",
        "Num Peaks: 5",
    ] + [f"{mz} {intensity}" for mz, intensity in _THEORY_PEAKS])
    ref = _write_chem_library(tmp_path / "lib.msp", [block])
    out = _run_theory(tmp_path, ref)
    assert len(pd.read_csv(out / "library_match_cosine_result.csv")) == 0
    unverified = pd.read_csv(out / "library_match_cosine_candidate_unverified.csv")
    assert unverified.iloc[0]["mass_status"] == "unverified_chemistry"
    assert "ion mode" in str(unverified.iloc[0]["adduct_parse_reason"])
