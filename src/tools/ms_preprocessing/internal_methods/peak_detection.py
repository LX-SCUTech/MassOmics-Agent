# mypy: ignore-errors
# step2 峰检测：XCMS/OpenMS/MZmine 等。
# 该脚本仅保留 KPIC / PITracer / TracMass / PeakOnly
import glob
import os
import subprocess
import tempfile
import time
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.tools._shared import _get_rscript

# ===== M15/M16: OpenMS / MZmine / XCMS 峰检测工具迁移至软件脚本
# 此处 re-export 占位保持旧导入路径可用（单一事实来源，FR-S.4）=====
from src.tools.MZmine import data_preprocessing_mzmine_impl as data_preprocessing_mzmine_impl
from src.tools.MZmine import peak_detection_mzmine_adap_impl as peak_detection_mzmine_adap_impl
from src.tools.MZmine import peak_detection_mzmine_gridmass_impl as peak_detection_mzmine_gridmass_impl
from src.tools.OpenMS import data_preprocessing_openms_impl as data_preprocessing_openms_impl
from src.tools.OpenMS import feature_detection_openms_featurefinder_impl as feature_detection_openms_featurefinder_impl
from src.tools.OpenMS import peak_picking_openms_impl as peak_picking_openms_impl
from src.tools.XCMS import data_preprocessing_xcms_impl as data_preprocessing_xcms_impl

# NumPy 兼容: trapezoid 在 2.0+ 中替代了 trapz
if not hasattr(np, "trapezoid"):
    np.trapezoid = np.trapz  # type: ignore


# ============================= data_preprocessing.py: KPIC / PITracer / TracMass / PeakOnly =============================

# 公用函数

def _parse_mzml_to_scans(mzml_path: str, ms_level: int = 1) -> List[Dict]:
    """
    解析 mzML 文件，提取指定 MS 级别的所有扫描数据。

    使用 pymzml 或纯 Python XML 解析。优先尝试 pymzml，失败则回退到
    基于 xml.etree.ElementTree 的解析。

    Parameters
    ----------
    mzml_path : str
        mzML 文件路径。
    ms_level : int
        要提取的 MS 级别（默认 1）。

    Returns
    -------
    list of dict
        每个扫描: {scan_num, rt, mz_array, intensity_array, ms_level, precursor_mz}
    """
    scans = []

    try:
        import contextlib
        import os

        import pymzml
        # pymzml 在两种情况下会 print() 警告:
        #   1) 初始 Reader 构造时，若文件无 index 且 build_index_from_scratch=False
        #   2) 迭代到 END 事件时，pymzml 内部硬编码了 build_index_from_scratch=False 重新打开文件 (run.py:182)
        # 使用 os.devnull 同时重定向 stdout 和 stderr，确保所有 pymzml 警告被抑制
        with open(os.devnull, 'w') as devnull:
            with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
                try:
                    run = pymzml.run.Reader(mzml_path, build_index_from_scratch=True)
                except TypeError:
                    run = pymzml.run.Reader(mzml_path)
                for spec in run:
                    if spec.ms_level == ms_level:
                        scans.append({
                            "scan_num": spec.ID,
                            "rt": spec.scan_time_in_minutes() * 60.0,  # 转换为秒
                            "mz_array": spec.mz,
                            "intensity_array": spec.i,
                            "ms_level": spec.ms_level,
                            "precursor_mz": spec.selected_precursors[0].get("mz") if spec.selected_precursors else None,
                        })
        return scans
    except ImportError:
        pass

    # 回退：使用 xml.etree.ElementTree
    import base64
    import re
    import struct
    import xml.etree.ElementTree as ET

    NS = {
        "mzml": "http://psi.hupo.org/ms/mzml",
    }

    # 处理命名空间
    def _tag(t):
        return f"{{http://psi.hupo.org/ms/mzml}}{t}"

    tree = ET.parse(mzml_path)
    root = tree.getroot()

    # 查找 spectrumList
    spec_list = root.find(".//" + _tag("spectrumList"))
    if spec_list is None:
        return scans

    for spec_elem in spec_list.findall(_tag("spectrum")):
        # 确定 MS 级别
        # MS:1000511 = ms level, value=1/2/3...
        # MS:1000579 = MS1 spectrum, MS:1000580 = MSn spectrum
        ms_lvl = 1
        for cv_param in spec_elem.findall(".//" + _tag("cvParam")):
            acc = cv_param.get("accession", "")
            if acc == "MS:1000511":
                try:
                    ms_lvl = int(cv_param.get("value", 1))
                except (ValueError, TypeError):
                    ms_lvl = 1
            elif acc == "MS:1000579":
                ms_lvl = 1  # Explicitly MS1
            elif acc == "MS:1000580":
                ms_lvl = 2  # Explicitly MSn (>=2)

        if ms_lvl != ms_level:
            continue

        scan_id = spec_elem.get("id", spec_elem.get("index", "0"))
        try:
            scan_num = int(scan_id)
        except (ValueError, TypeError):
            # ID may be a string like "controllerType=0 controllerNumber=1 scan=1"
            import re
            scan_match = re.search(r'scan=(\d+)', str(scan_id))
            scan_num = int(scan_match.group(1)) if scan_match else 0

        # RT
        rt = 0.0
        for cv_param in spec_elem.findall(".//" + _tag("cvParam")):
            acc = cv_param.get("accession", "")
            if acc == "MS:1000016":
                try:
                    rt = float(cv_param.get("value", 0))
                    unit = cv_param.get("unitName", "second")
                    if unit == "minute":
                        rt *= 60.0
                except (ValueError, TypeError):
                    pass

        # 二进制数据
        mz_arr = np.array([], dtype=np.float64)
        int_arr = np.array([], dtype=np.float64)

        binary_data_arrays = spec_elem.findall(".//" + _tag("binaryDataArray"))
        for bda in binary_data_arrays:
            is_mz = False
            is_intensity = False
            precision = 32
            compressed = False

            for cv_param in bda.findall(_tag("cvParam")):
                acc = cv_param.get("accession", "")
                if acc == "MS:1000514":
                    is_mz = True
                elif acc == "MS:1000515":
                    is_intensity = True
                elif acc == "MS:1000523":
                    precision = 64
                elif acc == "MS:1000574":
                    compressed = True

            if not (is_mz or is_intensity):
                continue

            binary_elem = bda.find(_tag("binary"))
            if binary_elem is None or binary_elem.text is None:
                continue

            raw = base64.b64decode(binary_elem.text.strip())

            if compressed:
                import zlib
                raw = zlib.decompress(raw)

            fmt = "<" + ("d" if precision == 64 else "f") * (len(raw) // (precision // 8))
            try:
                arr = np.array(struct.unpack(fmt, raw), dtype=np.float64)
            except struct.error:
                continue

            if is_mz:
                mz_arr = arr
            elif is_intensity:
                int_arr = arr

        if len(mz_arr) == 0 or len(int_arr) == 0:
            continue

        scans.append({
            "scan_num": scan_num,
            "rt": rt,
            "mz_array": mz_arr,
            "intensity_array": int_arr,
            "ms_level": ms_lvl,
            "precursor_mz": None,
        })

    return sorted(scans, key=lambda s: s["rt"])


def _extract_rois_from_scans(
    scans: List[Dict],
    mz_tol: float = 0.01,
    min_length: int = 5,
    min_intensity: float = 1000.0,
    max_gap: int = 0,
) -> List[Dict]:
    """
    从扫描数据中提取 ROI（Region of Interest）。

    使用贪婪最近邻追踪算法：对每对相邻扫描，将 m/z 在容差范围内的数据点
    分配到同一个 ROI，生成纯离子色谱图。

    Parameters
    ----------
    scans : list of dict
        扫描列表。
    mz_tol : float
        m/z 容差（Da）。
    min_length : int
        ROI 最小长度（扫描数）。
    min_intensity : float
        最小强度阈值。
    max_gap : int, default=0
        迹线允许的连续缺失扫描数（gap 容忍）。默认 0 = 一缺即断（原行为，供
        KPIC/TracMass/PeakOnly 复用不改变行为）；设为 >0 时，迹线在缺失扫描
        间保持延续（缺失扫描以 intensity=0 记录进 rt_values，保持时间网格连续），
        min_length 按实际匹配点数（scan_nums）判定，避免同一条纯离子迹线被
        扫描间噪声切碎成多个片段（PITracer 论文的 split-peak 问题）。

    Returns
    -------
    list of dict
        每个 ROI: {roi_id, mz, rt_array, intensity_array, scan_nums}
    """
    if len(scans) < 2:
        return []

    # 初始化：第一个扫描中每个数据点作为种子 ROI
    active_rois = []
    roi_id_counter = 0

    for i, pt in enumerate(zip(scans[0]["mz_array"], scans[0]["intensity_array"])):
        mz, intens = pt
        if intens >= min_intensity:
            active_rois.append({
                "roi_id": roi_id_counter,
                "mz_sum": mz * intens,
                "intensity_sum": intens,
                "rt_values": [scans[0]["rt"]],
                "intensity_values": [intens],
                "scan_nums": [scans[0]["scan_num"]],
                "missed": 0,
            })
            roi_id_counter += 1

    finished_rois = []

    # 逐扫描追踪
    for scan_idx in range(1, len(scans)):
        scan = scans[scan_idx]
        scan_mz = scan["mz_array"]
        scan_int = scan["intensity_array"]
        rt = scan["rt"]

        used_in_scan = np.zeros(len(scan_mz), dtype=bool)
        new_active = []

        for roi in active_rois:
            # ROI 当前的 m/z (加权平均)
            roi_mz = roi["mz_sum"] / roi["intensity_sum"] if roi["intensity_sum"] > 0 else 0

            # 在容差范围内找匹配
            mass_diff = np.abs(scan_mz - roi_mz)
            candidates = np.where((mass_diff <= mz_tol) & (~used_in_scan))[0]

            if len(candidates) > 0:
                # 选择最近的匹配
                best_idx = candidates[np.argmin(mass_diff[candidates])]
                mz, intens = scan_mz[best_idx], scan_int[best_idx]

                roi["mz_sum"] += mz * intens
                roi["intensity_sum"] += intens
                roi["rt_values"].append(rt)
                roi["intensity_values"].append(intens)
                roi["scan_nums"].append(scan["scan_num"])
                roi["missed"] = 0
                used_in_scan[best_idx] = True
                new_active.append(roi)
            else:
                if max_gap > 0 and roi["missed"] < max_gap:
                    # gap 容忍: 缺失扫描以 intensity=0 记入 rt_values, 保持时间网格
                    # 连续, 迹线保持 active 等待后续扫描恢复匹配
                    roi["missed"] += 1
                    roi["rt_values"].append(rt)
                    roi["intensity_values"].append(0.0)
                    new_active.append(roi)
                else:
                    # 缺口超过 max_gap: 按实际匹配点数 (scan_nums) 判定是否保存
                    if len(roi["scan_nums"]) >= min_length:
                        finished_rois.append(roi)

        # 未匹配的数据点 → 新 ROI
        for i in range(len(scan_mz)):
            if not used_in_scan[i] and scan_int[i] >= min_intensity:
                new_active.append({
                    "roi_id": roi_id_counter,
                    "mz_sum": scan_mz[i] * scan_int[i],
                    "intensity_sum": scan_int[i],
                    "rt_values": [rt],
                    "intensity_values": [scan_int[i]],
                    "scan_nums": [scan["scan_num"]],
                    "missed": 0,
                })
                roi_id_counter += 1

        active_rois = new_active

    # 处理最后一个扫描后剩余的 ROI (按实际匹配点数判定)
    for roi in active_rois:
        if len(roi["scan_nums"]) >= min_length:
            finished_rois.append(roi)

    # 移除内部辅助键, 保持返回结构向后兼容
    for roi in finished_rois:
        roi.pop("missed", None)

    return finished_rois


def _detect_peaks_in_chromatogram(
    rt: np.ndarray,
    intensity: np.ndarray,
    sn_threshold: float = 3.0,
    min_peak_width: float = 5.0,
    max_peak_width: float = 60.0,
) -> List[Dict]:
    """
    使用一阶导数法检测 EIC 中的色谱峰。

    峰定义为: 信号上升 → 下降的转折点，且满足 SNR 和峰宽要求。

    Parameters
    ----------
    rt : np.ndarray
        保留时间数组（秒）。
    intensity : np.ndarray
        强度数组。
    sn_threshold : float
        信噪比阈值。
    min_peak_width : float
        最小峰宽（秒）。
    max_peak_width : float
        最大峰宽（秒）。

    Returns
    -------
    list of dict
        每个峰: {rt, rt_start, rt_end, mz, intensity, area, sn}
    """
    if len(intensity) < 3:
        return []

    # 平滑（简单移动平均）
    from scipy.ndimage import uniform_filter1d
    smoothed = uniform_filter1d(intensity.astype(np.float64), size=3)

    # 估计噪声（强度中位绝对偏差的 1.4826 倍）
    noise = np.median(np.abs(smoothed - np.median(smoothed))) * 1.4826
    if noise == 0:
        noise = np.mean(smoothed) * 0.01
        if noise == 0:
            noise = 1.0

    # 一阶差分
    diff = np.diff(smoothed)
    sign_change = np.diff(np.signbit(diff))

    peaks = []
    i = 1
    while i < len(sign_change):
        if sign_change[i] and diff[i] >= 0 and (i + 1 < len(diff) and diff[i + 1] <= 0):
            # 找到峰顶点
            apex_idx = i + 1
            apex_intensity = smoothed[apex_idx]
            sn = apex_intensity / noise

            if sn < sn_threshold:
                i += 1
                continue

            # 向左找峰起点（回到基线或信号不再下降）
            left_idx = apex_idx - 1
            while left_idx > 0 and smoothed[left_idx] > smoothed[left_idx - 1]:
                left_idx -= 1
            left_idx = max(0, left_idx)

            # 向右找峰终点
            right_idx = apex_idx + 1
            while right_idx < len(smoothed) - 1 and smoothed[right_idx] > smoothed[right_idx + 1]:
                right_idx += 1
            right_idx = min(len(smoothed) - 1, right_idx)

            peak_width = rt[right_idx] - rt[left_idx]
            if peak_width < min_peak_width or peak_width > max_peak_width:
                i += 1
                continue

            # 面积 (梯形积分)
            area = np.trapezoid(intensity[left_idx:right_idx + 1], rt[left_idx:right_idx + 1])

            peaks.append({
                "rt": rt[apex_idx],
                "rt_start": rt[left_idx],
                "rt_end": rt[right_idx],
                "intensity": apex_intensity,
                "area": float(area),
                "sn": float(sn),
                "peak_width": float(peak_width),
            })

        i += 1

    return peaks


def _write_peak_table(features: List[Dict], output_path: str, sample_name: str):
    """将检测到的特征写入标准 CSV 峰表。

    列与合并表 all_peak_table.csv 保持一致（含 peak_width/rt_start/rt_end）；
    纯增量变更，下游消费的简化格式 all_peaks.csv 不受影响。
    """
    cols = ["feature_id", "mz", "rt", "rt_start", "rt_end",
            "intensity", "area", "peak_width", "sn", "sample"]
    if not features:
        df = pd.DataFrame(columns=cols)
    else:
        df = pd.DataFrame(features)
        if "feature_id" not in df.columns:
            df["feature_id"] = [f"FT_{i + 1:04d}" for i in range(len(df))]
        df["sample"] = sample_name

    # 确保列顺序
    for c in cols:
        if c not in df.columns:
            df[c] = None
    df = df[cols]
    df.to_csv(output_path, index=False)


def _classify_roi_heuristic(
    intensity: np.ndarray,
    rt: np.ndarray,
) -> Dict[str, object]:
    """
    基于启发式统计特征对 ROI 进行分类（传统模式，作为深度学习的后备方案）。

    分类依据:
    - 峰形对称性
    - 信噪比
    - 峰平滑度
    - 最大强度与平均强度的比值

    Returns dict with keys: class ("peak"/"noise"/"uncertain"), confidence
    """
    if len(intensity) < 3:
        return {"class": "noise", "confidence": 0.9}

    intens = intensity.astype(np.float64)

    # 特征 1: SNR
    noise = np.median(np.abs(intens - np.median(intens))) * 1.4826
    if noise == 0:
        noise = np.mean(intens) * 0.01 or 1.0
    snr = np.max(intens) / noise

    # 特征 2: 峰形对称性
    max_idx = np.argmax(intens)
    left_energy = np.sum(intens[:max_idx + 1]) if max_idx > 0 else 0
    right_energy = np.sum(intens[max_idx:]) if max_idx < len(intens) - 1 else 0
    total_energy = left_energy + right_energy
    symmetry = min(left_energy, right_energy) / max(left_energy, right_energy) if max(left_energy, right_energy) > 0 else 0

    # 特征 3: 峰值比率
    peak_ratio = np.max(intens) / (np.mean(intens) + 1e-10)

    # 特征 4: 平滑度（二阶差分的方差）
    if len(intens) >= 3:
        second_diff = np.diff(intens, n=2)
        roughness = np.std(second_diff) / (np.std(intens) + 1e-10)
    else:
        roughness = 1.0

    # 综合评分
    score = 0.0

    # SNR 贡献
    if snr > 10:
        score += 0.4
    elif snr > 5:
        score += 0.25
    elif snr > 2:
        score += 0.1

    # 对称性贡献
    if symmetry > 0.6:
        score += 0.3
    elif symmetry > 0.3:
        score += 0.15

    # 峰值比率贡献
    if peak_ratio > 5:
        score += 0.2
    elif peak_ratio > 2:
        score += 0.1

    # 平滑度贡献（低粗糙度 = 好）
    if roughness < 0.5:
        score += 0.1
    elif roughness < 1.0:
        score += 0.05

    if score >= 0.5:
        return {"class": "peak", "confidence": min(score, 0.99)}
    elif score >= 0.25:
        return {"class": "uncertain", "confidence": score}
    else:
        return {"class": "noise", "confidence": 1.0 - min(score, 0.9)}



# KPIC2

def data_preprocessing_kpic_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    level: float = 1000.0,
    mztol: float = 0.1,
    gap: int = 3,
    width: float = 5.0,
    min_snr: float = 4.0,
):
    """
    基于 KPIC2（Kernel-based Peak Identification 2）对 LC-MS 数据进行峰检测。

    实现：优先调用官方 KPIC2 R 包（hcji/KPIC2，Anal. Chem. 2017, DOI
    10.1021/acs.analchem.7b01547）——LoadData 读 mzML → getPIC（landmark +
    Ckmeans.1d.dp 最优一维聚类 + 小波 MSPD 峰检测）→ getPeaks 输出 peakinfo
    表；Python 读回并格式化为标准峰表。当 Rscript 不可用或 KPIC 包缺失时，
    回退到内置纯 Python 实现（贪婪最近邻 PIC + 高斯核平滑 + 一阶导数峰检测）。

    官方参数语义（见 KPIC2 论文 / 源码 getPIC）:
    - level: 种子离子强度阈值，> level 的离子作为 landmark 起点，默认 1000.0
    - mztol: PIC 聚类 m/z 容差（Da），默认 0.1
    - gap: 允许缺失扫描数，PIC 可跨 gap 个缺失扫描延续，默认 3
    - width: 预期峰宽（秒，换算成扫描数作为 ROI 最小宽度），默认 5.0
    - min_snr: 峰信噪比阈值（MSPD 峰过滤），默认 4.0

    回退参数映射（纯 Python 路径）：level→min_intensity、min_snr→sn_thresh、
    width→peak_width、mztol→m/z 容差(Da)；gap 不映射（回退保持 max_gap=0
    旧行为，一缺即断）；kernel_sigma/min_scans 用固定默认（2.0 / 5）。

    Parameters
    ----------
    input_dir : str
        输入目录，包含 mzML 文件。
    output_dir : str
        输出目录，保存峰检测结果。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    level : float, default=1000.0
        种子离子强度阈值（官方参数）。
    mztol : float, default=0.1
        PIC 聚类 m/z 容差（Da，官方参数）。
    gap : int, default=3
        允许缺失扫描数（官方参数）。
    width : float, default=5.0
        预期峰宽（秒，官方参数）。
    min_snr : float, default=4.0
        峰信噪比阈值（官方参数）。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_peak_table.csv       — 每个样本的标准峰表
    ├── {sample}_kpic_peakinfo.csv    — 官方 KPIC2 peakinfo 原始输出（R 路径）
    ├── all_peak_table.csv            — 合并峰表
    ├── all_peaks.csv                 — 合并峰表（简化格式，兼容下游）
    └── kpic_summary.txt              — 统计摘要
    """
    print(f"\n[KPIC] 开始峰检测（KPIC2 官方 R 包优先）...")
    print(f"  输入目录: {input_dir}")
    print(f"  参数: level={level}, mztol={mztol}, gap={gap}, width={width}s, min_snr={min_snr}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    mzml_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_dir} 中未找到匹配 {file_pattern} 的文件")

    print(f"  找到 {len(mzml_files)} 个 mzML 文件")

    from scipy.ndimage import gaussian_filter1d

    # ===== KPIC2 官方 R 包优先路径（缺 R / 缺包时回退纯 Python）=====
    r_peaks, r_ok = _run_kpic_r(output_dir, mzml_files, level, mztol, gap, width, min_snr)
    if r_ok:
        all_peaks = r_peaks
        sample_peak_counts = {}
        for pk in all_peaks:
            sample_peak_counts[pk["sample"]] = sample_peak_counts.get(pk["sample"], 0) + 1
        for sample_name in sorted(sample_peak_counts):
            sample_pks = [pk for pk in all_peaks if pk["sample"] == sample_name]
            _write_peak_table(
                sample_pks, os.path.join(output_dir, f"{sample_name}_peak_table.csv"), sample_name
            )
        print(f"\n  [R] 官方 KPIC2 (R 包) 完成: {len(all_peaks)} 峰")
        _finalize_kpic_output(
            output_dir, input_dir, all_peaks, sample_peak_counts,
            mzml_files, level, mztol, gap, width, min_snr, t_start,
        )
        return

    print(f"\n  [Python] 官方 KPIC2 R 包不可用，回退纯 Python 实现（非官方 KPIC2）")
    print(f"          参数映射: level→min_intensity, min_snr→sn_thresh, "
          f"width→peak_width, mztol→m/z 容差, gap→max_gap=0")

    all_peaks = []
    sample_peak_counts = {}

    for f_idx, mzml_file in enumerate(mzml_files):
        sample_name = os.path.splitext(os.path.basename(mzml_file))[0]
        print(f"\n  [{f_idx + 1}/{len(mzml_files)}] 处理: {sample_name}")

        # Step 1: 解析 mzML
        print(f"    [1/4] 解析 mzML 扫描...")
        scans = _parse_mzml_to_scans(mzml_file, ms_level=1)
        if len(scans) < 2:
            print(f"    ⚠️ 扫描数不足 ({len(scans)})，跳过")
            continue
        print(f"    读取 {len(scans)} 个 MS1 扫描")

        # Step 2: 提取 PIC（mztol 为绝对 Da 容差）
        print(f"    [2/4] 提取纯离子色谱图 (PIC)...")

        pics = _extract_rois_from_scans(
            scans,
            mz_tol=max(mztol, 0.001),
            min_length=5,
            min_intensity=level,
        )
        print(f"    提取 {len(pics)} 个 PIC")

        # Step 3: 核平滑 + 峰检测
        print(f"    [3/4] 核平滑和峰检测 (sigma=2.0)...")
        sample_peaks = []

        for pic in pics:
            rt_arr = np.array(pic["rt_values"])
            int_arr = np.array(pic["intensity_values"])
            roi_mz = pic["mz_sum"] / pic["intensity_sum"]

            # 高斯核平滑
            smoothed = gaussian_filter1d(int_arr.astype(np.float64), sigma=2.0)

            # 检测峰
            peaks = _detect_peaks_in_chromatogram(
                rt_arr, smoothed, sn_threshold=min_snr,
                min_peak_width=width * 0.2,  # 最小值约为期望峰宽的 20%
                max_peak_width=width * 3.0,   # 最大值约为期望峰宽的 3 倍
            )

            for p in peaks:
                p["mz"] = round(roi_mz, 4)
                p["sample"] = sample_name
                sample_peaks.append(p)

        print(f"    检测到 {len(sample_peaks)} 个峰")

        # Step 4: 保存单个样本的结果
        print(f"    [4/4] 保存结果...")
        peak_csv = os.path.join(output_dir, f"{sample_name}_peak_table.csv")
        _write_peak_table(sample_peaks, peak_csv, sample_name)
        print(f"    ✅ {peak_csv}")

        all_peaks.extend(sample_peaks)
        sample_peak_counts[sample_name] = len(sample_peaks)

    _finalize_kpic_output(
        output_dir, input_dir, all_peaks, sample_peak_counts,
        mzml_files, level, mztol, gap, width, min_snr, t_start,
    )
    summary_path = os.path.join(output_dir, "kpic_summary.txt")
    with open(summary_path, "a", encoding="utf-8") as f:
        f.write("\n  实现: Python fallback（非官方 KPIC2；官方 R 包未安装）\n")


