# step5 峰对齐：OpenMS PeakGroup / MZmine JointAligner
# FFT / DTW 改进版（2026-08-18，M2 收尾）：
#   依据官方方法学重构 —— FFT-based 参照 metAlign（Lommen 2009 Anal. Chem. 81(8):3079，
#   按质量通道 FFT 互相关位移估计）；DTW-based 参照 Sakoe & Chiba 1978
#   （IEEE ASSP-26(1):43，斜率约束 P=1）+ xcms obiwarp / Prince & Marcotte 2006
#   （warp 函数语义）。依据要点与验证记录见 test_py/PeakAlignment/sections/。
# 公共 API 与产物命名保持不变，仅新增带默认值的可选参数（MCP 注册面兼容）。
import glob
import os
import time

import numpy as np
import pandas as pd

from src.table_contracts import normalize_feature_table, read_table

# ===== M15/M16: OpenMS PeakGroup / MZmine JointAligner / xcms-loess 迁移至软件脚本
# 此处 re-export 占位保持旧导入路径可用（单一事实来源，FR-S.4）=====
from src.tools.MZmine import align_features_mzmine_joint_aligner_impl as align_features_mzmine_joint_aligner_impl
from src.tools.OpenMS import peak_group_alignment_openms_impl as peak_group_alignment_openms_impl
from src.tools.XCMS import peak_alignment_xcms_loess_impl as peak_alignment_xcms_loess_impl

# =====================================================================
# B 组新增（L1）：xcms-loess / FFT / DTW 跨运行保留时间校正
# =====================================================================


def _discover_feature_tables(input_dir: str):
    """发现 input_dir 中的运行级特征表 CSV（多文件对齐的输入约定）。

    约定（按优先级）:
      1. input_dir 根目录下直接放置 ≥2 个 *.csv（Layout A: 多个运行表）
      2. input_dir 下唯一子目录内的所有 *.csv（Layout B: 一个子目录含多个运行表）
      3. input_dir 根目录下仅 1 个 *.csv（合并表，退化为单表直通）

    返回按文件名排序的 CSV 绝对路径列表；未找到抛 FileNotFoundError。
    """
    input_abs = os.path.abspath(input_dir)
    if not os.path.isdir(input_abs):
        raise FileNotFoundError(f"input_dir 不存在: {input_abs}")

    top_csv = sorted(glob.glob(os.path.join(input_abs, "*.csv")))
    if len(top_csv) >= 2:
        return top_csv

    subdirs = [
        os.path.join(input_abs, d)
        for d in sorted(os.listdir(input_abs))
        if os.path.isdir(os.path.join(input_abs, d))
        and d not in {"companions", "_canonical_inputs", "_abc_handoff"}
    ]
    if len(subdirs) == 1:
        sub_csv = sorted(glob.glob(os.path.join(subdirs[0], "*.csv")))
        if sub_csv:
            return sub_csv

    if len(top_csv) == 1:
        return top_csv

    raise FileNotFoundError(
        f"在 {input_abs} 中未找到特征表 CSV。已尝试: 根目录 *.csv、唯一子目录 *.csv。"
    )


def _read_feature_table(path: str):
    """读取并校验单个运行级特征表 CSV。

    期望列格式: feature_id,mz,rt_med,<sample1>,<sample2>,...
    缺少 feature_id/mz/rt_med 或没有样本列时抛 ValueError（附列候选清单）。
    """
    return normalize_feature_table(read_table(path))


def _load_all_tables(table_paths):
    """读取所有特征表，返回 [{path, df, sample_cols}]。"""
    return [
        {"path": p, "df": df, "sample_cols": sc}
        for p in table_paths
        for df, sc in [_read_feature_table(p)]
    ]


def _pick_reference(loaded, reference_file=None):
    """选择参考表：显式指定，否则取特征行数最多者。"""
    if reference_file is not None:
        ref_abs = os.path.abspath(reference_file)
        for item in loaded:
            if os.path.abspath(item["path"]) == ref_abs:
                return item
        raise ValueError(
            f"参考表 {ref_abs} 不在输入文件列表中: {[i['path'] for i in loaded]}"
        )
    return max(loaded, key=lambda it: len(it["df"]))


def _write_degenerate_result(output_abs, tool_name, df, source_path):
    """单表（合并表）退化路径：rt_corrected = rt_med，直通输出。"""
    df = df.copy()
    df["rt_corrected"] = df["rt_med"]
    result_path = os.path.join(output_abs, f"{tool_name}_result.csv")
    df.to_csv(result_path, index=False)
    report_path = os.path.join(output_abs, f"{tool_name}_report.txt")
    with open(report_path, "w") as f:
        f.write(
            f"{tool_name} 对齐报告\n"
            f"==================\n"
            f"输入: 仅一张表（合并表），退化为按原 RT 直通校正。\n"
            f"文件: {source_path}\n"
            f"行数: {len(df)}\n"
        )
    return result_path


def _strip_ext(name):
    return os.path.splitext(name)[0]


# =====================================================================
# FFT-based 改进版私有辅助（metAlign 方法学）
#   依据: Lommen 2009 Anal. Chem. 81(8):3079-3086 (MetAlign) +
#   SpringerProtocols doi:10.1007/978-1-61779-594-7_15 + WUR edepot 718443 /
#   Zenodo 7273832。改进点: 质量通道分箱(mz_bin_width)、归一化互相关
#   (corr_mode raw/phase/zscore)、强度变换(sqrt/log1p)、亚 bin 抛物线插值、
#   峰锐度置信度、截断标记、NaN/Inf 清洗与稳健网格回退。
# =====================================================================

# 防御性上限：rt 极值导致 nbins 超过此值时改用稳健分位网格
_MAX_NBINS = 1 << 18          # 262144
# mz 通道数上限：超出则退回单通道以避免逐通道内存放大
_MAX_CHANNELS = 1000
# 小量，用于除法保护
_EPS = 1e-12
# 峰锐度（主峰 / 其余部分均值）低于此值标记"低置信"（峰模糊）
_LOW_CONF_SHARPNESS = 4.0


def _channel_specs(df, sample_cols, rt_min, rt_bin_width, nbins,
                   transform="none", mz_lo=None, mz_hi=None):
    """构建（可选 m/z 通道过滤的）RT 强度谱，返回 (谱, 变换前总能量)。

    相比旧版 _binned_spectrum 的增强：
      * 强度 NaN->0、±Inf->0、负值截为 0，避免污染分箱求和；
      * 可选强度变换 sqrt/log1p（抑制大峰支配，metAlign 强度缩放思想）；
      * 可选 m/z 区间过滤（metAlign 质量通道分箱）。
    返回的能量为变换前强度之和，用于通道加权与零信号判定。
    """
    if mz_lo is not None and mz_hi is not None:
        mz = df["mz"].to_numpy(dtype=float)
        mask = (mz >= mz_lo) & (mz < mz_hi)
        rt = df["rt_med"].to_numpy(dtype=float)[mask]
        inten = df[sample_cols].fillna(0.0).to_numpy(dtype=float)[mask]
    else:
        rt = df["rt_med"].to_numpy(dtype=float)
        inten = df[sample_cols].fillna(0.0).to_numpy(dtype=float)
    # NaN/±Inf 清洗 + 截负为 0（防御性）
    inten = np.nan_to_num(inten, nan=0.0, posinf=0.0, neginf=0.0)
    inten = np.maximum(inten, 0.0)
    energy = float(inten.sum())
    if inten.ndim == 2:  # 多样本列 -> 按行汇总成 1D
        inten = inten.sum(axis=1)
    bins = np.clip(((rt - rt_min) / rt_bin_width).astype(np.intp), 0, nbins - 1)
    spec = np.zeros(nbins)
    np.add.at(spec, bins, inten)
    if transform == "sqrt":
        spec = np.sqrt(np.maximum(spec, 0.0))
    elif transform == "log1p":
        spec = np.log1p(np.maximum(spec, 0.0))
    return spec, energy


