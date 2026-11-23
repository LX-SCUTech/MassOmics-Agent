"""Web-only names and explanations; never used to authorize or execute tools."""
from __future__ import annotations

import re
from typing import Any


_STAGES = (
    "data_conversion", "feature_detection", "redundant_filtering", "isotope_analysis",
    "peak_alignment", "missing_value_imputation", "batch_correction", "matrix_normalization",
    "statistical_analysis", "differential_feature_extraction", "library_matching",
    "unknown_identification", "network_analysis", "enrichment_analysis", "pathway_analysis",
)

# Display identities use the actual package / method spelling; helper tools use descriptive names.
# Entries outside the execution catalog remain outside the execution catalog.
_EXTRA_TOOLS = {
    "spectral_annotation": ("Spectra_MetaboAnnotation", "library_matching", "多谱库注释", "Multi-library annotation"),
    "kegg_compound_enrichment": ("KEGG_ORA", "pathway_analysis", "化合物通路富集", "Compound enrichment"),
    "data_transformation_proteowizard_batch": ("ProteoWizard_batch", "data_conversion", "批量格式转换", "Batch conversion"),
    "data_preprocessing_openms": ("OpenMS_pipeline", "feature_detection", "完整预处理", "Complete preprocessing"),
    "redundant_feature_filtering_pipeline": (
        "CAMERA / mzAnnotation / RAMClust", "redundant_filtering", "联合冗余过滤", "Combined filtering",
    ),
    "peak_alignment_xcms_loess_peakgroups": ("XCMS_loess_peakGroups", "peak_alignment", "LOESS 峰组对齐", "LOESS peak-group alignment"),
    "statistical_analysis_metaboanalyst": ("MetaboAnalyst_statistics", "statistical_analysis", "统计分析", "Statistical analysis"),
    "metdna_annotation": ("MetDNA", "unknown_identification", "代谢网络注释（受限）", "Metabolic annotation (restricted)"),
    "e_sgmn_annotation": ("E-SGMN", "unknown_identification", "结构引导网络（受限）", "Structure-guided network (restricted)"),
    "neims_annotation": ("NEIMS", "unknown_identification", "EI 谱预测（受限）", "EI prediction (restricted)"),
}

_NAMES = {
    "XCMS-Centwave": ("XCMS_centWave", "完整预处理", "Complete preprocessing"),
    "XCMS-Obiwarp": ("XCMS_obiwarp", "Obiwarp 保留时间对齐", "Obiwarp alignment"),
    "XCMS-LOESS": ("XCMS_loess", "LOESS 特征表对齐", "LOESS feature-table alignment"),
    "MZMine-GirdMass": ("MZMine_GridMass", "GridMass 峰检测", "GridMass peak detection"),
    "MZMine-ADAP": ("MZMine_ADAP", "ADAP 峰检测", "ADAP peak detection"),
    "MZMine-Pipeline": ("MZMine_pipeline", "完整预处理", "Complete preprocessing"),
    "MZMine-JointAligner": ("MZMine_JoinAligner", "JoinAligner 谱峰对齐", "JoinAligner alignment"),
    "OpenMS FileConverter": ("OpenMS_FileConverter", "FileConverter 格式转换", "FileConverter conversion"),
    "OpenMS-PeakPicking": ("OpenMS_PeakPickerHiRes", "质心化峰提取", "Peak picking"),
    "OpenMS-FeatureFinderMetabo": ("OpenMS_FeatureFinderMetabo", "FeatureFinderMetabo 特征提取", "FeatureFinderMetabo detection"),
    "OpenMS-IsotopeTools": ("OpenMS_MetaboliteAdductDecharger", "同位素分析", "Isotope analysis"),
    "OpenMS-PeakGroup": ("OpenMS_peak_group_alignment", "谱峰分组对齐", "Peak-group alignment"),
    "msconvert": ("msconvert", "msconvert 格式转换", "msconvert conversion"),
    "RAMClust": ("RAMClust", "冗余特征过滤", "Redundant-feature filtering"),
    "LCMS-Signal-Diagnostics": ("色谱信号诊断", "信号诊断", "Signal diagnostics"),
    "LCMS-Source-Signal-Survey": ("原始质谱信号概览", "原始信号概览", "Source signal survey"),
    "Quantitative matrix integration": ("定量矩阵整合", "多模式矩阵整合", "Multi-mode matrix integration"),
    "Compound identifier mapping": ("化合物标识映射", "名称与 KEGG 标识映射", "Name / KEGG identifier mapping"),
    "FELLA database preparation": ("FELLA_prepare", "数据库准备", "Database preparation"),
    "FELLA diffusion": ("FELLA_diffusion", "通路扩散分析", "Pathway diffusion"),
    "Explicit matrix preprocessing": ("定量矩阵预处理", "显式缺失值与过滤策略", "Explicit missing-value / filtering policy"),
    "Internal-standard ratio": ("内标归一化", "内标比值归一化", "Internal-standard ratio normalization"),
    "extract_differential_features": ("差异特征提取", "统计结果与 MS2 谱图配对", "Statistics / MS2 feature pairing"),
    "DeepLearning-based": ("DeepLearning-based", "统计分析", "Statistical analysis"),
}

