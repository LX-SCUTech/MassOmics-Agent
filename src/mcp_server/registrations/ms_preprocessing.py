"""01 软件完整预处理与信号诊断入口；接收唯一服务实例。"""

import os
from typing import Annotated
from pydantic import Field
from src.tools.MZmine import GRIDMASS_MZ_TOLERANCE, data_preprocessing_mzmine_impl
from src.tools.OpenMS import data_preprocessing_openms_impl
from src.tools.step2_peak_detection import (
    data_preprocessing_kpic_impl,
    data_preprocessing_peakonly_impl,
    data_preprocessing_pitracer_impl,
    data_preprocessing_tracmass_impl,
)
from src.tools.XCMS import data_preprocessing_xcms_impl
from src.mcp_server.registrations._legacy_result import _format_tool_result


async def lcms_source_signal_survey_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    max_features: int = 40,
    max_samples: int = 3,
    max_seed_scans: int = 500,
    mz_tol_ppm: float = 10.0,
    rt_half_window_seconds: float = 60.0,
    ion_mode: str | None = None,
    seed_sample: str | None = None,
):
    import json
    from pathlib import Path
    from src.tools.lcms_source_signal_survey import collect_lcms_source_signal_survey

    summary = collect_lcms_source_signal_survey(
        input_dir, output_dir, metadata_csv=metadata_csv,
        max_features=max_features, max_samples=max_samples, max_seed_scans=max_seed_scans,
        mz_tol_ppm=mz_tol_ppm, rt_half_window_seconds=rt_half_window_seconds,
        ion_mode=ion_mode, seed_sample=seed_sample,
    )
    audit = json.loads(Path(summary["seed_audit_path"]).read_text())
    available = summary["seed_status"] == "available" and summary["eic_status"] == "available"
    fact = {"status": "observed" if available else "unavailable",
            "value": audit["widths_by_role"] if available else None,
            "source": summary["seed_audit_path"], "unit": "seconds",
            "method": "uniform observed MS1 ordinal sampling and local EIC FWHM",
            "scope": "bounded raw seeds and actual selected sample roles; not full peak duration",
            "reason": summary["seed_reason"] or summary["eic_reason"]}
    result = json.loads(_format_tool_result("lcms_source_signal_survey", [output_dir],
                                            extra_metrics={"peak_width": fact,
                                                           "raw_seed_sampling": summary["raw_seed_sampling"]}))
    result["files_created"] = [record for record in result["files_created"]
                               if "_diagnostic_inputs" not in Path(record["path"]).parts]
    result["diagnostic_status"] = "observed" if available else "unavailable"
    result["limitations"] = audit["limitations"]
    result["total_files"] = len(result["files_created"])
    result["csv_summaries"] = {key: value for key, value in result["csv_summaries"].items()
                               if "_diagnostic_inputs" not in Path(key).parts}
    return json.dumps(result, ensure_ascii=False)

async def lcms_signal_diagnostics_tool(
    input_dir: str,
    output_dir: str,
    feature_table: str,
    metadata_csv: str | None = None,
    feature_ids: list[str] | None = None,
    max_features: int = 200,
    max_samples: int = 12,
    mz_tol_ppm: float = 10.0,
    rt_half_window_seconds: float = 30.0,
    ion_mode: str | None = None,
):
    from src.tools.lcms_signal_diagnostics import collect_lcms_signal_diagnostics
    from src.tools._artifact_resolve import resolve_feature_table_csv

    table = resolve_feature_table_csv(feature_table) if os.path.isdir(feature_table) else feature_table
    summary = collect_lcms_signal_diagnostics(
        input_dir, output_dir, table, metadata_csv=metadata_csv, feature_ids=feature_ids,
        max_features=max_features, max_samples=max_samples, mz_tol_ppm=mz_tol_ppm,
        rt_half_window_seconds=rt_half_window_seconds, ion_mode=ion_mode,
    )
    import pandas as pd

    diagnostics = pd.read_csv(summary["diagnostics_path"])
    widths = pd.to_numeric(diagnostics["fwhm_seconds"], errors="coerce").dropna()
    fact = {"status": "unavailable", "value": None, "source": summary["diagnostics_path"],
            "method": "local EIC FWHM with window-baseline subtraction and interpolated half-height crossings",
            "unit": "seconds", "scope": "declared bounded feature/sample traces",
            "reason": "no trace has an evaluable local FWHM"}
    if not widths.empty:
        fact.update(status="observed", reason="", value={
            "count": len(widths), "median": float(widths.median()),
            "p25": float(widths.quantile(.25)), "p75": float(widths.quantile(.75))})
    return _format_tool_result("lcms_signal_diagnostics", [output_dir], extra_metrics={"peak_width": fact})