def _precompute_ref_rfft(ref_spec, corr_mode, pad):
    """预计算参考谱的 FFT（zscore 模式先做去均值/标准化），供多运行复用。"""
    if corr_mode == "zscore":
        rstd = float(ref_spec.std())
        if rstd <= 0.0:
            return None  # 参考谱无波动 -> 由调用方按无信号处理
        rmean = float(ref_spec.mean())
        return np.fft.rfft((ref_spec - rmean) / rstd, pad)
    return np.fft.rfft(ref_spec, pad)


def _fft_shift_robust(ref_spec, query_spec, corr_mode="raw", sub_bin=True,
                      ref_rfft=None):
    """FFT 互相关估计 query 相对 ref 的最佳时移（bin，支持亚 bin）。

    返回 (shift_bin, peak_val, sharpness, status)：
      * shift_bin 语义与旧版 _fft_shift 一致：query 峰延后（rt_corrected 需
        减）时为负，rt_corrected = rt_med + shift_bin * rt_bin_width；
      * peak_val / sharpness 为主相关峰值与峰锐度（置信度量化）；
      * status: "ok" / "lowconf"（峰模糊，估计仍可用）/ "nosignal"（零信号）。

    周期回绕：pad = 2n 时线性互相关与循环相关在滞后 (-n, n) 内严格一致；
    argmax 落入 (n, pad) 时映射为负滞后（k -= pad）。k == n 为循环退化的
    歧义点（n 与 -n 循环等价），量级恰好等于 n 的漂移由 max_shift 截断兜底。
    亚 bin 抛物线插值在循环空间内进行（邻域索引取模），避免跨界错位。
    """
    n = len(ref_spec)
    if n == 0:
        return (0.0, 0.0, 0.0, "nosignal")
    rsum = float(ref_spec.sum())
    qsum = float(query_spec.sum())
    if not (np.isfinite(rsum) and np.isfinite(qsum)) or rsum <= 0.0 or qsum <= 0.0:
        # 全零/无效强度：无信号可对齐，保守估计 0
        return (0.0, 0.0, 0.0, "nosignal")
    pad = 2 * n
    if corr_mode == "zscore":
        # 归一化互相关：两谱各自去均值/标准化，消除尺度与基线差异
        qmean, qstd = float(query_spec.mean()), float(query_spec.std())
        if qstd <= 0.0:
            return (0.0, 0.0, 0.0, "nosignal")
        R = ref_rfft if ref_rfft is not None else \
            np.fft.rfft((ref_spec - float(ref_spec.mean())) / float(ref_spec.std()), pad)
        Q = np.fft.rfft((query_spec - qmean) / qstd, pad)
        C = R * np.conj(Q)
    else:
        R = ref_rfft if ref_rfft is not None else np.fft.rfft(ref_spec, pad)
        Q = np.fft.rfft(query_spec, pad)
        C = R * np.conj(Q)
        if corr_mode == "phase":
            # 相位相关：交叉功率谱白化，对乘性幅度畸变稳健、相关峰更尖锐
            denom = np.maximum(np.abs(R) * np.abs(Q), _EPS)
            C = C / denom
    corr = np.fft.irfft(C, pad)
    k0 = int(np.argmax(corr))
    v0 = float(corr[k0])
    kf = float(k0)
    if sub_bin:
        # 抛物线插值求亚 bin 峰值：corr[k] 在峰邻域近似抛物线，
        # 顶点偏移 delta = 0.5*(v(k-1)-v(k+1)) / (v(k-1)-2v(k)+v(k+1))
        vm = float(corr[(k0 - 1) % pad])
        vp = float(corr[(k0 + 1) % pad])
        den = vm - 2.0 * v0 + vp
        if abs(den) > _EPS * max(1.0, abs(v0)):
            kf = k0 + float(np.clip(0.5 * (vm - vp) / den, -1.0, 1.0))
    # 峰锐度 = 主峰 / 其余部分平均 |相关|（排除主峰 ±1 邻域）：
    # 单峰锐利->大值；周期性/多候选峰/平坦噪声->接近 1，标记低置信
    mask = np.ones(pad, dtype=bool)
    for j in (-1, 0, 1):
        mask[(k0 + j) % pad] = False
    rest_mean = float(np.mean(np.abs(corr[mask]))) if mask.any() else 0.0
    sharpness = v0 / (rest_mean + _EPS)
    status = "ok" if sharpness >= _LOW_CONF_SHARPNESS else "lowconf"
    # 周期回绕：k > n -> 负滞后
    if kf > n:
        kf -= pad
    return (kf, v0, sharpness, status)


def _weighted_median(values, weights):
    """按权重累计到 50% 位置取值的加权中位数（用于 mz 多通道汇总）。"""
    if len(values) == 0:
        return 0.0
    order = np.argsort(np.asarray(values, dtype=float), kind="stable")
    vals = np.asarray(values, dtype=float)[order]
    w = np.asarray(weights, dtype=float)[order]
    cw = np.cumsum(w)
    total = float(cw[-1])
    if total <= 0.0:
        return float(np.median(vals))
    idx = int(np.searchsorted(cw, 0.5 * total))
    return float(vals[min(idx, len(vals) - 1)])


def n_ch_info(mz_mode, n_chan):
    """通道数报告后缀（仅 mz 通道模式显示）。"""
    return f", 通道数 {n_chan}" if mz_mode else ""


# =====================================================================
# 输出产物扩展（对应官方交付语义, 2026-08-18 补充）:
#   - delta_rt 列: 特征级校正量 (= rt_corrected - rt_med)。对应 OBI-Warp
#     论文的 warp 函数逐点映射 / metAlign 每样品校准位移（下游 QC 审计用）。
#   - <run>_warp_curve.csv: 每运行 warp 曲线（rt_med, rt_corrected,
#     delta_rt, 按 rt_med 升序）。对应 OBI-Warp 的 warp 函数输出文件。
#   - <tool_name>_matrix.csv: feature × sample 宽表矩阵（行 = feature_id
#     并集, 列 = 全部样本列, 缺失 = NaN）。对应官方喂给缺失值填充的交付
#     形态：metAlign 合并矩阵 / xcms fillChromPeaks 后的 featureValues。
#   全部为附加产物，不影响既有文件与公共 API。
# =====================================================================


