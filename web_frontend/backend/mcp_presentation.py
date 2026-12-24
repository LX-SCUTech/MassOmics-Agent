"""Web-only names and explanations; never used to authorize or execute tools."""
from __future__ import annotations

import re
from typing import Any


_COMMON_HELP = {
    "parameters": ("工具选项", "由 Agent B 结合当前工具和实际数据决定。"),
    "input_dir": ("输入目录", "选择该工具要求的输入数据目录；具体文件要求见功能说明。"),
    "output_dir": ("输出目录", "工具结果保存目录。"),
    "input_mgf": ("输入谱图", "MGF 格式的串联质谱文件。"),
    "metadata_csv": ("样本信息表", "样本分组与角色的 CSV 文件，须与输入样本对应。"),
    "file_pattern": ("文件匹配规则", "用于选择输入文件的规则；支持的模式以工具说明为准。"),
    "extract_ms2": ("导出 MS2 谱图", "是否关联 MS2 扫描并导出串联质谱。"),
    "export_ms2": ("导出 MS2 谱图", "是否导出串联质谱；输出条件以所选工作流为准。"),
    "n_cores": ("并行核心数", "并行计算使用的 CPU 核心数。"),
    "n_jobs": ("并行任务数", "同时执行的计算任务数。"),
    "seed": ("随机种子", "用于重复计算中随机步骤的种子。"),
    "random_state": ("随机种子", "控制随机算法的重复性。"),
    "reference_mgf": ("参考谱库", "MGF 格式的参考谱库文件。"),
    "reference_path": ("参考谱库路径", "工具支持的谱库文件或谱库清单。"),
    "feature_table": ("特征表", "包含特征标识与丰度的输入表。"),
    "workflow": ("处理流程", "选择该工具支持的处理流程。"),
    "timeout": ("超时时间", "本次调用允许的等待时间；单位以工具说明为准。"),
    "model_path": ("模型路径", "所需的已安装模型文件路径。"),
    "database_dir": ("数据库目录", "该工具要求的数据库或已准备快照目录。"),
}

_XCMS_HELP = {
    "ppm": ("质量容差", "centWave 峰检测的质量容差，单位 ppm。"),
    "peakwidth": ("预期峰宽", "色谱峰宽的下限与上限，单位秒。"),
    "prefilter": ("预过滤条件", "两个数依次表示最少扫描点数与最低强度。"),
    "center": ("对齐参考样本", "Obiwarp 参考文件的序号，从 1 开始；对应排序后的 mzML 文件。"),
    "snthresh": ("信噪比阈值", "centWave 峰检测采用的最低信噪比。"),
    "noise": ("最低质心强度", "centWave ROI 的最低质心强度。"),
    "bin_size": ("质量分箱宽度", "Obiwarp 对齐的 m/z 分箱宽度。"),
    "bw": ("峰分组带宽", "PeakDensity 峰分组的保留时间带宽，单位秒。"),
    "min_fraction": ("最低样本比例", "峰分组所需的最低样本比例。"),
    "min_samples": ("最低样本数", "峰分组所需的最低样本数量。"),
    "blank_pattern": ("空白样本规则", "用于识别空白样本文件名的匹配规则。"),
    "blank_ratio_threshold": ("样本／空白强度比", "BlankFlag 使用的样本与空白平均强度比阈值。"),
    "ms2_ppm": ("MS2 质量容差", "关联 MS2 扫描与特征的质量容差，单位 ppm。"),
    "ms2_rt_window": ("MS2 时间窗口", "关联 MS2 扫描的保留时间窗口，单位秒。"),
    "refine_peaks": ("合并相邻峰", "是否使用 refineChromPeaks 合并重叠或人工分裂峰。"),
    "refine_expand_rt": ("合并峰时间扩展", "合并相邻峰时的保留时间边界扩展，单位秒。"),
    "refine_expand_mz": ("合并峰质量扩展", "合并相邻峰时的 m/z 边界扩展。"),
    "refine_min_prop": ("合并峰谷值比例", "允许合并两峰的最低谷值比例。"),
    "grouping_scope": ("峰分组范围", "选择全样本统一分组或使用已确认的 metadata 分组。"),
    "group_bin_size": ("分组质量分箱", "峰分组使用的 m/z 分箱宽度。"),
    "group_ppm": ("分组质量容差", "峰分组使用的质量容差，单位 ppm。"),
}

