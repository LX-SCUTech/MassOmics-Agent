"""PITracer 工具单元测试：gap 容忍 / 迹线合并 / 容差估计 / 边连接 / TIPick / 校准
（仿 test_xcms.py 样式）。

不解析真实 mzML（离线套件）：用合成扫描数据直接调用 step2_peak_detection.py
的 PITracer 辅助函数，验证：
- _extract_rois_from_scans 的 max_gap gap 容忍（跨缺失扫描延续, 修复碎片化/split peaks）
- _merge_rois 相邻迹线合并（中位 m/z 差 < 容差 且 RT 区间重叠/邻近）
- _estimate_mass_tolerance_ppm / _estimate_overall_tolerance_ppm 容差估计（KDE / 论文 eq.1）
- _extract_traces_edge_connecting 边连接迹线提取（最小优先 / eq.2 饱和容差 / 无交叉 / δᵢ,b）
- _estimate_saturation_params eq.2 饱和参数自动估计
- _detect_peaks_tipick 论文 TIPick 递归峰检测
- 基峰校准（跨文件全局参考 / 每文件校正量）
"""

import numpy as np

from src.tools.step2_peak_detection import (
    _detect_peaks_tipick,
    _estimate_base_peak_reference,
    _estimate_file_calibration,
    _estimate_mass_tolerance_ppm,
    _estimate_overall_tolerance_ppm,
    _estimate_saturation_params,
    _extract_rois_from_scans,
    _extract_traces_edge_connecting,
    _merge_rois,
)


def _scan(mz: np.ndarray, intensity: np.ndarray, rt: float, idx: int) -> dict:
    """构造单个 MS1 扫描 dict（对齐 _parse_mzml_to_scans 返回结构）。"""
    return {
        "scan_num": idx,
        "rt": rt,
        "mz_array": mz,
        "intensity_array": intensity,
        "ms_level": 1,
        "precursor_mz": None,
    }


# ---------------------------------------------------------------- gap 容忍 (G2)
def test_extract_rois_gap_tolerance_merges_fragmented_trace():
    """同一条离子在扫描 2 缺失（gap）→ max_gap=1 时合并为一条, max_gap=0 断裂为两条。"""
    mz_base = [500.000, 500.001, 500.003, 500.004]  # 4 个匹配点
    scans = [
        _scan(np.array([mz_base[0]]), np.array([1e4]), 0.0, 1),
        _scan(np.array([mz_base[1]]), np.array([1e4]), 1.0, 2),
        _scan(np.array([], dtype=np.float64), np.array([], dtype=np.float64), 2.0, 3),  # gap
        _scan(np.array([mz_base[2]]), np.array([1e4]), 3.0, 4),
        _scan(np.array([mz_base[3]]), np.array([1e4]), 4.0, 5),
    ]
    rois_gap = _extract_rois_from_scans(
        scans, mz_tol=0.005, min_length=2, min_intensity=100.0, max_gap=1,
    )
    assert len(rois_gap) == 1, f"gap 容忍应合并为一条迹线, 实际 {len(rois_gap)}"
    # 匹配点数 = 4 (gap 扫描不计入 scan_nums), rt_values 含 gap 点(5 个, intensity=0)
    assert len(rois_gap[0]["scan_nums"]) == 4
    assert len(rois_gap[0]["rt_values"]) == 5
    assert rois_gap[0]["intensity_values"][2] == 0.0  # gap 点强度为 0

    # 旧行为: max_gap=0 → 一缺即断, 片段 1(扫描1-2) 与片段 2(扫描4-5) 各自一条
    rois_legacy = _extract_rois_from_scans(
        scans, mz_tol=0.005, min_length=2, min_intensity=100.0, max_gap=0,
    )
    assert len(rois_legacy) == 2, f"max_gap=0 应一缺即断, 实际 {len(rois_legacy)}"


def test_extract_rois_default_max_gap_is_legacy_behavior():
    """不传 max_gap（默认 0）时行为与旧版一致：缺失扫描即断裂。"""
    scans = [
        _scan(np.array([500.0]), np.array([1e4]), 0.0, 1),
        _scan(np.array([500.001]), np.array([1e4]), 1.0, 2),
        _scan(np.array([], dtype=np.float64), np.array([], dtype=np.float64), 2.0, 3),
        _scan(np.array([500.002]), np.array([1e4]), 3.0, 4),
    ]
    rois = _extract_rois_from_scans(scans, mz_tol=0.005, min_length=1, min_intensity=100.0)
    assert len(rois) == 2