def _write_warp_curve(df, output_abs, base):
    """写每运行 warp 曲线（rt_med, rt_corrected, delta_rt; 按 rt_med 升序）。

    FFT 模式下曲线为常数偏移（同运行内所有特征 delta_rt 相同）；
    DTW 模式下为逐特征校正函数映射。返回输出路径。
    """
    w = df[["rt_med", "rt_corrected", "delta_rt"]].sort_values("rt_med")
    path = os.path.join(output_abs, f"{_strip_ext(base)}_warp_curve.csv")
    w.to_csv(path, index=False)
    return path


def _write_feature_matrix(loaded, ref, output_abs, tool_name, report):
    """写 feature × sample 宽表矩阵（缺失 = NaN），返回输出路径。

    语义对应官方交付（metAlign 合并矩阵 / xcms featureValues）：
      * 行 = feature_id 并集，顺序参考表优先、其余按输入顺序；
      * mz / rt_med = 该特征在参考表的值（参考表缺失时取首个含该特征的运行）；
      * 样本列 = 全部运行样本列并集；某运行未检出某特征 → 该列 NaN；
      * 同名样本列跨运行重复时取"首个非空值"并在报告提示。
    """
    tables = [ref] + [t for t in loaded if t is not ref]
    ids, seen = [], set()
    for t in tables:
        for fid in t["df"]["feature_id"]:
            if fid not in seen:
                seen.add(fid)
                ids.append(fid)
    sample_cols, seen_cols = [], set()
    for t in tables:
        for c in t["sample_cols"]:
            if c not in seen_cols:
                seen_cols.add(c)
                sample_cols.append(c)

    # feature 信息（mz/rt_med）：参考表优先
    info: dict = {}
    for t in tables:
        sub = t["df"].set_index("feature_id")
        for fid in ids:
            if fid not in info and fid in sub.index:
                info[fid] = (sub.loc[fid, "mz"], sub.loc[fid, "rt_med"])
    # 强度：首个包含该特征且含该样本列的非空值
    val: dict = {}
    for t in tables:
        sub = t["df"].set_index("feature_id")
        for c in t["sample_cols"]:
            if c not in sub.columns:
                continue
            for fid, v in sub[c].items():
                if pd.notna(v) and (fid, c) not in val:
                    val[(fid, c)] = v

    rows = [
        {"feature_id": fid, "mz": info.get(fid, (np.nan, np.nan))[0],
         "rt_med": info.get(fid, (np.nan, np.nan))[1],
         **{c: val.get((fid, c), np.nan) for c in sample_cols}}
        for fid in ids
    ]
    path = os.path.join(output_abs, f"{tool_name}_matrix.csv")
    pd.DataFrame(rows).to_csv(path, index=False)
    dup_cols = [c for c in sample_cols
                if sum(c in t["sample_cols"] for t in loaded) > 1]
    report.append(
        f"特征矩阵: {os.path.basename(path)} "
        f"({len(ids)} 特征 × {len(sample_cols)} 样本列, 缺失为 NaN)")
    if dup_cols:
        report.append(f"  提示: 同名样本列跨运行重复: {dup_cols} (取首个非空值)")
    return path


# =====================================================================
# DTW-based 改进版私有辅助（Sakoe-Chiba 1978 + xcms obiwarp）
#   依据: Sakoe & Chiba 1978 IEEE Trans. ASSP-26(1):43-49（斜率约束 P=1
#   对称型 DP，Table I p.46；端点边界条件 eq.(7) p.44）+
#   Prince & Marcotte 2006 Anal. Chem. 78(17):6140（OBI-Warp: ordered
#   bijective interpolated warping）+ xcms retcor.obiwarp（response≈0
#   端点线性 warp 基线、distFunc 强度相似度代价）。
#   修复旧实现 bug：up 步恒 inf（列向量化赋值失效）与 n>m 时端点 (n,m)
#   不可达导致回溯垃圾路径；校正函数改为 warp 语义 + PAVA 保序单调化。
# =====================================================================


def _band_from_max_shift(ref_sorted_rt, dtw_max_shift):
    """由 dtw_max_shift（RT 单位）折算 DTW 特征索引带宽。

    带宽 = dtw_max_shift / 参考表 RT 中位间距。
    防御：间距取"正间距的中位数"——参考表存在重复 RT（并列特征）时
    旧实现 np.median(np.diff) 可能为 0，导致除零；全并列时回退 1.0。
    """
    if len(ref_sorted_rt) < 2:
        return 1, 1.0
    diffs = np.diff(np.asarray(ref_sorted_rt, dtype=float))
    pos = diffs[diffs > 0]
    if pos.size:
        spacing = float(np.median(pos))
    else:
        spacing = 1.0
    if not np.isfinite(spacing) or spacing <= 0.0:
        spacing = 1.0
    return max(1, int(round(dtw_max_shift / spacing))), spacing


def _zlog_inten(inten):
    """强度 -> log1p 后 z 分（用于可选强度差代价，obiwarp distFunc 的特征级近似）。

    零方差（全部强度相同）时返回全 0，避免 NaN。
    """
    z = np.log1p(np.maximum(np.asarray(inten, dtype=float), 0.0))
    sd = float(z.std())
    if sd > 0.0:
        z = (z - z.mean()) / sd
    else:
        z = np.zeros_like(z)
    return z


def _median_spacing(arr):
    """数组正相邻差的中位数（RT 间距）；空/全并列时回退 1.0。"""
    a = np.asarray(arr, dtype=float)
    if a.size < 2:
        return 1.0
    pos = np.diff(a)
    pos = pos[pos > 0]
    if pos.size:
        sp = float(np.median(pos))
        if np.isfinite(sp) and sp > 0.0:
            return sp
    return 1.0


def _pava_non_decreasing(y):
    """保序（非降）最小二乘拟合，PAVA（Pool Adjacent Violators）栈实现。

    返回与 y 等长、单调不降、且最小化 Σ(y - fit)² 的序列；
    输入本已单调时输出与输入逐点相等（幂等）。
    """
    y = np.asarray(y, dtype=np.float64)
    n = y.size
    if n <= 1:
        return y.copy()
    vals = [float(y[0])]
    wts = [1]
    for v in y[1:]:
        vals.append(float(v))
        wts.append(1)
        while len(vals) >= 2 and vals[-2] > vals[-1]:
            s = vals[-2] * wts[-2] + vals[-1] * wts[-1]
            w = wts[-2] + wts[-1]
            vals[-2] = s / w
            wts[-2] = w
            vals.pop()
            wts.pop()
    return np.repeat(np.asarray(vals), np.asarray(wts, dtype=int))