async def data_preprocessing_xcms_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    extract_ms2: bool = False,
    ms2_ppm: float = 20,
    ms2_rt_window: float = 5,
    blank_ratio_threshold: float = 2,
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    bin_size: float = 0.25,
    center: int = 1,
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    refine_peaks: bool = False,
    refine_expand_rt: float = 2.0,
    refine_expand_mz: float = 0.0,
    refine_min_prop: float = 0.75,
    noise: float = 0.0,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
):
    data_preprocessing_xcms_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        blank_pattern=blank_pattern,
        extract_ms2=extract_ms2,
        ms2_ppm=ms2_ppm,
        ms2_rt_window=ms2_rt_window,
        blank_ratio_threshold=blank_ratio_threshold,
        n_cores=n_cores,
        ppm=ppm,
        peakwidth=peakwidth,
        snthresh=snthresh,
        prefilter=prefilter,
        noise=noise,
        bin_size=bin_size,
        center=center,
        bw=bw,
        min_fraction=min_fraction,
        min_samples=min_samples,
        refine_peaks=refine_peaks,
        refine_expand_rt=refine_expand_rt,
        refine_expand_mz=refine_expand_mz,
        refine_min_prop=refine_min_prop,
        metadata_csv=metadata_csv, grouping_scope=grouping_scope,
        group_bin_size=group_bin_size, group_ppm=group_ppm,
    )

    return _format_tool_result("data_preprocessing_xcms", [output_dir])

async def data_preprocessing_openms_tool(
    input_dir: str,
    output_dir: str,
    threads: int = 4,
    mass_error_ppm: float = 10.0,
    openms_path: str = "",
):
    data_preprocessing_openms_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        threads=threads,
        mass_error_ppm=mass_error_ppm,
        openms_path=openms_path,
    )
    return _format_tool_result("data_preprocessing_openms", [output_dir])

async def data_preprocessing_mzmine_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    mass_detector: str = "auto",
    ms1_noise_level: float = 1000.0,
    ms2_noise_level: float = 100.0,
    min_height: float = 1000.0,
    mz_tolerance: float = GRIDMASS_MZ_TOLERANCE,
    min_peak_width: float = 0.05,
    max_peak_width: float = 2.0,
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    rt_tolerance: float = 0.2,
    mz_tol_align: float = 0.01,
    group_mz_tol: Annotated[float, Field(description="Absolute m/z grouping tolerance in Da; distinct from group_mz_ppm_tol in ppm")] = 0.01,
    group_rt_tol: float = 0.2,
    min_consecutive_scans: int = 5,
    min_intensity_consecutive: float = 0.0,
    min_absolute_height: float = 1000.0,
    mz_tolerance_scan_to_scan: float = 0.002,
    mz_tolerance_scan_to_scan_ppm: float = 10.0,
    chromatographic_threshold: float = 0.85,
    min_search_range_rt: float = 0.05,
    min_relative_height: float = 0.0,
    min_feature_height: float = 1000.0,
    min_ratio_peak_top_edge: float = 1.7,
    min_scans_per_peak: int = 3,
    peak_duration_min: Annotated[float, Field(description="Minimum chromatographic peak duration in MINUTES; convert measured seconds to minutes before setting; this is not XCMS peakwidth in seconds")] = 0.0,
    peak_duration_max: Annotated[float, Field(description="Maximum chromatographic peak duration in MINUTES, including the official MZmine resolver range")] = 10.0,
    isotope_mz_tol: float = 0.0005,
    isotope_mz_ppm_tol: float = 10.0,
    isotope_max_charge: int = 1,
    group_mz_ppm_tol: Annotated[float, Field(description="Relative m/z grouping tolerance in ppm; distinct from group_mz_tol in Da")] = 5.0,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    mzuser_file: str | None = None,
    workflow: str = "legacy",
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    export_ms1_full: bool = True,
    rt_start: float | None = None,
    rt_end: float | None = None,
    isotope_rt_tol: float | None = None,
    isotope_monotonic_shape: bool = False,
    require_same_charge: bool = False,
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
    gap_filling: bool = True,
    metadata_csv: str | None = None,
    inspect_source_signals: bool = True,
):
    data_preprocessing_mzmine_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        mass_detector=mass_detector,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_consecutive_scans=min_consecutive_scans,
        min_intensity_consecutive=min_intensity_consecutive,
        min_absolute_height=min_absolute_height,
        mz_tolerance_scan_to_scan=mz_tolerance_scan_to_scan,
        mz_tolerance_scan_to_scan_ppm=mz_tolerance_scan_to_scan_ppm,
        chromatographic_threshold=chromatographic_threshold,
        min_search_range_rt=min_search_range_rt,
        min_relative_height=min_relative_height,
        min_feature_height=min_feature_height,
        min_ratio_peak_top_edge=min_ratio_peak_top_edge,
        min_scans_per_peak=min_scans_per_peak,
        peak_duration_min=peak_duration_min,
        peak_duration_max=peak_duration_max,
        isotope_mz_tol=isotope_mz_tol,
        isotope_mz_ppm_tol=isotope_mz_ppm_tol,
        isotope_max_charge=isotope_max_charge,
        group_mz_ppm_tol=group_mz_ppm_tol,
        weight_mz=weight_mz,
        weight_rt=weight_rt,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        gap_filling=gap_filling,
        metadata_csv=metadata_csv,
        inspect_source_signals=inspect_source_signals,
        rt_tolerance=rt_tolerance,
        mz_tol_align=mz_tol_align,
        group_mz_tol=group_mz_tol,
        group_rt_tol=group_rt_tol,
        mzmine_user=mzuser_file,
        workflow=workflow,
        export_ms2=export_ms2,
        export_ms2_format=export_ms2_format,
        export_ms1_full=export_ms1_full,
        rt_start=rt_start,
        rt_end=rt_end,
        isotope_rt_tol=isotope_rt_tol,
        isotope_monotonic_shape=isotope_monotonic_shape,
        require_same_charge=require_same_charge,
        ms2_pairing_mz_tol=ms2_pairing_mz_tol,
        ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        ms2_pairing_rt_tol=ms2_pairing_rt_tol,
        ms2_pairing_rt_filter_mode=ms2_pairing_rt_filter_mode,
    )
    return _format_tool_result("data_preprocessing_mzmine", [output_dir])