def test_extract_rois_new_seed_mid_run_then_gap():
    """后续扫描新产生的种子 ROI 立即遭遇缺失扫描: max_gap>0 不抛 KeyError 且 gap 容忍。

    回归: 第二处种子创建(未匹配数据点)曾漏加 'missed' 键, 新种子遇缺口时 KeyError('missed')。
    """
    scans = [
        _scan(np.array([500.000]), np.array([1e4]), 0.0, 1),
        _scan(np.array([500.001, 510.000]), np.array([1e4, 1e4]), 1.0, 2),   # B(510) 种子在此产生
        _scan(np.array([500.002]), np.array([1e4]), 2.0, 3),                 # B 缺失
        _scan(np.array([500.003, 510.001]), np.array([1e4, 1e4]), 3.0, 4),   # B 恢复
        _scan(np.array([500.004, 510.002]), np.array([1e4, 1e4]), 4.0, 5),
    ]
    rois = _extract_rois_from_scans(
        scans, mz_tol=0.005, min_length=2, min_intensity=100.0, max_gap=1,
    )
    assert len(rois) == 2, f"应为 A、B 两条迹线, 实际 {len(rois)}"
    b = next(r for r in rois if r["mz_sum"] / r["intensity_sum"] > 505.0)
    assert b["scan_nums"] == [2, 4, 5], f"B 匹配点应为 [2,4,5], 实际 {b['scan_nums']}"
    assert len(b["rt_values"]) == 4  # 含 gap 点 (rt 网格连续)
    assert b["intensity_values"][1] == 0.0  # gap 点 (scan3, rt=2.0) 强度为 0


def test_extract_rois_returns_no_internal_key():
    """返回的 ROI 不含内部辅助键 'missed'（向后兼容其他调用方）。"""
    scans = [
        _scan(np.array([500.0, 510.0]), np.array([1e4, 2e4]), 0.0, 1),
        _scan(np.array([500.001, 510.001]), np.array([1e4, 2e4]), 1.0, 2),
    ]
    rois = _extract_rois_from_scans(scans, mz_tol=0.005, min_length=1, min_intensity=100.0, max_gap=1)
    assert rois and all("missed" not in r for r in rois)


# ---------------------------------------------------------------- 迹线合并 (G3)
def _roi(mz: float, rt_values, intensities, scan_nums) -> dict:
    return {
        "roi_id": 0,
        "mz_sum": mz * 100.0,
        "intensity_sum": 100.0,
        "rt_values": rt_values,
        "intensity_values": intensities,
        "scan_nums": scan_nums,
    }


def test_merge_rois_merges_close_overlapping_traces():
    """两条中位 m/z 接近且 RT 重叠的迹线合并为一条。"""
    rois = [
        _roi(500.000, [0.0, 1.0, 2.0], [1.0, 2.0, 1.0], [1, 2, 3]),
        _roi(500.001, [2.0, 3.0, 4.0], [1.0, 2.0, 1.0], [3, 4, 5]),
    ]
    merged = _merge_rois(rois, mz_tol=0.005, rt_window=1.0)
    assert len(merged) == 1
    assert len(merged[0]["rt_values"]) == 5  # 去重后 5 个 RT 点
    assert merged[0]["scan_nums"] == [1, 2, 3, 4, 5]


def test_merge_rois_keeps_distant_traces_separate():
    """RT 区间相距很远（间距 >= rt_window）的迹线不合并。"""
    rois = [
        _roi(500.000, [0.0, 1.0, 2.0], [1.0, 2.0, 1.0], [1, 2, 3]),
        _roi(500.001, [100.0, 101.0, 102.0], [1.0, 2.0, 1.0], [101, 102, 103]),
    ]
    merged = _merge_rois(rois, mz_tol=0.005, rt_window=1.0)
    assert len(merged) == 2


