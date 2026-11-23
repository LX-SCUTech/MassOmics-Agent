"""TracMass 工具单元测试（仿 test_step2_pitracer.py 合成数据风格）。

不解析真实 mzML（离线套件）：直接调用 step2_peak_detection.py 的 TracMass
模块级辅助函数，验证官方 TracMass 2（zafPeakDetect2_2 全语义）的对齐：
- mk_zaf: 零均值 + L2 归一化（官方 zaf = zaf/norm(zaf)，非旧版 L1）
- mk_gauss: 高斯核 sum 归一；maFilt 边界 mode='nearest'（官方 maFilt 边缘复制填充）
- stdFilter3: 局部加权标准差（白噪声上接近全局 std），供噪声模型校准
- [.5 1 .5]'/2 预平滑 + maxima：平坦峰顶微扰动不产生相邻点假峰
- 峰宽边界取"响应降至顶点 10%"处、面积在与最近邻峰的中点处分割 →
  相邻峰各自独立边界区域/面积（旧版 self>self*0.1 自引用比较会让同一响应
  区域内的所有顶点共享同一 [rt_start, rt_end]/area）
- 噪声双分量（Poisson sqrt(x) 下界）→ apex 处 sn 有界
"""

import numpy as np

from src.tools.step2_peak_detection import (
    _tracmass_calibrate_f,
    _tracmass_detect_pic_peaks,
    _tracmass_mk_gauss,
    _tracmass_mk_zaf,
    _tracmass_std_filter3,
)


def _run_detect(sig: np.ndarray, rt: np.ndarray, **kwargs) -> list[dict]:
    """默认官方参数（dt=1, zaf=1.0/1.5, gauss=2, stdFiltWidth=4, nSignalToNoise=3）跑单 PIC 检测。"""
    zaf = _tracmass_mk_zaf(1.0, 1.0)
    zaf2 = _tracmass_mk_zaf(1.0, 1.5)
    gauss = _tracmass_mk_gauss(1.0, 2.0)
    f = _tracmass_calibrate_f(gauss, 4.0)
    params = dict(std_filt_width=4.0, n_err=3.0, f=f)
    params.update(kwargs)
    return _tracmass_detect_pic_peaks(sig, rt, 500.0, zaf, zaf2, gauss, **params)


# ---------------------------------------------------------------- 滤波器构造 (mk_zaf)
def test_tracmass_zaf_zero_mean():
    """零面积滤波器积分为零（零均值）。"""
    for sigma in [1.0, 1.5, 3.0]:
        f = _tracmass_mk_zaf(1.0, sigma)
        assert abs(f.sum()) < 1e-9, f"sigma={sigma} 滤波器应零均值, sum={f.sum():.2e}"


def test_tracmass_zaf_l2_norm():
    """L2 归一化使 norm(zaf) = 1（官方 mk_zaf 的 zaf = zaf/norm(zaf)，非 L1）。"""
    for sigma in [1.0, 1.5, 3.0]:
        f = _tracmass_mk_zaf(1.0, sigma)
        assert abs(np.linalg.norm(f) - 1.0) < 1e-9, \
            f"sigma={sigma} 应 L2 归一化到 1, 实际 {np.linalg.norm(f):.6f}"


def test_tracmass_gauss_sum_one():
    """高斯预平滑核 sum 归一（官方 mk_gauss.m）。"""
    g = _tracmass_mk_gauss(1.0, 2.0)
    assert abs(g.sum() - 1.0) < 1e-9, f"gauss 核应 sum=1, 实际 {g.sum():.6f}"


# ---------------------------------------------------------------- 噪声模型 (stdFilter3)
def test_tracmass_std_filter3_white_noise():
    """局部加权标准差（官方 stdFilter3）：白噪声上 mean ≈ 全局 std。

    stdFilter3 是噪声 err0 的核心，calibrate_stdFilter3 据其校准 f；
    若它系统性低估/高估，噪声阈值会整体偏移。白噪声上它应无偏。
    """
    rng = np.random.RandomState(7)
    for n in [2000, 5000]:
        x = rng.randn(n)
        s = _tracmass_std_filter3(x, 4.0)
        assert abs(s.mean() - 1.0) < 0.15, \
            f"n={n} 白噪声上局部 std 应 ≈1, 实际 {s.mean():.3f}"


def test_tracmass_calibrate_f_deterministic():
    """校准因子 f 为正且重复调用确定（RandomState 固定种子，官方 calibrate 语义）。"""
    gauss = _tracmass_mk_gauss(1.0, 2.0)
    f1 = _tracmass_calibrate_f(gauss, 4.0)
    f2 = _tracmass_calibrate_f(gauss, 4.0)
    assert f1 > 0 and f2 > 0
    assert f1 == f2, f"校准应确定, f1={f1} f2={f2}"