def _dtw_banded_dp(ref_rt, query_rt, band, step_mode, cost_metric,
                   z_ref=None, z_q=None, inten_w=0.0,
                   deviation_alpha=0.0, spacing=1.0):
    """带状 DTW 前向计算 + 回溯（滚动两列，内存 O(m·band)）。

    旧实现分配 (n+1)×(m+1) 全矩阵且"up 步"恒为 inf（列向量化赋值失效，
    见 _dtw_rt_correction docstring）；此处每列只存储带内 G 值（float64）
    与前驱选择（uint8），前向逐列 numpy 向量化，回溯按每列前驱回放。

    Parameters
    ----------
    ref_rt : np.ndarray, 升序
        参考特征 RT（作为 DTW 的 i 轴 / ref 行）。
    query_rt : np.ndarray, 升序
        待校正特征 RT（作为 DTW 的 j 轴 / query 列）。
    band : int
        最大特征索引差（有效带宽，已含端点可达性放宽）。
    step_mode : str
        "p1": Sakoe-Chiba 对称型 P=1 斜率约束 DP（Table I, p.46），
              步长 (Δi,Δj) ∈ {(1,2),(1,1),(2,1)}，局部斜率 ∈ [1/2,2]；
        "classic": 经典 DTW 步长 {(1,0),(0,1),(1,1)}（up 步正确生效）。
    cost_metric : str
        "linear" | "squared"。
    z_ref / z_q : np.ndarray, optional
        log1p 强度 z 分，inten_w > 0 时启用强度差代价。
    inten_w : float
        强度差代价权重。
    deviation_alpha : float, default=0.0
        偏离"端点线性（rank）warp"的规整化惩罚强度。
    spacing : float
        参考 RT 间距（惩罚的 RT 单位换算）。

    Returns
    -------
    path_points : list[(i, j), ...]
        1-based 稠密单调路径（含全部中间点），从 (1,1) 到 (n,m)。
    """
    n, m = len(ref_rt), len(query_rt)
    INF = np.inf
    ref, q = np.asarray(ref_rt, dtype=float), np.asarray(query_rt, dtype=float)
    # rank 线斜率：端点 (1,1)→(n,m) 的线性 warp（obiwarp response≈0 基线）
    s_rank = (n - 1) / (m - 1) if m > 1 else 1.0

    def col_cost(rows0, j0):
        """rows0: 0-based ref 行索引向量；j0: 0-based query 列索引。"""
        d = np.abs(ref[rows0] - q[j0])
        if cost_metric == "squared":
            d = d * d
        if inten_w > 0.0 and z_ref is not None and z_q is not None:
            d = d + inten_w * np.abs(z_ref[rows0] - z_q[j0])
        return d

    def rank_pen(rows1, j):
        """偏离 rank 线的惩罚（1-based 行向量 rows1，列 j）：α·spacing·|Δ偏离特征|。"""
        return deviation_alpha * spacing * np.abs((rows1 - 1) - s_rank * (j - 1))

    def gather(G, base, rows1):
        """按 1-based 行向量 rows1 从带内数组 G（base 为存储起始行）取值，越界 inf。"""
        idx = rows1 - base
        ok = (idx >= 0) & (idx < len(G))
        return np.where(ok, G[np.clip(idx, 0, len(G) - 1)], INF)

    # 哨兵列：列 0 仅含 G(0,0)=0；列 -1 全 inf（均为 1-based 行 0 的数组）
    G_prev2 = np.array([INF])      # 列 j-2
    G_prev1 = np.array([0.0])      # 列 j-1
    base_prev2 = 0
    base_prev1 = 0

    Gcols = [None] * (m + 1)
    predcols = [None] * (m + 1)
    bases = [0] * (m + 1)

    for j in range(1, m + 1):
        lo = max(1, j - band)
        hi = min(n, j + band)
        lo_s = max(0, lo - 2)
        hi_s = min(n, hi + 2)
        base = lo_s
        I = np.arange(lo_s, hi_s + 1)            # 1-based 行（含哨兵行 0）
        valid = I >= 1
        rows0 = np.maximum(I - 1, 0)
        dcur = np.where(valid, col_cost(rows0, j - 1), INF)
        if j >= 2:
            dprev = np.where(valid, col_cost(rows0, j - 2), INF)
        else:
            dprev = np.full_like(dcur, INF)

        if step_mode == "p1":
            # 对称型 P=1（Table I, p.46）：
            #   g(i,j) = min(
            #       g(i-1,j-2) + 2*d(i,j-1) + d(i,j),   # A: 段 (i-1,j-2)-(i,j-1)-(i,j)
            #       g(i-1,j-1) + 2*d(i,j),              # B: 段 (i-1,j-1)-(i,j)
            #       g(i-2,j-1) + 2*d(i-1,j) + d(i,j))   # C: 段 (i-2,j-1)-(i-1,j)-(i,j)
            rows1 = np.maximum(rows0 - 1, 0)
            drows = np.where(valid & (I >= 2), col_cost(rows1, j - 1), INF)
            gA = gather(G_prev2, base_prev2, I - 1)   # G(i-1, j-2)
            gB = gather(G_prev1, base_prev1, I - 1)   # G(i-1, j-1)
            gC = gather(G_prev1, base_prev1, I - 2)   # G(i-2, j-1)
            pen = rank_pen(I, j)                      # 目标格 (i,j) 的 rank 偏离惩罚
            candA = gA + 2.0 * dprev + dcur + pen
            candB = gB + 2.0 * dcur + pen
            candC = gC + 2.0 * drows + dcur + pen
            cands = np.stack([candA, candB, candC])
            Gnew = np.minimum(candA, np.minimum(candB, candC))
            band_mask = (I >= lo) & (I <= hi)
            Gnew = np.where(band_mask, Gnew, INF)
            pred = np.argmin(cands, axis=0).astype(np.uint8)
            pred = np.where(band_mask, pred, 0).astype(np.uint8)
        else:
            # 经典 DTW：g(i,j) = d(i,j) + min(g(i-1,j), g(i,j-1), g(i-1,j-1))
            # 同列 up 依赖 g(i-1,j) → 前缀扫描向量化：
            #   记 S_i = Σ_{t≤i} d_t，m_i = min(g(i,j-1), g(i-1,j-1))，
            #   u_i = g(i,j) - S_i 满足 u_i = min(u_{i-1}, m_i - S_{i-1})
            #   故 u = minimum.accumulate(m - [0, S[:-1]])，g = u + S。
            Iband = np.arange(lo, hi + 1)
            db = col_cost(Iband - 1, j - 1) + rank_pen(Iband, j)
            mleft = gather(G_prev1, base_prev1, Iband)         # g(i, j-1)
            mdiag = gather(G_prev1, base_prev1, Iband - 1)     # g(i-1, j-1)
            mmin = np.minimum(mleft, mdiag)
            S = np.cumsum(db)
            u = np.minimum.accumulate(mmin - np.concatenate(([0.0], S[:-1])))
            g_band = u + S
            g_up = np.concatenate(([INF], g_band[:-1]))   # g(i-1, j) 同列上一行
            cands = np.stack([g_up + db, mleft + db, mdiag + db])
            Gnew = np.full(len(I), INF)
            Gnew[lo - base:hi - base + 1] = g_band
            pred = np.zeros(len(I), dtype=np.uint8)
            pred[lo - base:hi - base + 1] = np.argmin(cands, axis=0).astype(np.uint8)

        Gcols[j] = Gnew
        predcols[j] = pred
        bases[j] = base
        G_prev2, base_prev2 = G_prev1, base_prev1
        G_prev1, base_prev1 = Gnew, base

    # ---- 回溯 ----
    i, j = n, m
    pts = [(i, j)]
    safety = 0
    while (i, j) != (1, 1) and i >= 1 and j >= 1 and safety < 4 * (n + m):
        safety += 1
        pred = predcols[j]
        b = bases[j]
        local = i - b
        if local < 0 or local >= len(pred):
            break  # 防御：理论不可达
        k = int(pred[local])
        if step_mode == "p1":
            if k == 0:          # A: 中间点 (i,j-1)，前驱 (i-1,j-2)
                pts.append((i, j - 1))
                i, j = i - 1, j - 2
            elif k == 1:        # B
                i, j = i - 1, j - 1
            else:               # C: 中间点 (i-1,j)，前驱 (i-2,j-1)
                pts.append((i - 1, j))
                i, j = i - 2, j - 1
        else:
            if k == 0:          # up (i-1, j)
                i -= 1
            elif k == 1:        # left (i, j-1)
                j -= 1
            else:               # diag (i-1, j-1)
                i, j = i - 1, j - 1
        if i >= 1 and j >= 1:   # 哨兵 (0,0) 不入路径
            pts.append((i, j))
    pts.reverse()
    return pts