_MZMINE_LABELS = {
    "mass_detector": "质量检测算法", "ms1_noise_level": "MS1 噪声阈值", "ms2_noise_level": "MS2 噪声阈值",
    "min_height": "最低峰高（legacy 工作流）", "mz_tolerance": "质量容差（legacy 工作流）",
    "min_peak_width": "最短峰宽（legacy 工作流）", "max_peak_width": "最长峰宽（legacy 工作流）",
    "smoothing_time": "时间平滑窗口", "smoothing_mz": "质量平滑窗口",
    "false_positive_ratio": "假阳性比例", "ignore_times": "忽略的时间区间",
    "rt_tolerance": "保留时间容差（legacy 工作流）", "mz_tol_align": "对齐质量容差（legacy 工作流）",
    "group_mz_tol": "分组绝对质量容差", "group_mz_ppm_tol": "分组相对质量容差",
    "group_rt_tol": "分组保留时间容差", "min_consecutive_scans": "最少连续扫描数",
    "min_intensity_consecutive": "连续扫描最低强度", "min_absolute_height": "最低绝对峰高",
    "mz_tolerance_scan_to_scan": "相邻扫描绝对质量容差",
    "mz_tolerance_scan_to_scan_ppm": "相邻扫描相对质量容差",
    "chromatographic_threshold": "色谱阈值", "min_search_range_rt": "最小保留时间搜索范围",
    "min_relative_height": "最低相对峰高", "min_feature_height": "最低特征高度",
    "min_ratio_peak_top_edge": "峰顶与边缘最低比值", "min_scans_per_peak": "单峰最少扫描数",
    "peak_duration_min": "最短色谱峰持续时间", "peak_duration_max": "最长色谱峰持续时间",
    "isotope_mz_tol": "同位素绝对质量容差", "isotope_mz_ppm_tol": "同位素相对质量容差",
    "isotope_max_charge": "同位素最大电荷数", "weight_mz": "质量对齐权重", "weight_rt": "时间对齐权重",
    "mzmine_user": "MZmine 授权文件", "export_ms2_format": "MS2 导出格式",
    "export_ms1_full": "保留完整 MS1 定量表", "rt_start": "保留时间起点", "rt_end": "保留时间终点",
    "isotope_rt_tol": "同位素保留时间容差", "isotope_monotonic_shape": "同位素强度单调约束",
    "require_same_charge": "要求相同电荷", "ms2_pairing_mz_tol": "MS2 配对绝对质量容差",
    "ms2_pairing_mz_ppm_tol": "MS2 配对相对质量容差", "ms2_pairing_rt_tol": "MS2 配对时间容差",
    "ms2_pairing_rt_filter_mode": "MS2 配对时间过滤方式", "gap_filling": "缺失峰填补",
    "inspect_source_signals": "检查原始信号",
}


# Public MCP tools accept these documented options inside parameters.
# These labels never create arguments or modify the server's schema.
_OPTION_HELP = {
    "ms_preprocessing_xcms": _XCMS_HELP,
    "ms_preprocessing_mzmine": {key: (label, "") for key, label in _MZMINE_LABELS.items()},
}


def tool_presentation(name: str, description: str, schema: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    """Project semantic labels without mutating the MCP schema or support status."""
    entry = next((e for e in catalog.get("tools", []) if name in e.get("mcp_tools", [])), {})
    stage = entry.get("module", "unclassified")
    stages = catalog.get("modules", {})
    definition = stages.get(stage, {})
    display = entry.get("keyword", name)
    capability = {"zh": definition.get("name_cn", "未分类"), "en": definition.get("name_en", "Unclassified")}
    tags = [{"id": stage, **capability}]
    if display == "msconvert" and entry:
        capability = {"zh": "msconvert 格式转换", "en": "msconvert conversion"}
    help_by_name = {}
    for parameter in schema.get("properties", {}):
        if parameter in _COMMON_HELP:
            label, text = _COMMON_HELP[parameter]
            help_by_name[parameter] = {"label": label, "description": text}
            if parameter == "parameters" and entry and name in _OPTION_HELP:
                help_by_name[parameter]["options"] = {
                    key: {"label": title, "description": detail}
                    for key, (title, detail) in _OPTION_HELP[name].items()
                }
            continue
        # Exact parameter bullets only; never infer units from a similar key.
        match = re.search(r"^\s*-\s*" + re.escape(parameter) + r"\s*[:：]\s*(.+)$", description, re.MULTILINE)
        if match:
            help_by_name[parameter] = {"description": match.group(1).strip()}
    return {
        "display_name": display,
        "capability_name": capability,
        "stage_id": stage, "stage_order": list(stages).index(stage) if stage in stages else 999,
        "tags": tags, "parameter_help": help_by_name,
    }