# ------------------------------------------------------------- KDE 容差估计 (G1)
def test_estimate_mass_tolerance_ppm_finds_dense_main_peak():
    """峰内密集的小 ppm 差 + 少量均匀噪声 → est_ppm 落在密集主峰附近。"""
    dense = list(np.linspace(3.0, 3.2, 600))          # 峰内离子对 (密集)
    noise = list(np.linspace(50.0, 800.0, 60))        # 无关离子/噪声 (近似均匀)
    est = _estimate_mass_tolerance_ppm(dense + noise)
    assert 3.0 <= est <= 15.0, f"est_ppm 应接近密集主峰 3.0-3.2 ppm, 实际 {est:.2f}"


def test_estimate_mass_tolerance_ppm_uniform_distribution():
    """均匀分布输入 → est_ppm 落在分布中段 (KDE 峰值处) 且被 clip 到 [3,50]。"""
    est = _estimate_mass_tolerance_ppm(list(np.linspace(3.0, 5.0, 500)))
    assert 3.0 <= est <= 15.0, f"est_ppm 应在分布中段, 实际 {est:.2f}"


def test_estimate_mass_tolerance_ppm_few_samples_fallback():
    """样本不足 3 个时回落默认 10.0 ppm。"""
    assert _estimate_mass_tolerance_ppm([1.0, 2.0]) == 10.0
    assert _estimate_mass_tolerance_ppm([]) == 10.0


# -------------------------------------------- eq.1 容差估计 (P1, 论文全文件排序)
def test_estimate_overall_tolerance_dense_main_peak():
    """eq.1: 峰内密集小 δ + 均匀噪声背景 → δ̂overall 落在密集主峰右缘附近。

    构造: 200 个 m/z 值使相邻差 ∈ [1,3) ppm（密集主峰）+ 400 个均匀 m/z
    （背景噪声, δ 均匀覆盖 0-200 ppm）→ 估计值应 < 10 ppm。
    """
    mz = np.arange(200, dtype=np.float64) * 1e-3 + 500.0  # 密集 (1 mDa 步, 2 ppm @500)
    mz = np.concatenate([mz, np.linspace(500.0, 500.0 + 0.2, 400) * 1.0])
    # 上面第二段间隔太密, 重新构造: 均匀背景需要较大 m/z 间隔
    mz = np.arange(200, dtype=np.float64) * 1e-3 + 500.0          # 密集段
    mz = np.concatenate([mz, np.linspace(502.0, 602.0, 400)])     # 均匀背景 (0.25 Da 间隔)
    est = _estimate_overall_tolerance_ppm(mz)
    assert 1.0 <= est <= 12.0, f"δ̂overall 应接近密集主峰右缘, 实际 {est:.2f}"


def test_estimate_overall_tolerance_uniform_background():
    """eq.1: 纯均匀 m/z 分布（无密集主峰）→ 返回上限（无可靠容差）。"""
    mz = np.linspace(100.0, 1000.0, 5000)
    est = _estimate_overall_tolerance_ppm(mz, delta_max_ppm=50.0)
    assert est == 50.0, f"纯均匀分布应返回上限 50.0, 实际 {est:.2f}"


def test_estimate_overall_tolerance_few_samples_fallback():
    """eq.1: 样本过少兜底 10.0 ppm。"""
    assert _estimate_overall_tolerance_ppm(np.array([500.0, 500.1])) == 10.0


# ----------------------------------------------- eq.2 饱和参数估计 (P2)
def test_estimate_saturation_params_high_intensity_platform():
    """eq.2: 高强度数据（含饱和平台）→ I_sat 落在平台量级, δ_sat = clip(2×δ̂, 13, 50)。"""
    rng = np.random.default_rng(1)
    low = rng.uniform(1e3, 1e5, 2000)
    plat = rng.uniform(1e6, 1.2e6, 500)  # 饱和平台 (~1.1e6)
    i_sat, delta_sat = _estimate_saturation_params(
        np.concatenate([low, plat]), delta_overall_ppm=6.5)
    assert 9e5 <= i_sat <= 1.2e6, f"I_sat 应落平台量级, 实际 {i_sat:.2e}"
    assert delta_sat == 13.0, f"clip(2×6.5, 13, 50) = 13, 实际 {delta_sat}"