def _warp_to_corrected(path_points, ref_rt, query_rt, m):
    """由稠密单调路径生成校正后的 RT 序列（obiwarp warp 函数语义）。

    每个 query 索引 j 的校正值 = 其匹配到的 ref 特征段的 RT 均值
    （匹配段取平均）；随后对整条校正序列做 PAVA 保序单调化（ordered
    约束）。未匹配列（防御分支）由最近已匹配列线性插值，首尾边缘保持原 RT。

    Returns
    -------
    (corrected, n_unmatched, raw_max_drop)
        corrected : 与 query_rt 等长、单调不降的校正 RT；
        n_unmatched : 未匹配（插值）列数；
        raw_max_drop : 单调化前序列的最大回落（≤0 表示本已单调）。
    """
    ref = np.asarray(ref_rt, dtype=float)
    matched = [[] for _ in range(m)]
    for (i, j) in path_points:
        if 1 <= j <= m and 1 <= i <= len(ref):
            matched[j - 1].append(i - 1)

    raw = np.empty(m, dtype=float)
    for j in range(m):
        rows = matched[j]
        raw[j] = ref[rows].mean() if rows else np.nan

    nan_mask = ~np.isfinite(raw)
    n_unmatched = int(nan_mask.sum())
    if n_unmatched:
        good = np.flatnonzero(~nan_mask)
        for j in np.flatnonzero(nan_mask):
            pos = int(np.searchsorted(good, j))
            if pos == 0 or pos >= len(good):
                raw[j] = float(query_rt[j])  # 边缘：保持原 RT
            else:
                g0, g1 = int(good[pos - 1]), int(good[pos])
                t = (j - g0) / (g1 - g0)
                raw[j] = raw[g0] * (1.0 - t) + raw[g1] * t

    # 单调化前最大回落（报告用；≤0 说明本已单调）
    diff_raw = np.diff(raw)
    raw_max_drop = float(-diff_raw.min()) if diff_raw.size else 0.0
    if raw_max_drop < 0.0:
        raw_max_drop = 0.0

    corrected = _pava_non_decreasing(raw)
    return corrected, n_unmatched, raw_max_drop


def _dtw_rt_correction(ref_rt, query_rt, band,
                       slope_constraint: float = 1.0,
                       cost_metric: str = "linear",
                       ref_inten=None, query_inten=None,
                       intensity_cost_weight: float = 0.5,
                       deviation_penalty: float = 4.0):
    """特征级一维 DTW（numpy 手写，带状 O(m·band)）：把 query RT 序列规整到 ref。

    改进版语义（obiwarp ordered bijective interpolated warping）：
    DTW 路径定义 query 时间轴 → ref 时间轴的单调映射；每个 query 特征的
    校正值 = 路径上该列匹配到的 ref 特征段 RT 均值，再做保序单调化。

    旧实现缺陷（本次修复）：列向量化赋值导致"up 步"恒为 inf，回溯只能在
    (0,1)/(1,1) 步间选择，当 ref 特征多于 query（默认参考表取"特征最多者"，
    即 n>m 常见）时端点 (n,m) 不可达、回溯产生垃圾路径；且校正值为匹配
    ref 索引 RT 的中位数，无单调性保证。新实现正确实现全部转移并保证
    端点可达（band 过小自动放宽到 |n-m|）。

    Parameters
    ----------
    ref_rt / query_rt : np.ndarray, 升序
        参考 / 待校正特征 RT。
    band : int
        最大特征索引差（内部自动放宽到 ≥ |len(ref)-len(query)| 保证端点可达）。
    slope_constraint : float, default=1.0
        斜率约束强度：0 关闭（经典 DTW）；>0 采用 Sakoe-Chiba 对称型
        P=1（论文实验最优，Table I p.46）。仅支持 0/1 两档，其他正值按
        1 处理；长度比 > 2:1 时自动回退经典模式。
    cost_metric : str, default="linear"
        "linear"（|ΔRT|）或 "squared"（ΔRT²）。
    ref_inten / query_inten : np.ndarray, optional
        特征强度（与 RT 数组同序），intensity_cost_weight > 0 时启用
        强度差代价项。
    intensity_cost_weight : float, default=0.5
        强度差代价权重（对 log1p z 分强度差）。
    deviation_penalty : float, default=4.0
        偏离端点线性（rank）warp 的规整化惩罚系数（×参考 RT 间距换算为
        秒）：代价中加入 α·spacing·|Δ偏离特征数|，使校正函数默认偏向
        rank 对齐（obiwarp response≈0 的线性 warp 语义），仅在数据强
        支持（代价节省超过惩罚）时偏离。设 0 关闭（纯 DTW）。

    Returns
    -------
    (corrected_rt, stats)
        corrected_rt : 与 query_rt 等长的校正后 RT（单调不降）；
        stats : dict，含 matched/unmatched/med_abs/max_abs/monotone_ok/
                band_eff/step_mode/slope_fallback/raw_max_drop/elapsed_ms。
    """
    ref = np.asarray(ref_rt, dtype=float)
    q = np.asarray(query_rt, dtype=float)
    n, m = len(ref), len(q)
    t0 = time.perf_counter()

    # 端点可达性：有效带宽至少 |n-m|
    band_eff = max(1, int(band), abs(n - m))
    # P=1 可行性：斜率 ∈ [1/2,2] 要求 |n-m| ≤ min(n,m)（长度比 ≤ 2:1）
    want_p1 = bool(slope_constraint > 0.0) and (abs(n - m) <= max(1, min(n, m)))
    step_mode = "p1" if want_p1 else "classic"
    slope_fallback = bool(slope_constraint > 0.0) and not want_p1

    z_ref = z_q = None
    inten_w = 0.0
    if intensity_cost_weight > 0.0 and ref_inten is not None and query_inten is not None:
        z_ref = _zlog_inten(ref_inten)
        z_q = _zlog_inten(query_inten)
        inten_w = float(intensity_cost_weight)

    spacing = _median_spacing(ref)
    path_points = _dtw_banded_dp(ref, q, band_eff, step_mode, cost_metric,
                                 z_ref, z_q, inten_w,
                                 deviation_alpha=float(deviation_penalty),
                                 spacing=spacing)
    corrected, n_unmatched, raw_max_drop = _warp_to_corrected(
        path_points, ref, q, m)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    delta = np.abs(corrected - q)
    stats = {
        "matched": m - n_unmatched,
        "unmatched": n_unmatched,
        "med_abs": float(np.median(delta)),
        "max_abs": float(delta.max()),
        "monotone_ok": bool(np.all(np.diff(corrected) >= -1e-9)),
        "band_eff": band_eff,
        "step_mode": step_mode,
        "slope_fallback": slope_fallback,
        "raw_max_drop": raw_max_drop,
        "elapsed_ms": elapsed_ms,
    }
    return corrected, stats