_R_MISSING_EXIT = 20  # R 脚本以 quit(status=20) 表示缺 KPIC 包（与 step13 约定一致）


def _run_kpic_r(output_dir, mzml_files, level, mztol, gap, width, min_snr):
    """用官方 KPIC2 R 包做峰检测。返回 (sample_peaks, used_r)。

    - Rscript 不可用 / KPIC 包缺失 / R 脚本失败 → (None, False)，调用方回退纯 Python。
    - 成功时 R 侧对每个文件写 {sample}_kpic_peakinfo.csv（官方 peakinfo 表，
      每 PIC 一行取最强峰），Python 读回并映射为 10 列标准峰表。
    """
    try:
        rscript = _get_rscript()
    except FileNotFoundError:
        print("  [R] Rscript 不可用")
        return None, False

    files_lit = ", ".join(repr(f.replace("\\", "/")) for f in mzml_files)
    outdir_r = output_dir.replace("\\", "/")
    r_script = f'''\
.libPaths(c(Sys.getenv("R_LIBS_USER"), .libPaths()))
if (!requireNamespace("KPIC", quietly=TRUE)) quit(status={_R_MISSING_EXIT})
suppressMessages(library(KPIC))
files <- c({files_lit})
outdir <- "{outdir_r}"
level <- {level}; mztol <- {mztol}; gap <- {gap}; width <- {width}; min_snr <- {min_snr}
for (f in files) {{
  raw <- LoadData(f)
  p <- getPIC(raw, level=level, mztol=mztol, gap=gap, width=width, min_snr=min_snr)
  base <- tools::file_path_sans_ext(basename(f))
  if (length(p$pics) > 0) {{
    p <- getPeaks(p)
    pk <- as.data.frame(p$peakinfo)
  }} else {{
    pk <- data.frame(rt=numeric(0), rtmin=numeric(0), rtmax=numeric(0),
                     mz=numeric(0), mzmin=numeric(0), mzmax=numeric(0),
                     mzrsd=numeric(0), maxo=numeric(0), area=numeric(0), snr=numeric(0))
  }}
  write.csv(pk, file.path(outdir, paste0(base, "_kpic_peakinfo.csv")), row.names=FALSE)
}}
'''
    with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False, encoding="utf-8") as f:
        f.write(r_script)
        r_file = f.name
    try:
        proc = subprocess.run([rscript, r_file], capture_output=True, text=True)
    except Exception as e:  # noqa: BLE001
        print(f"  [R] R 子进程执行异常: {e}")
        os.unlink(r_file)
        return None, False
    os.unlink(r_file)

    if proc.returncode == _R_MISSING_EXIT:
        print("  [R] rlib_B 中未安装官方 KPIC2 包 (KPIC)")
        return None, False
    if proc.returncode != 0:
        print(f"  [R] R 脚本执行失败 (code={proc.returncode}):\n{proc.stderr[-1500:]}")
        return None, False

    sample_peaks = []
    for mzml_file in mzml_files:
        sample_name = os.path.splitext(os.path.basename(mzml_file))[0]
        csv_path = os.path.join(output_dir, f"{sample_name}_kpic_peakinfo.csv")
        if not os.path.isfile(csv_path):
            print(f"  [R] 警告: 未找到 {sample_name}_kpic_peakinfo.csv")
            continue
        df = pd.read_csv(csv_path).fillna(0.0)
        for _, row in df.iterrows():
            sample_peaks.append({
                "mz": float(row["mz"]),
                "rt": float(row["rt"]),
                "rt_start": float(row["rtmin"]),
                "rt_end": float(row["rtmax"]),
                "intensity": float(row["maxo"]),
                "area": float(row["area"]),
                "peak_width": float(row["rtmax"] - row["rtmin"]),
                "sn": float(row["snr"]),
                "sample": sample_name,
            })
    return sample_peaks, True