_COMMON_HELP = {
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
    "min_height": "最低峰高（旧流程）", "mz_tolerance": "质量容差（旧流程）",
    "min_peak_width": "最短峰宽（旧流程）", "max_peak_width": "最长峰宽（旧流程）",
    "smoothing_time": "时间平滑窗口", "smoothing_mz": "质量平滑窗口",
    "false_positive_ratio": "假阳性比例", "ignore_times": "忽略的时间区间",
    "rt_tolerance": "保留时间容差（旧流程）", "mz_tol_align": "对齐质量容差（旧流程）",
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
    "mzuser_file": "MZmine 授权文件", "export_ms2_format": "MS2 导出格式",
    "export_ms1_full": "保留完整 MS1 定量表", "rt_start": "保留时间起点", "rt_end": "保留时间终点",
    "isotope_rt_tol": "同位素保留时间容差", "isotope_monotonic_shape": "同位素强度单调约束",
    "require_same_charge": "要求相同电荷", "ms2_pairing_mz_tol": "MS2 配对绝对质量容差",
    "ms2_pairing_mz_ppm_tol": "MS2 配对相对质量容差", "ms2_pairing_rt_tol": "MS2 配对时间容差",
    "ms2_pairing_rt_filter_mode": "MS2 配对时间过滤方式", "gap_filling": "缺失峰填补",
    "inspect_source_signals": "检查原始信号",
}


def tool_presentation(name: str, description: str, schema: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    """Project semantic labels without mutating the MCP schema or support status."""
    entry = next((e for e in catalog.get("tools", []) if name in e.get("mcp_tools", [])), {})
    stage = entry.get("stage", "unclassified")
    stages = catalog.get("stages", {})
    definition = stages.get(stage, {})
    display = entry.get("keyword", name)
    capability = {"zh": definition.get("name_cn", "未分类"), "en": definition.get("name_en", "Unclassified")}
    if display in _NAMES:
        display, zh, en = _NAMES[display]
        capability = {"zh": zh, "en": en}
    if name in _EXTRA_TOOLS:
        display, stage, zh, en = _EXTRA_TOOLS[name]
        capability = {"zh": zh, "en": en}
        definition = stages.get(stage, {})
    tags = [{"id": stage, "zh": definition.get("name_cn", "未分类"), "en": definition.get("name_en", "Unclassified")}]
    if name == "data_preprocessing_xcms":
        tags += [{"id": "peak_alignment", "zh": "保留时间对齐", "en": "RT alignment"},
                 {"id": "gap_filling", "zh": "缺失峰填补", "en": "Gap filling"}]
    explanations = dict(_COMMON_HELP)
    if name == "data_preprocessing_xcms":
        explanations.update(_XCMS_HELP)
    help_by_name = {}
    for parameter in schema.get("properties", {}):
        if parameter in explanations:
            label, text = explanations[parameter]
            help_by_name[parameter] = {"label": label, "description": text}
            continue
        # Exact parameter bullets only; never infer units from a similar key.
        match = re.search(r"^\s*-\s*" + re.escape(parameter) + r"\s*[:：]\s*(.+)$", description, re.MULTILINE)
        if match:
            help_by_name[parameter] = {"description": match.group(1).strip()}
        if name == "data_preprocessing_mzmine" and parameter in _MZMINE_LABELS:
            help_by_name.setdefault(parameter, {})["label"] = _MZMINE_LABELS[parameter]
    return {
        "display_name": ({"zh": display, "en": entry.get("keyword", name)}
                         if any(ord(char) > 127 for char in display) else display),
        "capability_name": capability,
        "stage_id": stage, "stage_order": _STAGES.index(stage) if stage in _STAGES else 999,
        "tags": tags, "parameter_help": help_by_name,
    }