def test_estimate_saturation_params_clip_bounds():
    """δ_sat 上下限: δ̂ 大时 clip 到 50, 小时被 fallback 13 抬升。"""
    i_sat, d1 = _estimate_saturation_params(np.linspace(1e3, 1e7, 5000),
                                            delta_overall_ppm=30.0)
    assert d1 == 50.0, f"clip(2×30, 13, 50) = 50, 实际 {d1}"
    i_sat, d2 = _estimate_saturation_params(np.linspace(1e3, 1e7, 5000),
                                            delta_overall_ppm=2.0)
    assert d2 == 13.0, f"clip(2×2, 13, 50) = 13, 实际 {d2}"
    assert 9.9e6 <= i_sat <= 1e7, f"I_sat 应为 99.5 分位 ~9.95e6, 实际 {i_sat:.2e}"


def test_estimate_saturation_params_few_samples_fallback():
    """样本不足 → fallback 值。"""
    assert _estimate_saturation_params(np.array([1.0, 2.0])) == (1e6, 13.0)


# ------------------------------------- 边连接迹线提取 (P2, 论文 Step3)
def _edge_scans(rows):
    """rows: [(mz_array, intensity_array), ...] → 扫描列表（RT=索引秒）。"""
    return [_scan(np.array(mz), np.array(int), float(i), i + 1)
            for i, (mz, int) in enumerate(rows)]


def test_edge_connecting_smallest_delta_wins():
    """最小优先: 两左点竞争同一右点 → δ 小的迹线获胜, δ 大的左点成孤立。"""
    scans = _edge_scans([
        ([500.000, 500.010], [1e5, 1e5]),   # scan0: A=500.000, B=500.010
        ([500.006], [1e5]),                  # scan1: 单点 500.006
    ])
    traces = _extract_traces_edge_connecting(
        scans, delta_overall_ppm=30.0, i_sat=1e9, delta_sat=50.0,
        min_length=1, min_intensity=100.0)
    mzs = sorted(t["mz_sum"] / t["intensity_sum"] for t in traces)
    # δ(500.010→500.006)=8 ppm < δ(500.000→500.006)=12 ppm → B 赢 (中位
    # m/z = 加权平均 500.008); A 成孤立单点 → 无条件移除（论文 cleanup A）
    assert len(traces) == 1 and abs(mzs[0] - 500.008) < 1e-3, f"B 应连接 500.006, 实际 {mzs}"


def test_edge_connecting_saturation_eq2_merges_drifting():
    """eq.2: 饱和离子（I ≥ R×I_sat）12 ppm 漂移 → δ_sat 窗口合并为单条;
    同漂移非饱和离子（δ̂ 窗口）→ 断裂。"""
    i_sat, r_sat, delta_sat, d_overall = 1e6, 0.80, 25.0, 8.0
    # 两组都用第二扫描点 700 作固定 base ion（δᵢ,b ≈ 0, 不干扰目标离子判定）;
    # 目标离子 500: 24 ppm 漂移。
    # 饱和组: I=8e5 ≥ 0.8e6 → δ̂=δ_sat=25 → 24 ppm 匹配
    scans_sat = _edge_scans([
        ([500.000, 700.000], [8e5, 9e5]),
        ([500.012, 700.000], [8e5, 9e5]),
    ])
    t_sat = _extract_traces_edge_connecting(
        scans_sat, delta_overall_ppm=d_overall, i_sat=i_sat, delta_sat=delta_sat,
        r_sat=r_sat, min_length=1, min_intensity=100.0)
    # 700 恒定点自成迹线 + 500 合并成单条 (24 ppm ≤ δ_sat=25)
    assert len(t_sat) == 2
    assert any(abs(t["mz_sum"] / t["intensity_sum"] - 500.006) < 1e-3 for t in t_sat), \
        f"饱和离子应合并为单条 (eq.2 δ_sat), 实际 {[t['mz_sum']/t['intensity_sum'] for t in t_sat]}"
    # 非饱和组: I=5e5 < 0.8e6 → δ̂=8 → 24 ppm > 8 断裂 → 500 成孤立被移除
    scans_unsat = _edge_scans([
        ([500.000, 700.000], [5e5, 9e5]),
        ([500.012, 700.000], [5e5, 9e5]),
    ])
    t_unsat = _extract_traces_edge_connecting(
        scans_unsat, delta_overall_ppm=d_overall, i_sat=i_sat, delta_sat=delta_sat,
        r_sat=r_sat, min_length=1, min_intensity=100.0)
    assert len(t_unsat) == 1 and abs(t_unsat[0]["mz_sum"] / t_unsat[0]["intensity_sum"] - 700.0) < 1e-3, \
        f"非饱和离子应断裂为两条, 实际 {len(t_unsat)}"