def _finalize_kpic_output(output_dir, input_dir, all_peaks, sample_peak_counts,
                          mzml_files, level, mztol, gap, width, min_snr, t_start):
    """合并峰表 + 简化峰表 + kpic_summary.txt（R / 纯 Python 两条路径共用收尾）。"""
    if all_peaks:
        all_df = pd.DataFrame(all_peaks)
        all_df["feature_id"] = [f"KPIC_{i + 1:05d}" for i in range(len(all_df))]

        all_csv = os.path.join(output_dir, "all_peak_table.csv")
        all_df.to_csv(all_csv, index=False)
        print(f"\n  ✅ 合并峰表: {all_csv} ({len(all_df)} 个峰)")

        # 简化格式（兼容下游分析）
        simplified = all_df[["feature_id", "mz", "rt", "intensity", "area", "sn"]].copy()
        simplified_csv = os.path.join(output_dir, "all_peaks.csv")
        simplified.to_csv(simplified_csv, index=False)
        print(f"  ✅ 简化峰表: {simplified_csv}")
    else:
        print(f"\n  ⚠️ 未检测到任何峰")

    t_elapsed = time.time() - t_start
    summary_lines = [
        "=" * 60,
        "  KPIC Kernel-based Peak Identification — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  文件数: {len(mzml_files)}",
        f"  总峰数: {len(all_peaks)}",
        f"  参数: level={level}, mztol={mztol}, gap={gap}, width={width}s, min_snr={min_snr}",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, count in sample_peak_counts.items():
        summary_lines.append(f"  {sample}: {count} 个峰")
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "kpic_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))

    for line in summary_lines:
        print(line)

    print(f"\n✅ [KPIC] 峰检测完成!")

    if len(all_peaks) == 0:
        print(f"\n⚠️  警告: 未检测到任何峰。建议:")
        print(f"    - 降低 min_snr (当前 {min_snr}) → 尝试 1.5-2.0")
        print(f"    - 降低 level (当前 {level}) → 尝试 100-500")
        print(f"    - 增大 width (当前 {width}s) → 尝试 10-20")



# PITracer
# ===== PITracer 专用函数（基峰校准 / 容差与饱和参数估计 / 迹线提取与合并 / TIPick 峰检测）=====

def _merge_rois(
    rois: List[Dict],
    mz_tol: float,
    rt_window: float = 1.0,
) -> List[Dict]:
    """
    合并相邻纯离子迹线（PITracer 论文 G3：中位 m/z 差 < 容差 且 RT 距离 < 窗口）。

    合并语义：两条迹线中位 m/z 差 <= mz_tol 且 RT 区间重叠或区间间距 < rt_window
    时合并为一条（rt_values/intensity_values 按 rt 归并、同 rt 强度求和，
    mz_sum/intensity_sum 累加），消除因质量容差波动而分裂的同源迹线。

    实现：m/z 容差极小（通常 <0.01 Da）而全谱迹线数可达 ~1e5，按 RT 起点的
    全局贪心内层遍历整个已合并列表是 O(n^2)（实测单文件数十分钟量级）。改为
    先按中位 m/z 排序，把相邻且 m/z 差 < mz_tol 的迹线链式分组（同源迹线 m/z
    几乎相同，组内通常 1-3 条），组内再做 RT 贪心合并——复杂度 O(n log n)。
    组内合并仍校验累积 m/z 差，语义与全局贪心一致。

    仅 PITracer 调用，不改变 KPIC/TracMass/PeakOnly 行为。

    Parameters
    ----------
    rois : list of dict
        _extract_rois_from_scans 返回的迹线列表。
    mz_tol : float
        m/z 容差（Da），中位 m/z 差小于等于此值视为同源。
    rt_window : float, default=1.0
        RT 合并窗口（秒），区间重叠或间距小于此值才允许合并。

    Returns
    -------
    list of dict
        合并后的迹线列表。
    """
    if len(rois) < 2:
        return list(rois)

    def _median_mz(roi: Dict) -> float:
        return roi["mz_sum"] / roi["intensity_sum"] if roi["intensity_sum"] > 0 else 0.0

    # 按中位 m/z 排序 → 同源迹线相邻; 链式分组: 相邻且 m/z 差 < mz_tol 归一组
    ordered = sorted(rois, key=_median_mz)
    groups: List[List[Dict]] = []
    for roi in ordered:
        if groups and abs(_median_mz(roi) - _median_mz(groups[-1][-1])) < mz_tol:
            groups[-1].append(roi)
        else:
            groups.append([roi])

    merged: List[Dict] = []
    for group in groups:
        if len(group) == 1:
            merged.append(dict(group[0]))
            continue
        # 组内按 RT 起点贪心合并 (组通常很小, 组内 O(k^2) 可忽略)
        sub: List[Dict] = []
        for roi in sorted(group, key=lambda r: r["rt_values"][0]):
            target = None
            roi_mz = _median_mz(roi)
            for m in sub:
                if abs(_median_mz(m) - roi_mz) > mz_tol:
                    continue
                # RT 区间重叠, 或区间间距 < rt_window
                ov_start = max(m["rt_values"][0], roi["rt_values"][0])
                ov_end = min(m["rt_values"][-1], roi["rt_values"][-1])
                if ov_start <= ov_end or ov_start - ov_end < rt_window:
                    target = m
                    break
            if target is None:
                sub.append(dict(roi))
            else:
                # 合并: m/z 加权和累加, rt/intensity 按 rt 归并排序 (同 rt 强度求和)
                target["mz_sum"] += roi["mz_sum"]
                target["intensity_sum"] += roi["intensity_sum"]
                pts: Dict[float, float] = {}
                for r, iv in zip(target["rt_values"], target["intensity_values"]):
                    pts[r] = pts.get(r, 0.0) + iv
                for r, iv in zip(roi["rt_values"], roi["intensity_values"]):
                    pts[r] = pts.get(r, 0.0) + iv
                ordered_pts = sorted(pts.items())
                target["rt_values"] = [r for r, _ in ordered_pts]
                target["intensity_values"] = [iv for _, iv in ordered_pts]
                target["scan_nums"] = sorted(set(target["scan_nums"] + roi["scan_nums"]))
        merged.extend(sub)
    return merged


def _collect_base_ions(mzml_path: str, ms_level: int = 1) -> np.ndarray:
    """流式收集各 MS1 扫描 base ion（最丰离子）的 m/z（G6 基峰校准预扫描）。

    仅跟踪每扫描最大强度点，不构建完整 scans 列表（基峰校准只在显式启用
    calibration_mode="base_peak" 时调用；解析成本与 _parse_mzml_to_scans
    相同——整个文件需读一遍，但不额外占用内存）。
    """
    import contextlib
    import os

    try:
        import pymzml
    except ImportError:
        # Keep the explicit base-peak calibration mode usable in the same
        # environments where the main parser already supports XML fallback.
        scans = _parse_mzml_to_scans(mzml_path, ms_level=ms_level)
        return np.asarray([
            float(scan["mz_array"][int(np.argmax(scan["intensity_array"]))])
            for scan in scans
            if len(scan["mz_array"]) and len(scan["intensity_array"])
        ], dtype=np.float64)
    mzs = []
    with open(os.devnull, 'w') as devnull:
        with contextlib.redirect_stdout(devnull), contextlib.redirect_stderr(devnull):
            try:
                run = pymzml.run.Reader(mzml_path, build_index_from_scratch=True)
            except TypeError:
                run = pymzml.run.Reader(mzml_path)
            for spec in run:
                if spec.ms_level != ms_level:
                    continue
                ma, ia = spec.mzArray, spec.intensityArray
                if ma is None or ia is None or len(ma) == 0:
                    continue
                mzs.append(float(np.asarray(ma, dtype=np.float64)
                                 [int(np.argmax(np.asarray(ia, dtype=np.float64)))]))
    return np.asarray(mzs, dtype=np.float64)


def _estimate_base_peak_reference(all_file_base_ions: List[np.ndarray],
                                  bin_w: float = 0.01) -> float:
    """全局基峰参考 m/z（论文 SI "Mass calibration by base ions" 近似, G6）。

    论文语义："base ions 中最常出现的 m/z 值" 作参考校准其他 m/z，须保证该
    离子每个样本都检出（跨样本/跨文件收集）。近似实现：全部文件 base ion m/z
    按 bin_w（0.01 Da ≈ 20 ppm @ 500 Da，容差量级）聚合频次 → 最高频 bin 的
    中位数作全局参考。样本不足（< 10 扫描）返回 0.0（不校准）。
    """
    base = np.concatenate(all_file_base_ions) if all_file_base_ions else np.array([])
    if base.size < 10:
        return 0.0
    keys = np.round(base / bin_w).astype(np.int64)
    uniq, counts = np.unique(keys, return_counts=True)
    ref_key = uniq[int(np.argmax(counts))]
    return float(np.median(base[keys == ref_key]))


def _estimate_file_calibration(file_base_ions: np.ndarray, ref_mz: float) -> float:
    """单文件基峰校准量 = 全局参考 − 该文件 base ion 观测值的中位数。

    论文按样本（文件）逐次校准；参考来自跨文件收集，故文件间的系统 m/z
    偏移（批间漂移）能被校正，而文件内自洽的参考做不到这一点。样本不足
    （< 10 扫描）或参考缺失返回 0.0。
    """
    if ref_mz <= 0.0 or file_base_ions.size < 10:
        return 0.0
    return float(np.median(ref_mz - file_base_ions))


def _estimate_mass_tolerance_ppm(relative_diffs: List[float]) -> float:
    """
    高斯核密度估计相对质量容差（PITracer 论文 G1）。

    峰内离子对的相对质量差（ppm）形成低 ppm 段的密集主峰，无关离子/噪声在
    更宽范围近似均匀分布。实现：固定小带宽（0.5 ppm）的 KDE 限定在 [3,100]
    ppm 低区段估计（scott/silverman 自适应带宽会被宽尾噪声拉大，使密集主峰
    退化为平台、主峰退化到边界），容差取主峰位置 × 1.5 覆盖峰内波动（平台
    半宽对窄峰分布不可靠，故不用半宽）。样本不足或数值奇异时回落默认
    10.0 ppm，并限制在 [3,50]。

    Parameters
    ----------
    relative_diffs : list of float
        相邻离子对的相对质量差（ppm, >0）。

    Returns
    -------
    float
        估计的相对质量容差（ppm）。
    """
    if len(relative_diffs) < 3:
        return 10.0

    from scipy.stats import gaussian_kde

    rel_diffs = np.array(relative_diffs, dtype=np.float64)
    # 低 ppm 区段: 峰内离子对的相对质量差不会超过 ~100 ppm
    low = rel_diffs[rel_diffs < 100.0]
    if len(low) < 3:
        return 10.0

    try:
        kde = gaussian_kde(low, bw_method=0.5)
        grid = np.linspace(3.0, 100.0, 200)
        dens = kde(grid)
        peak_ppm = float(grid[int(np.argmax(dens))])
        est_ppm = peak_ppm * 1.5
    except np.linalg.LinAlgError:
        est_ppm = 10.0
    return float(np.clip(est_ppm, 3.0, 50.0))


def _estimate_overall_tolerance_ppm(
    mz_values: np.ndarray,
    delta_est_factor: float = 1.0,
    delta_min_ppm: float = 2.0,
    delta_max_ppm: float = 50.0,
    grid_max_ppm: float = 500.0,
    n_bins: int = 20000,
    kde_bandwidth_ppm: float = 0.2,
) -> float:
    """PITracer 论文 Step1 的 profile 级相对质量差容差估计（eq.1）。

    全文件所有 m/z 值（跨扫描）排序后，相邻对的相对质量差
    δ₀ = |m/z₀ − m/z₀₋₁| / m/z₀ × 10⁶ (ppm) 构成密度分布：同一代谢物离子
    的测量波动（极小，密集主峰）+ 不同分析物/随机噪声的间隙（排序后近似
    均匀分布背景）。用高斯核计算每个 δ 的密度，以 平均密度 +
    delta_est_factor × 标准差 为最小密度阈值，δ̂overall = 密度首次低于
    阈值的 δ（主峰右缘，即峰内最大测量波动）。

    注：scipy gaussian_kde 对百万级 δ 样本是 O(n²)，不可行 → 用直方图 +
    FFT 高斯卷积的快速 KDE（计算近似，等价于带宽固定的小核平滑）。

    Parameters
    ----------
    mz_values : np.ndarray
        全文件所有扫描的 m/z 值（profile 级，跨扫描，无需排序）。
    delta_est_factor : float, default=1.0
        最小密度阈值系数。论文方法节写平均密度 + 1 个标准差、结果节写
        0.5 个标准差（自相矛盾）→ 参数化，实测对比。
    delta_min_ppm / delta_max_ppm : float
        估计值裁剪范围。
    grid_max_ppm : float, default=500.0
        δ 过滤上界与密度网格范围（>500 ppm 为纯分析物间隙，无信息）。
    n_bins : int, default=20000
        直方图/密度网格的 bin 数（[0, grid_max] ppm，分辨率 0.025 ppm）。
    kde_bandwidth_ppm : float, default=0.2
        高斯核带宽（ppm）。远小于密集主峰宽度（~数 ppm），主峰右缘定位
        对该参数不敏感（R5 标注为计算近似）。

    Returns
    -------
    float
        估计的 profile 级相对质量差容差 δ̂overall（ppm），裁剪到
        [delta_min_ppm, delta_max_ppm]；δ 样本过少（<100）时兜底 10.0；
        无显著密集主峰（如纯均匀分布）时返回上限（裁剪后的 grid_max）。
    """
    mz = np.asarray(mz_values, dtype=np.float64)
    if mz.size < 2:
        return 10.0
    mz = np.sort(mz)
    with np.errstate(divide="ignore"):
        delta = np.diff(mz) / mz[:-1] * 1e6  # eq.1 (ppm)
    delta = delta[(delta > 0.0) & (delta < grid_max_ppm)]
    if delta.size < 100:
        return 10.0

    # 快速 KDE: 直方图 + FFT 高斯卷积（高斯核频域: exp(-2π²σ²f²)）
    bin_width = grid_max_ppm / n_bins
    counts, edges = np.histogram(delta, bins=n_bins, range=(0.0, grid_max_ppm))
    freqs = np.fft.rfftfreq(n_bins, d=bin_width)
    kernel = np.exp(-2.0 * (np.pi * kde_bandwidth_ppm * freqs) ** 2)
    smooth = np.maximum(np.fft.irfft(np.fft.rfft(counts) * kernel, n=n_bins), 0.0)
    dens = smooth / (delta.size * bin_width)  # 密度（每 ppm）

    # 最小密度阈值 = 平均密度 + factor × 标准差
    threshold = float(np.mean(dens) + delta_est_factor * float(np.std(dens)))
    peak_idx = int(np.argmax(dens))
    if dens[peak_idx] < 4.0 * threshold:
        # 无显著密集主峰（纯均匀分布等）→ 无可靠容差，返回上限
        return float(np.clip(grid_max_ppm, delta_min_ppm, delta_max_ppm))

    # δ̂overall = 主峰右侧密度首次低于阈值的 δ（主峰右缘）
    grid = edges[:-1] + bin_width / 2.0
    below = np.where(dens[peak_idx + 1:] < threshold)[0]
    if below.size == 0:
        est_ppm = grid_max_ppm
    else:
        est_ppm = float(grid[peak_idx + 1 + int(below[0])])
    return float(np.clip(est_ppm, delta_min_ppm, delta_max_ppm))


def _estimate_saturation_params(
    intensity_values: np.ndarray,
    r_sat: float = 0.80,
    i_sat_fallback: float = 1e6,
    delta_sat_fallback: float = 13.0,
    delta_overall_ppm: Optional[float] = None,
) -> Tuple[float, float]:
    """自动估计 eq.2 的 I_saturated 与 δ_saturated（论文 L332-334 饱和容差
    "autoidentified"，无用户先验）。

    I_sat: 对数强度 99.5 分位——饱和点占多时落饱和平台区域，无饱和数据时
    给出高值使 eq.2 自然不触发（不依赖不可靠的平台判据）。
    δ_sat: 饱和时 m/z 测量噪声约为正常 ~2×（论文实测 δ_sat≈13 ppm vs
    δ̂overall≈6.5-8 ppm）→ 2×δ̂overall, clamp [delta_sat_fallback, 50];
    δ̂overall 未知时直接兜底。饱和离子对的 δ 统计受不同化合物相邻对污染
    （均匀背景实测 p95 伪值 42 ppm），无法稳健分离，故不采用（R 风险）。
    """
    pos = intensity_values[intensity_values > 0.0]
    if pos.size < 100:
        return i_sat_fallback, delta_sat_fallback
    i_sat = float(np.clip(10.0 ** np.percentile(np.log10(pos), 99.5), 1e5, 1e8))
    if delta_overall_ppm is not None:
        return i_sat, float(np.clip(2.0 * delta_overall_ppm, delta_sat_fallback, 50.0))
    return i_sat, delta_sat_fallback


def _extract_traces_edge_connecting(
    scans: List[Dict],
    delta_overall_ppm: float,
    i_sat: float,
    delta_sat: float,
    r_sat: float = 0.80,
    min_length: int = 5,
    min_intensity: float = 1000.0,
    max_gap: int = 1,
    delta_base_ion: Optional[float] = None,
) -> List[Dict]:
    """PITracer 论文 Step3 的纯离子迹线提取：建边 + 最小优先分配（边连接）。

    论文语义（L184-214）：
    (A) 对每对相邻扫描 (i−1, i) 建边。每右点至多 2 条候选边：floor/ceil 邻居
        （排序后夹住该右点 m/z 的左右两个左点，SI S-1 的"无交叉排序条件"：
        论文双不等式 (m/z′)ᵢ₋₁,ₖ₊₁ ≥ (m/z′)ᵢ,ⱼ ≥ (m/z′)ᵢ₋₁,ₖ ≥ (m/z′)ᵢ,ⱼ₋₁
        与反向式 → floor 边要求右点 j−1 ≤ 左点 k，ceil 边要求右点 j+1 ≥ 左点 k），
        且相对质量差 δ ≤ max(δ̂ᵢ,ⱼ, δᵢ,b)（δ̂ᵢ,ⱼ = eq.2 逐点容差：饱和离子
        取 δ_sat 否则 δ̂overall；δᵢ,b = 相邻扫描 base ion 的相对质量差，
        SI S-1 定义不可得 → 近似为两扫描最丰离子对的 δ，R3）。
    (B) 边按 δ 升序排序，每次取最小 δ 的边：左离子 TraceID=0 → 分配新
        TraceID；左离子已有 TraceID → 传递给右离子；接受后移除该边两端
        离子连接的其他边（左/右点各标记已认领）。
    (C) 仍有 < 容差的边 → 继续 (B)（不重排序）；无 → 下一对扫描。
    清理 (B) Lmin 过滤（长度 < min_length 的迹线移除）在本函数内完成；
    孤立离子天然不存在（仅被认领的点入迹线）。迹线合并（中位 m/z 差 <
    容差 且 RT 距离 < 窗口）由调用方 _merge_rois 完成。

    输出迹线契约与 _extract_rois_from_scans 一致（mz_sum / intensity_sum /
    rt_values / intensity_values / scan_nums），下游（合并/峰检测/保存）可复用。
    gap 容忍：迹线缺失扫描时以强度 0 记入 rt_values 保持时间网格连续
    （max_gap 个连续缺失扫描内出现新匹配点时续接），scan_nums 只记实际匹配点。

    Parameters
    ----------
    scans : list of dict
        按 RT 升序的 MS1 扫描列表（_parse_mzml_to_scans 输出）。
    delta_overall_ppm : float
        profile 级相对质量差容差 δ̂overall（eq.1 估计）。
    i_sat : float
        饱和强度阈值 I_saturated（eq.2）。0 或 None 语义由调用方归一（<=0 禁用饱和容差）。
    delta_sat : float
        饱和峰相对质量差容差 δ_saturated（eq.2）。
    r_sat : float, default=0.80
        eq.2 的 R：p(x=0.6745)/p(x=0) ≈ 0.80（标准正态密度比）。
    min_length : int, default=5
        迹线最小长度 Lmin（实际匹配离子数，论文实验设置 5 谱/2.5s）。
    min_intensity : float, default=1000.0
        最小强度阈值，低于此强度的离子不参与建边。
    max_gap : int, default=1
        迹线允许的连续缺失扫描数（gap 容忍，与前序实现语义一致）。
    delta_base_ion : float, optional
        相邻扫描 base ion 的相对质量差 δᵢ,b（SI S-1 近似）。None 时逐扫描对
        自动取两扫描最丰离子对的相对质量差；给定标量时全部扫描对使用该值。

    Returns
    -------
    list of dict
        每条迹线: {mz_sum, intensity_sum, rt_values, intensity_values,
        scan_nums}（不含 roi_id/missed 内部键）。
    """
    if len(scans) < 2:
        return []

    # 预处理: 每扫描 m/z 升序排序（论文"所有 m/z 值排序"）
    sorted_scans = []
    for s in scans:
        mz = s["mz_array"]
        inten = s["intensity_array"]
        order = np.argsort(mz, kind="stable")
        sorted_scans.append({
            "rt": s["rt"],
            "scan_num": s["scan_num"],
            "mz": mz[order],
            "intensity": inten[order],
        })
        del mz, inten, order

    # 每扫描 base ion（最丰离子）的 m/z, 供 δᵢ,b 逐对估计（SI S-1 近似）
    base_mz = np.array([
        float(s["mz"][int(np.argmax(s["intensity"]))]) if s["mz"].size else 0.0
        for s in sorted_scans
    ], dtype=np.float64)

    # 迹线状态: {mz_sum, intensity_sum, rt_values, intensity_values, scan_nums, last_scan_idx}
    traces: List[Dict] = []
    # 孤迹线索引: {last_scan_idx: [tid(1-based), ...]} — 未被续接的迹线, 供 gap 续接
    orphan_index: Dict[int, List[int]] = {}
    # 左侧扫描每点的迹线 id (0 = 未分配); prev_trace_scan 记录该数组对应的扫描
    prev_trace_id = np.zeros(len(sorted_scans[0]["mz"]), dtype=np.int64)
    prev_trace_scan = 0

    def _extend(tid: int, mz: float, inten: float, rt: float, scan_num: int,
                scan_idx: int) -> None:
        """把一点加入迹线, 维护 mz 加权和与孤迹线索引。"""
        t = traces[tid - 1]
        old_last = t["last_scan_idx"]
        if old_last != scan_idx:
            # 从旧孤迹线桶移除
            bucket = orphan_index.get(old_last)
            if bucket is not None and tid in bucket:
                bucket.remove(tid)
                if not bucket:
                    orphan_index.pop(old_last, None)
            # 填充缺失扫描 (gap 点, 强度 0, 保持时间网格连续)
            for g in range(old_last + 1, scan_idx):
                t["rt_values"].append(sorted_scans[g]["rt"])
                t["intensity_values"].append(0.0)
        t["mz_sum"] += mz * inten
        t["intensity_sum"] += inten
        t["rt_values"].append(rt)
        t["intensity_values"].append(inten)
        t["scan_nums"].append(scan_num)
        t["last_scan_idx"] = scan_idx
        orphan_index.setdefault(scan_idx, []).append(tid)

    def _try_gap_connect(seed_mz: float, seed_int: float, scan_idx: int) -> int:
        """gap 容忍: 新种子前查最近 max_gap 个扫描内的孤迹线, 中位 m/z 差 ≤
        容差则续接（返回 tid），否则 0。容差取 max(δ̂(种子强度), δᵢ,b)。"""
        if max_gap <= 0 or scan_idx <= 0:
            return 0
        if i_sat > 0.0 and seed_int >= r_sat * i_sat:
            tol_j = max(delta_sat, delta_base_ion_eff)
        else:
            tol_j = max(delta_overall_ppm, delta_base_ion_eff)
        tol_da = tol_j / 1e6 * seed_mz
        best_tid, best_rel = 0, float("inf")
        # 缺扫描数 = 种子扫描 − 1 − 末点扫描 ∈ [1, max_gap]
        for g in range(2, max_gap + 2):
            cands = orphan_index.get(scan_idx - g)
            if not cands:
                continue
            for tid in cands:
                t = traces[tid - 1]
                if abs(t["mz_sum"] / t["intensity_sum"] - seed_mz) > tol_da:
                    continue
                rel = abs(t["mz_sum"] / t["intensity_sum"] - seed_mz) / seed_mz * 1e6
                if rel < best_rel:
                    best_tid, best_rel = tid, rel
        return best_tid

    for i in range(1, len(sorted_scans)):
        left = sorted_scans[i - 1]
        right = sorted_scans[i]
        l_mz, l_int = left["mz"], left["intensity"]
        r_mz, r_int = right["mz"], right["intensity"]
        n_l, n_r = l_mz.size, r_mz.size

        if prev_trace_scan != i - 1 or prev_trace_id.size != n_l:
            # prev_trace_id 失效（中间扫描被跳过/为空）→ 重置为当前左扫描的 0 态
            prev_trace_id = np.zeros(n_l, dtype=np.int64)

        # 逐点容差 (eq.2): 饱和离子取 δ_sat, 否则 δ̂overall; 再与 δᵢ,b 取大
        tol_j = np.full(n_r, delta_overall_ppm, dtype=np.float64)
        if i_sat > 0.0:
            tol_j[r_int >= r_sat * i_sat] = delta_sat
        if delta_base_ion is None:
            # 本对扫描 base ion 的相对质量差 (SI S-1 近似): 仅当相邻扫描最丰
            # 离子可视为同一离子（漂移 ≤ cap = max(2×δ̂overall, δ_saturated)）
            # 时生效（饱和漂移/仪器漂移放宽容差）；最丰离子切换为不同化合物
            # （δ 远超漂移量级）时忽略，退回 δ̂overall 防容差爆炸（R3）。
            m1 = base_mz[i - 1]
            m2 = base_mz[i]
            cap = max(2.0 * delta_overall_ppm, delta_sat)
            if m1 > 0.0 and m2 > 0.0 and abs(m1 - m2) > 0.0:
                base_diff = abs(m1 - m2) / m2 * 1e6
                delta_base_ion_eff = base_diff if base_diff <= cap else delta_overall_ppm
            else:
                delta_base_ion_eff = delta_overall_ppm
        else:
            delta_base_ion_eff = delta_base_ion
        np.maximum(tol_j, delta_base_ion_eff, out=tol_j)

        if n_l == 0:
            # 左扫描无点: 右点作为新种子, 跨 gap 续接更早扫描的孤迹线
            # （δᵢ,b 因左扫描无最丰离子已回退 δ̂overall）; 连不上则开新迹线。
            # prev_trace_id 同步为右点认领态, 供下一扫描对传递
            prev_trace_scan = i
            prev_trace_id = np.zeros(n_r, dtype=np.int64)
            for j in range(n_r):
                tid = _try_gap_connect(float(r_mz[j]), float(r_int[j]), i)
                if tid == 0:
                    tid = len(traces) + 1
                    traces.append({
                        "mz_sum": 0.0,
                        "intensity_sum": 0.0,
                        "rt_values": [],
                        "intensity_values": [],
                        "scan_nums": [],
                        "last_scan_idx": i - 1,  # 使 _extend 从扫描 i 起无 gap
                    })
                prev_trace_id[j] = tid
                _extend(tid, float(r_mz[j]), float(r_int[j]), right["rt"],
                        right["scan_num"], i)
            continue

        if n_r == 0:
            # 右扫描无点: left 未认领的点成为孤迹线末端（进 orphan 供后续
            # gap 续接）; 已认领的点已在迹线上, last_scan_idx 已置 i−1
            prev_trace_scan = i
            for k in range(n_l):
                if prev_trace_id[k] != 0:
                    continue
                tid = _try_gap_connect(float(l_mz[k]), float(l_int[k]), i - 1)
                if tid == 0:
                    tid = len(traces) + 1
                    traces.append({
                        "mz_sum": 0.0,
                        "intensity_sum": 0.0,
                        "rt_values": [],
                        "intensity_values": [],
                        "scan_nums": [],
                        "last_scan_idx": i - 2,  # 使 _extend 从扫描 i−1 起无 gap
                    })
                _extend(tid, float(l_mz[k]), float(l_int[k]), left["rt"],
                        left["scan_num"], i - 1)
            continue

        # (A) 建边: 每右点至多 2 条候选边 — floor/ceil 邻居（排序后夹住右点
        #     m/z 的左右两个左点）且相对质量差 ≤ 容差、无交叉边界条件
        #     （floor 边: 右点 j−1 ≤ 左点 k; ceil 边: 右点 j+1 ≥ 左点 k）
        ok_r = (r_int >= min_intensity) & (r_mz > 0.0)
        ceil_idx = np.searchsorted(l_mz, r_mz, side="left")
        floor_idx = ceil_idx - 1
        d_floor = np.full(n_r, np.inf)
        d_ceil = np.full(n_r, np.inf)
        kf_mask = (floor_idx >= 0) & ok_r
        kc_mask = (ceil_idx < n_l) & ok_r
        if np.any(kf_mask):
            kf = floor_idx[kf_mask]
            lk = l_mz[kf]
            js = np.nonzero(kf_mask)[0]
            prev_ok = np.ones(js.size, dtype=bool)
            if js.size and n_r > 0:
                prev_ok[1:] = r_mz[js[1:] - 1] <= lk[1:]  # 右点 j−1 ≤ L_k
            ok = prev_ok & (lk <= r_mz[js]) & (lk > 0.0)
            ok &= l_int[kf] >= min_intensity
            rel = np.abs(lk - r_mz[js]) / r_mz[js] * 1e6
            ok &= rel <= tol_j[js]
            if np.any(ok):
                d_floor[js[ok]] = rel[ok]
        if np.any(kc_mask):
            kc = ceil_idx[kc_mask]
            lk = l_mz[kc]
            js = np.nonzero(kc_mask)[0]
            next_ok = np.ones(js.size, dtype=bool)
            if js.size:
                next_ok[:-1] = r_mz[js[:-1] + 1] >= lk[:-1]  # 右点 j+1 ≥ L_k
            ok = next_ok & (lk >= r_mz[js]) & (lk > 0.0)
            ok &= l_int[kc] >= min_intensity
            rel = np.abs(lk - r_mz[js]) / r_mz[js] * 1e6
            ok &= rel <= tol_j[js]
            if np.any(ok):
                d_ceil[js[ok]] = rel[ok]

        # 收集候选边 (δ_ppm, 左点索引, 右点索引), 按 δ 升序排序 (δ 相同按
        # 右点/左点索引, 确定性)
        edges: List[tuple] = []
        if np.any(np.isfinite(d_floor)):
            jj = np.nonzero(np.isfinite(d_floor))[0]
            for j in jj.tolist():
                edges.append((float(d_floor[j]), int(floor_idx[j]), int(j)))
        if np.any(np.isfinite(d_ceil)):
            jj = np.nonzero(np.isfinite(d_ceil))[0]
            for j in jj.tolist():
                edges.append((float(d_ceil[j]), int(ceil_idx[j]), int(j)))
        if not edges:
            continue
        edges.sort(key=lambda e: (e[0], e[2], e[1]))

        # (B) 最小优先分配: 每次取最小 δ 的边; 接受后移除端点其他边
        r_claimed = [False] * n_r
        l_claimed = [False] * n_l
        for rel_d, k, j in edges:
            if r_claimed[j] or l_claimed[k]:
                continue
            tid = int(prev_trace_id[k])
            if tid == 0:
                # 左离子未在任何迹线上 → gap 续接或开新迹线（种子点入迹线）
                tid = _try_gap_connect(float(l_mz[k]), float(l_int[k]), i - 1)
                if tid == 0:
                    tid = len(traces) + 1
                    traces.append({
                        "mz_sum": 0.0,
                        "intensity_sum": 0.0,
                        "rt_values": [],
                        "intensity_values": [],
                        "scan_nums": [],
                        "last_scan_idx": i - 2,  # 使 _extend 从扫描 i−1 起无 gap
                    })
                _extend(tid, float(l_mz[k]), float(l_int[k]), left["rt"],
                        left["scan_num"], i - 1)
            # tid != 0 传递: 左点已在迹线中（上一扫描对作为右点加入），不重复入
            _extend(tid, float(r_mz[j]), float(r_int[j]), right["rt"],
                    right["scan_num"], i)
            r_claimed[j] = True
            l_claimed[k] = True
            prev_trace_id[k] = tid

        # 右侧点成为下一对的左点: prev_trace_id 换为右侧认领状态
        new_prev = np.zeros(n_r, dtype=np.int64)
        for rel_d, k, j in edges:
            if r_claimed[j] and l_claimed[k]:
                new_prev[j] = prev_trace_id[k]
        prev_trace_id = new_prev
        prev_trace_scan = i

    # 清理: (A) 移除孤立离子（1 点迹线 = 无任何连接）; (B) 移除含离子数 <
    # Lmin 的迹线（按实际匹配点数; 1 点迹线无条件移除, 故保底 2）
    traces = [t for t in traces if len(t["scan_nums"]) >= max(2, min_length)]
    for t in traces:
        t.pop("last_scan_idx", None)
    return traces


def _detect_peaks_tipick(
    rt: np.ndarray,
    intensity: np.ndarray,
    min_peak_width: float = 2.5,
    max_peak_width: float = 60.0,
    min_points: int = 3,
    score_threshold: float = 0.75,
    gap_seconds: float = 2.0,
    enhancement_factors: Tuple[float, ...] = (0.5, 0.25, 0.125),
    max_peaks: int = 10,
) -> List[Dict]:
    """TIPick 递归峰检测（PITracer 论文 L96-101 引用 ref 33 的有界近似）。

    TIPick（Ho et al. 2013, JMS 48:234-242）全文在付费墙内，评分公式为有界
    近似（R2 风险，集中在单函数可替换）：
    - 归一化: n_i = I_i / max(I)
    - 区域积分: 按 RT 间隔 > gap_seconds 分段，每段积分 = Σn
    - 评分: S = a_max × (1 − 0.5·min(1, a_2nd/a_max)) × gate
      a_max/a_2nd = 最大/次大区域积分占比，gate = 宽度门控
      （支配区域宽度 ∈ [min_peak_width, max_peak_width]）。
      S ≥ 0.75 ⇔ 存在携带 ≥~2/3 总强度的支配区域且宽度达标
    - 增强循环: S < 阈值时逐因子省略低强度点（< f×max）重评；
      确认后取支配区域为峰并剥离，剩余数据递归检测
    - 增强因子耗尽无收益 → 该分支 0 峰

    峰 dict 契约与 _detect_peaks_in_chromatogram 一致：
    {rt, rt_start, rt_end, intensity, area, sn, peak_width}。
    """
    if len(intensity) < min_points or intensity.max() <= 0:
        return []
    times = np.asarray(rt, dtype=np.float64)
    vals = np.asarray(intensity, dtype=np.float64)
    scale = float(vals.max())
    norm = vals / scale
    peaks: List[Dict] = []

    def _noise() -> float:
        mad = np.median(np.abs(vals - np.median(vals))) * 1.4826
        if mad > 0:
            return float(mad)
        return float(np.mean(vals)) * 0.01 if np.mean(vals) > 0 else 1.0

    noise = _noise()

    def _split_regions(times_: np.ndarray, v: np.ndarray) -> List[tuple]:
        """区域 = v ≥ 0.1×max 的连续点 run（谷底分离判据: 双峰谷底 < 0.1×max
        时断开成独立区域），段内再按 RT 间隔 > gap_seconds 细分。
        返回 [(start, end, 归一化积分, 顶点idx)]"""
        if v.size == 0:
            return []
        v_cut = np.where(v >= 0.1 * v.max(), v, 0.0)
        pos = v_cut > 0
        edges = np.nonzero(np.diff(pos.astype(np.int8)))[0] + 1
        segs = np.split(np.arange(v.size), edges) if edges.size else [np.arange(v.size)]
        regs = []
        for seg in segs:
            if seg.size == 0 or not pos[seg[0]]:
                continue
            sub_breaks = np.nonzero(np.diff(times_[seg]) > gap_seconds)[0] + 1
            for sub in (np.split(seg, sub_breaks) if sub_breaks.size else [seg]):
                if sub.size == 0:
                    continue
                vsub = v[sub]
                if vsub.size == 0 or vsub.sum() <= 0:
                    continue
                regs.append((int(sub[0]), int(sub[-1]), float(vsub.sum()),
                             int(sub[int(np.argmax(vsub))])))
        return regs

    def _shrink(times_: np.ndarray, v: np.ndarray, s: int, e: int) -> tuple:
        """峰边界收缩到信号主体（强度 > 2% 顶点），去归一化尾巴/基线抖动。"""
        apex = s + int(np.argmax(v[s:e + 1]))
        thr = 0.02 * v.max()
        ls, rs = apex, apex
        while ls > s and v[ls - 1] > thr:
            ls -= 1
        while rs < e and v[rs + 1] > thr:
            rs += 1
        return ls, rs

    def _score(regs: List[tuple], total: float, times_: np.ndarray, v: np.ndarray,
               apply_peakness: bool = True) -> float:
        """S = a_max×(1−0.5·min(1, a_2nd/a_max))×gate（有界近似）"""
        if not regs or total <= 0:
            return 0.0
        integs = sorted((r[2] for r in regs), reverse=True)
        a_max = integs[0] / total
        a_2nd = integs[1] / total if len(integs) > 1 else 0.0
        s = a_max * (1.0 - 0.5 * min(1.0, a_2nd / a_max if a_max > 0 else 0.0))
        top = max(regs, key=lambda r: r[2])
        ls, rs = _shrink(times_, v, top[0], top[1])
        width = times_[rs] - times_[ls]
        gate = 1.0 if min_peak_width <= width <= max_peak_width else 0.0
        # 峰形门控: 顶点 ≥ 4× 基线中位数（优先区域外非零点; 区域覆盖全迹线时
        # 用全迹线）。a_max 判据对无竞争区域的纯噪声迹线退化（S≈1），此门控
        # 剔除均匀噪声（极值/中位 ≈ 2）。增强视图区域外全 0、二值化，门控
        # 无意义 → apply_peakness=False 跳过（R2 修正）
        if apply_peakness:
            outside = np.concatenate([v[:top[0]], v[top[1] + 1:]])
            pos_out = outside[outside > 0.0]
            if pos_out.size >= 3:
                baseline = float(np.median(pos_out))
            else:
                pos_v = v[v > 0.0]
                baseline = float(np.median(pos_v)) if pos_v.size else 0.0
            peakness = float(v[top[3]]) / baseline if baseline > 0 else 0.0
            gate = gate and (peakness >= 4.0)
        return s * gate

    def _emit(times_: np.ndarray, v: np.ndarray, s: int, e: int, apex: int) -> None:
        """从当前视图（递归剥离后索引已压缩）取值; 强度/面积按全局缩放还原。"""
        ls, rs = _shrink(times_, v, s, e)
        span = v[ls:rs + 1] * scale
        peaks.append({
            "rt": float(times_[apex]),
            "rt_start": float(times_[ls]),
            "rt_end": float(times_[rs]),
            "intensity": float(span.max()),
            "area": float(np.trapezoid(span, times_[ls:rs + 1])),
            "sn": float(span.max() / noise),
            "peak_width": float(times_[rs] - times_[ls]),
        })

    def _recursive(times_: np.ndarray, v: np.ndarray) -> None:
        if len(peaks) >= max_peaks or v.size < min_points:
            return
        total = float(v.sum())
        if total <= 0:
            return
        regs = _split_regions(times_, v)
        if not regs:
            return
        if _score(regs, total, times_, v) >= score_threshold:
            top = max(regs, key=lambda r: r[2])
            s, e, _, apex = top
            _emit(times_, v, s, e, apex)
            keep = np.ones(v.size, dtype=bool)
            keep[s:e + 1] = False
            _recursive(times_[keep], v[keep])
            return
        # 增强循环: 省略低强度点重评
        for f in enhancement_factors:
            v2 = np.where(v < f * v.max(), 0.0, v)
            total2 = float(v2.sum())
            if total2 <= 0:
                break
            regs2 = _split_regions(times_, v2)
            if regs2 and _score(regs2, total2, times_, v2, apply_peakness=False) >= score_threshold:
                top = max(regs2, key=lambda r: r[2])
                s, e, _, apex = top
                _emit(times_, v2, s, e, apex)
                keep = np.ones(v.size, dtype=bool)
                keep[s:e + 1] = False
                _recursive(times_[keep], v[keep])
                return

    _recursive(times, norm)
    return peaks


def data_preprocessing_pitracer_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    min_trace_length: int = 5,
    min_intensity: float = 1000.0,
    saturation_intensity: Optional[float] = None,
    saturation_mz_tol_factor: float = 4.0,
    mass_calibration_mz: Optional[float] = None,
    calibration_mode: str = "none",
    tolerance_mode: str = "paper",
    delta_est_factor: float = 1.0,
    r_sat: float = 0.80,
    saturated_ppm: Optional[float] = None,
    sn_threshold: float = 3.0,
    min_peak_width: float = 2.5,
    max_peak_width: float = 60.0,
    max_gap: int = 1,
    merge_rt_window: float = 1.0,
    peak_detector: str = "tipick",
):
    """
    基于 PITracer（Pure Ion Tracer）算法对 LC-MS 数据进行纯离子示踪和峰检测。

    算法流程:
    1. 解析 mzML → 提取扫描
    2. 自动估计相对质量差异容差（paper: 论文 eq.1 全文件排序 + 高斯核密度;
       kde: 池化 KDE 主峰）
    3. 检测纯离子迹线 — paper: 建边 + δ 升序最小优先分配（eq.2 饱和容差内嵌）;
       kde: 逐迹线最近邻 + 饱和重提取
    4. 过滤短/孤立离子迹线（paper 模式在提取时完成）
    5. 相邻迹线合并 — 中位 m/z 差 < 容差且 RT 距离 < merge_rt_window 的迹线合并
    6. 可选的质量校准（base_peak 自动 / user 指定）
    7. 峰检测（tipick: 论文 TIPick 递归; derivative: 旧一阶导数法）+ 输出峰表

    特点:
    - 自动参数估计，减少手动调参
    - paper 模式完全按论文语义：eq.1 容差、边连接迹线、eq.2 饱和强度相关容差
    - 迹线跨缺失扫描延续 + 相邻迹线合并，饱和峰不产生 split peaks
    - 适合 LC/TOF-MS 非靶向代谢组学

    参考:
        Wang et al. "Ion Trace Detection Algorithm..." Analytical Chemistry,
        2015, 87, 3048–3055.

    Parameters
    ----------
    input_dir : str
        输入目录，包含 mzML 文件。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    min_trace_length : int, default=5
        最小离子迹线长度（连续扫描数）。≈ 2.5 秒。
    min_intensity : float, default=1000.0
        最小强度阈值。
    saturation_intensity : float, optional
        饱和峰强度阈值 I_saturated（eq.2）。None（默认）时自动估计（对数强度
        99.5 分位，clip [1e5,1e8]）；给定浮点数时固定该值。仅 paper 模式生效。
    saturation_mz_tol_factor : float, default=4.0
        饱和峰的质量容差放大因子（仅 kde 模式的饱和重提取用）。
    mass_calibration_mz : float, optional
        用于质量校准的参考代谢物 m/z（calibration_mode="user" 时生效）。
        向后兼容：仅提供此参数时按 "user" 模式处理（旧行为不变）。
    calibration_mode : str, default="none"
        质量校准模式（论文 SI "Mass calibration by base ions"，G6 近似）：
        "none" 不校准；"base_peak" 以全部文件最常出现的基峰离子 m/z 为参考
        自动校准（跨样本语义，参考来自跨文件收集；预扫描一遍额外解析成本）；
        "user" 用 mass_calibration_mz 指定的参考。
    tolerance_mode : str, default="paper"
        容差估计模式（论文 eq.1 为主模式）：
        "paper" — 全文件 m/z 排序相邻对 δ 分布 → 高斯核密度 → 平均密度 +
        delta_est_factor×标准差 阈值 → δ̂overall 为密度首次低于阈值的 δ；
        迹线提取用边连接（建边+最小优先，eq.2 饱和容差内嵌）；
        "kde" — 旧池化 KDE 模式（现状行为完全保留：_extract_rois_from_scans
        + 饱和重提取 + 分桶去重）。
    delta_est_factor : float, default=1.0
        eq.1 最小密度阈值系数（方法节写 +1σ、结果节写 +0.5σ，论文自相矛盾
        → 参数化实测对比；仅 paper 模式）。
    r_sat : float, default=0.80
        eq.2 的 R：p(x=0.6745)/p(x=0) ≈ 0.80（标准正态密度比）。
    saturated_ppm : float, optional
        eq.2 的 δ_saturated 固定值（ppm）。None（默认）时自动估计
        （clip(2×δ̂overall, 13, 50)，论文实测比例）。
    sn_threshold : float, default=3.0
        信噪比阈值（仅 derivative 峰检测模式）。
    min_peak_width : float, default=2.5
        最小峰宽（秒）。
    max_peak_width : float, default=60.0
        最大峰宽（秒）。
    max_gap : int, default=1
        迹线允许的连续缺失扫描数（gap 容忍，论文 split-peak 修复）。缺省 1，
        即扫描间偶发无匹配时迹线不断裂；设为 0 恢复旧版"一缺即断"行为。
    merge_rt_window : float, default=1.0
        相邻迹线合并的 RT 窗口（秒）。中位 m/z 差 < 容差且 RT 区间重叠或
        间距 < 此窗口的迹线合并为一条；设 0 关闭合并。
    peak_detector : str, default="tipick"
        峰检测器："tipick" 论文 TIPick 递归评分（无 SNR 门控，R4 行为变更）;
        "derivative" 旧一阶导数法（sn_threshold 生效）。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_pitracer_peaks.csv  — 各样本峰表
    ├── {sample}_pure_ions.csv       — 纯离子迹线汇总
    ├── all_peak_table.csv           — 合并峰表
    ├── all_peaks.csv                — 简化合并峰表
    └── pitracer_summary.txt         — 统计摘要
    """
    print(f"\n[PITracer] 开始纯离子示踪峰检测...")
    print(f"  输入目录: {input_dir}")
    print(f"  参数: min_trace_length={min_trace_length}, min_intensity={min_intensity}, "
          f"saturation_intensity={saturation_intensity}")
    print(f"        max_gap={max_gap}, merge_rt_window={merge_rt_window}")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    mzml_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_dir} 中未找到匹配 {file_pattern} 的文件")

    print(f"  找到 {len(mzml_files)} 个 mzML 文件")


    # 基峰校准预扫描（calibration_mode="base_peak" 时启用; 论文跨样本语义:
    # 全部文件 base ions 收集 → 全局参考 → 每文件一个校正量）
    base_ions_by_file: Optional[List[np.ndarray]] = None
    base_peak_ref = 0.0
    if calibration_mode == "base_peak":
        print(f"  [base_peak] 预扫描收集 base ions（{len(mzml_files)} 文件）...")
        base_ions_by_file = [_collect_base_ions(f) for f in mzml_files]
        base_peak_ref = _estimate_base_peak_reference(base_ions_by_file)
        if base_peak_ref <= 0:
            print("    ⚠️ 基峰校准: base ion 样本不足，跳过校准")
        else:
            print(f"    全局基峰参考 m/z: {base_peak_ref:.4f}")
    all_peaks = []
    sample_stats = {}

    for f_idx, mzml_file in enumerate(mzml_files):
        sample_name = os.path.splitext(os.path.basename(mzml_file))[0]
        print(f"\n  [{f_idx + 1}/{len(mzml_files)}] 处理: {sample_name}")

        # Step 1: 解析扫描
        print(f"    [1/5] 解析 mzML...")
        scans = _parse_mzml_to_scans(mzml_file, ms_level=1)
        if len(scans) < 2:
            print(f"    ⚠️ 扫描数不足，跳过")
            continue
        print(f"    {len(scans)} 个 MS1 扫描")

        # Step 2: 自动估计质量容差（tolerance_mode: paper=eq.1 全文件排序 |
        # kde=池化 KDE 主峰, 现状行为）
        print(f"    [2/5] 自动估计质量差异容差 ({tolerance_mode} 模式)...")

        if tolerance_mode == "paper":
            # 论文 eq.1: 全文件所有 m/z 值排序 → 相邻对 δ → 高斯核密度 → 阈值
            all_mz = np.concatenate([s["mz_array"] for s in scans])
            est_ppm = _estimate_overall_tolerance_ppm(all_mz, delta_est_factor=delta_est_factor)
            # eq.2 饱和参数: I_sat / δ_sat 自动估计（参数覆盖优先）
            all_int = np.concatenate([s["intensity_array"] for s in scans])
            est_i_sat, est_delta_sat = _estimate_saturation_params(
                all_int, r_sat=r_sat, delta_overall_ppm=est_ppm)
            i_sat = float(saturation_intensity) if saturation_intensity is not None else est_i_sat
            delta_sat = float(saturated_ppm) if saturated_ppm is not None else est_delta_sat
            print(f"    饱和参数: I_sat={i_sat:.2e}, δ_sat={delta_sat:.1f} ppm "
                  f"(R={r_sat:.2f})")
        else:
            # 收集最近邻离子对的相对 m/z 差
            relative_diffs = []
            for scan in scans[:min(50, len(scans))]:
                mz_arr = np.sort(scan["mz_array"])
                if len(mz_arr) < 2:
                    continue
                # 最近邻差 / mz → 相对质量差 (ppm)
                mz_diff = np.diff(mz_arr)
                with np.errstate(divide="ignore"):
                    rel_diff = mz_diff / mz_arr[:-1] * 1e6  # ppm
                relative_diffs.extend(rel_diff[(rel_diff > 0) & (rel_diff < 1000)].tolist())

            est_ppm = _estimate_mass_tolerance_ppm(relative_diffs)

        # 计算 m/z 容差（paper 模式用于校准匹配判定等; 迹线提取本身用 ppm 级容差）
        median_mz = np.median(np.concatenate([s["mz_array"][:100] for s in scans[:10]])) if scans else 400.0
        base_mz_tol = est_ppm * median_mz / 1e6
        sat_mz_tol = base_mz_tol * saturation_mz_tol_factor

        # 质量校准 (G6): none | base_peak | user
        # 向后兼容: 仅传 mass_calibration_mz 时按 "user" 处理（旧行为不变）
        cal_mode = calibration_mode if calibration_mode != "none" or mass_calibration_mz is None \
            else "user"
        mz_correction = 0.0
        if cal_mode == "base_peak":
            if base_ions_by_file is not None and base_peak_ref > 0:
                mz_correction = _estimate_file_calibration(
                    base_ions_by_file[f_idx], base_peak_ref)
            if abs(mz_correction) > 0:
                print(f"    基峰校准偏移: {mz_correction:.6f} Da "
                      f"(全局参考 {base_peak_ref:.4f} Da)")
            else:
                print("    ⚠️ 基峰校准: 参考基峰缺失或样本不足，跳过校准")
        elif cal_mode == "user":
            # 查找最接近校准 m/z 的离子
            found_ref = False
            for scan in scans:
                diff = np.abs(scan["mz_array"] - mass_calibration_mz)
                min_idx = np.argmin(diff)
                if diff[min_idx] < base_mz_tol * 2:
                    mz_correction = mass_calibration_mz - scan["mz_array"][min_idx]
                    found_ref = True
                    break
            if found_ref:
                print(f"    质量校准偏移: {mz_correction:.6f} Da")
            else:
                print(f"    ⚠️ 未找到校准离子 {mass_calibration_mz}，跳过校准")

        print(f"    估计质量容差: {est_ppm:.1f} ppm → {base_mz_tol:.4f} Da")
        if tolerance_mode == "kde":
            print(f"    饱和容差: {sat_mz_tol:.4f} Da (×{saturation_mz_tol_factor})")

        # Step 3: 纯离子迹线检测
        print(f"    [3/5] 纯离子迹线检测...")
        if tolerance_mode == "paper":
            # 论文 Step3: 建边 + δ 升序最小优先分配（eq.2 饱和容差内嵌）;
            # 孤立离子移除 + Lmin 过滤在提取时完成
            pure_traces = _extract_traces_edge_connecting(
                scans, delta_overall_ppm=est_ppm, i_sat=i_sat, delta_sat=delta_sat,
                r_sat=r_sat, min_length=min_trace_length,
                min_intensity=min_intensity, max_gap=max_gap,
            )
        else:
            # 旧路径: 逐迹线最近邻 (max_gap 允许迹线跨缺失扫描延续)
            pure_traces = _extract_rois_from_scans(
                scans, mz_tol=base_mz_tol, min_length=min_trace_length,
                min_intensity=min_intensity, max_gap=max_gap,
            )
        print(f"    初始纯离子迹线: {len(pure_traces)}")

        if tolerance_mode == "kde":
            # Step 4: 饱和峰处理（旧路径: 放宽容差重提取 + 分桶去重）
            # saturation_intensity 语义变更后（None=paper 自动估计）kde 模式
            # 回退旧默认 1e6 保持行为不变
            sat_threshold = saturation_intensity if saturation_intensity is not None else 1e6
            print(f"    [4/5] 饱和峰处理...")
            n_saturated = 0
            for scan in scans:
                if np.any(scan["intensity_array"] > sat_threshold):
                    n_saturated += 1

            if n_saturated > 0:
                print(f"    检测到 {n_saturated} 个含饱和信号的扫描 "
                      f"({100*n_saturated/len(scans):.1f}%)")
                if sat_mz_tol > base_mz_tol:
                    extra_traces = _extract_rois_from_scans(
                        scans, mz_tol=sat_mz_tol, min_length=max(3, min_trace_length // 2),
                        min_intensity=min_intensity * 0.5, max_gap=max_gap,
                    )
                    # 去重：与已提取迹线中位 m/z 差 < base_mz_tol 且 RT 区间重叠的视为
                    # 重复（替代旧的 (round(mz,2), round(rt,1)) 粗键判定，G5 改进）
                    # 实现: 按 m/z 分桶 (桶宽 = base_mz_tol, 候选只查相邻桶), 避免
                    # O(n_extra × n_pure) 双层遍历 (~1e5 迹线时是灾难级瓶颈);
                    # 新迹线动态入桶, 保持原"pure_traces 动态增长"的去重语义。
                    n_added = 0
                    buckets: Dict[int, List[Dict]] = {}
                    for e in pure_traces:
                        buckets.setdefault(int((e["mz_sum"] / e["intensity_sum"]) / base_mz_tol),
                                           []).append(e)
                    for t in extra_traces:
                        t_mz = t["mz_sum"] / t["intensity_sum"]
                        t_rt0, t_rt1 = t["rt_values"][0], t["rt_values"][-1]
                        is_dup = False
                        key = int(t_mz / base_mz_tol)
                        for k in (key - 1, key, key + 1):
                            for e in buckets.get(k, ()):
                                if abs((e["mz_sum"] / e["intensity_sum"]) - t_mz) > base_mz_tol:
                                    continue
                                e_rt0, e_rt1 = e["rt_values"][0], e["rt_values"][-1]
                                if max(t_rt0, e_rt0) <= min(t_rt1, e_rt1):
                                    is_dup = True
                                    break
                            if is_dup:
                                break
                        if not is_dup:
                            pure_traces.append(t)
                            buckets.setdefault(key, []).append(t)
                            n_added += 1
                    print(f"    饱和容差重提取: +{n_added} 条迹线 (总数: {len(pure_traces)})")
        else:
            # paper 模式: eq.2 强度相关容差已在提取阶段内嵌（根源解决, 无重提取）
            print(f"    [4/5] 饱和峰处理: eq.2 内嵌（I_sat={i_sat:.2e}, "
                  f"δ_sat={delta_sat:.1f} ppm, R={r_sat:.2f}）")

        # Step 4.5: 相邻迹线合并 (论文 G3)
        if merge_rt_window > 0:
            n_before = len(pure_traces)
            pure_traces = _merge_rois(pure_traces, mz_tol=base_mz_tol, rt_window=merge_rt_window)
            print(f"    相邻迹线合并: {n_before} → {len(pure_traces)}")

        # Step 5: 峰检测（tipick: 论文 TIPick 递归 | derivative: 旧一阶导数法）
        print(f"    [5/5] 峰检测和结果保存 (peak_detector={peak_detector})...")
        sample_peaks = []

        for trace in pure_traces:
            rt_arr = np.array(trace["rt_values"])
            int_arr = np.array(trace["intensity_values"])
            trace_mz = trace["mz_sum"] / trace["intensity_sum"]

            # 应用质量校准
            if mz_correction != 0.0:
                trace_mz += mz_correction

            if peak_detector == "tipick":
                peaks = _detect_peaks_tipick(
                    rt_arr, int_arr, min_peak_width=min_peak_width,
                    max_peak_width=max_peak_width,
                )
            else:
                peaks = _detect_peaks_in_chromatogram(
                    rt_arr, int_arr, sn_threshold=sn_threshold,
                    min_peak_width=min_peak_width, max_peak_width=max_peak_width,
                )

            for p in peaks:
                p["mz"] = round(trace_mz, 4)
                p["sample"] = sample_name
                p["trace_length"] = len(trace["rt_values"])
                sample_peaks.append(p)

        print(f"    检测到 {len(sample_peaks)} 个峰")

        # 保存
        peak_csv = os.path.join(output_dir, f"{sample_name}_pitracer_peaks.csv")
        _write_peak_table(sample_peaks, peak_csv, sample_name)

        # 保存纯离子迹线汇总
        traces_data = []
        for t in pure_traces[:1000]:  # 限制保存数量
            traces_data.append({
                "mz": round(t["mz_sum"] / t["intensity_sum"], 4),
                "rt_start": round(t["rt_values"][0], 2),
                "rt_end": round(t["rt_values"][-1], 2),
                "length": len(t["rt_values"]),
                "max_intensity": max(t["intensity_values"]),
                "mean_intensity": np.mean(t["intensity_values"]),
            })
        if traces_data:
            traces_df = pd.DataFrame(traces_data)
            traces_df.to_csv(
                os.path.join(output_dir, f"{sample_name}_pure_ions.csv"), index=False
            )

        all_peaks.extend(sample_peaks)
        sample_stats[sample_name] = {
            "peaks": len(sample_peaks),
            "traces": len(pure_traces),
            "est_ppm": est_ppm,
            "i_sat": i_sat if tolerance_mode == "paper" else None,
            "delta_sat": delta_sat if tolerance_mode == "paper" else None,
        }

    # 合并和摘要
    if all_peaks:
        all_df = pd.DataFrame(all_peaks)
        all_df["feature_id"] = [f"PIT_{i + 1:05d}" for i in range(len(all_df))]
        all_csv = os.path.join(output_dir, "all_peak_table.csv")
        all_df.to_csv(all_csv, index=False)
        print(f"\n  ✅ 合并峰表: {all_csv} ({len(all_df)} 个峰)")

        simplified = all_df[["feature_id", "mz", "rt", "intensity", "area", "sn"]].copy()
        simplified_csv = os.path.join(output_dir, "all_peaks.csv")
        simplified.to_csv(simplified_csv, index=False)

    t_elapsed = time.time() - t_start
    summary_lines = [
        "=" * 60,
        "  PITracer Pure Ion Tracer — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  文件数: {len(mzml_files)}",
        f"  总峰数: {len(all_peaks)}",
        f"  参数: min_trace_length={min_trace_length}, sn_threshold={sn_threshold}",
        f"        min_peak_width={min_peak_width}s, max_peak_width={max_peak_width}s",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, stats in sample_stats.items():
        sat_txt = (f", I_sat={stats['i_sat']:.2e}, δ_sat={stats['delta_sat']:.1f} ppm"
                   if stats.get("i_sat") else "")
        summary_lines.append(
            f"  {sample}: {stats['peaks']} 个峰, "
            f"{stats['traces']} 条迹线, est_ppm={stats['est_ppm']:.1f}{sat_txt}"
        )
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "pitracer_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)

    print(f"\n✅ [PITracer] 纯离子示踪峰检测完成!")

    if len(all_peaks) == 0:
        print(f"\n⚠️  警告: 未检测到任何峰。建议:")
        print(f"    - 降低 min_trace_length (当前 {min_trace_length}) → 尝试 3-4")
        print(f"    - 降低 sn_threshold (当前 {sn_threshold}) → 尝试 1.5-2.0")
        print(f"    - 减小 min_peak_width (当前 {min_peak_width}) → 尝试 1.0")



# Tracmass

def _tracmass_mafilt(x: np.ndarray, f: np.ndarray) -> np.ndarray:
    """官方 maFilt.m：边缘复制填充卷积（mode='nearest'），输出同尺寸。

    `Z = conv([x(1)*ones(h); x; x(end)*ones(h)], f)` 再截取同长，等价于
    scipy.ndimage.convolve1d(mode='nearest')（核对称时）。"""
    from scipy.ndimage import convolve1d
    return convolve1d(np.asarray(x, dtype=np.float64),
                      np.asarray(f, dtype=np.float64), mode="nearest")


def _tracmass_mk_zaf(dt: float, sigma: float, width: float = 3.5) -> np.ndarray:
    """官方 mk_zaf.m：零均值 + L2 归一化（zaf = zaf/norm(zaf)）。

    zafsigma 以秒计，zafwidth 为 zafsigma 的倍数（官方默认 3.5）。"""
    t = np.arange(0, width * sigma + dt * 0.5, dt)      # 0:dt:width*sigma (含端点)
    t = np.concatenate([-t[:0:-1], t])                   # [-fliplr(t(2:end)), t]
    x = t / sigma
    zaf = np.exp(-0.5 * x ** 2) - x ** 2 * np.exp(-0.5 * x ** 2)
    zaf = zaf - zaf.mean()
    return zaf / np.linalg.norm(zaf)


def _tracmass_mk_gauss(dt: float, sigma: float, width: float = 3.5) -> np.ndarray:
    """官方 mk_gauss.m：高斯核，sum 归一。"""
    t = np.arange(0, width * sigma + dt * 0.5, dt)
    t = np.concatenate([-t[:0:-1], t])
    x = t / sigma
    g = np.exp(-0.5 * x ** 2)
    return g / g.sum()


def _tracmass_std_filter3(data: np.ndarray, n_filter: float) -> np.ndarray:
    """官方 stdFilter3.m：局部加权标准差（time 未参与计算，省略）。"""
    n_filter = int(np.floor(n_filter))
    if n_filter % 2 == 0:
        n_filter += 1
    data = np.asarray(data, dtype=np.float64).ravel()
    tf = np.linspace(-3.5, 3.5, n_filter)
    weights = np.exp(-0.5 * tf ** 2)
    weights = weights / weights.sum()
    xw = _tracmass_mafilt(data, weights)
    xxw = _tracmass_mafilt(data ** 2, weights)
    return np.sqrt((xxw - xw ** 2) / (1.0 - (weights ** 2).sum()))


def _tracmass_calibrate_f(gauss: np.ndarray, std_filt_width: float, n: int = 10000) -> float:
    """官方 calibrate_stdFilter3.m：白噪声校准噪声尺度因子 f（固定种子 314）。"""
    rng = np.random.RandomState(314)
    x = rng.randn(n)
    xs = _tracmass_mafilt(x, gauss)
    err0 = _tracmass_std_filter3(x - xs, std_filt_width)
    return float(x.std() / err0.mean())


def _tracmass_maxima(x: np.ndarray):
    """官方 maxima.m（无 minDistance 路径）：局部最大，按值降序。"""
    x = np.asarray(x, dtype=np.float64).ravel()
    m, ndx = [], []
    if x.size == 0:
        return np.array(m, dtype=float), np.array(ndx, dtype=int)
    if x.size == 1:
        return x, np.array([0])
    if x[0] > x[1]:
        m.append(x[0]); ndx.append(0)
    d = np.diff(x)
    for i in range(1, d.size):                    # 官方 for i=1:length(d)-1
        if d[i - 1] > 0 and d[i - 1] * d[i] <= 0:
            m.append(x[i]); ndx.append(i)
    if x[-1] > x[-2]:
        m.append(x[-1]); ndx.append(len(x) - 1)
    m, ndx = np.array(m, dtype=float), np.array(ndx, dtype=int)
    order = np.argsort(-m)                         # 官方 sort(m,1,'descend')
    return m[order], ndx[order]


def _tracmass_detect_pic_peaks(
    int_arr: np.ndarray,
    rt_arr: np.ndarray,
    pic_mz: float,
    zaf: np.ndarray,
    zaf2: np.ndarray,
    gauss: np.ndarray,
    std_filt_width: float,
    n_err: float,
    f: float,
    min_peak_width: float = 0.0,
    max_peak_width: float = 0.0,
) -> List[Dict]:
    """
    对单个 PIC 执行官方 TracMass 2 zafPeakDetect2_2 峰检测（逐行对齐 .m 源码）。

    官方流程（zafPeakDetect2_2.m）:
    1. xs = maFilt(x, gauss)：高斯预平滑
    2. z = max(maFilt(xs,zaf), maFilt(xs,zaf2))：窄/宽 ZAF 响应取逐点最大
       （zaf 为官方 mk_zaf：零均值 + L2 归一化）
    3. 噪声 err = max(err0, err1)：
       - err0 = stdFilter3(xs − maFilt(x,[1 2 1]'/4), stdFiltWidth) × f
         （校准局部标准差, f 由 calibrate_stdFilter3 白噪声校准）
       - err1 = sqrt(x)（Poisson 统计下界）
       - err 再经 mk_gauss(1, stdFiltWidth, 3.5) 平滑
    4. z < n_err*err 置零（n_err = nSignalToNoise, 官方默认 3）
    5. [.5 1 .5]'/2 加权平滑后找局部最大（官方 maxima），首尾数据点不产峰

    元数据补算（官方只输出峰索引；rt_start/rt_end/area/peak_width/sn 由本实现界定）:
    - 峰宽边界取"响应降至顶点 10%"处（修复旧版 self>self*0.1 自引用 bug）
    - 面积在与最近邻峰中点处分割，相邻峰 area 各自独立
    - intensity 对齐官方 mkPeakList2（gauss 平滑值, 且不超过相邻原始点最大值）
    - sn = apex 原始强度 / 官方噪声 err（官方阈值语义 z >= n_err*err）
    - min_peak_width/max_peak_width 过滤仅在 >0 时启用（官方默认无此过滤）

    Returns
    -------
    list of dict
        每个峰: {mz, rt, rt_start, rt_end, intensity, area, sn, peak_width}
    """
    N = len(int_arr)
    if N == 0:
        return []

    # ---- 官方 zafPeakDetect2_2 流程 ----
    xs = _tracmass_mafilt(int_arr, gauss)
    z = np.maximum(_tracmass_mafilt(xs, zaf), _tracmass_mafilt(xs, zaf2))

    err0 = _tracmass_std_filter3(
        xs - _tracmass_mafilt(int_arr, np.array([1.0, 2.0, 1.0]) / 4.0),
        std_filt_width,
    ) * f
    err = np.maximum(err0, np.sqrt(int_arr))
    err = _tracmass_mafilt(err, _tracmass_mk_gauss(1.0, std_filt_width, 3.5))

    z[z < n_err * err] = 0.0
    resp_smooth = _tracmass_mafilt(z, np.array([0.5, 1.0, 0.5]) / 2.0)
    _, inds = _tracmass_maxima(resp_smooth)
    inds = inds[(inds != 0) & (inds != N - 1)]      # 首尾数据点不产峰
    if len(inds) == 0:
        return []
    inds = np.sort(inds)                            # 按 rt 升序, 供中点分割

    # ---- 元数据补算 ----
    peaks = []
    for k, i in enumerate(inds):
        apex_resp = resp_smooth[i]
        left = i - 1
        while left > 0 and resp_smooth[left] > apex_resp * 0.1:
            left -= 1
        right = i + 1
        while right < N - 1 and resp_smooth[right] > apex_resp * 0.1:
            right += 1
        peak_width = rt_arr[right] - rt_arr[left]
        if min_peak_width > 0 and peak_width < min_peak_width:
            continue
        if max_peak_width > 0 and peak_width > max_peak_width:
            continue

        # 面积在与最近邻峰中点处分割（相邻峰 area 各自独立）
        area_left, area_right = left, right
        if k > 0:
            prev_i = inds[k - 1]
            mid = (prev_i + i) // 2
            if mid > area_left:
                area_left = mid
        if k < len(inds) - 1:
            next_i = inds[k + 1]
            mid = (i + next_i) // 2
            if mid < area_right:
                area_right = mid
        area = np.trapezoid(int_arr[area_left:area_right + 1],
                            rt_arr[area_left:area_right + 1])

        # intensity 对齐官方 mkPeakList2：平滑估计, 且不超过相邻原始点最大值
        intensity = float(xs[i])
        intensity = min(intensity, float(int_arr[max(i - 1, 0):min(i + 2, N)].max()))
        # sn 语义: apex 处原始强度 / 官方噪声 err（官方阈值即 z >= n_err*err）
        sn = float(int_arr[i] / (err[i] + 1e-10))

        peaks.append({
            "mz": round(pic_mz, 4),
            "rt": round(rt_arr[i], 2),
            "rt_start": round(rt_arr[area_left], 2),
            "rt_end": round(rt_arr[area_right], 2),
            "intensity": intensity,
            "area": float(area),
            "sn": sn,
            "peak_width": float(peak_width),
        })
    return peaks


def data_preprocessing_tracmass_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    mz_tol_ppm: float = 10.0,
    min_trace_length: int = 8,
    narrow_filter_width: float = 1.0,
    wide_filter_width: float = 1.5,
    min_intensity: float = 1000.0,
    sn_threshold: float = 3.0,
    min_peak_width: float = 0.0,
    max_peak_width: float = 0.0,
):
    """
    基于 TracMass 追踪算法对 LC-MS 数据进行峰检测。

    使用 PIC 追踪 + 双零面积滤波器卷积的模块化方法。

    算法流程（峰检测逐行对齐官方 zafPeakDetect2_2.m）:
    1. 解析 mzML → 提取 MS1 扫描
    2. 贪婪最近邻追踪 → 纯离子色谱图(PIC)
        - m/z 容差模型: 常量绝对 Da 容差（由 mz_tol_ppm × 中位 m/z 换算）
          （官方支持与 m/z^(1/2) 成正比，此处未实现，记为已知偏差 G4）
    3. 每个 PIC 先经高斯预平滑（gauss），再与窄/宽两个 ZAF 卷积取逐点最大
        - 窄滤波器 (narrow_filter_width) → zaf sigma（秒），检测窄峰
        - 宽滤波器 (wide_filter_width) → zaf2 sigma（秒），检测宽峰
        - ZAF 构造对齐官方 mk_zaf：零均值 + L2 归一化（非 L1）
    4. 噪声 err = max(校准局部标准差×f, Poisson sqrt(x))，再高斯平滑
       （官方 zafPeakDetect2_2 双分量噪声模型；f 由 calibrate_stdFilter3 白噪声校准）
    5. 响应 z < sn_threshold×err 置零；[.5 1 .5]'/2 平滑后找局部最大（官方 maxima），
       首尾数据点不产峰
    6. 峰宽过滤仅在 min_peak_width > 0 时启用（官方默认无此过滤）

    特点:
    - 模块化设计，每个步骤可独立调参
    - 双滤波器比单滤波器更全面
    - 适合 LCD、GC/MS 等需要灵活参数的场景

    参考:
        Tengstrand et al. "TracMass 2—A Modular Suite..."
        Analytical Chemistry, 2014, 86, 3435–3442.

    Parameters
    ----------
    input_dir : str
        输入目录，包含 mzML 文件。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.mzML"
        文件匹配模式。
    mz_tol_ppm : float, default=10.0
        PIC 追踪的 m/z 容差（ppm）。
    min_trace_length : int, default=8
        最小 PIC 长度（扫描数）。
    narrow_filter_width : float, default=1.0
        窄零面积滤波器的 zaf sigma（秒），官方默认 1.0（zafWidth=3.5σ）。检测窄峰。
    wide_filter_width : float, default=1.5
        宽零面积滤波器的 zaf2 sigma（秒），官方默认 1.5。检测宽峰。
    min_intensity : float, default=1000.0
        最小强度阈值。
    sn_threshold : float, default=3.0
        信噪比阈值（官方 nSignalToNoise=3）；响应 < 该阈值×噪声 的置零。
    min_peak_width : float, default=0.0
        最小峰宽（秒）；0 = 不启用（官方无峰宽过滤，默认对齐官方）。>0 时启用。
    max_peak_width : float, default=0.0
        最大峰宽（秒）；0 = 不启用。>0 时启用。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_tracmass_peaks.csv   — 各样本峰表
    ├── all_peak_table.csv            — 合并峰表
    ├── all_peaks.csv                 — 简化合并峰表
    └── tracmass_summary.txt          — 统计摘要
    """
    print(f"\n[TracMass] 开始基于追踪算法的峰检测...")
    print(f"  输入目录: {input_dir}")
    print(f"  参数: mz_tol={mz_tol_ppm}ppm, min_trace_length={min_trace_length}, "
          f"narrow_filter={narrow_filter_width}, wide_filter={wide_filter_width}")
    print(f"       sn_threshold={sn_threshold}, min_peak_width={min_peak_width}s")

    t_start = time.time()

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    mzml_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_dir} 中未找到匹配 {file_pattern} 的文件")

    print(f"  找到 {len(mzml_files)} 个 mzML 文件")

    all_peaks = []
    sample_stats = {}

    for f_idx, mzml_file in enumerate(mzml_files):
        sample_name = os.path.splitext(os.path.basename(mzml_file))[0]
        print(f"\n  [{f_idx + 1}/{len(mzml_files)}] 处理: {sample_name}")

        # Step 1: 解析
        print(f"    [1/5] 解析 mzML...")
        scans = _parse_mzml_to_scans(mzml_file, ms_level=1)
        if len(scans) < 2:
            print(f"    ⚠️ 扫描数不足，跳过")
            continue
        print(f"    读取 {len(scans)} 个 MS1 扫描")

        # Step 2: PIC 追踪（m/z 容差随 m/z^(1/2) 增长）
        print(f"    [2/5] PIC 追踪...")

        # 使用中位数 m/z 计算基准容差
        all_mz_sample = []
        for s in scans[:min(10, len(scans))]:
            all_mz_sample.extend(s["mz_array"][:200].tolist())
        median_mz = np.median(all_mz_sample) if all_mz_sample else 400.0
        base_mz_tol = mz_tol_ppm * median_mz / 1e6

        pics = _extract_rois_from_scans(
            scans, mz_tol=base_mz_tol, min_length=min_trace_length,
            min_intensity=min_intensity,
        )
        print(f"    提取 {len(pics)} 个 PIC (mz_tol={base_mz_tol:.4f} Da)")

        # Step 3: 双零面积滤波器卷积（对齐官方 zafPeakDetect2_2）
        print(f"    [3/5] 双零面积滤波器卷积...")

        # 全局采样间隔 dt（官方 param.dt = median(diff(raw.time_axis))）
        rt_all = np.array([s["rt"] for s in scans])
        dt = float(np.median(np.diff(rt_all))) if len(rt_all) > 1 else 1.0

        # 官方滤波器（mk_zaf L2 归一化; 官方默认 gaussSigma=2, stdFiltWidth=4, width=3.5σ）
        zaf = _tracmass_mk_zaf(dt, narrow_filter_width)
        zaf2 = _tracmass_mk_zaf(dt, wide_filter_width)
        gauss = _tracmass_mk_gauss(dt, 2.0)
        f = _tracmass_calibrate_f(gauss, std_filt_width=4.0)
        print(f"    dt={dt:.4f}s, zaf(len={len(zaf)}), gauss(len={len(gauss)}), f={f:.4f}")

        sample_peaks = []

        for pic in pics:
            rt_arr = np.array(pic["rt_values"])
            int_arr = np.array(pic["intensity_values"])
            pic_mz = pic["mz_sum"] / pic["intensity_sum"]

            sample_peaks.extend(_tracmass_detect_pic_peaks(
                int_arr=int_arr,
                rt_arr=rt_arr,
                pic_mz=pic_mz,
                zaf=zaf,
                zaf2=zaf2,
                gauss=gauss,
                std_filt_width=4.0,
                n_err=sn_threshold,
                f=f,
                min_peak_width=min_peak_width,
                max_peak_width=max_peak_width,
            ))

        print(f"    检测到 {len(sample_peaks)} 个峰")

        # Step 6: 保存
        print(f"    [4/5] 保存结果...")
        peak_csv = os.path.join(output_dir, f"{sample_name}_tracmass_peaks.csv")
        _write_peak_table(sample_peaks, peak_csv, sample_name)
        print(f"    ✅ {peak_csv}")

        all_peaks.extend(sample_peaks)
        sample_stats[sample_name] = {
            "peaks": len(sample_peaks),
            "traces": len(pics),
        }

    # 合并
    if all_peaks:
        all_df = pd.DataFrame(all_peaks)
        all_df["feature_id"] = [f"TM_{i + 1:05d}" for i in range(len(all_df))]
        all_csv = os.path.join(output_dir, "all_peak_table.csv")
        all_df.to_csv(all_csv, index=False)
        print(f"\n  ✅ 合并峰表: {all_csv} ({len(all_df)} 个峰)")

        simplified = all_df[["feature_id", "mz", "rt", "intensity", "area", "sn"]].copy()
        simplified_csv = os.path.join(output_dir, "all_peaks.csv")
        simplified.to_csv(simplified_csv, index=False)
        print(f"  ✅ 简化峰表: {simplified_csv}")

    # 摘要
    t_elapsed = time.time() - t_start
    summary_lines = [
        "=" * 60,
        "  TracMass Trace-based Peak Detection — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  文件数: {len(mzml_files)}",
        f"  总峰数: {len(all_peaks)}",
        f"  参数: mz_tol={mz_tol_ppm}ppm, narrow_filter={narrow_filter_width}, "
        f"wide_filter={wide_filter_width}",
        f"        sn_threshold={sn_threshold}, min_peak_width={min_peak_width}s",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, stats in sample_stats.items():
        summary_lines.append(
            f"  {sample}: {stats['peaks']} 个峰, {stats['traces']} 条 PIC"
        )
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "tracmass_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)

    print(f"\n✅ [TracMass] 追踪算法峰检测完成!")

    if len(all_peaks) == 0:
        print(f"\n⚠️  警告: 未检测到任何峰。建议:")
        print(f"    - 降低 sn_threshold (当前 {sn_threshold}) → 尝试 1.5-2.0")
        print(f"    - 减小 min_peak_width (当前 {min_peak_width}) → 尝试 1.0")
        print(f"    - 减小 min_trace_length (当前 {min_trace_length}) → 尝试 3-5")
        print(f"    - 减小滤波器宽度差异 (当前 {narrow_filter_width}/{wide_filter_width})")



# PeakOnly

class PeakOnlyModelUnavailableError(RuntimeError):
    """PeakOnly 官方模型权重不可用（未预置且自动下载失败）。"""


class PeakOnlyProcessingError(RuntimeError):
    """PeakOnly 模型已可用，但官方数据处理阶段失败。"""


def _resolve_peakonly_model_dir(model_dir: Optional[str]) -> str:
    """解析 PeakOnly 模型目录：显式指定，否则默认 <repo>/workspace/models/peakonly。"""
    if model_dir:
        return model_dir
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
    return os.path.join(repo_root, "workspace", "models", "peakonly")


def _peakonly_model_help(model_dir: str) -> str:
    """构造模型缺失时的可执行下载指引（仅按官方文档，权重托管于 Yandex Disk）。"""
    return (
        "PeakOnly 官方模型权重不可用：预置目录 %s 中缺少 Classifier.pt / "
        "Segmentator.pt / RecurrentCNN.pt，且自动下载失败（官方权重托管于 "
        "Yandex Disk，当前网络无法直连 downloader.disk.yandex.ru）。\n"
        "请在有网机器把 3 个 .pt 权重放入该目录后重试；下载命令（Yandex Disk "
        "公共 API 直链方式）见 test_py/PeakOnly/验证记录.md。"
        % model_dir
    )


def _peakonly_cnn_mode(
    mzml_files: List[str],
    output_dir: str,
    model_dir: Optional[str],
    mz_deviation: float,
    min_roi_length: int,
    max_zeros: int,
    min_peak_length: int,
) -> None:
    """官方 CNN 模式：真正调用 ms_peakonly.PeakOnly.process() 官方管线。

    官方管线（Arseha/peakonly，ms_peakonly 无头 API）：
      改进版 centWave ROI 提取（max_zeros 连续零点容忍）→ 跨样本 m/z 区域
      /RT 分组对齐 → CNN 分类(noise/peak) + 分段(U-Net 峰边界) → feature
      collapsing，返回 mz_mean/rt_min/rt_max/各样本 intensity 的表格。
    模型权重首次运行自动下载；下载失败抛 PeakOnlyModelUnavailableError
    （不静默降级到启发式）。
    """
    print(f"\n[PeakOnly] 官方 CNN 模式（ms_peakonly.PeakOnly.process）...")
    print(f"  参数: mz_deviation={mz_deviation} Da, min_roi_length={min_roi_length}, "
          f"max_zeros={max_zeros}, min_peak_length={min_peak_length}")
    resolved_model_dir = _resolve_peakonly_model_dir(model_dir)
    print(f"  模型目录: {resolved_model_dir}")

    t_start = time.time()
    os.makedirs(output_dir, exist_ok=True)

    from ms_peakonly import PeakOnly
    import socket

    po = PeakOnly(mz_deviation=mz_deviation, min_roi_length=min_roi_length,
                  max_zeros=max_zeros, min_peak_length=min_peak_length,
                  model_dir=resolved_model_dir)
    # 模型权重托管于 Yandex Disk；官方 urlretrieve 无超时，阻塞网络下先限时下载
    # （下载成功后 process() 内部对本地文件的重查不再触网）。
    old_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(20)
    try:
        po.maybe_get_models()
    except Exception as e:  # noqa: BLE001 — URLError 等，统一转为可执行指引
        raise PeakOnlyModelUnavailableError(
            _peakonly_model_help(resolved_model_dir)) from e
    finally:
        socket.setdefaulttimeout(old_timeout)

    print(f"  正在运行官方 CNN 管线（{len(mzml_files)} 个文件）...")
    try:
        df = po.process(mzml_files)
    except Exception as e:  # noqa: BLE001
        raise PeakOnlyProcessingError(
            f"PeakOnly 官方 process() 失败: {type(e).__name__}: {e}"
        ) from e

    t_elapsed = time.time() - t_start
    n_features = 0 if df is None else len(df)

    # 输出：官方格式表格 + 按样本拆分 + 摘要
    all_csv = os.path.join(output_dir, "all_peak_table.csv")
    if df is not None:
        df.to_csv(all_csv, index=False)
    print(f"  ✅ 合并峰表: {all_csv} ({n_features} 行)")

    per_sample = {}
    for mzml in mzml_files:
        sample = os.path.splitext(os.path.basename(mzml))[0]
        if df is None or mzml not in df.columns:
            continue
        sub = df.loc[df[mzml] > 0, ["mz_mean", "rt_min", "rt_max", mzml]].copy()
        sub = sub.rename(columns={mzml: "intensity"})
        sub.insert(0, "feature_id", [f"PO_{i + 1:05d}" for i in range(len(sub))])
        sub["sample"] = sample
        csv_path = os.path.join(output_dir, f"{sample}_peakonly_peaks.csv")
        sub.to_csv(csv_path, index=False)
        per_sample[sample] = len(sub)
        print(f"  ✅ {csv_path} ({per_sample[sample]} 特征)")

    summary_lines = [
        "=" * 60,
        "  PeakOnly Peak Detection (Official CNN / ms_peakonly) — 统计摘要",
        "=" * 60,
        f"  输入文件数: {len(mzml_files)}",
        f"  模式: Official CNN (ms_peakonly.PeakOnly.process)",
        f"  参数: mz_deviation={mz_deviation} Da, min_roi_length={min_roi_length}, "
        f"max_zeros={max_zeros}, min_peak_length={min_peak_length}",
        f"  模型目录: {resolved_model_dir}",
        f"  总特征数: {n_features}",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, n in per_sample.items():
        summary_lines.append(f"  {sample}: {n} 特征")
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "peakonly_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)

    print(f"\n✅ [PeakOnly] 峰检测完成!")


def _peakonly_heuristic_mode(
    mzml_files: List[str],
    input_dir: str,
    output_dir: str,
    ppm: float,
    min_intensity: float,
    min_scans: int,
    sn_threshold: float,
    min_peak_width: float,
    max_peak_width: float,
) -> None:
    """启发式后备模式（非官方自研实现）：ROI 提取 + 峰形启发式三分类 + 峰积分。

    仅 use_deep_learning=False 时调用，离线可跑。输出契约与旧实现完全一致。
    """
    from scipy.ndimage import gaussian_filter1d

    t_start = time.time()
    all_peaks = []
    all_roi_classifications = []
    sample_stats = {}

    for f_idx, mzml_file in enumerate(mzml_files):
        sample_name = os.path.splitext(os.path.basename(mzml_file))[0]
        print(f"\n  [{f_idx + 1}/{len(mzml_files)}] 处理: {sample_name}")

        # Step 1: 解析
        print(f"    [1/4] 解析 mzML...")
        scans = _parse_mzml_to_scans(mzml_file, ms_level=1)
        if len(scans) < 2:
            print(f"    ⚠️ 扫描数不足，跳过")
            continue
        print(f"    读取 {len(scans)} 个 MS1 扫描")

        # Step 2: ROI 提取
        print(f"    [2/4] ROI 提取...")
        all_mz_vals = []
        for s in scans[:min(10, len(scans))]:
            all_mz_vals.extend(s["mz_array"][:200].tolist())
        median_mz = np.median(all_mz_vals) if all_mz_vals else 400.0
        mz_tol = ppm * median_mz / 1e6

        rois = _extract_rois_from_scans(
            scans, mz_tol=max(mz_tol, 0.001), min_length=min_scans,
            min_intensity=min_intensity,
        )
        print(f"    提取 {len(rois)} 个 ROI")

        # Step 3: ROI 分类
        print(f"    [3/4] ROI 分类和峰检测...")

        sample_peaks = []
        sample_roi_classes = []

        for roi in rois:
            rt_arr = np.array(roi["rt_values"])
            int_arr = np.array(roi["intensity_values"])
            roi_mz = roi["mz_sum"] / roi["intensity_sum"]

            # 启发式分类（noise/peak/uncertain 三分类，非官方自研）
            classification = _classify_roi_heuristic(int_arr, rt_arr)

            sample_roi_classes.append({
                "mz": round(roi_mz, 4),
                "rt_start": round(rt_arr[0], 2),
                "rt_end": round(rt_arr[-1], 2),
                "n_scans": len(rt_arr),
                "max_intensity": float(np.max(int_arr)),
                "classification": classification["class"],
                "confidence": classification["confidence"],
            })

            if classification["class"] == "noise":
                continue

            # Step 4: 峰积分（对于被分类为峰的 ROI）
            smoothed = gaussian_filter1d(int_arr.astype(np.float64), sigma=1.5)
            peaks = _detect_peaks_in_chromatogram(
                rt_arr, smoothed,
                sn_threshold=sn_threshold,
                min_peak_width=min_peak_width,
                max_peak_width=max_peak_width,
            )

            for p in peaks:
                p["mz"] = round(roi_mz, 4)
                p["sample"] = sample_name
                p["roi_class"] = classification["class"]
                p["roi_confidence"] = classification["confidence"]
                sample_peaks.append(p)

        n_noise = sum(1 for c in sample_roi_classes if c["classification"] == "noise")
        n_peak = sum(1 for c in sample_roi_classes if c["classification"] == "peak")
        n_uncertain = sum(1 for c in sample_roi_classes if c["classification"] == "uncertain")

        print(f"    ROI 分类结果: {n_peak} 峰, {n_uncertain} 不确定, {n_noise} 噪声")
        print(f"    检测到 {len(sample_peaks)} 个峰")

        # 保存
        print(f"    [4/4] 保存结果...")
        peak_csv = os.path.join(output_dir, f"{sample_name}_peakonly_peaks.csv")
        _write_peak_table(sample_peaks, peak_csv, sample_name)
        print(f"    ✅ {peak_csv}")

        all_peaks.extend(sample_peaks)
        all_roi_classifications.extend(sample_roi_classes)
        sample_stats[sample_name] = {
            "peaks": len(sample_peaks),
            "rois": len(rois),
            "roi_peaks": n_peak,
            "roi_noise": n_noise,
            "roi_uncertain": n_uncertain,
        }

    # 合并和摘要
    if all_peaks:
        all_df = pd.DataFrame(all_peaks)
        all_df["feature_id"] = [f"PO_{i + 1:05d}" for i in range(len(all_df))]
        all_csv = os.path.join(output_dir, "all_peak_table.csv")
        all_df.to_csv(all_csv, index=False)
        print(f"\n  ✅ 合并峰表: {all_csv} ({len(all_df)} 个峰)")

        simplified = all_df[["feature_id", "mz", "rt", "intensity", "area", "sn"]].copy()
        simplified_csv = os.path.join(output_dir, "all_peaks.csv")
        simplified.to_csv(simplified_csv, index=False)
        print(f"  ✅ 简化峰表: {simplified_csv}")

    if all_roi_classifications:
        roi_df = pd.DataFrame(all_roi_classifications)
        roi_csv = os.path.join(output_dir, "roi_classifications.csv")
        roi_df.to_csv(roi_csv, index=False)
        print(f"  ✅ ROI 分类: {roi_csv}")

    t_elapsed = time.time() - t_start
    mode_label = "Traditional Heuristic (非官方后备)"
    summary_lines = [
        "=" * 60,
        f"  PeakOnly Peak Detection ({mode_label}) — 统计摘要",
        "=" * 60,
        f"  输入目录: {input_dir}",
        f"  文件数: {len(mzml_files)}",
        f"  总峰数: {len(all_peaks)}",
        f"  模式: {mode_label}",
        f"  参数: ppm={ppm}, min_scans={min_scans}, sn_threshold={sn_threshold}",
        f"        min_peak_width={min_peak_width}s, max_peak_width={max_peak_width}s",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
    ]
    for sample, stats in sample_stats.items():
        summary_lines.append(
            f"  {sample}: {stats['peaks']} 个峰, "
            f"ROI分类: {stats['roi_peaks']}峰/{stats['roi_uncertain']}不确定/"
            f"{stats['roi_noise']}噪声 (共{stats['rois']}个ROI)"
        )
    summary_lines.append("=" * 60)

    summary_out = os.path.join(output_dir, "peakonly_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))
    for line in summary_lines:
        print(line)

    print(f"\n✅ [PeakOnly] 峰检测完成!")

    if len(all_peaks) == 0:
        print(f"\n⚠️  警告: 未检测到任何峰。建议:")
        print(f"    - 降低 sn_threshold (当前 {sn_threshold}) → 尝试 1.0-1.5")
        print(f"    - 降低 min_intensity (当前 {min_intensity}) → 尝试 100-500")
        print(f"    - 降低 min_scans (当前 {min_scans}) → 尝试 3-4")
        print(f"    - 减小 min_peak_width (当前 {min_peak_width}) → 尝试 1.0")


def data_preprocessing_peakonly_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    model_dir: Optional[str] = None,
    mz_deviation: float = 0.01,
    min_roi_length: int = 15,
    max_zeros: int = 3,
    min_peak_length: int = 8,
    use_deep_learning: bool = True,
    ppm: float = 10.0,
    min_intensity: float = 1000.0,
    min_scans: int = 5,
    sn_threshold: float = 2.0,
    min_peak_width: float = 3.0,
    max_peak_width: float = 60.0,
):
    """
    基于 PeakOnly 对 LC-MS 数据进行峰检测（peak picking），按官方实现。

    两种运行模式:
    - 深度学习模式 (use_deep_learning=True, 默认): 真正调用官方 ms_peakonly
      PeakOnly.process()（改进版 centWave ROI + 双 CNN 分类/分段，见
      Arseha/peakonly）。官方参数: mz_deviation / min_roi_length / max_zeros /
      min_peak_length。首次运行自动下载模型权重（托管于 Yandex Disk）；
      下载失败抛 PeakOnlyModelUnavailableError，不静默降级。
    - 启发式后备模式 (use_deep_learning=False): 非官方自研启发式分类
      （noise/peak/uncertain 三分类 + 峰积分），离线可跑，仅作后备。

    参考: https://github.com/Arseha/peakonly（Melnikov et al., Anal. Chem.
    2020, 92, 588–592 的官方实现）

    Parameters
    ----------
    input_dir : str
        输入目录，包含 mzML 文件（质心化 MS1 数据）。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    model_dir : str, optional
        PeakOnly 模型权重目录（含 Classifier.pt/Segmentator.pt/RecurrentCNN.pt）。
        默认 <repo>/workspace/models/peakonly/。
    mz_deviation : float, default=0.01
        官方参数：ROI 构建的 m/z 容差（Da）。
    min_roi_length : int, default=15
        官方参数：ROI 最小点数（required_points）。
    max_zeros : int, default=3
        官方参数：ROI 内允许的连续零点数（dropped_points）。
    min_peak_length : int, default=8
        官方参数：峰最小长度（点数）。
    use_deep_learning : bool, default=True
        是否使用官方 CNN 模式；False 则用启发式后备模式。
    ppm : float, default=10.0
        启发式后备模式参数：质量精度（ppm）。
    min_intensity : float, default=1000.0
        启发式后备模式参数：最小强度阈值。
    min_scans : int, default=5
        启发式后备模式参数：最小连续扫描数（ROI 最小长度）。
    sn_threshold : float, default=2.0
        启发式后备模式参数：信噪比阈值。
    min_peak_width : float, default=3.0
        启发式后备模式参数：最小峰宽（秒）。
    max_peak_width : float, default=60.0
        启发式后备模式参数：最大峰宽（秒）。

    Outputs
    -------
    {output_dir}/
    ├── {sample}_peakonly_peaks.csv   — 各样本峰表
    ├── all_peak_table.csv            — 合并峰表
    ├── peakonly_summary.txt          — 统计摘要
    （CNN 模式另含官方 mz_mean/rt_min/rt_max 列；启发式模式另含
      roi_classifications.csv / all_peaks.csv）
    """
    print(f"\n[PeakOnly] 开始峰检测...")
    print(f"  输入目录: {input_dir}")
    mode_str = "官方 CNN (ms_peakonly)" if use_deep_learning else "启发式后备 (非官方)"
    print(f"  模式: {mode_str}")

    if not os.path.isdir(input_dir):
        raise FileNotFoundError(f"输入目录不存在: {input_dir}")

    os.makedirs(output_dir, exist_ok=True)

    mzml_files = sorted(glob.glob(os.path.join(input_dir, file_pattern)))
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_dir} 中未找到匹配 {file_pattern} 的文件")

    print(f"  找到 {len(mzml_files)} 个 mzML 文件")

    if use_deep_learning:
        _peakonly_cnn_mode(
            mzml_files, output_dir, model_dir,
            mz_deviation=mz_deviation, min_roi_length=min_roi_length,
            max_zeros=max_zeros, min_peak_length=min_peak_length,
        )
    else:
        _peakonly_heuristic_mode(
            mzml_files, input_dir, output_dir,
            ppm=ppm, min_intensity=min_intensity, min_scans=min_scans,
            sn_threshold=sn_threshold, min_peak_width=min_peak_width,
            max_peak_width=max_peak_width,
        )