async def data_preprocessing_kpic_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    level: float = 1000.0,
    mztol: float = 0.1,
    gap: int = 3,
    width: float = 5.0,
    min_snr: float = 4.0,
):
    data_preprocessing_kpic_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        level=level,
        mztol=mztol,
        gap=gap,
        width=width,
        min_snr=min_snr,
    )
    return _format_tool_result("data_preprocessing_kpic", [output_dir])

async def data_preprocessing_pitracer_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    min_trace_length: int = 5,
    min_intensity: float = 1000.0,
    saturation_intensity: float | None = None,
    saturation_mz_tol_factor: float = 4.0,
    mass_calibration_mz: float | None = None,
    calibration_mode: str = "none",
    tolerance_mode: str = "paper",
    delta_est_factor: float = 1.0,
    r_sat: float = 0.80,
    saturated_ppm: float | None = None,
    sn_threshold: float = 3.0,
    min_peak_width: float = 2.5,
    max_peak_width: float = 60.0,
    max_gap: int = 1,
    merge_rt_window: float = 1.0,
    peak_detector: str = "tipick",
):
    data_preprocessing_pitracer_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        min_trace_length=min_trace_length,
        min_intensity=min_intensity,
        saturation_intensity=saturation_intensity,
        saturation_mz_tol_factor=saturation_mz_tol_factor,
        mass_calibration_mz=mass_calibration_mz,
        calibration_mode=calibration_mode,
        tolerance_mode=tolerance_mode,
        delta_est_factor=delta_est_factor,
        r_sat=r_sat,
        saturated_ppm=saturated_ppm,
        sn_threshold=sn_threshold,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        max_gap=max_gap,
        merge_rt_window=merge_rt_window,
        peak_detector=peak_detector,
    )
    return _format_tool_result("data_preprocessing_pitracer", [output_dir])

async def data_preprocessing_tracmass_tool(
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
    data_preprocessing_tracmass_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        mz_tol_ppm=mz_tol_ppm,
        min_trace_length=min_trace_length,
        narrow_filter_width=narrow_filter_width,
        wide_filter_width=wide_filter_width,
        min_intensity=min_intensity,
        sn_threshold=sn_threshold,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
    )
    return _format_tool_result("data_preprocessing_tracmass", [output_dir])

async def data_preprocessing_peakonly_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    model_dir: str | None = None,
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
    data_preprocessing_peakonly_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        model_dir=model_dir,
        mz_deviation=mz_deviation,
        min_roi_length=min_roi_length,
        max_zeros=max_zeros,
        min_peak_length=min_peak_length,
        use_deep_learning=use_deep_learning,
        ppm=ppm,
        min_intensity=min_intensity,
        min_scans=min_scans,
        sn_threshold=sn_threshold,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
    )
    return _format_tool_result("data_preprocessing_peakonly", [output_dir])