def test_edge_connecting_no_crossing_order():
    """无交叉: 排序后认领序递增, 交叉候选边不产生交叉连接。"""
    scans = _edge_scans([
        ([500.000, 500.030], [1e5, 1e5]),   # scan0: A=500.000, B=500.030
        ([500.010, 500.040], [1e5, 1e5]),   # scan1: A'=500.010, B'=500.040
    ])
    traces = _extract_traces_edge_connecting(
        scans, delta_overall_ppm=30.0, i_sat=1e9, delta_sat=50.0,
        min_length=1, min_intensity=100.0)
    mzs = sorted(t["mz_sum"] / t["intensity_sum"] for t in traces)
    assert len(traces) == 2
    # trace 中位 m/z = 强度加权平均: A=500.005, B=500.035 (无交叉连接成立)
    assert abs(mzs[0] - 500.005) < 1e-3 and abs(mzs[1] - 500.035) < 1e-3, \
        f"应为 500.000→500.010 与 500.030→500.040, 实际 {mzs}"


def test_edge_connecting_delta_base_ion_loosens():
    """δᵢ,b: 相邻扫描 base ion 相对质量差 8 ppm > δ̂=5 → 目标离子对 8 ppm 差仍匹配。"""
    scans = _edge_scans([
        ([500.000, 501.000], [9e6, 1e5]),   # base ion = 500.000
        ([500.004, 501.004], [8e6, 1e5]),   # base ion = 500.004 → δᵢ,b = 8 ppm
    ])
    traces = _extract_traces_edge_connecting(
        scans, delta_overall_ppm=5.0, i_sat=1e9, delta_sat=13.0,
        min_length=1, min_intensity=100.0)
    # 501.000→501.004 = 8.0 ppm ≤ max(5, 8) = 8 ✓ (仅 δ̂=5 时 8 ppm 会断裂)
    mzs = sorted(t["mz_sum"] / t["intensity_sum"] for t in traces)
    assert any(abs(m - 501.002) < 1e-3 for m in mzs), f"501 离子应被 δᵢ,b 容差连接, 实际 {mzs}"


def test_edge_connecting_gap_tolerance():
    """gap 容忍: 中间扫描缺失仍延续, 匹配点数按实际点计。"""
    scans = [
        _scan(np.array([500.000]), np.array([1e5]), 0.0, 1),
        _scan(np.array([], dtype=np.float64), np.array([], dtype=np.float64), 1.0, 2),
        _scan(np.array([500.002]), np.array([1e5]), 2.0, 3),
        _scan(np.array([500.003]), np.array([1e5]), 3.0, 4),
    ]
    traces = _extract_traces_edge_connecting(
        scans, delta_overall_ppm=10.0, i_sat=1e9, delta_sat=50.0,
        min_length=2, min_intensity=100.0, max_gap=1)
    assert len(traces) == 1
    assert len(traces[0]["scan_nums"]) == 3, f"匹配点应为 3, 实际 {traces[0]['scan_nums']}"
    assert len(traces[0]["rt_values"]) == 4  # 含 gap 点 (时间网格连续)


def test_edge_connecting_min_length_and_isolated():
    """Lmin 过滤 + 孤立移除: 2 点迹线被 min_length=3 移除, 孤立单点不产生迹线。"""
    scans = _edge_scans([
        ([500.000, 510.000], [1e5, 1e5]),
        ([500.001, 510.100], [1e5, 1e5]),
        ([500.002, 510.200], [1e5, 1e5]),
    ])
    # 500 系: 3 点 (2,4,6 ppm) 成迹线; 510 系: 相邻差 196/100 ppm > 10 → 孤立
    traces = _extract_traces_edge_connecting(
        scans, delta_overall_ppm=10.0, i_sat=1e9, delta_sat=50.0,
        min_length=3, min_intensity=100.0)
    assert len(traces) == 1
    assert abs(traces[0]["mz_sum"] / traces[0]["intensity_sum"] - 500.001) < 1e-3