def peak_alignment_fft_impl(
    input_dir: str,
    output_dir: str,
    rt_bin_width: float = 2.0,
    max_shift: float = 200.0,
    reference_file: str | None = None,
    mz_bin_width: float | None = None,
    corr_mode: str = "raw",
    intensity_transform: str = "none",
    sub_bin_refine: bool = True,
) -> None:
    """
    基于 FFT 互相关的跨运行保留时间校正（全局刚性偏移，metAlign 方法学改进版）。

    对每个非参考运行表，将其特征强度在公共 RT 网格上做柱状谱，与参考谱做
    FFT 互相关求最佳时移，据此整体校正该运行所有特征 RT。相比旧版：

      * 可选用 mz_bin_width 按质量通道分箱、逐通道估计位移后用强度加权中位
        数汇总（metAlign 逐质量通道对齐）；默认 None 关闭，保持单通道行为。
      * 可选用 corr_mode=phase（相位相关）/ zscore（归一化互相关）提高幅度
        畸变鲁棒性；默认 raw 保持旧版数值行为。
      * 可选强度变换 sqrt/log1p 抑制大峰支配；默认 none。
      * 亚 bin 抛物线插值（sub_bin_refine）与峰锐度置信度标记。
      * max_shift 截断语义不变，截断/低置信/无信号运行在报告中标记，
        并输出全局汇总统计。

    输入约定见 _discover_feature_tables docstring。

    Parameters
    ----------
    input_dir : str
        输入目录，含多个运行级特征表 CSV（feature_id,mz,rt_med,<sample>...）。
    output_dir : str
        输出目录。核心结果 peak_alignment_fft_result.csv + 每运行校正表 + 报告 txt。
    rt_bin_width : float, default=2.0
        RT 柱状谱的 bin 宽度（与 rt_med 同单位），必须为正数。
    max_shift : float, default=200.0
        允许的最大校正偏移（绝对值，与 rt_med 同单位），超出则截断并为该
        运行在报告中打上截断标记；0 表示禁止任何校正。
    reference_file : str, optional
        显式指定参考表文件；默认取特征行数最多者。
    mz_bin_width : float, optional (新增)
        质量通道分箱宽度（与 mz 同单位）。启用后按 m/z 分通道逐通道估计
        FFT 位移，再按通道能量加权中位数汇总为运行级位移（metAlign 对齐
        思路）；None 表示单通道模式（旧版行为）。
    corr_mode : str, default="raw" (新增)
        互相关模式: "raw" 原始互相关（旧版行为）/ "phase" 相位相关 /
        "zscore" 归一化互相关（z-score 后互相关）。
    intensity_transform : str, default="none" (新增)
        强度变换: "none" / "sqrt" / "log1p"（抑制大峰支配）。
    sub_bin_refine : bool, default=True (新增)
        是否在相关峰邻域做抛物线插值以估计亚 bin 位移。
    """
    # ---- 参数合法性校验（防御性）----
    if rt_bin_width <= 0:
        raise ValueError(f"rt_bin_width 必须为正数, 收到 {rt_bin_width!r}")
    if corr_mode not in ("raw", "phase", "zscore"):
        raise ValueError(f"corr_mode 必须是 raw/phase/zscore 之一, 收到 {corr_mode!r}")
    if intensity_transform not in ("none", "sqrt", "log1p"):
        raise ValueError(
            f"intensity_transform 必须是 none/sqrt/log1p 之一, 收到 {intensity_transform!r}")
    max_shift = abs(float(max_shift))  # 负值防御性取绝对值；0 = 禁止校正
    if mz_bin_width is not None and mz_bin_width <= 0:
        raise ValueError(f"mz_bin_width 必须为正数, 收到 {mz_bin_width!r}")

    print("\n[fft] 开始跨运行保留时间校正...")
    print(f"  [参数] corr_mode={corr_mode}, transform={intensity_transform}, "
          f"sub_bin={sub_bin_refine}, mz_bin_width={mz_bin_width}, max_shift={max_shift}s")
    os.makedirs(output_dir, exist_ok=True)
    output_abs = os.path.abspath(output_dir)

    table_paths = _discover_feature_tables(input_dir)
    loaded = _load_all_tables(table_paths)
    ref = _pick_reference(loaded, reference_file)

    if len(loaded) == 1:
        result_path = _write_degenerate_result(
            output_abs, "peak_alignment_fft", ref["df"], ref["path"])
        print(f"  单表退化路径完成: {result_path}")
        return

    # ---- 公共 RT 网格 ----
    all_rt = np.concatenate(
        [t["df"]["rt_med"].to_numpy(dtype=float) for t in loaded])
    rt_min = float(all_rt.min())
    rt_max = float(all_rt.max())
    nbins = max(1, int(np.ceil((rt_max - rt_min) / rt_bin_width)))
    grid_note = ""
    if nbins > _MAX_NBINS:
        # 防御：rt 极值撑爆网格 -> 用 1~99 分位重建稳健网格
        lo, hi = np.percentile(all_rt, [1.0, 99.0])
        if hi > lo:
            rt_min, rt_max = float(lo), float(hi)
            nbins = max(1, int(np.ceil((rt_max - rt_min) / rt_bin_width)))
            grid_note = f" (rt 极值触发稳健网格: p1={rt_min:.4g}, p99={rt_max:.4g})"
        else:
            nbins = _MAX_NBINS
            grid_note = " (rt 高度集中, 网格截断至上限)"

    # ---- 通道模式准备（metAlign 质量通道分箱）----
    mz_mode = mz_bin_width is not None
    ref_channels = []
    if mz_mode:
        all_mz = np.concatenate(
            [t["df"]["mz"].to_numpy(dtype=float) for t in loaded])
        mz_min, mz_max = float(all_mz.min()), float(all_mz.max())
        edges = np.arange(mz_min, mz_max + mz_bin_width, mz_bin_width)
        if len(edges) < 2:
            mz_mode = False
            grid_note += " (mz 无有效跨度, 退回单通道)"
        elif len(edges) - 1 > _MAX_CHANNELS:
            mz_mode = False
            grid_note += (f" (mz 通道数 {len(edges)-1} 超过上限 "
                          f"{_MAX_CHANNELS}, 退回单通道)")
        else:
            pad = 2 * nbins
            for i in range(len(edges) - 1):
                lo, hi = float(edges[i]), float(edges[i + 1])
                spec, energy = _channel_specs(
                    ref["df"], ref["sample_cols"], rt_min, rt_bin_width,
                    nbins, intensity_transform, lo, hi)
                if energy > 0.0:  # 只保留参考表有信号的通道
                    ref_channels.append({
                        "lo": lo, "hi": hi, "spec": spec, "energy": energy,
                        "ref_rfft": _precompute_ref_rfft(spec, corr_mode, pad),
                    })
            if not ref_channels:
                mz_mode = False
                grid_note += " (参考表无有效信号通道, 退回单通道)"
    if not mz_mode:
        pad = 2 * nbins
        ref_spec_raw, _ = _channel_specs(
            ref["df"], ref["sample_cols"], rt_min, rt_bin_width, nbins,
            intensity_transform)
        ref_rfft = _precompute_ref_rfft(ref_spec_raw, corr_mode, pad)

    # ---- 逐运行估计与校正 ----
    report = [
        "fft 对齐报告",
        "==================",
        f"参考表: {os.path.basename(ref['path'])} (特征数 {len(ref['df'])})",
        f"RT 网格: {rt_min:.4g} ~ {rt_max:.4g}, bin={rt_bin_width}, "
        f"nbins={nbins}{grid_note}",
        f"参数: corr_mode={corr_mode}, intensity_transform={intensity_transform}, "
        f"sub_bin_refine={sub_bin_refine}, mz_bin_width={mz_bin_width}, "
        f"max_shift={max_shift}s",
        "每运行相对参考的 RT 偏移 (正=延后, 负=提前):",
    ]
    frames = []
    n_nonref = 0
    shift_abs_sum = 0.0
    n_trunc = 0
    n_lowconf = 0
    n_nosig = 0
    for t in loaded:
        df = t["df"].copy()
        base = os.path.basename(t["path"])
        df["run_id"] = base
        if t is ref:
            df["rt_corrected"] = df["rt_med"]
            df["delta_rt"] = 0.0
            reporter = f"  表 {base}: 参考表, 偏移=0 (特征数 {len(df)})"
        else:
            # ---- 位移估计（单通道或逐 mz 通道）----
            if mz_mode:
                shifts, energies, shps, pks, sts = [], [], [], [], []
                for ch in ref_channels:
                    qspec, qenergy = _channel_specs(
                        df, t["sample_cols"], rt_min, rt_bin_width, nbins,
                        intensity_transform, ch["lo"], ch["hi"])
                    if qenergy <= 0.0:
                        continue  # 查询端该通道无信号，无法估计
                    sk, pv, shp, st = _fft_shift_robust(
                        ch["spec"], qspec, corr_mode, sub_bin_refine,
                        ref_rfft=ch["ref_rfft"])
                    if st == "nosignal":
                        continue
                    shifts.append(sk)
                    energies.append(qenergy)
                    shps.append(shp)
                    pks.append(pv)
                    sts.append(st)
                if not shifts:
                    shift_bin, status = 0.0, "nosignal"
                    peak_val = sharpness = 0.0
                else:
                    shift_bin = _weighted_median(
                        np.asarray(shifts), np.asarray(energies))
                    peak_val = float(np.mean(pks))
                    sharpness = float(np.mean(shps))
                    status = "ok" if all(s == "ok" for s in sts) else "lowconf"
                n_chan = len(shifts)
            else:
                qspec, _ = _channel_specs(
                    df, t["sample_cols"], rt_min, rt_bin_width, nbins,
                    intensity_transform)
                shift_bin, peak_val, sharpness, status = _fft_shift_robust(
                    ref_spec_raw, qspec, corr_mode, sub_bin_refine,
                    ref_rfft=ref_rfft)
                n_chan = 1
            # ---- 截断 + 校正（截断语义与旧版一致）----
            shift_sec = shift_bin * rt_bin_width
            raw_sec = shift_sec
            truncated = abs(shift_sec) > max_shift
            if truncated:
                shift_sec = max_shift if shift_sec > 0 else -max_shift
                n_trunc += 1
            df["rt_corrected"] = df["rt_med"] + shift_sec
            df["delta_rt"] = df["rt_corrected"] - df["rt_med"]
            est_offset = -shift_sec  # 正=延后，与旧版报告语义一致
            n_nonref += 1
            shift_abs_sum += abs(est_offset)
            if status == "nosignal":
                n_nosig += 1
            elif status == "lowconf":
                n_lowconf += 1
            conf_label = {"ok": "置信高", "lowconf": "低置信", "nosignal": "无信号"}[status]
            reporter = (
                f"  表 {base}: offset={est_offset:+.4g}s "
                f"(k={shift_bin:+.4g} bin{n_ch_info(mz_mode, n_chan)}, "
                f"相关峰={peak_val:.4g}, 峰锐度={sharpness:.4g}, {conf_label})")
            if truncated:
                reporter += f" [截断: 原估计 {raw_sec:+.4g}s 截断至 {shift_sec:+.4g}s]"
            _write_warp_curve(df, output_abs, base)
        frames.append(df)
        report.append(reporter)
        df.to_csv(
            os.path.join(output_abs,
                         f"{_strip_ext(base)}_rt_corrected.csv"),
            index=False)

    combined = pd.concat(frames, ignore_index=True, sort=False)
    result_path = os.path.join(output_abs, "peak_alignment_fft_result.csv")
    combined.to_csv(result_path, index=False)

    # ---- 全局汇总 ----
    report.append("全局汇总:")
    report.append(f"  非参考运行数: {n_nonref}")
    if n_nonref:
        report.append(f"  平均 |偏移|: {shift_abs_sum / n_nonref:.4g} s")
    report.append(f"  截断运行数: {n_trunc}")
    report.append(f"  低置信运行数: {n_lowconf}")
    report.append(f"  无信号运行数: {n_nosig}")
    report.append(f"合并结果行数: {len(combined)}")
    _write_feature_matrix(loaded, ref, output_abs, "peak_alignment_fft", report)
    with open(os.path.join(output_abs, "peak_alignment_fft_report.txt"), "w") as f:
        f.write("\n".join(report))
    print(f"  ✅ fft 对齐完成: {result_path} ({len(combined)} 行)")