def test_tracmass_sn_bounded_by_poisson():
    """Poisson 噪声下界（err1 = sqrt(x)）→ apex sn 有界，不会无上限虚高。

    sn = int_arr[i]/err[i] 且 err >= sqrt(int_arr)，故 sn <= sqrt(intensity)。
    若噪声模型缺失 Poisson 分量，强峰 sn 会远超此界。
    """
    rt = np.arange(0, 120, 1.0)
    sig = 1000 + 80000 * np.exp(-0.5 * ((rt - 50) / 4.0) ** 2)
    peaks = _run_detect(sig, rt)
    assert len(peaks) == 1
    assert peaks[0]["sn"] <= np.sqrt(sig.max()) + 1.0, \
        f"sn 应受 Poisson 下界约束 (<=sqrt(apex)), 实际 {peaks[0]['sn']:.1f}"


# ---------------------------------------------------------------- 边界处理 (maFilt/maxima)
def test_tracmass_single_gaussian_no_edge_artifact():
    """单个高斯峰在长迹线中只检出一个峰，且无卷积零填充产生的边缘假峰。

    mode='nearest'（官方 maFilt 边缘复制填充）取代 np.convolve 零填充后，
    信号边缘不再出现伪响应；峰边界也应落在峰附近而非外扩到迹线边缘。
    """
    rt = np.arange(0, 120, 1.0)
    sig = 1000 + 8000 * np.exp(-0.5 * ((rt - 50) / 5.0) ** 2)
    peaks = _run_detect(sig, rt)
    assert len(peaks) == 1, f"单个高斯峰应只检出一个峰, 实际 {len(peaks)} 个"
    assert peaks[0]["rt"] == 50.0
    assert peaks[0]["rt_start"] > 30.0 and peaks[0]["rt_end"] < 70.0, \
        f"峰边界应贴近峰本身, 实际 [{peaks[0]['rt_start']}, {peaks[0]['rt_end']}]"


def test_tracmass_peak_width_bounded():
    """峰宽取 10%-apex 区域，远小于整条迹线（旧版 self 比较会让边界外扩到响应=0 处）。"""
    rt = np.arange(0, 120, 1.0)
    sig = 1000 + 8000 * np.exp(-0.5 * ((rt - 50) / 5.0) ** 2)
    peaks = _run_detect(sig, rt)
    assert len(peaks) == 1
    assert peaks[0]["peak_width"] < 25.0, \
        f"峰宽应受 10%-apex 边界约束(<25s), 实际 {peaks[0]['peak_width']:.1f}s"


def test_tracmass_no_adjacent_point_split():
    """平坦峰顶带微扰动: [.5 1 .5]'/2 预平滑 + maxima 只检出一个峰。

    官方 zafPeakDetect2_2 在局部最大检测前先做 [.5 1 .5]'/2 加权平滑；
    若跳过该平滑直接在原始响应上找局部最大，平坦峰顶的微小波动会被
    切成多个相邻点假峰。
    """
    rt = np.arange(0, 120, 1.0)
    base = 1000 + 8000 * np.exp(-0.5 * ((rt - 50) / 8.0) ** 2)
    rng = np.random.RandomState(11)
    sig = base + rng.randn(len(rt)) * 50          # 峰顶附近的扰动
    peaks = _run_detect(sig, rt)
    assert len(peaks) == 1, f"平坦峰顶应只检出一个峰, 实际 {len(peaks)} 个"


# ---------------------------------------------------------------- 边界 bug (G1)
def test_tracmass_nearby_peaks_get_distinct_regions():
    """相邻等高峰: 中点分割 → 各自独立边界区域（面积各自独立）。

    旧版 `resp[left] > resp[left]*0.1` 自引用比较恒真，边界外扩到响应=0 处；
    单用 10% 阈值（谷底仍高于 apex 的 10%）时，邻近峰仍共享同一 region/area。
    修复后面积在与最近邻峰的中点处分割 → 相邻顶点各自独立、不相交区域。
    """
    rt = np.arange(0, 160, 1.0)
    # 两个等高峰, 间距 20s (4σ), 谷底远高于 apex 的 10%
    sig = (
        1000
        + 8000 * np.exp(-0.5 * ((rt - 70) / 5.0) ** 2)
        + 8000 * np.exp(-0.5 * ((rt - 90) / 5.0) ** 2)
    )
    peaks = _run_detect(sig, rt)
    assert len(peaks) == 2, f"应检出两个峰, 实际 {len(peaks)} 个"
    # 两峰各自独立边界区域, 且在中点分割、不相交
    regions = sorted((p["rt_start"], p["rt_end"]) for p in peaks)
    assert len(regions) == 2, \
        f"相邻峰应各有独立边界区域, 实际共享 {regions}（旧版边界 bug 特征）"
    assert regions[0][1] <= regions[1][0], f"区域应在中点分割, 实际 {regions}"
    # 每个顶点落在自己的区域内
    for p in peaks:
        assert p["rt_start"] < p["rt"] < p["rt_end"]