# --------------------------------------------------- TIPick 峰检测 (P3)
def test_tipick_clean_single_peak():
    """干净单峰 → 1 峰, rt 偏差 < 0.5s, 宽度合理, 契约字段齐全。"""
    t = np.linspace(0, 100, 101)
    inten = np.exp(-0.5 * ((t - 50.0) / 5.0) ** 2) * 1e6
    peaks = _detect_peaks_tipick(t, inten)
    assert len(peaks) == 1
    assert abs(peaks[0]["rt"] - 50.0) < 0.5
    assert 5.0 < peaks[0]["peak_width"] < 30.0
    assert set(peaks[0].keys()) == {"rt", "rt_start", "rt_end", "intensity",
                                    "area", "sn", "peak_width"}


def test_tipick_uniform_noise_zero_peaks():
    """均匀噪声 → 0 峰（peakness 门控）。"""
    rng = np.random.default_rng(1)
    t = np.linspace(0, 100, 101)
    assert _detect_peaks_tipick(t, rng.uniform(0, 100, t.size)) == []
    assert _detect_peaks_tipick(np.linspace(0, 30, 31),
                                rng.uniform(0, 100, 31)) == []


def test_tipick_two_asymmetric_peaks():
    """非对称双峰 → 2 峰（主峰支配 + 增强循环检出伴峰）。"""
    t = np.linspace(0, 100, 101)
    inten = (np.exp(-0.5 * ((t - 30.0) / 3.0) ** 2) * 8.5e5
         + np.exp(-0.5 * ((t - 70.0) / 3.0) ** 2) * 1.5e5)
    peaks = _detect_peaks_tipick(t, inten)
    assert len(peaks) == 2
    rts = sorted(p["rt"] for p in peaks)
    assert abs(rts[0] - 30.0) < 1.0 and abs(rts[1] - 70.0) < 1.0


def test_tipick_short_trace_width_gate():
    """短迹线 (RT 跨度 < min_peak_width) → 0 峰（宽度门控）。"""
    p = _detect_peaks_tipick(np.array([0.0, 0.2, 0.4]),
                             np.array([100.0, 1000.0, 100.0]))
    assert p == []


def test_tipick_main_plus_satellite_peak():
    """主峰 + 伴峰 (5:1) → 2 峰（增强路径）。10:1 及以下伴峰受限于增强
    近似（主峰尾残片竞争, S<0.75）, 记录为 TIPick 有界近似的固有边界。"""
    t = np.linspace(0, 100, 101)
    inten = (np.exp(-0.5 * ((t - 50.0) / 4.0) ** 2) * 1e6
         + np.exp(-0.5 * ((t - 85.0) / 2.0) ** 2) * 2e5)
    peaks = _detect_peaks_tipick(t, inten)
    assert len(peaks) == 2
    rts = sorted(p["rt"] for p in peaks)
    assert abs(rts[0] - 50.0) < 1.5 and abs(rts[1] - 85.0) < 1.5


# --------------------------------------------------- 基峰校准 (P4, 跨文件)
def test_base_peak_reference_and_file_calibration():
    """跨文件: 漂移文件 A 被校正回全局参考, 正常文件 B 不校正。"""
    A = np.full(30, 150.02)   # 批间漂移 +0.02 Da
    B = np.full(30, 150.00)
    ref = _estimate_base_peak_reference([A, B], bin_w=0.01)
    assert abs(ref - 150.0) < 1e-6, f"全局参考应取最常见 bin 150.0, 实际 {ref}"
    assert abs(_estimate_file_calibration(A, ref) - (-0.02)) < 1e-9
    assert abs(_estimate_file_calibration(B, ref)) < 1e-9


def test_base_peak_calibration_insufficient_samples():
    """样本不足 / 空输入 → 0.0（不校准）。"""
    assert _estimate_base_peak_reference([np.full(3, 150.0)], bin_w=0.01) == 0.0
    assert _estimate_base_peak_reference([], bin_w=0.01) == 0.0
    assert _estimate_file_calibration(np.full(3, 150.0), 150.0) == 0.0
    assert _estimate_file_calibration(np.full(30, 150.0), 0.0) == 0.0