def register_ms_preprocessing(mcp) -> list[str]:
    """将本组入口注册到调用方提供的 FastMCP 实例。"""

    mcp.tool(
        name="lcms_source_signal_survey",
        description="""[Category: data_preprocessing]
    可选的提峰前真实MS1信号抽样，不需要特征表。按当前mzML实际梯度均匀抽样有限扫描，
    保存实测scan身份/mz/RT并重构有界EIC，按明确metadata角色报告局部半高宽。
    max_features/max_samples/max_seed_scans为调用预算；无角色时诚实标记未知。
    仅提供MS1信号和实测极性证据，不做MS2质量、质量校准、完整峰提取或自动调参。
    seed表是内部诊断输入，不能作为对齐丰度矩阵或统计输入。FWHM不等于完整resolver峰持续时间。""",
    )(lcms_source_signal_survey_tool)

    mcp.tool(
        name="lcms_signal_diagnostics",
        description="""[Category: data_preprocessing]
    有界真实MS1色谱证据：读取当前mzML及明确特征表，导出源scan EIC、局部半高宽、
    采集/角色抽样与不可评价原因。不做峰提取、不输出新统计矩阵、不自动调参。
    feature_table是本次有m/z和RT的特征CSV或其唯一生产目录，RT转换为秒。
    max_features/max_samples是任务预算配置。实质方法不确定性可以触发此诊断。""",
    )(lcms_signal_diagnostics_tool)

    mcp.tool(
        name="data_preprocessing_xcms",
        description="""[Category: data_preprocessing]
    This tool processes untargeted LC-MS/MS data using XCMS with standard steps: peak picking (centWave), retention time alignment (Obiwarp), peak grouping (PeakDensity), and gap filling. Blank samples are handled with the official BlankFlag semantics; a separate blank-corrected matrix is emitted for compatibility. MS/MS spectra are associated through XCMS feature-aware boundaries.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save the output files
    - file_pattern: mzML 文件的匹配模式；默认 "*.mzML" 会被转换为 R 正则 "\\.mzML$"
    - blank_pattern: 用于识别空白样本的文件名模式，默认为 "Blank"
    - extract_ms2: 是否关联 MS2 并导出 spectra.mgf，默认 False
    - ms2_ppm: MS/MS 匹配的质量精度，默认为 20 ppm
    - ms2_rt_window: MS/MS 匹配的保留时间窗口，默认为 5 秒
    - blank_ratio_threshold: 官方 BlankFlag 的样本/空白平均强度比率阈值，默认为 2
    - n_cores: 并行处理的核心数，默认为 None（使用所有可用核心）
    - ppm: 质量精度，默认为 10 ppm
    - peakwidth: 预期峰宽范围，默认为 (5, 20) 秒
    - snthresh: 信噪比阈值，默认为 10
    - prefilter: 预过滤参数，默认为 (3, 100)，表示至少有 3 个峰且强度至少为 100
    - noise: CentWave ROI 的最低质心强度，默认为 0（官方默认）
    - bin_size: m/z 分箱大小，默认为 0.25
    - center: Obiwarp 保留时间对齐参考文件的 1-based 索引（对应排序后的 mzML 文件列表），默认 1；不是峰分组方法。应依据实际信号和样本角色选择代表性参考，QC/空白角色本身不保证参考合适。
    - bw: 峰分组的带宽，默认为 5
    - min_fraction: 峰分组中至少需要的样本比例，默认为 0.5
    - min_samples: 峰分组中至少需要的样本数，默认为 2
    - refine_peaks: 是否在峰检测后运行 refineChromPeaks(MergeNeighboringPeaksParam) 合并重叠/人工分裂峰，默认 False
    - refine_expand_rt: refine_peaks 时的 RT 边界扩展（秒），默认 2.0
    - refine_expand_mz: refine_peaks 时的 m/z 边界扩展，默认 0.0
    - refine_min_prop: refine_peaks 时合并两峰所需的最小谷值占比（较小峰 maxo 的比例），默认 0.75

    Notes:
    - The MS2 matching tolerance (ms2_ppm, ms2_rt_window) should reflect your instrument’s accuracy.
    - If no blank samples are detected, the script skips BlankFlag and keeps all features eligible for MS2 association.
    - The run always writes a quality summary (per-file peak counts, peak width distribution, RT correction, gap-filling and blank/MS2 statistics) in data_preprocessing_xcms_quality_summary.txt.

    Output files (written to output_dir):
    - feature_table.csv / feature_table_ms1.csv — complete blank-filtered MS1 quantification for statistics; never filtered by MS2 availability
    - feature_table_ms2.csv — MS2-associated subset when extract_ms2=True, for molecular networking
    - ms2_feature_links.csv — scan association, RT difference in seconds, precursor difference and shared-scan count
    - feature_background_audit.csv — per-feature observed blank count and filtering state; unobserved blanks are not measured zeros
    - feature_definitions.csv / feature_values_into.csv — canonical XCMS feature metadata and abundance matrix
    - xcms_object.rds / xcms_process_history.txt — canonical XCMS object and processing history
    - spectra.mgf — compatibility MGF projection; canonical feature-aware associations are retained in the XCMS object
    - data_preprocessing_xcms_quality_summary.txt — diagnostic quality report for the peak detection / alignment run
    """
    )(data_preprocessing_xcms_tool)

    mcp.tool(
        name="data_preprocessing_openms",
        description="""[Category: data_preprocessing]

    🔥 OpenMS 端到端全流程（ALL-IN-ONE）：一步完成从原始 mzML 到定量峰表 + MGF 谱图的完整预处理。
    本工具是多样本流程，至少需要 2 个 mzML 输入文件。

    ⚡ 一键式管线，自动串联以下步骤：
    1. PeakPickerHiRes — 高分辨峰检测（质心化）
    2. FileConverter — 将质心化 mzML 转为 MGF 谱图文件（每样本一个 .mgf）
    3. FeatureFinderMetabo — 代谢组特征检测（质量轨迹 + 色谱峰）
    4. MapAlignerPoseClustering — 多样本保留时间对齐
    5. FeatureLinkerUnlabeledQT — 跨样本特征链接（共识分组）
    6. TextExporter — 导出合并定量峰表 CSV

    ⚠️ 工具选择指南（重要）：
    ┌──────────────────────────────────────────────────────────────────┐
    │ 需求场景                                  → 选用工具             │
    ├──────────────────────────────────────────────────────────────────┤
    │ 完整预处理，一步出结果                     → data_preprocessing_openms（本工具）│
    │ 只需峰拾取（centroiding）+ MGF            → peak_picking_openms  │
    │ 只需特征检测（需已质心化的 mzML）           → feature_detection_openms │
    │ 只需同位素注释（需 featureXML）            → isotope_analysis_openms │
    │ 只需 RT 对齐 + 峰分组（需 featureXML）     → peak_group_alignment_openms │
    │ 自定义管线，逐步精细控制                   → 按序调用上述模块工具   │
    └──────────────────────────────────────────────────────────────────┘

    💡 本工具 vs OpenMS 模块工具：
    - data_preprocessing_openms（本工具）：bash 脚本一次性执行，固定参数少，适合标准流程快速出结果。输出 feature_table.csv + mgf/ 目录。
    - peak_picking_openms / feature_detection_openms / isotope_analysis_openms / peak_group_alignment_openms：Python 子进程逐步调用，每步独立、参数完整、有 docstring、有错误恢复。适合需要精细控制每个步骤参数的场景。

    参数：
    - input_dir (str): 输入目录，包含原始 .mzML 文件
    - output_dir (str): 输出目录，所有结果文件将写入此目录
    - threads (int, 默认 4): 并行线程数
    - mass_error_ppm (float, 默认 10.0): 质量容差（ppm），用于 FeatureFinderMetabo
    - openms_path (str, 默认 ""): OpenMS 可执行文件目录路径（如 "/home/user/anaconda/envs/openms_env/bin"），留空则使用系统 PATH

    输出文件（写入 output_dir）：
    - feature_table.csv — 合并后的定量峰表（所有样本的共识特征）
    - mgf/*.mgf — 每个样本的 MS/MS 谱图文件（可用于 GNPS/FBMN 分子网络、库匹配等下游分析）
    - mzML_centroid/*.mzML — 质心化后的中间文件
    - featureXML/*.featureXML — 特征检测中间文件
    - consensus/consensus.consensusXML — 共识特征图
    """
    )(data_preprocessing_openms_tool)

    mcp.tool(
        name="data_preprocessing_mzmine",
        description="""The aligned export can retain missing intensity cells marked feature_state=UNKNOWN (peak not found).
    Gap filling does not guarantee a finite matrix; choose an explicit preprocessing policy before statistics/QC correction.

    MZmine complete LC-MS untargeted metabolomics data preprocessing pipeline.

    Workflow: official (ADAP -> resolver -> isotope processing -> Join -> optional gap filling)
    or legacy (GridMass -> RANSAC -> Join -> optional gap filling)

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save preprocessing results
    - file_pattern: file name pattern (default "*.mzML")
    - mass_detector: "auto" | "centroid" | "exact_mass" | "wavelet" (default "auto")
    - workflow: "official" or "legacy" (default "legacy" for backward compatibility)
      Official consumes min_absolute_height/min_feature_height, scan-to-scan m/z tolerance,
      resolver duration/search range and group_mz_tol/group_rt_tol. Legacy-only min_height,
      mz_tolerance, min/max_peak_width, smoothing_time/mz, false_positive_ratio,
      ignore_times, rt_tolerance, mz_tol_align are inactive in official mode; nondefaults are rejected.
    - export_ms2: when true, additionally export a pairing MGF + comprehensive CSV via
      MZmine's GNPS FBMN exporter (GnpsFbmnExportAndSubmitModule). The MGF FEATURE_ID and
      the CSV row ID come from the same aligned feature list and are verified to match.
      Requires workflow="official" (that path always runs the resolver).
    - export_ms1_full: retain complete MS1 CSV in addition to paired CSV/MGF (default True).
      False explicitly chooses paired-only scope and requires export_ms2=True.
    - ms1_noise_level: MS1 noise level (default 1000.0)
    - ms2_noise_level: MS2 noise level (default 100.0)
    - min_height: minimum peak height (default 1000.0; MZmine official default 20.0)
    - mz_tolerance: m/z tolerance for GridMass, absolute m/z (default 0.1, MZmine official)
    - min_peak_width: minimum peak width in minutes (default 0.05)
    - max_peak_width: maximum peak width in minutes (default 2.0)
    - smoothing_time: GridMass RT smoothing window in minutes (default 0.0; official 0.05)
    - smoothing_mz: GridMass m/z smoothing window (default 0.0; official 0.05)
    - false_positive_ratio: GridMass false positive ratio (default 0.5, official)
    - ignore_times: GridMass ignore time ranges "timeA-timeB, timeC-timeD" (default None)
    - gap_filling: run MZmine PeakFinder gap filling after JoinAligner (default True,
      preserves the existing behavior). When False the batch XML omits the PeakFinder step
      and the export reads the JoinAligner "{suffix}_grouped" table; the switch does not
      change KNN / UNKNOWN->0 / QC filtering or any other missing-value policy.
    - rt_tolerance: RT tolerance for alignment (default 0.2 min)
    - group_mz_tol: m/z tolerance for grouping (default 0.01)
    - group_rt_tol: RT tolerance for grouping (default 0.2 min)
    - mzuser_file: path to .mzuser file for MZmine.io authentication when required
      by the selected 4.x distribution or runtime

    Notes:
    - Single-file input skips the RANSAC alignment step (needs >= 2 files).
    - 4.x multi-file input defaults to threads=1 to avoid the mzML concurrent-parsing SIGSEGV.

    Outputs:
    - Complete feature quantification table ready for statistical analysis
    - With export_ms2=True: a paired .mgf plus comprehensive CSV (same row IDs) for FBMN
    """
    )(data_preprocessing_mzmine_tool)

    mcp.tool(
        name="data_preprocessing_kpic",
        description="""
    Use KPIC2 (Kernel-based Peak Identification 2) for LC-MS untargeted metabolomics peak detection based on pure ion chromatograms (PICs). Backed by the official KPIC2 R package (Analytical Chemistry, 2017, DOI 10.1021/acs.analchem.7b01547): LoadData reads mzML, getPIC extracts PICs via landmark iteration + optimal one-dimensional k-means clustering (Ckmeans.1d.dp), and peak detection uses multiscale peak detection (MSPD) with the Mexican-hat continuous wavelet transform. Falls back to a built-in pure-Python implementation when R / the KPIC package is unavailable.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file matching pattern (default "*.mzML")
    - level: seed-ion intensity threshold for landmark selection (default 1000.0)
    - mztol: m/z tolerance in Da for PIC clustering (default 0.1)
    - gap: allowed missing scans for PIC continuity (default 3)
    - width: expected peak width in seconds (default 5.0)
    - min_snr: signal-to-noise ratio threshold (default 4.0)

    Outputs:
    - CSV peak tables for each sample
    - merged peak table (all_peak_table.csv, all_peaks.csv)
    - summary statistics (kpic_summary.txt)
    """
    )(data_preprocessing_kpic_tool)

    mcp.tool(
        name="data_preprocessing_pitracer",
        description="""
    Use PITracer (Pure Ion Tracer) algorithm for pure ion chromatogram extraction and peak detection in LC/TOF-MS metabolomics data.

    Paper mode (default) follows Wang et al. 2015 exactly: step 1 estimates the overall relative mass-difference tolerance from the full-file sorted m/z distribution (eq. 1, Gaussian KDE with mean+σ density threshold); step 3 extracts pure ion traces by edge connecting between adjacent scans (candidate edges within max(δ̂, δ_base-ion) tolerance, no-crossing order, assigned smallest-δ-first) with eq. 2 saturation intensity-dependent tolerance embedded (I_sat/δ_sat auto-estimated); TIPick recursive peak scoring (step 4). A KDE mode preserves the previous pooled-KDE estimation + relaxed-tolerance re-extraction behavior for comparison.

    Key advantages:
    - Auto-estimates mass tolerance (eq. 1 full-file distribution) — no manual ppm tuning needed
    - Edge-connecting trace extraction with smallest-δ-first assignment, gap tolerance (max_gap)
    - Saturated peaks handled in-extraction via eq. 2 (R×I_saturated → δ_saturated), preventing split peaks
    - Optional mass calibration (base_peak auto reference / user-specified m/z)
    - Adjacent pure-ion trace merging (m/z tolerance + RT window)

    Reference: Wang et al. "Ion Trace Detection Algorithm to Extract Pure Ion Chromatograms to Improve Untargeted Peak Detection Quality for LC/TOF-MS Based Metabolomics Data." Analytical Chemistry, 2015, 87, 3048–3055.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file matching pattern (default "*.mzML")
    - min_trace_length: minimum consecutive scans for pure ion trace (default 5, ~2.5s)
    - min_intensity: minimum intensity threshold (default 1000.0)
    - saturation_intensity: eq. 2 I_saturated; None (default) = auto-estimate (log-intensity 99.5 percentile), float = fixed
    - saturation_mz_tol_factor: tolerance multiplier for saturated peaks, KDE mode only (default 4.0)
    - mass_calibration_mz: optional reference metabolite m/z (calibration_mode="user")
    - calibration_mode: "none" (default) | "base_peak" (most frequent base ion as auto reference) | "user"
    - tolerance_mode: "paper" (default, eq. 1 + edge connecting + eq. 2) | "kde" (legacy pooled-KDE behavior)
    - delta_est_factor: eq. 1 density threshold factor (default 1.0; paper reports 0.5σ in results — tune to compare)
    - r_sat: eq. 2 R ratio p(x=0.6745)/p(x=0) ≈ 0.80 (default 0.80)
    - saturated_ppm: eq. 2 δ_saturated in ppm; None (default) = auto (clip(2×δ̂overall, 13, 50))
    - sn_threshold: signal-to-noise ratio threshold, derivative peak detector only (default 3.0)
    - min_peak_width: minimum peak width in seconds (default 2.5)
    - max_peak_width: maximum peak width in seconds (default 60.0)
    - max_gap: max consecutive missed scans a pure ion trace may span before being cut (default 1; 0 = legacy one-miss-cut behavior)
    - merge_rt_window: RT window in seconds for merging adjacent traces with close median m/z (default 1.0; 0 = disable merging)
    - peak_detector: "tipick" (default, paper TIPick recursive scoring) | "derivative" (legacy first-derivative method)

    Outputs:
    - CSV peak tables for each sample
    - pure ion trace summaries (CSV)
    - merged peak table (all_peak_table.csv, all_peaks.csv)
    - summary statistics (pitracer_summary.txt)
    """
    )(data_preprocessing_pitracer_tool)

    mcp.tool(
        name="data_preprocessing_tracmass",
        description="""
    Use TracMass trace-based peak detection algorithm for LC-MS/GC-MS data. Modular processing with PIC tracking and dual zero-area filter convolution.

    TracMass uses a greedy nearest-neighbor tracking algorithm to extract pure ion chromatograms (PICs). Each PIC is Gaussian pre-smoothed, then convolved with two zero-area filters of different widths (narrow and wide), combining the maximum response from both to detect peaks. Peak detection follows the official zafPeakDetect2_2 pipeline: dual-component noise (calibrated local std x f + Poisson sqrt(x)), thresholding, then local maxima.

    Characteristics:
    - Modular design — each processing step can be independently tuned
    - Dual-filter approach catches both narrow and wide peaks
    - O(N log N) complexity — processes large files quickly
    - Transparent visual diagnostics (peak detection can be verified per chromatogram)
    - m/z tolerance is a constant absolute Da value (ppm x median m/z); the sqrt(m/z)
      tolerance model from the TracMass paper is not implemented (known deviation)
    - Peak detection (peak set) is line-by-line aligned with official TracMass 2 MATLAB source

    Reference: Tengstrand et al. "TracMass 2—A Modular Suite of Tools for Processing Chromatography-Full Scan Mass Spectrometry Data." Analytical Chemistry, 2014, 86, 3435–3442.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file matching pattern (default "*.mzML")
    - mz_tol_ppm: m/z tolerance for PIC tracking in ppm (default 10.0)
    - min_trace_length: minimum PIC length in scans (default 8)
    - narrow_filter_width: narrow zero-area filter sigma in seconds (official default 1.0, zafWidth=3.5sigma)
    - wide_filter_width: wide zero-area filter sigma in seconds (official default 1.5)
    - min_intensity: minimum intensity threshold (default 1000.0)
    - sn_threshold: signal-to-noise ratio threshold (official nSignalToNoise=3); response < threshold x noise is zeroed
    - min_peak_width: minimum peak width in seconds; 0 = disabled (official default, no width filter). >0 to enable
    - max_peak_width: maximum peak width in seconds; 0 = disabled. >0 to enable

    Outputs:
    - CSV peak tables for each sample
    - merged peak table (all_peak_table.csv, all_peaks.csv)
    - summary statistics (tracmass_summary.txt)
    """
    )(data_preprocessing_tracmass_tool)

    mcp.tool(
        name="data_preprocessing_peakonly",
        description="""
    Use PeakOnly deep learning-based peak detection for high-resolution LC-MS metabolomics data, per the official implementation (Arseha/peakonly).

    PeakOnly applies two convolutional neural networks to an improved centWave ROI extraction: a classifier decides each ROI is a peak or noise, and a U-Net segmentator determines precise peak boundaries for integration. In deep learning mode (default), this tool truly calls the official ms_peakonly.PeakOnly.process() pipeline on the given .mzML files.

    Model weights (Classifier.pt / Segmentator.pt / RecurrentCNN.pt) are hosted on Yandex Disk and auto-downloaded on first run into model_dir (default <repo>/workspace/models/peakonly/). If the download fails, the tool raises PeakOnlyModelUnavailableError with actionable download instructions — it does NOT silently fall back.

    When use_deep_learning=False, a non-official heuristic fallback is used (self-written ROI heuristic classification + peak integration); its parameters (ppm/min_intensity/min_scans/sn_threshold/min_peak_width/max_peak_width) are NOT part of the official algorithm.

    Characteristics:
    - Official pipeline: modified centWave ROI (allowing consecutive missing scans) → cross-sample m/z region / RT grouping alignment → CNN classification + segmentation → feature collapsing
    - Reported high precision with very low false positive rate compared to XCMS/MZmine
    - Works with centroided MS1 data (.mzML format)

    Reference: Melnikov et al. "Deep Learning for the Precise Peak Detection in High-Resolution LC-MS Data." Analytical Chemistry, 2020, 92, 588–592. Implementation: https://github.com/Arseha/peakonly

    Parameters:
    - input_dir: directory containing centroided .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file matching pattern (default "*.mzML")
    - model_dir: directory containing the 3 peakonly .pt weights (default <repo>/workspace/models/peakonly/)
    - mz_deviation: official ROI m/z tolerance in Da (default 0.01)
    - min_roi_length: official minimum ROI length in scans (default 15)
    - max_zeros: official max consecutive zero/empty scans allowed inside an ROI (default 3)
    - min_peak_length: official minimum peak length in scans (default 8)
    - use_deep_learning: whether to run the official CNN pipeline (default True). False selects the non-official heuristic fallback.
    - ppm: heuristic-fallback-only mass accuracy in ppm (default 10.0)
    - min_intensity: heuristic-fallback-only minimum intensity threshold (default 1000.0)
    - min_scans: heuristic-fallback-only minimum consecutive scans for ROI (default 5)
    - sn_threshold: heuristic-fallback-only signal-to-noise threshold (default 2.0)
    - min_peak_width: heuristic-fallback-only minimum peak width in seconds (default 3.0)
    - max_peak_width: heuristic-fallback-only maximum peak width in seconds (default 60.0)

    Outputs (CNN mode):
    - all_peak_table.csv with official columns: mz_mean / rt_min / rt_max (minutes) / per-sample intensity
    - per-sample peak tables (<sample>_peakonly_peaks.csv)
    - peakonly_summary.txt with honest mode/parameter/model status
    (Heuristic mode also emits roi_classifications.csv and all_peaks.csv.)
    """
    )(data_preprocessing_peakonly_tool)

    return [
        'lcms_source_signal_survey',
        'lcms_signal_diagnostics',
        'data_preprocessing_xcms',
        'data_preprocessing_openms',
        'data_preprocessing_mzmine',
        'data_preprocessing_kpic',
        'data_preprocessing_pitracer',
        'data_preprocessing_tracmass',
        'data_preprocessing_peakonly',
    ]


__all__ = [
    'lcms_source_signal_survey_tool',
    'lcms_signal_diagnostics_tool',
    'data_preprocessing_xcms_tool',
    'data_preprocessing_openms_tool',
    'data_preprocessing_mzmine_tool',
    'data_preprocessing_kpic_tool',
    'data_preprocessing_pitracer_tool',
    'data_preprocessing_tracmass_tool',
    'data_preprocessing_peakonly_tool',
    'GRIDMASS_MZ_TOLERANCE',
    'data_preprocessing_mzmine_impl',
    'data_preprocessing_openms_impl',
    'data_preprocessing_kpic_impl',
    'data_preprocessing_peakonly_impl',
    'data_preprocessing_pitracer_impl',
    'data_preprocessing_tracmass_impl',
    'data_preprocessing_xcms_impl',
]