def peak_alignment_dtw_impl(
    input_dir: str,
    output_dir: str,
    rt_bin_width: float = 2.0,
    dtw_max_shift: float = 200.0,
    reference_file: str | None = None,
    slope_constraint: float = 1.0,
    cost_metric: str = "linear",
    use_intensity_cost: bool = False,
    intensity_cost_weight: float = 0.5,
    deviation_penalty: float = 4.0,
) -> None:
    """
    基于 DTW（动态时间规整，numpy 手写）的跨运行保留时间校正（L1 级）。

    改进版（Sakoe-Chiba 1978 + obiwarp 方法学）：
      - 默认启用 Sakoe-Chiba 对称型 P=1 斜率约束（论文实验最优，
        slope_constraint=0 关闭）；
      - 校正函数按 obiwarp 语义生成：DTW 路径定义 query→ref 时间轴
        单调映射，校正值为匹配段 ref RT 均值，并经保序（PAVA）单调化；
      - 带状 DP 滚动两列存储，内存 O(m·band)（旧实现为 O(n·m) 全矩阵）；
      - 修复旧实现回溯 up 步失效 / ref 长于 query 时端点不可达的问题；
      - 带宽折算 spacing 使用正间距中位数（重复 RT 不再除零）。
    特征缺失/冗余通过 DTW 的多对一匹配自然处理；未匹配特征按最近已匹配
    点线性插值。DTW 为自带 numpy 实现，不依赖 dtaidistance。

    输入约定见 _discover_feature_tables docstring。

    Parameters
    ----------
    input_dir : str
        输入目录，含多个运行级特征表 CSV（feature_id,mz,rt_med,<sample>...）。
    output_dir : str
        输出目录。核心结果 peak_alignment_dtw_result.csv + 每运行校正表 + 报告 txt。
    rt_bin_width : float, default=2.0
        RT 网格 bin 宽度（与 rt_med 同单位）；DTW 不依赖网格，仅用于报告信息。
    dtw_max_shift : float, default=200.0
        允许的最大 RT 时移（与 rt_med 同单位），按参考表 RT 正间距中位
        折算为 DTW 特征索引带宽。
    reference_file : str, optional
        显式指定参考表文件；默认取特征行数最多者。
    slope_constraint : float, default=1.0 (新增)
        斜率约束：0 关闭；>0 采用 Sakoe-Chiba 对称型 P=1（最优档）。
        长度比 > 2:1 时自动回退经典模式并在报告注明。
    cost_metric : str, default="linear" (新增)
        代价函数："linear"（|ΔRT|）或 "squared"（ΔRT²）。
    use_intensity_cost : bool, default=False (新增)
        是否在代价中加入特征强度差项（obiwarp distFunc 的特征级近似）。
    intensity_cost_weight : float, default=0.5 (新增)
        强度差代价权重（仅 use_intensity_cost=True 时生效）。
    deviation_penalty : float, default=4.0 (新增)
        偏离端点线性（rank）warp 的规整化惩罚系数：校正函数默认偏向
        rank 对齐（obiwarp response≈0），仅在数据强支持时偏离；设 0
        关闭（纯 DTW）。
    """
    print("\n[dtw] 开始跨运行保留时间校正...")
    os.makedirs(output_dir, exist_ok=True)
    output_abs = os.path.abspath(output_dir)

    table_paths = _discover_feature_tables(input_dir)
    loaded = _load_all_tables(table_paths)
    ref = _pick_reference(loaded, reference_file)

    if len(loaded) == 1:
        result_path = _write_degenerate_result(
            output_abs, "peak_alignment_dtw", ref["df"], ref["path"])
        print(f"  单表退化路径完成: {result_path}")
        return

    # DTW 特征索引带宽：由 dtw_max_shift 除以参考表 RT 正间距中位数折算
    ref_sorted = ref["df"].sort_values("rt_med")
    ref_sorted_rt = ref_sorted["rt_med"].to_numpy()
    band, spacing = _band_from_max_shift(ref_sorted_rt, dtw_max_shift)
    # 参考强度（可选强度代价）与 ref_sorted_rt 同序
    ref_inten_sorted = None
    if use_intensity_cost:
        ref_inten_sorted = ref_sorted[ref["sample_cols"]].fillna(0.0).sum(axis=1).to_numpy()

    report = [
        "dtw 对齐报告",
        "==================",
        f"参考表: {os.path.basename(ref['path'])} (特征数 {len(ref['df'])})",
        f"参考 RT 正间距中位数: {spacing:.4g}, DTW 带宽: {band} 个特征索引",
        f"配置: slope_constraint={'P=1' if slope_constraint > 0 else '关闭'} "
        f"cost_metric={cost_metric} "
        f"intensity_cost={'开(w=' + str(intensity_cost_weight) + ')' if use_intensity_cost else '关'} "
        f"deviation_penalty={deviation_penalty} "
        f"rt_bin_width={rt_bin_width}(仅报告)",
        "每表校正统计:",
    ]
    frames = []
    for t in loaded:
        df = t["df"].copy()
        df["run_id"] = os.path.basename(t["path"])
        if t is ref:
            df["rt_corrected"] = df["rt_med"]
            df["delta_rt"] = 0.0
            report.append(
                f"  表 {os.path.basename(t['path'])}: 参考表, rt_corrected=rt_med "
                f"({len(df)} 特征)"
            )
        else:
            q_sorted = df.sort_values("rt_med")
            q_rt = q_sorted["rt_med"].to_numpy()
            q_inten = None
            if use_intensity_cost:
                q_inten = q_sorted[t["sample_cols"]].fillna(0.0).sum(axis=1).to_numpy()
            corrected, st = _dtw_rt_correction(
                ref_sorted_rt, q_rt, band,
                slope_constraint=slope_constraint,
                cost_metric=cost_metric,
                ref_inten=ref_inten_sorted,
                query_inten=q_inten,
                intensity_cost_weight=intensity_cost_weight,
                deviation_penalty=deviation_penalty,
            )
            df.loc[q_sorted.index, "rt_corrected"] = corrected
            df["delta_rt"] = df["rt_corrected"] - df["rt_med"]
            # warp 曲线：按 query RT 升序的 (rt_med, rt_corrected, delta_rt)
            _write_warp_curve(
                pd.DataFrame({
                    "rt_med": q_rt,
                    "rt_corrected": corrected,
                    "delta_rt": corrected - q_rt,
                }),
                output_abs, os.path.basename(t["path"]))
            mode_txt = "P=1" if st["step_mode"] == "p1" else "经典"
            if st["slope_fallback"]:
                mode_txt += "(回退: 长度比>2:1)"
            if st["band_eff"] > band:
                mode_txt += f", 带宽放宽至 {st['band_eff']} (|Δn|)"
            report.append(
                f"  表 {os.path.basename(t['path'])}: 校正量中位绝对值={st['med_abs']:.4g} "
                f"最大={st['max_abs']:.4g} ({len(df)} 特征, "
                f"匹配 {st['matched']}, 未匹配 {st['unmatched']})"
            )
            report.append(
                f"    带宽(有效)={st['band_eff']}  模式={mode_txt}  代价={cost_metric}"
                f"{'+强度' if use_intensity_cost else ''}  "
                f"单调化前最大回落={st['raw_max_drop']:.4g}  "
                f"单调性={'OK' if st['monotone_ok'] else 'FAIL'}  "
                f"耗时={st['elapsed_ms']:.1f} ms"
            )
        frames.append(df)
        df.to_csv(
            os.path.join(output_abs, f"{_strip_ext(os.path.basename(t['path']))}_rt_corrected.csv"),
            index=False,
        )

    combined = pd.concat(frames, ignore_index=True, sort=False)
    result_path = os.path.join(output_abs, "peak_alignment_dtw_result.csv")
    combined.to_csv(result_path, index=False)
    report.append(f"合并结果行数: {len(combined)}")
    _write_feature_matrix(loaded, ref, output_abs, "peak_alignment_dtw", report)
    with open(os.path.join(output_abs, "peak_alignment_dtw_report.txt"), "w") as f:
        f.write("\n".join(report))
    print(f"  ✅ dtw 对齐完成: {result_path} ({len(combined)} 行)")
