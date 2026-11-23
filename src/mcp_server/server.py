# ruff: noqa: E501, E402
import csv as _csv
import json as _json
import os
import sys as _sys
from typing import Annotated, Literal

from src.runtime_identity import assert_runtime_unchanged

from pydantic import Field

from mcp.server.fastmcp import FastMCP

def _run_stdio_server():
    import builtins

    assert_runtime_unchanged()
    print_original = builtins.print

    def print_to_stderr(*args, **kwargs):
        kwargs.setdefault("file", _sys.stderr)
        kwargs.setdefault("flush", True)
        print_original(*args, **kwargs)

    builtins.print = print_to_stderr
    try:
        mcp.run(transport="stdio")
    finally:
        builtins.print = print_original
# from src.tools.group_peaks import group_peaks_openms_PeakGroup_impl, group_peaks_xcms_groupChromPeaks_impl
# from src.tools.isotope_annotation import identify_isotopes_openms_IsotopeTools_impl
# from src.tools.mzmine_lcms import mzmine_lcms_datapreprocess_impl
# M15/M16: 软件工具改引独立软件脚本；分子网络 4 工具为本地算法独狼，留在原步骤脚本 step12（D-10 修订）
from src.tools.GNPS import (
    molecular_networking_gnps_impl,
    spectral_annotation_impl,
)
from src.tools.MZmine import (
    GRIDMASS_MZ_TOLERANCE,
    align_features_mzmine_joint_aligner_impl,
    data_preprocessing_mzmine_impl,
    peak_detection_mzmine_adap_impl,
    peak_detection_mzmine_gridmass_impl,
)
from src.tools.OpenMS import (
    convert_raw_to_mzml_OpenMS_FileConverter_impl,
    data_preprocessing_openms_impl,
    feature_detection_openms_featurefinder_impl,
    isotope_analysis_openms_impl,
    peak_group_alignment_openms_impl,
    peak_picking_openms_impl,
)
from src.tools.ProteoWizard import (
    convert_raw_to_mzml_msconvert_impl,
    data_transformation_proteowizard_batch_impl,
    data_transformation_proteowizard_impl,
)
from src.tools.step1_format_conversion import convert_raw_to_mzml_ThermoRawFileParser_impl

# from src.tools.peak_detection import peak_detection_kpic_impl, peak_detection_openms_featurefinder_impl, peak_detection_openms_peakpickerhires_impl, peak_detection_xcms_centwave_impl, peak_detection_peakonly_impl
# from src.tools.align_retention_time import align_retention_time_xcms_loess_impl, align_retention_time_xcms_obiwarp_impl
# from src.tools.missing_peak_filling import fill_missing_peaks_xcms_fillChromPeaks_impl
# from src.tools.filter_redundant_features import filter_redundant_features_camera_impl, filter_redundant_features_mzannotation_impl, filter_redundant_features_ramclustr_impl
from src.tools.step2_peak_detection import (
    data_preprocessing_kpic_impl,
    data_preprocessing_peakonly_impl,
    data_preprocessing_pitracer_impl,
    data_preprocessing_tracmass_impl,
)
from src.tools.step3_redundant_feature_filtering import (
    redundant_feature_filtering_camera_impl,
    redundant_feature_filtering_mzannotation_impl,
    redundant_feature_filtering_pipeline_impl,
    redundant_feature_filtering_ramclust_impl,
)
from src.tools.step4_isotope_identification import (
    isotope_identification_assayr_impl,
    isotope_identification_isoxpress_impl,
    isotope_identification_tarmet_impl,
)
from src.tools.step5_peak_alignment import (
    peak_alignment_dtw_impl,
    peak_alignment_fft_impl,
)
from src.tools.step6_missing_value_imputation import (
    feature_filtering_and_missing_value_imputation_KNN_impl,
    missing_value_imputation_bpca_impl,
    missing_value_imputation_missforest_impl,
)
from src.tools.step7_batch_effect_correction import (
    batch_effect_correction_metabogroups_impl,
    batch_effect_correction_metnormalizer_impl,
    batch_effect_correction_waveica_impl,
)
from src.tools.step8_statistical_analysis import (
    statistical_analysis_dl_impl,
    statistical_analysis_metaboanalyst_impl,
    statistical_analysis_metax_impl,
    statistical_analysis_mixomics_impl,
    statistical_analysis_simca_impl,
    statistical_analysis_sklearn_impl,
)
from src.tools.step9_differential_feature_extraction import extract_differential_features_impl
from src.tools.matrix_normalization import normalize_quantitative_matrix_impl
from src.tools.feature_matrix_preprocessing import preprocess_feature_matrix_impl
from src.tools.step10_library_matching import (
    library_match_blink_impl,
    library_match_cosine_impl,
    library_match_jaccard_impl,
    library_match_ms2deepscore_impl,
    library_match_msbert_impl,
    library_match_spec2vec_impl,
    library_match_spectral_entropy_impl,
)
from src.tools.step11_de_novo_identification import (
    cfm_id_annotation_impl,
    csu_ms2_annotation_impl,
    deepmass_annotation_impl,
    e_sgmn_annotation_impl,
    metdna_annotation_impl,
    neims_annotation_impl,
    sirius_annotation_impl,
)
from src.tools.step12_molecular_networking import (
    molecular_networking_fbmn_impl,
    molecular_networking_molnetenhancer_impl,
    molecular_networking_ms2lda_impl,
)
from src.tools.step13_enrichment_analysis import (
    enrichment_analysis_chemrich_impl,
    enrichment_analysis_gsea_impl,
    enrichment_analysis_metaboanalyst_impl,
    enrichment_analysis_mummichog_impl,
    kegg_compound_enrich_impl,
)
from src.tools.step14_pathway_analysis import (
    pathway_analysis_biocyc_impl,
    pathway_analysis_hmdb_impl,
    pathway_analysis_kegg_impl,
    pathway_analysis_reactome_impl,
)
from src.tools.XCMS import (
    data_preprocessing_xcms_impl,
    peak_alignment_xcms_loess_impl,
    peak_alignment_xcms_loess_peakgroups_impl,
    peak_alignment_xcms_obiwarp_impl,
)

mcp = FastMCP("MOA_tools")


# ═══════════════════════════════════════════════════════════════════════════════
# 工具返回结构化信息收集器
# ═══════════════════════════════════════════════════════════════════════════════


def _format_tool_result(tool_name, output_dirs, extra_metrics=None):
    """
    在工具 _impl 执行完后调用，扫描输出目录并生成结构化 JSON 返回值。

    收集信息包括：
    - 所有生成的文件列表（路径、大小、是否为空）
    - 各类文件数量统计
    - 摘要文件内容解析
    - 关键 CSV 的行数/列数
    - 空文件/缺失文件告警

    Args:
        tool_name: 工具名称
        output_dirs: 输出目录列表（支持多个目录）
        extra_metrics: 额外指标 dict（工具特有的指标）

    Returns:
        JSON 字符串，包含完整的结构化执行结果
    """
    result = {
        "tool": tool_name,
        "success": True,
        "output_dirs": list(output_dirs),
        "files_created": [],
        "total_files": 0,
        "total_size_bytes": 0,
        "file_type_counts": {},
        "csv_summaries": {},
        "summary_contents": {},
        "metrics": extra_metrics or {},
        "warnings": [],
        "errors": [],
    }

    total_size = 0
    ext_counts = {}

    for output_dir in output_dirs:
        if not isinstance(output_dir, str) or not output_dir.strip():
            continue
        if not os.path.isdir(output_dir):
            result["warnings"].append(f"Output directory not found: {output_dir}")
            continue

        from src.measurement_provenance import load_feature_views

        views = load_feature_views(output_dir)
        if views:
            result.setdefault("feature_views", []).extend(views)

        if tool_name.startswith("convert_raw_to_mzml") or tool_name in {
                "data_transformation_proteowizard", "data_transformation_proteowizard_batch"}:
            import gzip
            import xml.etree.ElementTree as ET
            from pathlib import Path
            from plan.inspect_data import acquisition_sample_facts, write_acquisition_samples_csv
            entries = []
            for source in sorted(Path(output_dir).glob("*.mzML*")):
                opener = gzip.open if source.name.casefold().endswith(".gz") else open
                with opener(source, "rb") as stream:
                    timestamp = None
                    for _, element in ET.iterparse(stream, events=("start",)):
                        if element.tag.rsplit("}", 1)[-1] == "run":
                            timestamp = element.get("startTimeStamp")
                            break
                entries.append((str(source), timestamp))
            acquisition = acquisition_sample_facts(entries)
            write_acquisition_samples_csv(output_dir, acquisition.get("samples", []))
            result["metrics"]["acquisition_samples"] = acquisition

        if tool_name in {"data_preprocessing_xcms", "peak_alignment_xcms_obiwarp",
                         "peak_alignment_xcms_loess_peakgroups"}:
            from pathlib import Path
            import pandas as pd

            parameters_path = Path(output_dir) / "group_mass_parameters.csv"
            grouping_path = Path(output_dir) / "feature_group_mass_audit.csv"
            if parameters_path.is_file() and grouping_path.is_file():
                parameters = pd.read_csv(parameters_path).fillna("").to_dict(orient="records")
                groups = pd.read_csv(grouping_path)
                spans = pd.to_numeric(groups["mz_span_ppm_detected"], errors="coerce").dropna()
                result["metrics"]["mass_grouping"] = {
                    "status": "observed", "source": [str(parameters_path), str(grouping_path)],
                    "method": "actual XCMS group parameters and detected peakidx member mass spans",
                    "unit": "Da floor, ppm term and member span ppm",
                    "scope": "all final feature groups before blank filtering; filled peaks excluded",
                    "value": {"parameters": parameters, "groups": len(groups),
                              "member_span_ppm": {"count": len(spans),
                                                  "median": float(spans.median()) if len(spans) else None,
                                                  "max": float(spans.max()) if len(spans) else None}},
                    "reason": "Parameters combine a Da floor and ppm term; neither is a hard member-span bound",
                }

        if tool_name == "data_preprocessing_mzmine":
            from pathlib import Path

            source_audit = Path(output_dir) / "MZ_source_signal_audit.json"
            if source_audit.is_file():
                observation = _json.loads(source_audit.read_text())
                result["metrics"]["source_signal_observation"] = {
                    "status": "observed" if observation.get("status") == "available" else "unavailable",
                    "value": observation, "source": str(source_audit),
                    "method": "bounded actual MS1 source survey independent of retained MZmine features",
                    "unit": "seconds for local FWHM; minutes for requested resolver duration",
                    "scope": "sampled source files/scan seeds and explicit metadata roles",
                    "reason": observation.get("reason", ""),
                }

        for root, dirs, files in os.walk(output_dir):
            dirs[:] = [directory for directory in dirs if directory != "_diagnostic_inputs"]
            for fname in files:
                fpath = os.path.join(root, fname)
                relpath = os.path.relpath(fpath, output_dir)
                try:
                    size = os.path.getsize(fpath)
                except OSError:
                    size = -1

                total_size += max(size, 0)
                ext = os.path.splitext(fname)[1] or "(no ext)"
                ext_counts[ext] = ext_counts.get(ext, 0) + 1

                file_entry = {
                    "path": relpath,
                    "size_bytes": size,
                    "is_empty": size == 0,
                    "directory": output_dir,
                }
                result["files_created"].append(file_entry)

                # — 读取摘要文件 —
                if "summary" in fname.lower() and fname.endswith(".txt"):
                    try:
                        with open(fpath, encoding="utf-8", errors="replace") as sf:
                            result["summary_contents"][relpath] = sf.read()[:3000]
                        from src.tool_quality import read_quality_summary
                        result["metrics"].update(read_quality_summary(fpath))
                    except Exception:
                        pass

                # — 解析关键 CSV —
                if fname.endswith(".csv") and size > 0:
                    try:
                        with open(fpath, encoding="utf-8", errors="replace") as cf:
                            reader = _csv.reader(cf)
                            headers = next(reader, [])
                            rows = sum(1 for _ in reader)
                        result["csv_summaries"][relpath] = {
                            "columns": headers[:30],
                            "column_count": len(headers),
                            "row_count": rows,
                        }
                    except Exception:
                        pass

    result["total_files"] = len(result["files_created"])
    result["total_size_bytes"] = total_size
    result["file_type_counts"] = ext_counts

    # — 告警：空输出 —
    if result["total_files"] == 0:
        result["success"] = False
        result["errors"].append("No output files generated")

    # — 告警：空文件 —
    empty_files = [f["path"] for f in result["files_created"] if f["is_empty"]]
    if empty_files:
        result["warnings"].append(f"Zero-byte files: {empty_files}")

    return _json.dumps(result, ensure_ascii=False, indent=2)


@mcp.tool(
    name="lcms_source_signal_survey",
    description="""[Category: data_preprocessing]
    可选的提峰前真实MS1信号抽样，不需要特征表。按当前mzML实际梯度均匀抽样有限扫描，
    保存实测scan身份/mz/RT并重构有界EIC，按明确metadata角色报告局部半高宽。
    max_features/max_samples/max_seed_scans为调用预算；无角色时诚实标记未知。
    仅提供MS1信号和实测极性证据，不做MS2质量、质量校准、完整峰提取或自动调参。
    seed表是内部诊断输入，不能作为对齐丰度矩阵或统计输入。FWHM不等于完整resolver峰持续时间。""",
)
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


@mcp.tool(
    name="lcms_signal_diagnostics",
    description="""[Category: data_preprocessing]
    有界真实MS1色谱证据：读取当前mzML及明确特征表，导出源scan EIC、局部半高宽、
    采集/角色抽样与不可评价原因。不做峰提取、不输出新统计矩阵、不自动调参。
    feature_table是本次有m/z和RT的特征CSV或其唯一生产目录，RT转换为秒。
    max_features/max_samples是任务预算配置。实质方法不确定性可以触发此诊断。""",
)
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



# # ============================= MZmine LC-MS 非靶向代谢组全流程 =============================
# @mcp.tool(
#     name="mzmine_lcms_datapreprocess",
#     description="""
#     MZmine LC-MS 非靶向代谢组数据预处理流程: mzML原始数据 → 峰检测 → 冗余过滤 → 保留时间对齐 → 同位素注释 → 谱峰对齐 → 缺失峰填充

#     适用于 LC-MS，不适用于 GC-MS

#     输出：可直接用于多元统计、差异分析的完整定量峰表
#     """
# )
# async def mzmine_lcms_datapreprocess_tool(
#     input_dir: str,
#     output_dir: str,
#     file_pattern: str = "*.mzML",
#     mz_tolerance: float = 0.01,
#     rt_tolerance: float = 0.2,
#     min_intensity: float = 1000.0,
#     sn_threshold: float = 3.0,
#     min_matched_samples: int = 2,
#     min_peak_width: float = 0.05,
#     max_peak_width: float = 2.0
# ):
#     mzmine_lcms_datapreprocess_impl(
#         input_dir=input_dir,
#         output_dir=output_dir,
#         file_pattern=file_pattern,
#         mz_tolerance=mz_tolerance,
#         rt_tolerance=rt_tolerance,
#         min_intensity=min_intensity,
#         sn_threshold=sn_threshold,
#         min_matched_samples=min_matched_samples,
#         min_peak_width=min_peak_width,
#         max_peak_width=max_peak_width
#     )
#     return f"已使用 MZmine 完成非靶向代谢组 LC-MS 数据预处理，输入目录: {input_dir}, 输出目录: {output_dir}"



# ============================= 数据转换 =============================
# ThermoRawFileParser
@mcp.tool(
    name="convert_raw_to_mzml_ThermoRawFileParser",
    description="""
    基于 ThermoRawFileParser，将质谱仪的 .raw 格式文件批量转换为 .mzml 格式文件，是 Thermo 专用的转换工具。

    此工具适用于：
    - 转换 Thermo 质谱仪的 .raw 文件
    - 进行质谱数据预处理

    参数：
    - input_dir: 输入目录，包含 .raw 文件
    - output_dir: 输出目录，保存转换后的 .mzML 文件

    此工具执行结果：
    - 转换得到的 .mzML 文件保存在指定输出目录
    """,
)
async def convert_raw_to_mzml_ThermoRawFileParser_tool(input_dir: str, output_dir: str):
    convert_raw_to_mzml_ThermoRawFileParser_impl(input_dir, output_dir)
    return _format_tool_result("convert_raw_to_mzml_ThermoRawFileParser", [output_dir])


# msconvert
@mcp.tool(
    name="convert_raw_to_mzml_msconvert",
    description="""[Category: data_conversion]
    基于 ProteoWizard 的 msconvert，将质谱仪的 .raw 格式文件批量转换为 .mzml 格式文件，支持峰拾取功能，适用于多种厂商的质谱数据转换。

    此工具适用于：
    - 转换质谱仪的 .raw 文件（不限于 Thermo）
    - 进行质谱数据预处理（如峰拾取）

    参数：
    - input_dir: 输入目录，包含 .raw 文件
    - output_dir: 输出目录，保存转换后的 .mzML 文件

    此工具执行结果：
    - 转换得到的 .mzML 文件保存在指定输出目录
    """
)
async def convert_raw_to_mzml_msconvert_tool(input_dir: str, output_dir: str):
    convert_raw_to_mzml_msconvert_impl(input_dir, output_dir)
    return _format_tool_result("convert_raw_to_mzml_msconvert", [output_dir])


# OpenMS FileConverter
@mcp.tool(
    name="convert_raw_to_mzml_OpenMS_FileConverter",
    description="""
    基于 OpenMS 的 FileConverter，将 input_dir 下所有指定格式文件批量互转（mzML/mzXML/mgf）。

    此工具适用于：
    - 进行质谱数据预处理
    - mzML/mzXML/mgf 数据格式的批量互转

    参数：
    - input_dir: 输入目录，包含待转换文件
    - output_dir: 输出目录，保存转换后文件（文件名与输入一致，仅扩展名不同）
    - input_format: 输入文件扩展名，如 ".mzML"（默认）
    - output_format: 输出格式（不含点号），如 "mzXML"（默认）、"mzML"、"mgf"
    - threads: 并行线程数（默认 4）
    - mgf_compact: 输出 mgf 时用紧凑格式（默认 False）
    - openms_path: OpenMS 可执行文件目录，留空则从系统 PATH 查找

    此工具执行结果：
    - 转换得到的文件保存在指定输出目录
    - 空输入、转换失败、空输出或已知 mzXML 扫描数异常会直接返回错误，不会报告为成功
    """
)
async def convert_raw_to_mzml_OpenMS_FileConverter_tool(
    input_dir: str,
    output_dir: str,
    input_format: str = ".mzML",
    output_format: str = "mzXML",
    threads: int = 4,
    mgf_compact: bool = False,
    openms_path: str = "",
):
    convert_raw_to_mzml_OpenMS_FileConverter_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        input_format=input_format,
        output_format=output_format,
        threads=threads,
        mgf_compact=mgf_compact,
        openms_path=openms_path,
    )
    return _format_tool_result("convert_raw_to_mzml_OpenMS_FileConverter", [output_dir])



# # ============================= 峰检测 =============================
# # xcms-CentWave
# @mcp.tool(
#     name="peak_detection_xcms_centwave",
#     description="""
#     基于 xcms-CentWave 对 LC-MS 代谢组学数据进行峰检测（peak picking）。

#     此工具适用于：
#     - 分析 mzML 文件
#     - 进行质谱数据预处理
#     - 提取色谱峰（feature detection）

#     特点：
#     - 峰检测时自动完成解卷积

#     参数：
#     - input_dir: 输入目录，包含 mzML 文件
#     - output_dir: 输出目录，保存峰检测结果
#     - file_pattern: mzML 文件的匹配模式，默认为 "*.mzML"
#     - peakwidth_min: 峰宽的最小值，默认为 5
#     - peakwidth_max: 峰宽的最大值，默认为 30
#     - snthresh: 信噪比阈值，默认为 10
#     - ppm: 质量精度，默认为 10
#     - prefilter_n: 预过滤的最小峰数，默认为 3
#     - prefilter_intensity: 预过滤的最小强度，默认为 1000

#     此工具执行结果：
#     - .rds: xcms-CentWave 完整结果对象，可用于下游分析
#     - .csv: 通用峰表，可用于解卷积/下游分析
#     """
# )
# async def peak_detection_xcms_centwave_tool(input_dir: str, output_dir: str, file_pattern: str, peakwidth_min: int, peakwidth_max: int, snthresh: int, ppm: int, prefilter_n: int, prefilter_intensity: int):
#     peak_detection_xcms_centwave_impl(input_dir, output_dir, file_pattern, peakwidth_min, peakwidth_max, snthresh, ppm, prefilter_n, prefilter_intensity)
#     return f"已使用 xcms-CentWave 完成峰检测，输入目录: {input_dir}, 输出目录: {output_dir}"


# # OpenMS-PeakPickerHiRes
# @mcp.tool(
#     name="peak_detection_openms_peakpickerhires",
#     description="""
#     基于 OpenMS-PeakPickerHiRes 对 LC-MS/GC-MS 代谢组学数据进行高精度峰检测。

#     工具特点：
#     - 高精度、高稳定性
#     - 适合 Orbitrap / QE 等高分辨质谱
#     - 输出标准 CSV 峰表

#     参数：
#     - input_dir: 输入目录，包含 mzML 文件
#     - output_dir: 输出目录
#     - file_pattern: 文件匹配模式，默认 *.mzML
#     - peak_width: 预期峰宽度（分钟），默认 0.15
#     - snr_threshold: 信噪比阈值，默认 3.0
#     - mz_tol_ppm: 质量容差，默认 10 ppm
#     - intensity_threshold: 最小强度阈值，默认 1000

#     输出：
#     - CSV 标准峰表
#     - .featureXML OpenMS 峰对象，包含完整峰信息，可用于下游分析
#     """
# )
# async def peak_detection_openms_peakpickerhires_tool(
#     input_dir: str,
#     output_dir: str,
#     file_pattern: str = "*.mzML",
#     peak_width: float = 0.15,
#     snr_threshold: float = 3.0,
#     mz_tol_ppm: float = 10.0,
#     intensity_threshold: float = 1000.0
# ):
#     peak_detection_openms_peakpickerhires_impl(
#         input_dir=input_dir,
#         output_dir=output_dir,
#         file_pattern=file_pattern,
#         peak_width=peak_width,
#         snr_threshold=snr_threshold,
#         mz_tol_ppm=mz_tol_ppm,
#         intensity_threshold=intensity_threshold
#     )
#     return f"已使用 OpenMS-PeakPickerHiRes 完成峰检测，输入目录: {input_dir}, 输出目录: {output_dir}"


# # OpenMS-FeatureFinderMetabo
# @mcp.tool(
#     name="peak_detection_openms_featurefinder",
#     description="""
#     基于 OpenMS-FeatureFinderMetabo 对 LC-MS 代谢组学非靶向数据进行峰检测。

#     特点：
#     - OpenMS 官方专为代谢组学设计的核心峰检测算法
#     - 自动过滤同位素、加合物、噪声
#     - 高稳定性、高重复性
#     - 适合高分辨质谱（Orbitrap、QE、Fusion）

#     参数：
#     - input_dir: 输入目录，包含 mzML 文件
#     - output_dir: 输出目录
#     - file_pattern: mzML 文件匹配模式，默认 "*.mzML"
#     - mass_error: 质量偏差（ppm），默认 10.0
#     - intensity_threshold: 最小强度阈值，默认 1000.0
#     - min_peak_width: 最小峰宽度（分钟），默认 0.05
#     - max_peak_width: 最大峰宽度（分钟），默认 0.5
#     - snr_threshold: 信噪比阈值，默认 3.0

#     输出：
#     - CSV 标准代谢组学峰表（m/z、RT、强度、峰面积、SNR）
#     - .featureXML OpenMS 峰对象，包含完整峰信息，可用于下游分析
#     """
# )
# async def peak_detection_openms_featurefinder_tool(
#     input_dir: str,
#     output_dir: str,
#     file_pattern: str = "*.mzML",
#     mass_error: float = 10.0,
#     intensity_threshold: float = 1000.0,
#     min_peak_width: float = 0.05,
#     max_peak_width: float = 0.5,
#     snr_threshold: float = 3.0
# ):
#     peak_detection_openms_featurefinder_impl(
#         input_dir=input_dir,
#         output_dir=output_dir,
#         file_pattern=file_pattern,
#         mass_error=mass_error,
#         intensity_threshold=intensity_threshold,
#         min_peak_width=min_peak_width,
#         max_peak_width=max_peak_width,
#         snr_threshold=snr_threshold
#     )
#     return f"已使用 OpenMS-FeatureFinderMetabo 完成代谢组学峰检测，输入目录: {input_dir}, 输出目录: {output_dir}"


# # KPIC
# @mcp.tool(
#     name="peak_detection_kpic",
#     description="""
#     基于 KPIC（Kernel-based Peak Identification）对 LC-MS 代谢组学数据进行峰检测。

#     特点：
#     - 基于核函数拟合，对噪声、基质效应更稳健
#     - 适合复杂基质、峰形较差、低信噪比数据
#     - 与 XCMS 对象兼容，可后续对齐/分组

#     适用：
#     - LC-MS 非靶向代谢组学
#     - 复杂基质（血清、植物、微生物样本）

#     参数：
#     - input_dir: 输入目录，包含 mzML 文件
#     - output_dir: 输出目录
#     - file_pattern: mzML 文件匹配模式，默认 "*.mzML"
#     - ppm: 质量偏差，默认 10.0
#     - peak_width: 预期峰宽（秒/点数），默认 10.0
#     - sn_thresh: 信噪比阈值，默认 3.0
#     - min_intensity: 最小强度阈值，默认 1000.0

#     输出：
#     - .rds: KPIC 完整结果对象
#     - .csv: 通用峰表，可用于解卷积/下游分析
#     """
# )
# async def peak_detection_kpic_tool(
#     input_dir: str,
#     output_dir: str,
#     file_pattern: str = "*.mzML",
#     ppm: float = 10.0,
#     peak_width: float = 10.0,
#     sn_thresh: float = 3.0,
#     min_intensity: float = 1000.0
# ):
#     peak_detection_kpic_impl(
#         input_dir=input_dir,
#         output_dir=output_dir,
#         file_pattern=file_pattern,
#         ppm=ppm,
#         peak_width=peak_width,
#         sn_thresh=sn_thresh,
#         min_intensity=min_intensity
#     )
#     return f"已使用 KPIC 完成峰检测，结果保存为 .rds + .csv，输入目录: {input_dir}, 输出目录: {output_dir}"


# # peakonly
# @mcp.tool(
#     name="peak_detection_peakonly",
#     description="""
#     基于 peakonly 对 LC-MS 代谢组学数据进行峰检测（peak picking）。

#     此工具适用于：
#     - 分析 mzML 文件
#     - 进行质谱数据预处理
#     - 提取色谱峰（feature detection）

#     参数：
#     - input_dir: 输入目录，包含 mzML 文件，文件应包含质心化的 MS1 数据
#     - output_dir: 输出目录，保存峰检测结果
#     - file_pattern: mzML 文件的匹配模式，默认为 "*.mzML"
#     - model_dir: peakonly 模型文件所在目录，默认为 "workspace/models/

#     此工具执行结果：
#     - .csv: 通用峰表，可用于解卷积/下游分析
#     """
# )
# async def peak_detection_peakonly_tool(input_dir: str, output_dir: str, file_pattern: str = "*.mzML", model_dir: str = "workspace/models/"):
#     peak_detection_peakonly_impl(input_dir, output_dir, file_pattern, model_dir)
#     return f"已使用 peakonly 完成峰检测，输入目录: {input_dir}, 输出目录: {output_dir}"



# # ============================= 峰解卷积 =============================



# # ============================= 过滤冗余特征 =============================
# # CAMERA
# @mcp.tool(
#     name="filter_redundant_features_camera",
#     description="""
#     使用 CAMERA 进行冗余特征过滤。

#     工具特点：
#     - 自动识别输入格式：XCMS的.rds格式，OpenMS的.featureXML格式，.csv通用峰表格式
#     - 基于同位素、加合物、碎片的特征关系进行过滤，去除冗余特征

#     参数：
#     - input_rds: 输入的 RDS 文件，包含 XCMS 处理后的色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存过滤后的结果

#     输出：
#     - 过滤后的 RDS 文件，包含去除冗余特征后的色谱峰数据
#     """
# )
# async def filter_redundant_features_camera_tool(
#     input_file: str,
#     output_rds: str
# ):
#     filter_redundant_features_camera_impl(input_file, output_rds)
#     return f"已使用 CAMERA 完成冗余特征过滤，输入文件: {input_file}, 输出文件: {output_rds}"


# # RAMClustR
# @mcp.tool(
#     name="filter_redundant_features_ramclustr",
#     description="""
#     使用 RAMClustR 进行冗余特征过滤。

#     工具特点：
#     - RAMClustR 基于谱图相关性 + RT 进行特征聚类，去除同位素/加合物/碎片冗余
#     - 自动识别输入格式：XCMS的.rds格式，OpenMS的.featureXML格式，.csv通用峰表格式

#     参数：
#     - input_rds: 输入的 .rds/.featureXML/.csv 文件，包含色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存过滤后的结果

#     输出：
#     - 过滤后的 RDS 文件，包含去除冗余特征后的色谱峰数据
#     """
# )
# async def filter_redundant_features_ramclustr_tool(
#     input_rds: str,
#     output_rds: str
# ):
#     filter_redundant_features_ramclustr_impl(input_rds, output_rds)
#     return f"已使用 RAMClustR 完成冗余特征过滤，输入文件: {input_rds}, 输出文件: {output_rds}"


# # mzAnnotation
# @mcp.tool(
#     name="filter_redundant_features_mzannotation",
#     description="""
#     使用 mzAnnotation 进行冗余特征过滤。

#     工具特点：
#     - 自动识别输入格式：XCMS的.rds格式，OpenMS的.featureXML格式，.csv通用峰表格式

#     参数：
#     - input_rds: 输入的 .rds/.featureXML/.csv 文件，包含色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存过滤后的结果

#     输出：
#     - 过滤后的 RDS 文件，包含去除冗余特征后的色谱峰数据
#     """
# )
# async def filter_redundant_features_mzannotation_tool(
#     input_rds: str,
#     output_rds: str
# ):
#     filter_redundant_features_mzannotation_impl(input_rds, output_rds)
#     return f"已使用 mzAnnotation 完成冗余特征过滤，输入文件: {input_rds}, 输出文件: {output_rds}"



# ============================= 同位素识别 =============================
# OpenMS-IsotopeTools
@mcp.tool(
    name="isotope_analysis_openms",
    description="""
    使用 OpenMS MetaboliteAdductDecharger 对已完成特征检测的 LC-MS 数据进行电荷去卷积与加合物聚类。

    处理流程：
    1. MetaboliteAdductDecharger（内置 MetaboliteFeatureDeconvolution 算法）— 估计每个特征的电荷状态并识别加合物
    2. TextExporter — 将去卷积后的 featureXML 导出为 OpenMS 官方多段 CSV 格式

    适用场景：
    - 对已完成特征检测（如 FeatureFinderMetabo）的 featureXML 文件进行电荷/加合物去卷积
    - 估计特征电荷状态并将可能的加合物/电荷变体聚类为中性代谢物实体
    - 非靶向代谢组学流程中，特征检测之后、峰组对齐之前的去电荷步骤
    - 为后续统计分析和代谢物鉴定提供电荷及加合物聚类结果

    局限：
    - 不做元素组成推断（如 C/H/N/O 原子数估算），也不是独立的同位素标记鉴定工具
    - 不区分同分异构体，仅依赖 m/z 和 RT 二维信息
    - 需要输入文件已完成特征检测（featureXML 格式），不接受原始 mzML

    参数：
    - input_dir (str): 包含 featureXML 文件的输入目录
    - output_dir (str): 输出目录，所有结果文件将写入此目录
    - file_pattern (str, 默认 "*.featureXML"): 用于匹配输入文件的 glob 模式
    - max_charge (int, 默认 3): 最大电荷数，影响电荷状态估计范围
    - openms_path (str, 默认 ""): OpenMS 可执行文件所在目录路径，留空则使用系统 PATH

    输出文件：
    - *_charged.featureXML: 带电荷状态信息（charge）的特征文件，可直接用于下游 OpenMS 工具
    - *_isotope_annotated.csv: TextExporter 导出的带电荷/特征信息表；其为 OpenMS 官方多段 CSV，不保证包含 isotope_group 列

    工作流位置：
    特征检测 → 【此工具：同位素分析】 → 峰组对齐
    """
)
async def isotope_analysis_openms_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.featureXML",
    max_charge: int = 3,
    openms_path: str = "",
):
    isotope_analysis_openms_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        max_charge=max_charge,
        openms_path=openms_path,
    )
    return _format_tool_result("isotope_analysis_openms", [output_dir])



# # ============================= 保留时间对齐 =============================
# # XCMS-Obiwarp
# @mcp.tool(
#     name="align_retention_time_xcms_obiwarp",
#     description="""
#     基于 XCMS 的 Obiwarp 方法进行保留时间（RT）对齐。

#     此工具适用于：
#     - 对 LC-MS 代谢组学数据进行保留时间对齐
#     - 解决不同样本之间的保留时间差异问题

#     参数：
#     - input_rds: 输入的 RDS 文件，包含需要对齐的色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存对齐后的结果

#     此工具执行结果：
#     - 对齐后的 RDS 文件，包含调整保留时间后的色谱峰数据
#     """
# )
# async def align_retention_time_xcms_obiwarp_tool(input_rds: str, output_rds: str):
#     align_retention_time_xcms_obiwarp_impl(input_rds, output_rds)
#     return f"已使用 XCMS_Obiwarp 完成保留时间（RT）对齐，输入文件: {input_rds}, 输出文件: {output_rds}"


# # XCMS-LOESS
# @mcp.tool(
#     name="align_retention_time_xcms_loess",
#     description="""
#     基于 XCMS 的 LOESS 方法进行保留时间（RT）对齐。

#     此工具适用于：
#     - 对 LC-MS 代谢组学数据进行保留时间校正
#     - 使用 LOESS 校正方法调整样本间的保留时间差异

#     参数：
#     - input_rds: 输入的 RDS 文件，包含需要校正的色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存校正后的结果

#     此工具执行结果：
#     - 校正后的 RDS 文件，包含调整保留时间后的色谱峰数据
#     """
# )
# async def align_retention_time_xcms_loess_tool(input_rds: str, output_rds: str):
#     align_retention_time_xcms_loess_impl(input_rds, output_rds)
#     return f"已使用 XCMS_LOESS 完成保留时间校正，输入文件: {input_rds}, 输出文件: {output_rds}"



# # ============================= 峰分组（谱峰对齐） =============================
# # XCMS-groupChromPeaks
# @mcp.tool(
#     name="group_peaks_xcms_groupChromPeaks",
#     description="""
#     基于 XCMS 的峰密度分组方法进行特征分组。

#     此工具适用于：
#     - 根据色谱峰的密度进行特征分组
#     - 对于具有多样本的 LC-MS 数据，进行相似特征的合并

#     参数：
#     - input_rds: 输入的 RDS 文件，包含已检测到的色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存分组后的结果
#     - groups: 样本组的定义（如果为空，将默认分为一组）
#     - bw: 带宽，默认值为 30
#     - min_fraction: 每个分组中需要至少的最小样本比例，默认值为 0.5
#     - min_samples: 每个分组中最少需要的样本数，默认值为 1

#     此工具执行结果：
#     - 分组后的 RDS 文件，包含分组信息的色谱峰数据
#     """
# )
# async def group_peaks_xcms_groupChromPeaks_tool(
#     input_rds: str,
#     output_rds: str,
#     bw: int,
#     min_fraction: float,
#     min_samples: int,
#     groups: list = None
# ):
#     group_peaks_xcms_groupChromPeaks_impl(input_rds, output_rds, groups, bw, min_fraction, min_samples)
#     return f"已使用 XCMS_groupChromPeaks 完成峰分组，输入文件: {input_rds}, 输出文件: {output_rds}"


# # OpenMS-PeakGroup
# @mcp.tool(
#     name="group_peaks_openms_PeakGroup",
#     description="""
#     基于 OpenMS-PeakGroupFinder 进行多样品谱峰分组与保留时间对齐。

#     此工具适用于：
#     - 对已完成同位素注释的 LC-MS 特征进行跨样本峰对齐
#     - 解决不同样本间 m/z 和保留时间漂移导致的峰不匹配问题

#     参数：
#     - input_rds: 输入的 RDS 文件（已完成同位素注释）
#     - output_rds: 输出的 RDS 文件，保存谱峰对齐结果

#     此工具执行结果：
#     - 新增 peak_group（峰组ID）、aligned_rt（对齐后保留时间）列
#     - 同一物质在不同样本中归属为同一组，实现标准化对齐
#     """
# )
# async def group_peaks_openms_PeakGroup_tool(input_rds: str, output_rds: str):
#     group_peaks_openms_PeakGroup_impl(input_rds, output_rds)
#     return f"已使用 OpenMS_PeakGroup 完成谱峰分组与保留时间对齐，输入文件: {input_rds}, 输出文件: {output_rds}"



# # ============================= 缺失峰填充 =============================
# # XCMS-fillChromPeaks
# @mcp.tool(
#     name="fill_missing_peaks_xcms_fillChromPeaks",
#     description="""
#     基于 XCMS 填补缺失的色谱峰数据。

#     此工具适用于：
#     - 填补因噪声或分辨率问题缺失的色谱峰
#     - 基于已知的保留时间和质量信息，填补缺失的数据

#     参数：
#     - input_rds: 输入的 RDS 文件，包含检测到的色谱峰数据
#     - output_rds: 输出的 RDS 文件，保存填补后的结果
#     - expand_rt: 允许扩展的保留时间窗口，默认为 0.0
#     - expand_mz: 允许扩展的质量窗口，默认为 0.0

#     此工具执行结果：
#     - 填补后的 RDS 文件，包含原有色谱峰数据以及填补的色谱峰数据
#     """
# )
# async def fill_missing_peaks_xcms_fillChromPeaks_tool(
#     input_rds: str,
#     output_rds: str,
#     expand_rt: float = 0.0,
#     expand_mz: float = 0.0
# ):
#     fill_missing_peaks_xcms_fillChromPeaks_impl(input_rds, output_rds, expand_rt, expand_mz)
#     return f"已使用 XCMS_fillChromPeaks 完成缺失峰填补，输入文件: {input_rds}, 输出文件: {output_rds}"



# # ============================= 库匹配定性 =============================
# # Cosine
# @mcp.tool(
#     name="library_match_cosine",
#     description="""
#     使用 Cosine（余弦相似度）对两个向量进行相似度计算，适用于谱图向量化后的库匹配定性任务。

#     此工具适用于：
#     - 计算查询谱图向量与参考谱图向量之间的相似度
#     - 作为库匹配定性的基础评分函数

#     参数：
#     - query_vector: 查询向量（数值列表）
#     - reference_vector: 参考向量（数值列表）

#     此工具执行结果：
#     - 返回两个向量的余弦相似度分数（范围 [-1, 1]）
#     """
# )
# async def library_match_cosine_tool(
#     query_vector: list[float],
#     reference_vector: list[float]
# ):
#     score = library_match_cosine_impl(query_vector, reference_vector)
#     return f"已完成 Cosine 相似度计算，score={score:.6f}"


# # Jaccard
# @mcp.tool(
#     name="library_match_jaccard",
#     description="""
#     使用 Jaccard 相似度对两个向量进行相似度计算，适用于基于“特征是否出现”的库匹配定性任务。

#     此工具适用于：
#     - 计算查询向量与参考向量的特征重叠程度
#     - 作为二值化特征匹配的基础评分函数

#     参数：
#     - query_vector: 查询向量（数值列表，非零表示该特征出现）
#     - reference_vector: 参考向量（数值列表，非零表示该特征出现）

#     此工具执行结果：
#     - 返回两个向量的 Jaccard 相似度分数（范围 [0, 1]）
#     """
# )
# async def library_match_jaccard_tool(
#     query_vector: list[float],
#     reference_vector: list[float]
# ):
#     score = library_match_jaccard_impl(query_vector, reference_vector)
#     return f"已完成 Jaccard 相似度计算，score={score:.6f}"


# # Spectral entropy
# @mcp.tool(
#     name="library_match_spectral_entropy",
#     description="""
#     使用 Spectral entropy 相似度对两个谱图向量进行匹配，适用于质谱库匹配定性任务。

#     此工具适用于：
#     - 计算查询谱图与参考谱图的谱熵相似度
#     - 作为谱图分布相似性的评分函数

#     参数：
#     - query_vector: 查询向量（数值列表，建议为非负强度）
#     - reference_vector: 参考向量（数值列表，建议为非负强度）

#     此工具执行结果：
#     - 返回两个向量的 Spectral entropy 相似度分数（范围 [0, 1]）
#     """
# )
# async def library_match_spectral_entropy_tool(
#     query_vector: list[float],
#     reference_vector: list[float]
# ):
#     score = library_match_spectral_entropy_impl(query_vector, reference_vector)
#     return f"已完成 Spectral entropy 相似度计算，score={score:.6f}"


# # Spec2Vec
# @mcp.tool(
#     name="library_match_spec2vec",
#     description="""
#     使用 Spec2Vec 嵌入向量进行库匹配定性评分。

#     此工具适用于：
#     - 计算查询谱图与参考谱图的 Spec2Vec 嵌入相似度
#     - 作为深度表示学习驱动的库匹配评分函数

#     参数：
#     - query_embedding: 查询谱图的 Spec2Vec 嵌入向量
#     - reference_embedding: 参考谱图的 Spec2Vec 嵌入向量

#     此工具执行结果：
#     - 返回两个嵌入向量的相似度分数（Cosine）
#     """
# )
# async def library_match_spec2vec_tool(
#     query_embedding: list[float],
#     reference_embedding: list[float]
# ):
#     score = library_match_spec2vec_impl(query_embedding, reference_embedding)
#     return f"已完成 Spec2Vec 相似度计算，score={score:.6f}"


# # MS2DeepScore
# @mcp.tool(
#     name="library_match_ms2deepscore",
#     description="""
#     使用 MS2DeepScore 嵌入向量进行库匹配定性评分。

#     此工具适用于：
#     - 计算查询谱图与参考谱图的 MS2DeepScore 嵌入相似度
#     - 作为深度学习驱动的库匹配评分函数

#     参数：
#     - query_embedding: 查询谱图的 MS2DeepScore 嵌入向量
#     - reference_embedding: 参考谱图的 MS2DeepScore 嵌入向量

#     此工具执行结果：
#     - 返回两个嵌入向量的相似度分数（Cosine）
#     """
# )
# async def library_match_ms2deepscore_tool(
#     query_embedding: list[float],
#     reference_embedding: list[float]
# ):
#     score = library_match_ms2deepscore_impl(query_embedding, reference_embedding)
#     return f"已完成 MS2DeepScore 相似度计算，score={score:.6f}"


# # BLINK
# @mcp.tool(
#     name="library_match_blink",
#     description="""
#     使用 BLINK 风格快速匹配计算两条谱图的相似度。

#     此工具适用于：
#     - 在给定 m/z 容差下进行谱峰快速匹配
#     - 对查询谱图与参考谱图进行快速库匹配打分

#     参数：
#     - query_mz: 查询谱图 m/z 列表
#     - query_intensity: 查询谱图强度列表
#     - reference_mz: 参考谱图 m/z 列表
#     - reference_intensity: 参考谱图强度列表
#     - mz_tolerance: 峰匹配容差（默认 0.01）

#     此工具执行结果：
#     - 返回 BLINK 风格相似度分数（范围 [0, 1]）
#     """
# )
# async def library_match_blink_tool(
#     query_mz: list[float],
#     query_intensity: list[float],
#     reference_mz: list[float],
#     reference_intensity: list[float],
#     mz_tolerance: float = 0.01
# ):
#     score = library_match_blink_impl(query_mz, query_intensity, reference_mz, reference_intensity, mz_tolerance)
#     return f"已完成 BLINK 相似度计算，score={score:.6f}"


# # MS-BERT
# @mcp.tool(
#     name="library_match_msbert",
#     description="""
#     使用 MS-BERT 嵌入向量进行库匹配定性评分。

#     此工具适用于：
#     - 计算查询谱图与参考谱图的 MS-BERT 嵌入相似度
#     - 作为 BERT 表示学习驱动的库匹配评分函数

#     参数：
#     - query_embedding: 查询谱图的 MS-BERT 嵌入向量
#     - reference_embedding: 参考谱图的 MS-BERT 嵌入向量

#     此工具执行结果：
#     - 返回两个嵌入向量的相似度分数（Cosine）
#     """
# )
# async def library_match_msbert_tool(
#     query_embedding: list[float],
#     reference_embedding: list[float]
# ):
#     score = library_match_msbert_impl(query_embedding, reference_embedding)
#     return f"已完成 MS-BERT 相似度计算，score={score:.6f}"




# ======================================================================================================================================



# ============================= xcms: data preprocessing =============================
@mcp.tool(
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
)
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



# ============================= feature filtering + KNN imputation =============================
@mcp.tool(
    name="feature_filtering_and_missing_value_imputation_knn",
    description="""[Category: missing_value_imputation]
    This tool performs feature-level filtering and KNN-based missing value imputation on metabolomics feature tables.

    Method controls: presence_filter/intensity_filter/background_ratio_filter/impute_missing can
    be disabled independently. Standard mode can explicitly subtract a selected constant
    background_subtract (None default), with independent negative_to_zero/drop_all_zero_features;
    missing values remain missing, and this is distinct from blank-ratio exclusion and QC drift correction.
    Explicit preprocessing_mode="fixed_background_qc" performs fixed
    background subtraction, negative clipping, all-zero and QC-zero-ratio filtering; requires all
    four standard switches=False, does not impute, and writes feature_table_lcms_preprocessed.csv.
    missing_value_policy=error by default; fixed_background_qc may explicitly encode only missing
    cells carrying MZmine feature_state=UNKNOWN as zero using mzmine_not_detected_zero, with a cell audit.
    all_na_policy defaults to error; keep retains missing columns, zero is explicit and audited.

    Steps (standard mode):
    1. Filter features based on presence ratio across samples
    2. Filter low-intensity features
    3. Apply KNN imputation to fill missing values
    Always exclude features with no biological observations even when optional filters are disabled.
    KNN uses sample-by-feature orientation; existing observations remain unchanged.

    Input (auto-detected in order):
    - Reads file: {input_dir}/ramclust_compound_intensities.csv (preferred — output from Stage 3 redundant feature filtering, columns: compound, sample1, sample2, ...)
    - Falls back to: {input_dir}/feature_table.csv (output from data_preprocessing_xcms step, columns: feature_id, mz, rt_med, sample1, sample2, ...)

    Parameters:
    - input_dir: directory containing the input feature table CSV (must contain ramclust_compound_intensities.csv or feature_table.csv)
    - output_dir: directory to save the filtered + imputed feature table and summary
    - min_presence: minimum fraction of non-missing values per feature (default 0.8, "80% rule")
    - min_intensity: minimum mean integrated peak area threshold (default 1000.0; 0 disables)
    - n_neighbors: number of neighbors for KNN imputation (default 5)
    - auto_neighbors: optionally select 1..min(10,n_samples-1) by current-data masked-cell validation; no group labels or paper results used (default False)
    - neighbor_scope: all_nonblank (compatible default, QC may donate) or sample_only (explicit metadata biological donors; retained QC can be transformed)
    - presence_scope: all_samples (compatible default across biological samples) or any_group (at least one original metadata Group meets min_presence; preserves possible group-specific signals)
    - qc_rsd_max / qc_detection_min: optional explicit filters on observed QC before imputation; RSD uses a ratio (0.3 means 30%), detection a fraction; no default cutoff, require at least two metadata QC samples

    Output files (written to output_dir):
    - feature_table_filtered_imputed.csv — filtered and KNN-imputed feature table
    - feature_filtering_and_missing_value_imputation_summary.txt — filtering statistics
    """
)
async def feature_filtering_and_missing_value_imputation_knn_tool(
    input_dir: str,
    output_dir: str,
    min_presence: float = 0.8,
    min_intensity: float = 1000.0,
    n_neighbors: int = 5,
    metadata_csv: str | None = None,
    blank_ratio_threshold: float = 2.0,
    presence_filter: bool = True,
    intensity_filter: bool = True,
    background_ratio_filter: bool = True,
    impute_missing: bool = True,
    all_na_policy: str = "error",
    sample_column: str | None = None,
    role_column: str | None = None,
    preprocessing_mode: str = "standard",
    auto_neighbors: bool = False,
    neighbor_scope: str = "all_nonblank",
    presence_scope: str = "all_samples",
    qc_rsd_max: float | None = None,
    qc_detection_min: float | None = None,
    background_subtract: Annotated[float, Field(strict=True, ge=0, description="Explicit nonnegative intensity constant c, computes x-c; pass the magnitude rather than a signed increment; negative values are invalid, zero does not estimate background; null means no subtraction")] | None = None,
    negative_to_zero: bool = True,
    drop_all_zero_features: bool = True,
    qc_zero_ratio_max: float = 0.1,
    missing_value_policy: str = "error",
    presence_basis: str = "legacy_finite",
    qc_measurement_basis: str = "legacy_finite",
):
    feature_filtering_and_missing_value_imputation_KNN_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        min_presence=min_presence,
        min_intensity=min_intensity,
        n_neighbors=n_neighbors,
        metadata_csv=metadata_csv,
        blank_ratio_threshold=blank_ratio_threshold,
        presence_filter=presence_filter, intensity_filter=intensity_filter,
        background_ratio_filter=background_ratio_filter, impute_missing=impute_missing,
        all_na_policy=all_na_policy, sample_column=sample_column, role_column=role_column,
        preprocessing_mode=preprocessing_mode, background_subtract=background_subtract,
        auto_neighbors=auto_neighbors,
        neighbor_scope=neighbor_scope, presence_scope=presence_scope,
        qc_rsd_max=qc_rsd_max, qc_detection_min=qc_detection_min,
        negative_to_zero=negative_to_zero, drop_all_zero_features=drop_all_zero_features,
        qc_zero_ratio_max=qc_zero_ratio_max, missing_value_policy=missing_value_policy,
        presence_basis=presence_basis, qc_measurement_basis=qc_measurement_basis,
    )

    return _format_tool_result("feature_filtering_and_missing_value_imputation_knn", [output_dir])



# ============================= statistical analysis (mixOmics) =============================
@mcp.tool(
    name="statistical_analysis_mixomics",
    description="""[Category: statistical_analysis]
    This tool performs metabolomics statistical analysis using mixOmics in R.

    Workflow:
    - PCA (unsupervised exploration)
    - PLS-DA (supervised classification)
    - Cross-validation (Mfold)
    - VIP score calculation
    - Volcano plot (2-group only)
    - Differential metabolite selection
    - Heatmap of top VIP features

    Input:
    - Reads file: {input_dir}/feature_table_filtered_imputed.csv (output from feature_filtering_and_missing_value_imputation_knn step)
    - metadata_csv: full path to sample metadata CSV file (columns: Sample, Group)

    Parameters:
    - input_dir: path to the input directory containing feature_table_filtered_imputed.csv
    - metadata_csv: sample metadata CSV with group labels
    - output_dir: directory to save the statistical analysis results
    - ncomp_pca: number of PCA components (default 5)
    - ncomp_plsda: number of PLS-DA components (default 2)
    - scale_method: data scaling method (default "autoscale")
    - top_n_heatmap: number of top features to show in heatmap (default 50)
    - seed: random seed for reproducibility (default 123)
    - vip_threshold: VIP score threshold for feature selection (default 1.0)
    - pvalue_threshold: p-value threshold for differential analysis (default 0.05)
    - padj_threshold: adjusted p-value threshold (default 0.05)
    - log2fc_threshold: log2 fold change threshold for differential analysis (default 0.58, which corresponds to 1.5-fold change)
    - use_fdr: whether to use FDR correction for p-values (default True)

    Output files (written to output_dir):
    - differential_metabolites.csv — differential metabolites table (Feature, log2FC, pvalue, padj, VIP, mz, rt columns), used as input for extract_differential_features step
    - differential_metabolites_up.csv — upregulated differential features
    - differential_metabolites_down.csv — downregulated differential features
    - differential_summary.txt — count of differential metabolites
    - vip_scores.csv — VIP scores for all features (Feature, VIP columns)
    - vip_gt_1.csv — features with VIP > 1
    - volcano_results.csv — volcano plot data (Feature, log2FC, pvalue, padj, neglog10p, Significant)
    - pca_scores.csv — PCA sample scores
    - pca_plot.png — PCA scores plot
    - plsda_scores.csv — PLS-DA sample scores
    - plsda_plot.png — PLS-DA scores plot
    - plsda_cv_results.txt — PLS-DA cross-validation error rates (+ official choice.ncomp optimal component counts)
    - plsda_auc.csv — PLS-DA cross-validated AUC (official perf(auc=TRUE): component, auc_label, AUC.mean, AUC.sd over repeats)
    - pca_explained_variance.csv — per-component and cumulative explained variance (official pca prop_expl_var$X / cum.var; columns component, explained_variance, cumulative)
    - plsda_explained_variance.csv — per-component explained variance of PLS-DA (official prop_expl_var$X; cumulative computed as cumsum)
    - pca_loadings.csv — PCA loadings (official loadings$X, features x components)
    - plsda_loadings.csv — PLS-DA loadings (official loadings$X)
    - plsda_loadings_star.csv — PLS-DA loadings.star (official loadings.star$X = W*, features x components)
    - heatmap_top_vip.png — heatmap of top VIP features
    - sessionInfo.txt — R session info for reproducibility
    """
)
async def statistical_analysis_mixomics_tool(
    input_dir: str,
    metadata_csv: str,
    output_dir: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    scale_method: str = "autoscale",
    top_n_heatmap: int = 50,
    seed: int = 123,
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    transform_method: str = "log2p1",
    center: bool = True,
    pca_sample_scope: str = "sample",
    group_mapping: dict | str | None = None,
    vip_strict: bool = False,
    n_permutations: int = 0,
    cv_folds: int = 5,
    cv_repeats: int = 10,
):
    statistical_analysis_mixomics_impl(
        input_dir=input_dir,
        metadata_csv=metadata_csv,
        output_dir=output_dir,
        ncomp_pca=ncomp_pca,
        ncomp_plsda=ncomp_plsda,
        scale_method=scale_method,
        top_n_heatmap=top_n_heatmap,
        seed=seed,
        vip_threshold=vip_threshold,
        pvalue_threshold=pvalue_threshold,
        padj_threshold=padj_threshold,
        log2fc_threshold=log2fc_threshold,
        use_fdr=use_fdr,
        transform_method=transform_method,
        center=center,
        pca_sample_scope=pca_sample_scope,
        group_mapping=group_mapping,
        vip_strict=vip_strict,
        n_permutations=n_permutations,
        cv_folds=cv_folds,
        cv_repeats=cv_repeats,
    )

    return _format_tool_result("statistical_analysis_mixomics", [output_dir])



# ============================= extract differential features =============================
@mcp.tool(
    name="extract_differential_features",
    description="""[Category: statistical_analysis]
    This tool extracts differential metabolite features and their MS/MS spectra.

    Workflow:
    - Read differential_metabolites.csv (from statistical_analysis step)
    - Filter feature table by selected Feature IDs
    - Extract corresponding MGF spectra blocks from the full MGF file

    Parameters:
    - differential_csv: full path to differential metabolite table (typically {statistical_analysis_output_dir}/differential_metabolites.csv)
    - input_mgf: full path to the complete MS/MS spectra MGF file from XCMS preprocessing step (named spectra.mgf in the XCMS output directory, i.e. {xcms_output_dir}/spectra.mgf)
    - output_dir: directory to save extracted differential features files

    Output files (written to output_dir):
    - differential_feature_table.csv — feature table filtered to only differential features
    - differential_spectra.mgf — MGF file containing only spectra of differential features (used as input for spectral_annotation, molecular_networking_gnps, and molecular_networking_fbmn)
    """
)
async def extract_differential_features_tool(
    differential_csv: str,
    input_mgf: str,
    output_dir: str
):
    extract_differential_features_impl(
        differential_csv=differential_csv,
        input_mgf=input_mgf,
        output_dir=output_dir
    )

    return _format_tool_result("extract_differential_features", [output_dir])



# ============================= spectral annotation =============================
@mcp.tool(
    name="spectral_annotation",
    description="""[Category: library_matching]
    This tool performs MS/MS spectral annotation using multiple spectral libraries via R (Spectra + MetaboAnnotation).

    Workflow:
    - Load query spectra (MGF)
    - Search GNPS positive/negative libraries (MSP) + optionally MoNA (MSP) + spectraverse (MGF)
    - Perform cosine similarity matching across all libraries
    - Merge results, keeping the best match per query spectrum
    - Annotate feature table with compound names, SMILES, and KEGG compound IDs

    Input (hardcoded — input_dir must contain these exact filenames):
    - {input_dir}/differential_spectra.mgf — MS/MS spectra of differential features (from extract_differential_features step)
    - {input_dir}/differential_feature_table.csv — differential feature table (from extract_differential_features step)

    Parameters:
    - input_dir: path to the directory containing differential_spectra.mgf and differential_feature_table.csv
    - output_dir: path to the directory saving annotation results CSV files
    - precursor_ppm: precursor tolerance in ppm (default 100)
    - fragment_tol: fragment tolerance in Da (default 0.05)
    - min_cosine: minimum similarity score (default 0.5)
    - include_precursor: if True, require precursor m/z match with parallel processing; default True
    - use_mona: if True, search MoNA libraries (828 MB pos + 246 MB neg); default True
    - use_spectraverse: if True, search spectraverse library (1.3 GB); default True

    Output files (written to output_dir):
    - differential_feature_table_library_match.csv — raw annotation matches
    - differential_feature_table_library_match_clean&add.csv — cleaned annotation table with compound names and scores (used as input for kegg_compound_enrichment and molecular_networking_molnetenhancer)
    """
)
async def spectral_annotation_tool(
    input_dir: str,
    output_dir: str,
    precursor_ppm: float = 100,
    fragment_tol: float = 0.05,
    min_cosine: float = 0.5,
    include_precursor: bool = True,
    use_mona: bool = True,
    use_spectraverse: bool = True
):
    spectral_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        precursor_ppm=precursor_ppm,
        fragment_tol=fragment_tol,
        min_cosine=min_cosine,
        include_precursor=include_precursor,
        use_mona=use_mona,
        use_spectraverse=use_spectraverse
    )

    return _format_tool_result("spectral_annotation", [output_dir])



# ============================= pathway enrichment analysis =============================
@mcp.tool(
    name="kegg_compound_enrichment",
    description="""[Category: pathway_analysis]
    This tool performs KEGG compound pathway enrichment analysis (ORA-based) using R (clusterProfiler).

    Workflow:
    - Read differential metabolite table (KEGG compound IDs)
    - Automatically supplements missing KEGG IDs via KEGG REST API (in Python layer)
    - Optionally uses mzAnnotation results as supplementary KEGG ID source
    - Load KEGG compound → pathway mapping (local TSV file)
    - Perform over-representation analysis (ORA) using enricher()
    - Generate enrichment result table
    - Generate bubble plot, dotplot, and barplot of top enriched pathways

    Input (hardcoded — input_dir must contain this exact filename):
    - {input_dir}/differential_feature_table_library_match_clean&add.csv — annotated feature table from spectral_annotation step

    Parameters:
    - input_dir: directory containing differential_feature_table_library_match_clean&add.csv (output from spectral_annotation)
    - output_dir: directory to save enrichment results and plots
    - pvalue_cutoff: p-value cutoff for enrichment (default: 0.05)
    - padj_method: multiple testing correction method (default: BH)
    - qvalue_cutoff: q-value cutoff (default: 0.1)
    - min_gs: minimum gene set size (default: 3)
    - max_gs: maximum gene set size (default: 500)
    - top_n: number of top pathways to show in bubble plot (default: 15)
    - mzannotation_dir: optional path to mzAnnotation output for supplementary KEGG ID lookup

    Output files (written to output_dir):
    - kegg_compound_enrich.csv — enrichment result table
    - kegg_compound_bubble.png — bubble plot of top pathways
    - kegg_compound_dotplot.png — dotplot of top pathways
    - kegg_compound_barplot.png — barplot of top pathways
    """
)
async def kegg_compound_enrichment_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    mzannotation_dir: str | None = None
):
    kegg_compound_enrich_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method,
        qvalue_cutoff=qvalue_cutoff,
        min_gs=min_gs,
        max_gs=max_gs,
        top_n=top_n,
        mzannotation_dir=mzannotation_dir
    )

    return _format_tool_result("kegg_compound_enrichment", [output_dir])



# ============================= GNPS 分子网络 =============================
@mcp.tool(
    name="molecular_networking_gnps",
    description="""[Category: networking]
    GNPS (Global Natural Products Social) classical molecular networking tool.

    This tool builds a molecular network from MS/MS spectra using all-vs-all cosine
    similarity comparison, following the GNPS classical molecular networking method
    (Wang et al., Nature Biotechnology, 2016).

    Workflow:
    - Parse MGF file containing MS/MS spectra (from differential feature extraction step)
    - Preprocess intensities with GNPS modified cosine (sqrt transform + full-spectrum L2 normalization)
    - Apply precursor window filter (±17 Da) and minimum fragment intensity filter (optional)
    - Compute all-vs-all greedy cosine similarity between spectra
    - Filter edges by minimum cosine score, minimum matched fragment peaks, and precursor tolerance (PIMT)
    - Apply MUTUAL top-K edge filtering per node (edge kept only if both endpoints rank it in their TopK)
    - Enforce maximum connected component size by iteratively removing lowest-cosine edges
    - Build molecular network graph using NetworkX, detect connected components as "molecular families"
    - Export GraphML (for Cytoscape), edge table, node table, and summary statistics

    Molecular families can be used for:
    - Annotation propagation: known compounds within a family can aid identification of unknowns
    - Structural analogue discovery: co-clustered metabolites often share core structures
    - Downstream enhanced annotation (MolNetEnhancer)

    Parameters:
    - input_mgf: full path to the MGF file containing differential MS/MS spectra (typically {extract_differential_features_output_dir}/differential_spectra.mgf, i.e. the output of extract_differential_features step)
    - output_dir: directory to save the molecular network and result tables
    - min_cosine: minimum cosine similarity threshold (default 0.7, GNPS standard)
    - min_matched_peaks: minimum number of matched fragment peaks (default 6, GNPS standard)
    - fragment_tol: fragment ion mass tolerance in Da (default 0.02, for Orbitrap high-res data; GNPS low-res default 0.5)
    - top_k: maximum number of strongest edges to retain per node (default 10, MUTUAL)
    - precursor_ppm: precursor ion mass tolerance in ppm, recorded as edge delta_ppm attribute only (default 5)
    - precursor_tol_da: retained compatibility field; does not limit network precursor differences
    - max_precursor_shift: maximum precursor mass difference in Da (default 500; method provenance recorded in plan, <=0 unlimited)
    - max_connected_size: maximum connected component size; oversized components have their lowest-cosine edges iteratively removed until all components fit (default 100, GNPS official default; 0 = unlimited)
    - filter_precursor_window: if True, drop fragment peaks within ±17 Da of the precursor m/z (default True, GNPS official default)
    - min_fragment_intensity: minimum fragment peak intensity; raw peaks below this are dropped before sqrt transform (default 0, GNPS official default = no filter)

    Output files (written to output_dir):
    - molecular_network.graphml: network graph file (Cytoscape compatible)
    - network_edges.csv: edge table with cosine scores and match statistics (used as input for molecular_networking_molnetenhancer)
    - network_nodes.csv: node table with molecular family assignments (used as input for molecular_networking_molnetenhancer)
    - network_clusters.csv: molecular family summary
    - network_summary.txt: network statistics summary
    - network_topology.png, degree_distribution.png, cosine_distribution.png, etc.
    """
)
async def molecular_networking_gnps_tool(
    input_mgf: str,
    output_dir: str,
    min_cosine: float = 0.7,
    min_matched_peaks: int = 6,
    fragment_tol: float = 0.02,
    top_k: int = 10,
    precursor_ppm: float = 5,
    precursor_tol_da: float = 2.0,
    max_connected_size: int = 100,
    filter_precursor_window: bool = True,
    min_fragment_intensity: float = 0.0,
    allow_shifted_fragment_matching: bool = False,
    max_precursor_shift: float = 500.0,
):
    molecular_networking_gnps_impl(
        input_mgf=input_mgf,
        output_dir=output_dir,
        min_cosine=min_cosine,
        min_matched_peaks=min_matched_peaks,
        fragment_tol=fragment_tol,
        top_k=top_k,
        precursor_ppm=precursor_ppm,
        precursor_tol_da=precursor_tol_da,
        max_connected_size=max_connected_size,
        filter_precursor_window=filter_precursor_window,
        min_fragment_intensity=min_fragment_intensity,
        allow_shifted_fragment_matching=allow_shifted_fragment_matching,
        max_precursor_shift=max_precursor_shift,
    )

    return _format_tool_result("molecular_networking_gnps", [output_dir])


# ============================= FBMN 特征基分子网络 =============================
@mcp.tool(
    name="molecular_networking_fbmn",
    description="""
    FBMN (Feature-Based Molecular Networking) tool — builds molecular networks
    that integrate MS/MS spectral similarity with quantitative feature information.

    Unlike classic GNPS which uses only MS/MS similarity, FBMN enriches the
    molecular network with quantitative data from the feature table (m/z, RT,
    sample intensities, group means, log2FC). This enables:
    - Identification of co-regulated metabolites within molecular families
    - Edge filtering by intensity profile correlation (Pearson r)
    - Node coloring by quantitative attributes (log2FC, group intensity)

    Reference: Nothias et al. Nature Methods, 2020, 17(9), 905-908.

    Parameters:
    - input_mgf: full path to differential MS/MS spectra MGF file (typically {extract_differential_features_output_dir}/differential_spectra.mgf)
    - input_feature_table: full path to feature quantification table CSV (typically {extract_differential_features_output_dir}/differential_feature_table.csv)
    - output_dir: directory to save FBMN network and result tables
    - metadata_csv: optional sample metadata CSV for group-based statistics (same file as used in statistical_analysis_mixomics)
    - min_cosine: minimum cosine similarity (default 0.7)
    - min_matched_peaks: minimum matched fragment peaks (default 4)
    - fragment_tol: fragment ion mass tolerance in Da (default 0.02)
    - top_k: max edges per node (default 10)
    - min_correlation: minimum Pearson r for intensity profile (default 0.0)
    - top_k_mode: "mutual" (default, GNPS official MUTUAL TopK: edge kept only if both endpoints are in each other's TopK) or "or" (legacy OR semantics)
    - max_connected_size: maximum nodes allowed in a single connected network (default 100, GNPS official; 0 = unlimited)
    - filter_precursor_window: drop fragment peaks within +/-17 Da of the precursor m/z (default True, GNPS official default)
    - min_fragment_intensity: minimum fragment peak raw intensity (default 0, GNPS official default = no filter)
    - precursor_tol_da: retained compatibility field; does not limit network precursor differences
    - max_precursor_shift: maximum precursor mass difference in Da (default 500; method provenance recorded in plan, <=0 unlimited)

    Output files (written to output_dir):
    - fbmn_network.graphml: network graph with quantitative node attributes
    - fbmn_edges.csv: edge table with cosine + pearson_r scores (used as input for molecular_networking_molnetenhancer)
    - fbmn_nodes.csv: node table with mz, rt, group means, log2FC (used as input for molecular_networking_molnetenhancer)
    - fbmn_clusters.csv: molecular family summary
    - fbmn_summary.txt: network statistics
    """
)
async def molecular_networking_fbmn_tool(
    input_mgf: str,
    input_feature_table: str,
    output_dir: str,
    metadata_csv: str | None = None,
    min_cosine: float = 0.7,
    min_matched_peaks: int = 4,
    fragment_tol: float = 0.02,
    top_k: int = 10,
    min_correlation: float = 0.0,
    top_k_mode: str = "mutual",
    max_connected_size: int = 100,
    filter_precursor_window: bool = True,
    min_fragment_intensity: float = 0.0,
    precursor_tol_da: float = 0.02,
    allow_shifted_fragment_matching: bool = False,
    max_precursor_shift: float = 500.0,
    layout_method: str = "auto",
):
    molecular_networking_fbmn_impl(
        input_mgf=input_mgf,
        input_feature_table=input_feature_table,
        output_dir=output_dir,
        metadata_csv=metadata_csv,
        min_cosine=min_cosine,
        min_matched_peaks=min_matched_peaks,
        fragment_tol=fragment_tol,
        top_k=top_k,
        min_correlation=min_correlation,
        top_k_mode=top_k_mode,
        max_connected_size=max_connected_size,
        filter_precursor_window=filter_precursor_window,
        min_fragment_intensity=min_fragment_intensity,
        precursor_tol_da=precursor_tol_da,
        allow_shifted_fragment_matching=allow_shifted_fragment_matching,
        max_precursor_shift=max_precursor_shift,
        layout_method=layout_method,
    )

    return _format_tool_result("molecular_networking_fbmn", [output_dir])


# ============================= MS2LDA Mass2Motif 发现 =============================
@mcp.tool(
    name="molecular_networking_ms2lda",
    description="""
    MS2LDA (Mass Spectrometry Latent Dirichlet Allocation) tool — discovers
    conserved fragmentation patterns (Mass2Motifs) from MS/MS spectra without
    requiring any spectral library.

    Uses topic modeling (LDA via sklearn) to find co-occurring fragment masses
    across spectra. Each discovered Mass2Motif represents a conserved chemical
    substructure or fragmentation pattern (e.g., sugar loss, amino acid residue,
    fatty acid chain).

    Reference: van der Hooft et al. PNAS, 2016, 113(48), 13738-13743.

    Parameters:
    - input_mgf: path to MS/MS spectra MGF file
    - output_dir: directory to save MS2LDA results
    - n_motifs: number of Mass2Motifs to discover (default 300)
    - fragment_tol: fragment binning tolerance in Da (default 0.005)
    - min_fragment_intensity: minimum relative fragment intensity (default 0.01)
    - n_iterations: LDA training iterations (default 1000)
    - random_seed: random seed for reproducibility (default 42)
    - use_neutral_losses: also generate neutral-loss features (precursor - fragment) alongside fragment features (default True, official MS2LDA design)
    - min_peaks_per_spectrum: minimum peaks required per spectrum; spectra below are dropped (default 3, official default)
    - max_peaks_per_spectrum: max peaks kept per spectrum (default 100)
    - neutral_loss_tol: binning tolerance for neutral losses in Da (default None = same as fragment_tol)
    - min_spectra_hard_limit: hard lower bound on spectrum count (default 10, ValueError below)
    - warn_min_spectra: warn when spectra below this suggested count (default 20, official recommendation)
    - auto_annotate: annotate Mass2Motifs with local common-neutral-loss dictionary (default True, approximation of official MotifDB)

    Outputs:
    - mass2motifs.csv: Mass2Motif details with top fragment masses
    - spectra_motif_scores.csv: spectrum × motif probability matrix
    - motif_fragment_distribution.csv: full motif × fragment distribution
    - ms2lda_summary.txt: summary statistics

    Notes:
    - Requires at least 20 spectra for meaningful results
    - n_motifs should be less than the number of spectra
    - Fragment mass differences within a motif often correspond to specific
      chemical transformations (e.g., 162.05 Da = hexose loss)
    """
)
async def molecular_networking_ms2lda_tool(
    input_mgf: str,
    output_dir: str,
    n_motifs: int = 300,
    fragment_tol: float = 0.005,
    min_fragment_intensity: float = 0.01,
    n_iterations: int = 1000,
    random_seed: int = 42,
    use_neutral_losses: bool = True,
    min_peaks_per_spectrum: int = 3,
    max_peaks_per_spectrum: int = 100,
    neutral_loss_tol: float | None = None,
    min_spectra_hard_limit: int = 10,
    warn_min_spectra: int = 20,
    auto_annotate: bool = True,
):
    molecular_networking_ms2lda_impl(
        input_mgf=input_mgf,
        output_dir=output_dir,
        n_motifs=n_motifs,
        fragment_tol=fragment_tol,
        min_fragment_intensity=min_fragment_intensity,
        n_iterations=n_iterations,
        random_seed=random_seed,
        use_neutral_losses=use_neutral_losses,
        min_peaks_per_spectrum=min_peaks_per_spectrum,
        max_peaks_per_spectrum=max_peaks_per_spectrum,
        neutral_loss_tol=neutral_loss_tol,
        min_spectra_hard_limit=min_spectra_hard_limit,
        warn_min_spectra=warn_min_spectra,
        auto_annotate=auto_annotate,
    )

    return _format_tool_result("molecular_networking_ms2lda", [output_dir])


# ============================= MolNetEnhancer 增强注释 =============================
@mcp.tool(
    name="molecular_networking_molnetenhancer",
    description="""
    MolNetEnhancer tool — enhances molecular networks by integrating spectral
    library annotations with chemical classification and annotation propagation.

    Workflow:
    - Maps library annotations (compound names) to network nodes
    - Infers chemical categories from compound names (carbohydrates, lipids,
      flavonoids, terpenoids, alkaloids, amino acids/peptides, etc.)
    - Propagates annotations within molecular families: unannotated neighbors
      in the same molecular family inherit the consensus chemical category
    - Outputs an enhanced network ready for Cytoscape visualization

    Reference: Ernst et al. Metabolites, 2019, 9(7), 144.

    Parameters:
    - network_edges_csv: full path to edge table from GNPS/FBMN output (e.g. network_edges.csv or fbmn_edges.csv)
    - network_nodes_csv: full path to node table from GNPS/FBMN output (e.g. network_nodes.csv or fbmn_nodes.csv)
    - annotation_csv: full path to spectral annotation result CSV from spectral_annotation step (specifically the file differential_feature_table_library_match_clean&add.csv)
    - output_dir: directory to save enhanced network and tables
    - annotation_col: column name for compound names in annotation_csv (default "compound_name")
    - id_mapping_csv: optional path to feature_id -> compound_id mapping table. Bridges network node IDs (XCMS feature_id, e.g. FT00073) and annotation IDs (RAMClust compound_id, e.g. C0044). Usually the ramclust_clusters.csv from Stage 3 with columns: feature_id, cluster. If not provided, MolNetEnhancer assumes direct ID match between network nodes and annotation table.
    - ms2lda_dir: optional MS2LDA output directory (containing spectra_motif_scores.csv / mass2motifs.csv) for Mass2Motif integration (official MolNetEnhancer integrates MS2LDA substructure info)
    - spectra_motif_scores_csv: optional explicit path to spectrum x motif score table
    - mass2motifs_csv: optional explicit path to Mass2Motif metadata table
    - top_motifs_per_node: number of top motifs kept per node (default 5, official TopX)
    - motif_overlap_threshold: overlap score threshold for motif assignment (default 0.3, official default)

    Output files (written to output_dir):
    - enhanced_network.graphml: network with chemical_category node attributes
    - enhanced_nodes.csv: node table with chemical_category and confidence
    - chemical_class_distribution.csv: chemical class distribution per family
    - annotation_propagation_log.csv: log of propagated annotations
    - molnetenhancer_summary.txt: summary statistics
    - chemical_class_distribution.png, family_chemical_consensus.png, annotation_propagation_summary.png, etc.

    Usage in Cytoscape:
    Open enhanced_network.graphml and map node fill color to
    "chemical_category" column to visualize the chemical class distribution
    across the molecular network.
    """
)
async def molecular_networking_molnetenhancer_tool(
    network_edges_csv: str,
    network_nodes_csv: str,
    annotation_csv: str | None,
    output_dir: str,
    annotation_col: str = "compound_name",
    id_mapping_csv: str | None = None,
    ms2lda_dir: str | None = None,
    spectra_motif_scores_csv: str | None = None,
    mass2motifs_csv: str | None = None,
    top_motifs_per_node: int = 5,
    motif_overlap_threshold: float = 0.3,
):
    molecular_networking_molnetenhancer_impl(
        network_edges_csv=network_edges_csv,
        network_nodes_csv=network_nodes_csv,
        annotation_csv=annotation_csv,
        output_dir=output_dir,
        annotation_col=annotation_col,
        id_mapping_csv=id_mapping_csv,
        ms2lda_dir=ms2lda_dir,
        spectra_motif_scores_csv=spectra_motif_scores_csv,
        mass2motifs_csv=mass2motifs_csv,
        top_motifs_per_node=top_motifs_per_node,
        motif_overlap_threshold=motif_overlap_threshold,
    )

    return _format_tool_result("molecular_networking_molnetenhancer", [output_dir])


# ======================================================================================================================================

# ============================= ProteoWizard 数据转换 =============================
@mcp.tool(
    name="data_transformation_proteowizard",
    description="""
    Use ProteoWizard (msconvert) to perform complete data transformation pipeline
    on raw mass spectrometry data, supporting format conversion, peak picking
    (centroiding), spectrum filtering, and compression optimization.

    ProteoWizard is the most universal MS data conversion tool in metabolomics,
    supporting nearly all major vendor formats: Thermo (.raw), Agilent (.d),
    Bruker (.d), AB Sciex (.wiff), Waters (.raw), etc.

    Parameters:
    - input_dir: directory containing raw data files
    - output_dir: directory to save converted files
    - input_format: input file format (default .raw)
    - output_format: output file format (default mzML)
    - peak_picking: whether to perform centroiding (default True)
    - peak_picking_algorithm: peak picking algorithm (default "vendor")
    - peak_picking_ms_level: MS levels for peak picking (default "1-")
    - precision_64: use 64-bit precision (default True)
    - srfilter: spectrum filter string, e.g. "activation HCD" for MS2 only
    - file_pattern: file name pattern (default "*")
    - parallel: enable parallel processing (default False)
    - n_cores: number of parallel cores

    Outputs:
    - Converted files in output_dir
    """
)
async def data_transformation_proteowizard_tool(
    input_dir: str,
    output_dir: str,
    input_format: str = ".raw",
    output_format: str = "mzML",
    peak_picking: bool = True,
    peak_picking_algorithm: str = "vendor",
    peak_picking_ms_level: str = "1-",
    ms_level: str | None = None,
    mz_range: str | None = None,
    compression: bool = False,
    zlib_compression: bool = False,
    precision_64: bool = True,
    combine_spectra: bool = False,
    scan_summing: bool = False,
    sim_as_spectra: bool = True,
    srfilter: str | None = None,
    file_pattern: str = "*",
    parallel: bool = False,
    n_cores: int | None = None,
):
    data_transformation_proteowizard_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        input_format=input_format,
        output_format=output_format,
        peak_picking=peak_picking,
        peak_picking_algorithm=peak_picking_algorithm,
        peak_picking_ms_level=peak_picking_ms_level,
        ms_level=ms_level,
        mz_range=mz_range,
        compression=compression,
        zlib_compression=zlib_compression,
        precision_64=precision_64,
        combine_spectra=combine_spectra,
        scan_summing=scan_summing,
        sim_as_spectra=sim_as_spectra,
        srfilter=srfilter,
        file_pattern=file_pattern,
        parallel=parallel,
        n_cores=n_cores,
    )
    return _format_tool_result("data_transformation_proteowizard", [output_dir])


@mcp.tool(
    name="data_transformation_proteowizard_batch",
    description="""
    Batch data transformation: run ProteoWizard conversion pipeline on multiple
    input directories. Each input directory's results are saved in a subdirectory
    with the same name under output_base_dir.

    Parameters:
    - input_dirs: list of input directory paths
    - output_base_dir: output root directory
    - input_format: input file format (default .raw)
    - output_format: output file format (default mzML)
    - peak_picking: whether to perform centroiding (default True)

    Outputs:
    - Converted files in subdirectories under output_base_dir
    """
)
async def data_transformation_proteowizard_batch_tool(
    input_dirs: list[str],
    output_base_dir: str,
    input_format: str = ".raw",
    output_format: str = "mzML",
    peak_picking: bool = True,
):
    data_transformation_proteowizard_batch_impl(
        input_dirs=input_dirs,
        output_base_dir=output_base_dir,
        input_format=input_format,
        output_format=output_format,
        peak_picking=peak_picking,
    )
    return _format_tool_result("data_transformation_proteowizard_batch", [output_base_dir])


# ============================= OpenMS 峰拾取 =============================
@mcp.tool(
    name="peak_picking_openms",
    description="""
    [OpenMS 模块工具 - 步骤 1/4] 使用 OpenMS PeakPickerHiRes 进行高分辨 LC-MS 数据峰拾取（质心化），并自动导出 MGF 谱图。

    PeakPickerHiRes 实现适用于高分辨质谱数据（FT-ICR-MS, Orbitrap）的快速峰检测算法：
    在 profile 模式谱图中检测离子信号，通过样条拟合报告 m/z 和强度。

    ⚠️ 工具选择：
    - 如需完整预处理（峰拾取→特征检测→对齐→分组→导出），请使用 data_preprocessing_openms（一键端到端）
    - 本工具仅做峰拾取 + MGF 导出，适合只需 centroiding 的场景，或作为自定义管线的第一步
    - 后续步骤：feature_detection_openms → isotope_analysis_openms → peak_group_alignment_openms

    Reference: Pfeuffer, J. et al. OpenMS 3 enables reproducible analysis of
    large-scale mass spectrometry data. Nature Methods, 2024.

    Parameters:
    - input_dir: directory containing profile-mode .mzML files
    - output_dir: directory to save centroided .mzML files, centroid peak-point CSV, and MGF spectra
    - file_pattern: file name pattern (default "*.mzML")
    - signal_to_noise: signal-to-noise threshold (default 0.0 = auto)
    - spacing_difference_gap: minimum gap between consecutive peaks in raw data
    - spacing_difference: minimum difference between consecutive peaks
    - ms_levels: MS levels to process (None = all)
    - threads: number of threads
    - openms_path: path to OpenMS bin directory (default "" uses system PATH)

    Outputs:
    - Centroided .mzML files in output_dir
    - mgf/*.mgf — 每个样本的 MGF 谱图文件
    - feature_table_peakpicking.csv — 仅包含实际被 PeakPickerHiRes 处理且标记为 centroid 的谱图数据点；不是 FeatureFinder feature 表
    """
)
async def peak_picking_openms_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    signal_to_noise: float = 0.0,
    spacing_difference_gap: float = 4.0,
    spacing_difference: float = 1.5,
    missing: int = 1,
    ms_levels: str | None = None,
    threads: int | None = None,
    openms_path: str = "",
):
    peak_picking_openms_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        signal_to_noise=signal_to_noise,
        spacing_difference_gap=spacing_difference_gap,
        spacing_difference=spacing_difference,
        missing=missing,
        ms_levels=ms_levels,
        threads=threads,
        openms_path=openms_path,
    )
    return _format_tool_result("peak_picking_openms", [output_dir])


# ============================= OpenMS 特征检测 =============================
@mcp.tool(
    name="feature_detection_openms",
    description="""
    [OpenMS 模块工具 - 步骤 2/4] 使用 OpenMS FeatureFinderMetabo 对已质心化的 LC-MS 数据进行基于质量轨迹的特征检测。

    FeatureFinderMetabo 是 OpenMS 为代谢组学设计的核心特征检测算法：
    - 在 m/z 维度上连接连续的质谱信号，构建质量轨迹（mass traces）
    - 在 RT 维度上检测色谱峰
    - 自动过滤同位素峰、加合物峰和噪声信号
    - 将属于同一化合物的同位素峰组装为特征（feature）

    ⚠️ 工具选择：
    - 如需完整预处理，请使用 data_preprocessing_openms（一键端到端）
    - 本工具仅做特征检测，输入需为已质心化的 mzML（来自 peak_picking_openms）
    - 前置步骤：peak_picking_openms；后续步骤：isotope_analysis_openms → peak_group_alignment_openms

    Parameters:
    - input_dir: directory containing centroided .mzML files
    - output_dir: directory to save .featureXML feature files and per-file feature CSV
    - file_pattern: file name pattern (default "*.mzML")
    - mass_error: mass error in ppm (default 10.0)
    - intensity_threshold: minimum intensity (default 1000.0)
    - min_peak_width: minimum peak width in minutes (default 0.05)
    - max_peak_width: maximum peak width in minutes (default 0.5)
    - snr_threshold: signal-to-noise ratio threshold (default 3.0)
    - threads: number of threads
    - openms_path: path to OpenMS bin directory (default "" uses system PATH)

    Outputs:
    - .featureXML files in output_dir
    - *_features.csv — 每个文件的特征表
    """
)
async def feature_detection_openms_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    mass_error: float = 10.0,
    intensity_threshold: float = 1000.0,
    min_peak_width: float = 0.05,
    max_peak_width: float = 0.5,
    snr_threshold: float = 3.0,
    threads: int | None = None,
    openms_path: str = "",
):
    feature_detection_openms_featurefinder_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        mass_error=mass_error,
        intensity_threshold=intensity_threshold,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        snr_threshold=snr_threshold,
        threads=threads,
        openms_path=openms_path,
    )
    return _format_tool_result("feature_detection_openms", [output_dir])


# ============================= OpenMS 峰组对齐 =============================
@mcp.tool(
    name="peak_group_alignment_openms",
    description="""
    [OpenMS 模块工具 - 步骤 4/4] 使用 OpenMS 工具链对多样本 LC-MS 特征进行保留时间对齐和跨样本峰组链接。

    处理流程：
    1. MapAlignerPoseClustering — 基于 PoseClustering 算法的 RT 对齐
    2. FeatureLinkerUnlabeled — 基于 m/z 和 RT 相似度的跨样本特征分组
    3. TextExporter — 导出合并定量峰表 CSV

    ⚠️ 工具选择：
    - 如需完整预处理，请使用 data_preprocessing_openms（一键端到端，内部包含本步骤）
    - 本工具是模块管线的最后一步，输入需为 .featureXML 文件
    - 前置步骤：peak_picking_openms → feature_detection_openms → (可选) isotope_analysis_openms → 本工具

    Parameters:
    - input_dir: directory containing .featureXML files
    - output_dir: directory to save alignment results
    - file_pattern: file name pattern (default "*.featureXML")
    - rt_max_difference: max RT difference for initial grouping (default 100.0 s)
    - mz_max_difference: max m/z difference for grouping (default 0.3 Da)
    - aligner_rt_max_difference: max RT difference for alignment (default 100.0 s)
    - aligner_mz_max_difference: max m/z difference for alignment (default 0.3 Da)
    - threads: number of threads
    - openms_path: path to OpenMS bin directory (default "" uses system PATH)

    Outputs:
    - feature_table_peakgroup.csv — 合并定量峰表
    - consensus_map.consensusXML — 共识特征图
    - aligned/*.featureXML — 对齐后的特征文件
    - trafo/*.trafoXML — RT 变换参数
    """
)
async def peak_group_alignment_openms_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.featureXML",
    rt_max_difference: float = 100.0,
    mz_max_difference: float = 0.3,
    mz_unit: str = "Da",
    aligner_rt_max_difference: float = 100.0,
    aligner_mz_max_difference: float = 0.3,
    aligner_mz_unit: str = "Da",
    ignore_charge: bool = False,
    threads: int | None = None,
    openms_path: str = "",
):
    peak_group_alignment_openms_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        rt_max_difference=rt_max_difference,
        mz_max_difference=mz_max_difference,
        mz_unit=mz_unit,
        aligner_rt_max_difference=aligner_rt_max_difference,
        aligner_mz_max_difference=aligner_mz_max_difference,
        aligner_mz_unit=aligner_mz_unit,
        ignore_charge=ignore_charge,
        threads=threads,
        openms_path=openms_path,
    )
    return _format_tool_result("peak_group_alignment_openms", [output_dir])


# ============================= OpenMS 端到端全流程数据预处理 =============================
@mcp.tool(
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
)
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


# ============================= MZmine 峰检测 (GridMass) =============================
@mcp.tool(
    name="peak_detection_mzmine_gridmass",
    description="""
    Use MZmine 3/4 GridMass algorithm for 2D peak detection on LC-MS data.

    GridMass is a grid-probe-based feature detection algorithm:
    - Places a uniform probe grid across the 2D chromatographic space (m/z x RT)
    - Each probe searches for local maxima in a local rectangular region
    - Probes converging to the same maximum are merged into one feature
    - Merged probes define m/z and time boundaries of the feature

    Suitable for high-resolution LC-MS untargeted metabolomics data. GridMass runs on MS level 1 only.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file name pattern (default "*.mzML")
    - min_height: minimum peak height (default 1000.0; MZmine official default 20.0)
    - mz_tolerance: m/z tolerance for merging, absolute m/z (default 0.1, MZmine official)
    - min_peak_width: minimum peak width in minutes (default 0.05)
    - max_peak_width: maximum peak width in minutes (default 2.0)
    - smoothing_time: RT smoothing window in minutes (default 0.0; official 0.05)
    - smoothing_mz: m/z smoothing window (default 0.0; official 0.05)
    - false_positive_ratio: false positive intensity similarity ratio (default 0.5, official)
    - ignore_times: ignore time ranges "timeA-timeB, timeC-timeD" (default None)
    - threads: number of threads (4.x multi-file defaults to 1 to avoid the mzML
      concurrent-parsing SIGSEGV; pass explicitly to override)
    - official workflow controls: ADAP builder, MinimumSearch resolver, isotope, and
      Join weights can be set explicitly; retain their source in parameter evidence
    - mzuser_file: path to .mzuser file for MZmine.io authentication when required
      by the selected 4.x distribution or runtime

    Outputs:
    - Peak detection results in output_dir
    """
)
async def peak_detection_mzmine_gridmass_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    min_height: float = 1000.0,
    mz_tolerance: float = GRIDMASS_MZ_TOLERANCE,
    min_peak_width: float = 0.05,
    max_peak_width: float = 2.0,
    smoothing_time: float = 0.0,
    smoothing_mz: float = 0.0,
    false_positive_ratio: float = 0.5,
    ignore_times: str | None = None,
    threads: int | None = None,
    mzuser_file: str | None = None,
):
    peak_detection_mzmine_gridmass_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        threads=threads,
        mzmine_user=mzuser_file,
    )
    return _format_tool_result("peak_detection_mzmine_gridmass", [output_dir])


# ============================= MZmine 峰检测 (ADAP) =============================
@mcp.tool(
    name="peak_detection_mzmine_adap",
    description="""
    Use MZmine 4 ADAP (Automated Data Analysis Pipeline) for chromatographic peak detection.

    ADAP uses a two-step approach:
    1. ADAP Chromatogram Builder: connects consecutive scans to build EICs
    2. Optional MinimumSearch Resolver: deconvolves overlapping peaks
       (MZmine 4 removed the ADAP wavelet/CWT resolver, GitHub issue #1817)

    Optional MS/MS spectra export (mgf/msp) via AdapMgf/AdapMspExportModule.

    Suitable for complex LC-MS datasets with co-eluting compounds.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save peak detection results
    - file_pattern: file name pattern (default "*.mzML")
    - ms1_noise_level: MS1 noise level (default 1000.0)
    - ms2_noise_level: MS2 noise level (default 100.0)
    - min_consecutive_scans: minimum consecutive scans for EIC (default 5)
    - min_intensity_consecutive: minimum intensity for consecutive scans (default 3000.0)
    - min_absolute_height: minimum absolute feature height (default 10000.0)
    - mz_tolerance_scan_to_scan: scan-to-scan m/z tolerance, absolute Da (default 0.003)
    - mz_tolerance_scan_to_scan_ppm: optional relative tolerance in ppm (default 0.0)
    - min_feature_height: minimum feature height for resolver (default 10000.0)
    - peak_duration_min: minimum peak duration in minutes (default 0.01)
    - peak_duration_max: maximum peak duration in minutes (default 10.0)
    - min_relative_height: MinimumSearch relative height ratio 0-1 (default 0.0, resolver only)
    - chromatographic_threshold: resolver chromatographic threshold (default 0.95; official 0.85)
    - min_search_range_rt: resolver minimum search range RT (default 0.05, official;
      0.0 实测必空表)
    - min_ratio_peak_top_edge: resolver min ratio of peak top/edge (default 0.0; official 1.7)
    - export_ms2: export MS/MS spectra to mgf/msp (default False)
    - export_ms2_format: "mgf" or "msp" (default "mgf")
    - skip_resolver: skip MinimumSearch deconvolution (default True; degraded path without auth)
    - mzuser_file: path to .mzuser file for MZmine.io authentication when required
      by the selected 4.x distribution or runtime

    Outputs:
    - EIC features or deconvolved features in output_dir
    - Optional ms2_spectra_{suffix}_{sample}.mgf/.msp in output_dir
    """
)
async def peak_detection_mzmine_adap_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    ms1_noise_level: float = 1000.0,
    ms2_noise_level: float = 100.0,
    min_consecutive_scans: int = 5,
    min_intensity_consecutive: float = 3000.0,
    min_absolute_height: float = 10000.0,
    mz_tolerance_scan_to_scan: float = 0.003,
    min_feature_height: float = 10000.0,
    peak_duration_min: Annotated[float, Field(description="Minimum chromatographic peak duration in MINUTES; convert measured seconds to minutes before setting; this is not XCMS peakwidth in seconds")] = 0.01,
    peak_duration_max: Annotated[float, Field(description="Maximum chromatographic peak duration in MINUTES, including the official MZmine resolver range")] = 10.0,
    min_relative_height: float = 0.0,
    chromatographic_threshold: float = 0.95,
    min_search_range_rt: float = 0.05,
    min_ratio_peak_top_edge: float = 0.0,
    export_ms2: bool = False,
    export_ms2_format: str = "mgf",
    skip_resolver: bool = True,
    threads: int | None = None,
    mzuser_file: str | None = None,
    mz_tolerance_scan_to_scan_ppm: float = 0.0,
    rt_start: float | None = None,
    rt_end: float | None = None,
    ms2_pairing_mz_tol: float = 0.01,
    ms2_pairing_mz_ppm_tol: float = 10.0,
    ms2_pairing_rt_tol: float = 0.2,
    ms2_pairing_rt_filter_mode: str = "feature_edges",
):
    peak_detection_mzmine_adap_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_consecutive_scans=min_consecutive_scans,
        min_intensity_consecutive=min_intensity_consecutive,
        min_absolute_height=min_absolute_height,
        mz_tolerance_scan_to_scan=mz_tolerance_scan_to_scan,
        mz_tolerance_scan_to_scan_ppm=mz_tolerance_scan_to_scan_ppm,
        min_feature_height=min_feature_height,
        peak_duration_min=peak_duration_min,
        peak_duration_max=peak_duration_max,
        min_relative_height=min_relative_height,
        chromatographic_threshold=chromatographic_threshold,
        min_search_range_rt=min_search_range_rt,
        min_ratio_peak_top_edge=min_ratio_peak_top_edge,
        export_ms2=export_ms2,
        export_ms2_format=export_ms2_format,
        skip_resolver=skip_resolver,
        threads=threads,
        mzmine_user=mzuser_file,
        rt_start=rt_start,
        rt_end=rt_end,
        ms2_pairing_mz_tol=ms2_pairing_mz_tol,
        ms2_pairing_mz_ppm_tol=ms2_pairing_mz_ppm_tol,
        ms2_pairing_rt_tol=ms2_pairing_rt_tol,
        ms2_pairing_rt_filter_mode=ms2_pairing_rt_filter_mode,
    )
    return _format_tool_result("peak_detection_mzmine_adap", [output_dir])


# ============================= MZmine 全流程数据预处理 =============================
@mcp.tool(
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
)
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


# ============================= MZmine Join Aligner 特征对齐 =============================
@mcp.tool(
    name="align_features_mzmine_joint_aligner",
    description="""
    Use MZmine 3/4 Join Aligner for cross-sample feature alignment.

    The Join Aligner matches features across samples based on m/z and RT similarity
    with weighted scoring, creating a unified aligned feature table.

    Parameters:
    - input_dir: directory containing .mzML files
    - output_dir: directory to save alignment results
    - file_pattern: file name pattern (default "*.mzML")
    - align_mz_tol: m/z tolerance for alignment, absolute Da (default 0.01)
    - align_rt_tol: RT tolerance for alignment in min (default 0.5, must be > 0)
    - align_mz_ppm_tol: m/z tolerance ppm component (default 9999999.0
      = m/z dimension effectively unconstrained, verified 2026-08-18;
      official loader default is 0.001 Da + 5 ppm; e.g. 5.0 tightens the window)
    - weight_mz: weight for m/z in scoring (default 5.0; 4.x Batch Wizard preset 100.0)
    - weight_rt: weight for RT in scoring (default 1.0; must not both be 0 with weight_mz)
    - require_same_charge: require same charge state for matching (default False)
    - require_same_id: require same compound ID for matching (default False)
    - compare_isotope_pattern: enable isotope-pattern scoring (default False; now truly
      effective via proper OptionalModuleParameter XML serialization)
    - compare_spectra_similarity: enable MS1/MS2 spectra similarity scoring (default False)
    - smoothing_time/smoothing_mz/false_positive_ratio/ignore_times: GridMass tuning
    - threads: number of threads (4.x multi-file defaults to 1, see notes)
    - mzuser_file: path to .mzuser file for MZmine.io authentication when required
      by the selected 4.x distribution or runtime

    Outputs:
    - Aligned feature table in output_dir
    """
)
async def align_features_mzmine_joint_aligner_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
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
    align_mz_tol: float = 0.01,
    align_rt_tol: float = 0.5,
    align_mz_ppm_tol: float = 9999999.0,
    weight_mz: float = 5.0,
    weight_rt: float = 1.0,
    require_same_charge: bool = False,
    require_same_id: bool = False,
    compare_isotope_pattern: bool = False,
    compare_spectra_similarity: bool = False,
    threads: int | None = None,
    mzuser_file: str | None = None,
):
    align_features_mzmine_joint_aligner_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        ms1_noise_level=ms1_noise_level,
        ms2_noise_level=ms2_noise_level,
        min_height=min_height,
        mz_tolerance=mz_tolerance,
        min_peak_width=min_peak_width,
        max_peak_width=max_peak_width,
        smoothing_time=smoothing_time,
        smoothing_mz=smoothing_mz,
        false_positive_ratio=false_positive_ratio,
        ignore_times=ignore_times,
        align_mz_tol=align_mz_tol,
        align_rt_tol=align_rt_tol,
        align_mz_ppm_tol=align_mz_ppm_tol,
        weight_mz=weight_mz,
        weight_rt=weight_rt,
        require_same_charge=require_same_charge,
        require_same_id=require_same_id,
        compare_isotope_pattern=compare_isotope_pattern,
        compare_spectra_similarity=compare_spectra_similarity,
        threads=threads,
        mzmine_user=mzuser_file,
    )
    return _format_tool_result("align_features_mzmine_joint_aligner", [output_dir])


# ============================= DeepMASS2 深度学习注释 =============================
@mcp.tool(
    name="deepmass_annotation",
    description="""
    Use DeepMASS2 for deep learning-based annotation of differential metabolite spectra.

    Unlike spectral_annotation (which uses GNPS library cosine matching and only
    identifies known compounds), this tool uses Spec2Vec semantic similarity search
    to predict structurally related candidate metabolites for completely unknown
    compounds.

    Parameters:
    - input_dir: directory containing differential_spectra.mgf file
    - output_dir: directory to save annotation result CSV files

    Outputs:
    - One CSV file per query spectrum containing: Title, MolecularFormula,
      CanonicalSMILES, InChIKey, Formula Score, Structure Score, Consensus Score, DeepMASS_raw
    """
)
async def deepmass_annotation_tool(
    input_dir: str,
    output_dir: str,
):
    deepmass_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
    )
    return _format_tool_result("deepmass_annotation", [output_dir])


# ============================= KPIC2 峰检测 =============================
@mcp.tool(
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
)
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


# ============================= PITracer 纯离子示踪 =============================
@mcp.tool(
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
)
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


# ============================= TracMass 追踪算法峰检测 =============================
@mcp.tool(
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
)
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


# ============================= PeakOnly 深度学习峰检测 =============================
@mcp.tool(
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
)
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


# ============================= CAMERA 冗余特征过滤 =============================
@mcp.tool(
    name="redundant_feature_filtering_camera",
    description="""
    Use CAMERA (Collection of Algorithms for MEtabolite pRofile Annotation) for redundant feature filtering and annotation of LC-MS metabolomics data.

    CAMERA annotates isotope peaks, adducts, and in-source fragments by grouping co-eluting signals into pseudospectra, then applying rule-based annotation. This identifies which features belong to the same metabolite, enabling downstream merging of redundant signals.

    Workflow:
    1. Pseudospectrum grouping (groupFWHM) — groups peaks by retention time window
    2. Isotope annotation (findIsotopes) — identifies 13C, 34S isotope peaks within pseudospectra
    3. EIC correlation verification (groupCorr) — validates co-elution via Pearson correlation
    4. Adduct annotation (findAdducts) — matches observed m/z to known adduct rules
    5. Neutral loss screening (findNeutralLoss) — detects H2O, CO2, NH3 losses
    6. Redundant feature marking — labels isotope peaks, in-source fragments, and multimers

    Reference: Kuhl et al. "CAMERA: an integrated strategy for compound spectra extraction and annotation of LC-MS data sets." Analytical Chemistry, 2012, 84(1), 283–289.

    Parameters:
    - input_dir: directory containing peak table CSV files (must have mz, rt, intensity columns)
    - output_dir: directory to save annotated peak tables and redundancy reports
    - file_pattern: file matching pattern (default "*.csv")
    - polarity: ionization mode — "positive" or "negative" (default "positive")
    - ppm: mass accuracy in ppm (default 10.0)
    - mzabs: absolute m/z tolerance in Da (default 0.01)
    - perfwhm: FWHM model peak width coefficient (default 0.6)
    - cor_eic_th: EIC Pearson correlation threshold for pseudospectrum validation (default 0.75)
    - sigma: standard deviation multiplier for RT window (default 6.0)
    - maxcharge: maximum charge state (default 3)
    - maxiso: maximum number of isotopes to annotate (default 4)
    - filter_by_ips: mark in-source products as redundant (default True)
    - max_peaks_per_pcgroup: max number of peaks per pseudospectrum (PC) group (default 50)
    - engine: execution engine — "auto" (R preferred via the official CAMERA package, invoked through Rscript; falls back to Python), "r" (force R), or "python" (force Python fallback) (default "auto")
    - raw_dir: real mzML directory (passed through only; the R path currently does not use it) (default None)

    Outputs:
    - {sample}_camera_annotated.csv: peak table with pcgroup, isotopes, adduct, is_redundant columns
    - {sample}_camera_pcgroups.csv: pseudospectrum group summary
    - {sample}_camera_redundant.csv: list of redundant features
    - all_camera_annotated.csv: merged annotated peak table (per-sample, all samples concatenated)
    - feature_table_filtered.csv: ALIGNED-level feature table with redundant features removed (majority vote across samples). This is the primary input for downstream Stage 4 (Missing Value Imputation). Format matches XCMS feature_table.csv: feature_id, mz, rt_med, sample columns.
    - camera_summary.txt: statistics summary
    """
)
async def redundant_feature_filtering_camera_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: Literal["positive", "negative"] = "positive",
    ppm: float = 10.0,
    mzabs: float = 0.01,
    perfwhm: float = 0.6,
    cor_eic_th: float = 0.75,
    sigma: float = 6.0,
    maxcharge: int = 3,
    maxiso: int = 4,
    filter_by_ips: bool = True,
    max_peaks_per_pcgroup: int = 50,
    engine: str = "auto",
    raw_dir: str | None = None,
):
    redundant_feature_filtering_camera_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        perfwhm=perfwhm,
        cor_eic_th=cor_eic_th,
        sigma=sigma,
        maxcharge=maxcharge,
        maxiso=maxiso,
        filter_by_ips=filter_by_ips,
        max_peaks_per_pcgroup=max_peaks_per_pcgroup,
        engine=engine,
        raw_dir=raw_dir,
    )
    return _format_tool_result("redundant_feature_filtering_camera", [output_dir])


# ============================= RAMClust 特征聚类 =============================
@mcp.tool(
    name="redundant_feature_filtering_ramclust",
    description="""
    Use RAMClust (R-based Mass Spectrometry Feature Clustering) to cluster redundant features into compound spectra based on retention time similarity and cross-sample intensity correlation.

    RAMClust groups features that originate from the same metabolite by combining RT similarity (exponential decay model) and correlational patterns of feature intensities across samples. Unlike CAMERA's rule-based approach, RAMClust is fully data-driven and does not require adduct rule tables.

    Workflow:
    1. Build feature × sample intensity matrix from multiple peak table CSVs
    2. Missing value imputation (1/2 minimum detection intensity)
    3. Blank filtering — remove features where sample/blank ratio < 3
    4. QC-CV filtering — remove features with high variation in QC samples
    5. Normalization (TIC, quantile, or none)
    6. Compute joint similarity matrix: S = (1-sr)*|correlation| + sr*RT_similarity
    7. Hierarchical clustering + dynamic tree cutting
    8. Spectrum collapse — merge member intensities into compound-level quantification
    9. Main peak inference — identify the most likely molecular ion per cluster

    Reference: Broeckling et al. "RAMClust: A Novel Feature Clustering Method Enables Spectral-Matching-Based Annotation for Metabolomics Data." Analytical Chemistry, 2014, 86(14), 6812–6817.

    Parameters:
    - input_dir: directory containing multiple sample peak table CSV files
    - output_dir: directory to save clustering results
    - file_pattern: file matching pattern (default "*.csv")
    - st: RT similarity decay factor sigma_t (default 5.0)
    - sr: correlation weight in joint distance, 0-1 (default 0.5)
    - maxt: maximum RT difference in minutes (default 2.0)
    - deep_split: dynamic tree cut depth 0-4, higher = more clusters (default 2)
    - min_module_size: minimum features per cluster (default 2)
    - cor_method: correlation method — "pearson" or "spearman" (default "pearson")
    - linkage_method: HCA linkage — "average", "complete", "single", "ward" (default "average")
    - normalize_method: normalization — "none", "TIC", "quantile" (default "none")
    - qc_tag: string tag to identify QC samples in filenames (default "QC")
    - blank_tag: string tag to identify blank samples in filenames (default "Blank")
    - cv_threshold: QC CV threshold for feature filtering (default 0.3)
    - collapse_method: spectrum collapse — "max", "sum", "mean", "median", "apex" (default "max")
    - blocksize: block size for the clustering correlation computation (default 2000)
    - engine: execution engine — "auto" (R preferred via the official RAMClustR 1.3.4 package, invoked through Rscript; falls back to Python), "r" (force R), or "python" (force Python fallback) (default "auto")
    - Unit note: st/maxt are in minutes for the Python engine and in seconds for the R engine (units differ, no conversion is applied)

    Outputs:
    - feature_intensity_matrix.csv: feature × sample intensity matrix
    - ramclust_clusters.csv: cluster assignment for each feature
    - ramclust_compound_spectra.csv: compound-level spectral summary
    - ramclust_compound_intensities.csv: compound × sample intensity matrix
    - ramclust_filtered_features.csv: features removed by blank/CV filtering
    - ramclust_summary.txt: statistics summary

    Notes:
    - Requires multiple sample files for correlation computation
    - At least 2 sample files are needed for meaningful clustering
    - QC and blank filtering are optional — will be skipped if no matching samples found
    """
)
async def redundant_feature_filtering_ramclust_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    st: float = 5.0,
    sr: float = 0.5,
    maxt: float = 2.0,
    deep_split: int = 2,
    min_module_size: int = 2,
    cor_method: str = "pearson",
    linkage_method: str = "average",
    normalize_method: str = "none",
    qc_tag: str | None = "QC",
    blank_tag: str | None = "Blank",
    cv_threshold: float = 0.3,
    feature_filter_blanks: bool = True,
    feature_filter_cv: bool = True,
    collapse_method: str = "max",
    max_features: int = 8000,
    blocksize: int = 2000,
    engine: str = "auto",
):
    redundant_feature_filtering_ramclust_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        st=st,
        sr=sr,
        maxt=maxt,
        deep_split=deep_split,
        min_module_size=min_module_size,
        cor_method=cor_method,
        linkage_method=linkage_method,
        normalize_method=normalize_method,
        qc_tag=qc_tag,
        blank_tag=blank_tag,
        cv_threshold=cv_threshold,
        feature_filter_blanks=feature_filter_blanks,
        feature_filter_cv=feature_filter_cv,
        collapse_method=collapse_method,
        max_features=max_features,
        blocksize=blocksize,
        engine=engine,
    )
    return _format_tool_result("redundant_feature_filtering_ramclust", [output_dir])


# ============================= mzAnnotation 精确质量注释 =============================
@mcp.tool(
    name="redundant_feature_filtering_mzannotation",
    description="""
    Use mzAnnotation for high-resolution mass spectrometry m/z putative annotation. Calculates possible molecular masses from observed m/z values by iterating through all known adduct, isotope, and chemical transformation rules.

    Unlike CAMERA (which relies on RT co-elution and pseudospectra) and RAMClust (which uses cross-sample correlation patterns), mzAnnotation performs pure mass-based annotation suitable for high-resolution instruments (Orbitrap, FT-ICR, Q-TOF with >30k resolution).

    Workflow:
    1. Load peak table CSV
    2. For each observed m/z, iterate through all 58 official adduct rules (42 positive-mode and 16 negative-mode)
    3. For each adduct, calculate possible neutral mass: M = (mz * |charge| - massdiff) / nmol
    4. Cross-predict: for each neutral mass, search for other features matching alternative adduct forms
    5. Isotope annotation: identify 13C, 15N, 34S, 37Cl, 81Br isotope peaks
    6. Chemical transformation annotation: methylation, acetylation, glucuronidation, etc.
    7. Score and rank hypotheses by mass error and adduct likelihood (oidscore)
    8. Mark redundant features (isotopes, in-source fragments, non-quasi-molecular ions)

    Reference: mzAnnotation R package (aberHRML/jasenfinch). https://aberhrml.github.io/mzAnnotation/

    Parameters:
    - input_dir: directory containing peak table CSV files
    - output_dir: directory to save annotation results
    - file_pattern: file matching pattern (default "*.csv")
    - polarity: ionization mode — "positive" or "negative" (default "positive")
    - ppm: mass accuracy in ppm for HRMS data (default 5.0)
    - mzabs: absolute m/z tolerance in Da (default 0.001)
    - max_annotations_per_feature: max annotations retained per feature (default 5)
    - include_isotopes: include isotope annotations (default True)
    - include_transformations: include chemical transformation annotations (default True)
    - filter_redundant_adducts: mark non-quasi-molecular features as redundant (default True)
    - mass_range: valid neutral mass range in Da, e.g. (50, 2000) (default None = auto)
    - charge_range: valid charge range (min, max) (default (1, 3))
    - min_oidscore: minimum adduct likelihood score (default 0.3)
    - engine: execution engine — "auto" (R preferred via the official mzAnnotation R package, invoked through Rscript; falls back to Python), "r" (force R), or "python" (force Python fallback) (default "auto")

    Outputs:
    - {sample}_mzannotation_annotated.csv: peak table with best_adduct, neutral_mass, is_redundant
    - {sample}_mzannotation_hypotheses.csv: all annotation hypotheses per feature
    - {sample}_mzannotation_redundant.csv: list of redundant features with reasons
    - all_mzannotation_annotated.csv: merged annotated peak table
    - mzannotation_summary.txt: statistics summary

    Notes:
    - Best suited for high-resolution MS data (sub-ppm mass accuracy)
    - For low-resolution data, increase ppm to 10-20 and mzabs to 0.01
    - The adduct rule table includes all 58 official adduct_rules() entries (42 positive-mode and 16 negative-mode adducts)
    """
)
async def redundant_feature_filtering_mzannotation_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: Literal["positive", "negative"] = "positive",
    ppm: float = 5.0,
    mzabs: float = 0.001,
    max_annotations_per_feature: int = 5,
    include_isotopes: bool = True,
    include_transformations: bool = True,
    filter_redundant_adducts: bool = True,
    mass_range_min: float | None = None,
    mass_range_max: float | None = None,
    charge_min: int = 1,
    charge_max: int = 3,
    min_oidscore: float = 0.3,
    max_features: int = 15000,
    engine: str = "auto",
):
    mass_range = None
    if mass_range_min is not None and mass_range_max is not None:
        mass_range = (mass_range_min, mass_range_max)

    redundant_feature_filtering_mzannotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        polarity=polarity,
        ppm=ppm,
        mzabs=mzabs,
        max_annotations_per_feature=max_annotations_per_feature,
        include_isotopes=include_isotopes,
        include_transformations=include_transformations,
        filter_redundant_adducts=filter_redundant_adducts,
        mass_range=mass_range,
        charge_range=(charge_min, charge_max),
        min_oidscore=min_oidscore,
        max_features=max_features,
        engine=engine,
    )
    return _format_tool_result("redundant_feature_filtering_mzannotation", [output_dir])


def _parse_step3_kwargs_json(value: str | None, name: str) -> dict | None:
    """解析子工具 JSON 参数串为 dict；None 时返回 None，非法/非对象 JSON 抛 ValueError。"""
    if value is None:
        return None
    try:
        parsed = _json.loads(value)
    except _json.JSONDecodeError as exc:
        raise ValueError(f"{name} 不是合法 JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{name} 必须是一个 JSON 对象（dict），实际为 {type(parsed).__name__}")
    return parsed


# ============================= 冗余特征过滤综合管线 =============================
@mcp.tool(
    name="redundant_feature_filtering_pipeline",
    description="""[Category: redundant_feature_filtering]
    Run the complete redundant feature filtering pipeline: CAMERA → mzAnnotation → RAMClust.

    This pipeline applies three complementary redundant feature filtering approaches sequentially:
    1. CAMERA — rule-based annotation (isotopes, adducts, neutral losses) using pseudospectra
    2. mzAnnotation — high-resolution mass-based putative annotation using exact mass calculation
    3. RAMClust — data-driven clustering based on RT similarity and cross-sample intensity correlation

    Each tool's output is saved in its own subdirectory under output_dir. A combined redundant feature report is generated at the end.

    Use this pipeline when you need comprehensive redundant feature identification combining chromatographic (CAMERA), mass spectrometric (mzAnnotation), and statistical (RAMClust) evidence.

    Parameters:
    - input_dir: directory containing peak table CSV files
    - output_dir: root output directory (results saved in camera/, mzannotation/, ramclust/ subdirs)
    - file_pattern: file matching pattern (default "*.csv")
    - polarity: ionization mode — "positive" or "negative" (default "positive")
    - camera_kwargs_json: JSON object string passed as extra kwargs to the CAMERA sub-tool (default None)
    - mzannotation_kwargs_json: JSON object string passed as extra kwargs to the mzAnnotation sub-tool (default None)
    - ramclust_kwargs_json: JSON object string passed as extra kwargs to the RAMClust sub-tool (default None)
    - engine: global engine switch injected into each sub-tool's kwargs (unless that sub-tool already specifies "engine") — "auto" | "r" | "python" (default "auto")

    Outputs:
    - output_dir/camera/: CAMERA annotated peak tables and pseudospectrum summaries
    - output_dir/mzannotation/: mzAnnotation hypotheses and redundancy reports
    - output_dir/ramclust/: RAMClust cluster assignments and compound spectra

    Notes:
    - Each stage runs independently; failure in one stage does not stop the pipeline
    - For parameter customization of individual tools, use the specific tool instead
    """
)
async def redundant_feature_filtering_pipeline_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.csv",
    polarity: Literal["positive", "negative"] = "positive",
    camera_kwargs_json: str | None = None,
    mzannotation_kwargs_json: str | None = None,
    ramclust_kwargs_json: str | None = None,
    engine: str = "auto",
):
    camera_kwargs = _parse_step3_kwargs_json(camera_kwargs_json, "camera_kwargs_json")
    mzannotation_kwargs = _parse_step3_kwargs_json(mzannotation_kwargs_json, "mzannotation_kwargs_json")
    ramclust_kwargs = _parse_step3_kwargs_json(ramclust_kwargs_json, "ramclust_kwargs_json")
    for kwargs in (camera_kwargs, mzannotation_kwargs, ramclust_kwargs):
        if kwargs is not None and "engine" not in kwargs:
            kwargs["engine"] = engine
    redundant_feature_filtering_pipeline_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        polarity=polarity,
        camera_kwargs=camera_kwargs,
        mzannotation_kwargs=mzannotation_kwargs,
        ramclust_kwargs=ramclust_kwargs,
    )
    return _format_tool_result("redundant_feature_filtering_pipeline", [output_dir])


# ============================= step4 同位素识别（新增，算法复现） =============================
@mcp.tool(
    name="isotope_identification_isoxpress",
    description="""[Category: isotope_identification]
    IsoXpress 算法复现+工程完善（查无官方出处）：在特征表中检测同位素簇（Δm≈1.0033548378/z Da 的 M/M+1/M+2 系列）。
    按强度降序锚峰 + RT 窗口 + 样本强度轮廓相关分配簇；可选 max_charge 电荷遍历选最优方案、
    M1/M0 丰度比校验（check_ratio）与强度单调递减约束（monotonic）。核心结果：isotope_identification_isoxpress_result.csv。""",
)
async def isotope_identification_isoxpress_tool(
    input_dir: str,
    output_dir: str,
    charge: int = 1,
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    corr_threshold: float = 0.5,
    max_charge: int = 3,
    check_ratio: bool = False,
    ratio_tolerance: float = 0.5,
    monotonic: bool = False,
):
    isotope_identification_isoxpress_impl(
        input_dir=input_dir, output_dir=output_dir, charge=charge,
        mz_tol_ppm=mz_tol_ppm, rt_tol=rt_tol, corr_threshold=corr_threshold,
        max_charge=max_charge, check_ratio=check_ratio,
        ratio_tolerance=ratio_tolerance, monotonic=monotonic,
    )
    return _format_tool_result("isotope_identification_isoxpress", [output_dir])


@mcp.tool(
    name="isotope_identification_tarmet",
    description="""[Category: isotope_identification]
    TarMet 官方算法（R 优先）+ Python 回退：有原始 MS 文件（raw_data_dir 或 input_dir 下 *.mzML/*.mzXML/*.cdf）
    且 Rscript/官方 R 包可用时，用官方 TarMet R 算法做靶向同位素定量（tarmet_r_peaks.csv / tarmet_r_summary.csv）；
    否则按 mz/rt 窗口在特征表中匹配目标（targets 参数或 targets.csv）。
    max_iso：R 路径同位素窗口宽度（M0..M(max_iso-1)），默认 4（M0..M3）；13C6 全标记需设 7 及以上。
    核心结果：isotope_identification_tarmet_result.csv。""",
)
async def isotope_identification_tarmet_tool(
    input_dir: str,
    output_dir: str,
    targets: list | None = None,
    targets_csv: str = "targets.csv",
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    raw_data_dir: str = "",
    mode: str = "targeted",
    charge: int = 1,
    resolution: float = 50000.0,
    max_iso: int = 4,
):
    isotope_identification_tarmet_impl(
        input_dir=input_dir, output_dir=output_dir, targets=targets,
        targets_csv=targets_csv, mz_tol_ppm=mz_tol_ppm, rt_tol=rt_tol,
        raw_data_dir=raw_data_dir, mode=mode, charge=charge, resolution=resolution,
        max_iso=max_iso,
    )
    return _format_tool_result("isotope_identification_tarmet", [output_dir])


@mcp.tool(
    name="isotope_identification_assayr",
    description="""[Category: isotope_identification]
    AssayR 官方 R 包（R 优先）+ Python 回退：有 mzML 文件（raw_data_dir 或 input_dir）且 AssayR 包可用时，
    用官方 R 包做稳定同位素示踪定量（result1.csv → assayr_area_matrix.csv）；否则对同位素簇计算
    M0/M1/M2 占比 + ^13C 理论分布与 M1 富集度。核心结果：isotope_identification_assayr_result.csv。""",
)
async def isotope_identification_assayr_tool(
    input_dir: str,
    output_dir: str,
    charge: int = 1,
    mz_tol_ppm: float = 10.0,
    rt_tol: float = 30.0,
    corr_threshold: float = 0.5,
    config_csv: str = "",
    raw_data_dir: str = "",
    c13_max: int = 3,
    n15_max: int = 0,
    h2_max: int = 0,
):
    isotope_identification_assayr_impl(
        input_dir=input_dir, output_dir=output_dir, charge=charge,
        mz_tol_ppm=mz_tol_ppm, rt_tol=rt_tol, corr_threshold=corr_threshold,
        config_csv=config_csv, raw_data_dir=raw_data_dir,
        c13_max=c13_max, n15_max=n15_max, h2_max=h2_max,
    )
    return _format_tool_result("isotope_identification_assayr", [output_dir])


# ============================= step5 谱峰对齐（新增） =============================
@mcp.tool(
    name="peak_alignment_xcms_loess",
    description="""[Category: peak_alignment]
    Legacy/custom CSV 级保留时间校正：对多个运行级特征表按 m/z 匹配，
    拟合 m/z-中心化 RT 偏差并校正合并。该工具不等价于 xcms::adjustRtime(PeakGroupsParam)。
    核心结果：peak_alignment_xcms_loess_result.csv。
    rt_outlier_k: RT 合理性护栏（MAD 倍数），剔除残差超阈值的异常匹配对后重拟合，
    防止 m/z 容差过松产生荒谬校正；设 0 关闭。""",
)
async def peak_alignment_xcms_loess_tool(
    input_dir: str,
    output_dir: str,
    mz_tol: float = 0.01,
    span: float = 0.6,
    min_matches: int = 10,
    rt_outlier_k: float = 3.0,
    reference_file: str | None = None,
):
    peak_alignment_xcms_loess_impl(
        input_dir=input_dir, output_dir=output_dir, mz_tol=mz_tol,
        span=span, min_matches=min_matches, rt_outlier_k=rt_outlier_k,
        reference_file=reference_file,
    )
    return _format_tool_result("peak_alignment_xcms_loess", [output_dir])


@mcp.tool(
    name="peak_alignment_xcms_obiwarp",
    description="""[Category: peak_alignment]
    XCMS retention-time alignment via the obiwarp curve method at mzML level.
    基于 xcms 的保留时间对齐（ObiwarpParam 曲线法，mzML 级输入）。

    Workflow / 流程概述:
    mzML → CentWave 峰检测 → ObiwarpParam RT 对齐 → PeakDensity 峰分组 → 补峰 → feature_table.csv + peak_alignment_xcms_obiwarp_quality_summary.txt。

    Parameters / 参数:
    - input_dir: directory containing .mzML files（包含 mzML 文件的输入目录）
    - output_dir: directory to save output files（输出目录）
    - file_pattern: mzML 文件匹配模式，默认使用 R 正则 "\\.mzML$"
    - blank_pattern: 空白样本文件名模式，默认为 "Blank"
    - n_cores: 并行处理核心数，默认 None（使用所有可用核心减一）
    - ppm: 质量精度，默认为 10 ppm
    - peakwidth: 预期峰宽范围（秒），默认为 (5, 20)
    - snthresh: 峰检测信噪比阈值，默认为 10
    - prefilter: CentWave 预过滤（最少扫描数, 最低强度），默认为 (3, 100)
    - bin_size: obiwarp 对齐的分箱大小，默认为 1.0
    - center_sample: 对齐参考样本索引，默认 None（由 xcms 自动选接近样本数中位数的样本）
    - dist_fun: obiwarp 距离函数，默认为 "cor_opt"
    - local_alignment: 是否启用局部对齐，默认为 False
    - rtime_difference_threshold: 样本间最大可接受 RT 差（秒），默认为 5.0
    - bw: 峰分组带宽，默认为 5
    - min_fraction: 峰分组所需最小样本比例，默认为 0.5
    - min_samples: 峰分组所需最小样本数，默认为 2

    Output files / 输出文件 (written to output_dir):
    - feature_table.csv — feature quantification table（特征定量表）
    - feature_definitions.csv / feature_values_into.csv — canonical XCMS feature metadata and abundance matrix
    - xcms_object.rds / xcms_process_history.txt — canonical XCMS object and processing history
    - peak_alignment_xcms_obiwarp_quality_summary.txt — diagnostic quality report（质量摘要）
    """
)
async def peak_alignment_xcms_obiwarp_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    bin_size: float = 1.0,
    center_sample: int | None = None,
    dist_fun: str = "cor_opt",
    local_alignment: bool = False,
    rtime_difference_threshold: float = 5.0,
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
):
    peak_alignment_xcms_obiwarp_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        blank_pattern=blank_pattern,
        n_cores=n_cores,
        ppm=ppm,
        peakwidth=peakwidth,
        snthresh=snthresh,
        prefilter=prefilter,
        bin_size=bin_size,
        center_sample=center_sample,
        dist_fun=dist_fun,
        local_alignment=local_alignment,
        rtime_difference_threshold=rtime_difference_threshold,
        bw=bw,
        min_fraction=min_fraction,
        min_samples=min_samples,
        metadata_csv=metadata_csv, grouping_scope=grouping_scope,
        group_bin_size=group_bin_size, group_ppm=group_ppm,
    )
    return _format_tool_result("peak_alignment_xcms_obiwarp", [output_dir])


@mcp.tool(
    name="peak_alignment_xcms_loess_peakgroups",
    description="""[Category: peak_alignment]
    XCMS retention-time alignment via the PeakGroupsParam / official LOESS peak-groups method at mzML level.
    基于 xcms 的保留时间对齐（PeakGroupsParam / 官方 LOESS 峰组法，mzML 级输入）。

    Workflow / 流程概述:
    mzML → CentWave 峰检测 → 初始分组（hook peaks）→ PeakGroupsParam LOESS RT 对齐 → 最终再分组 → 补峰 → feature_table.csv + peak_alignment_xcms_loess_peakgroups_quality_summary.txt。

    Parameters / 参数:
    - input_dir: directory containing .mzML files（包含 mzML 文件的输入目录）
    - output_dir: directory to save output files（输出目录）
    - file_pattern: mzML 文件匹配模式，默认使用 R 正则 "\\.mzML$"
    - blank_pattern: 空白样本文件名模式，默认为 "Blank"
    - n_cores: 并行处理核心数，默认 None（使用所有可用核心减一）
    - ppm: 质量精度，默认为 10 ppm
    - peakwidth: 预期峰宽范围（秒），默认为 (5, 20)
    - snthresh: 峰检测信噪比阈值，默认为 10
    - prefilter: CentWave 预过滤（最少扫描数, 最低强度），默认为 (3, 100)
    - span: LOESS 平滑参数 span（PeakGroupsParam），默认为 0.2
    - peakgroups_min_fraction: 初始分组（hook peaks）所需的最小样本比例，用于定义参考峰群，默认为 0.9
    - extra_peaks: 每个参考峰群额外允许的峰数（PeakGroupsParam extraPeaks），默认为 1
    - family: LOESS 拟合使用的分布族（"gaussian" 或 "symmetric"），默认为 "gaussian"
    - bw: 峰分组带宽，默认为 5
    - min_fraction: 峰分组所需最小样本比例，默认为 0.5
    - min_samples: 峰分组所需最小样本数，默认为 2

    Output files / 输出文件 (written to output_dir):
    - feature_table.csv — feature quantification table（特征定量表）
    - feature_definitions.csv / feature_values_into.csv — canonical XCMS feature metadata and abundance matrix
    - xcms_object.rds / xcms_process_history.txt — canonical XCMS object and processing history
    - peak_alignment_xcms_loess_peakgroups_quality_summary.txt — diagnostic quality report（质量摘要）
    """
)
async def peak_alignment_xcms_loess_peakgroups_tool(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    blank_pattern: str = "Blank",
    n_cores: int | None = None,
    ppm: float = 10,
    peakwidth: tuple = (5, 20),
    snthresh: float = 10,
    prefilter: tuple = (3, 100),
    span: float = 0.2,
    peakgroups_min_fraction: float = 0.9,
    extra_peaks: float = 1,
    family: str = "gaussian",
    bw: float = 5,
    min_fraction: float = 0.5,
    min_samples: int = 2,
    metadata_csv: str | None = None,
    grouping_scope: str = "pooled",
    group_bin_size: float | None = None,
    group_ppm: float | None = None,
):
    peak_alignment_xcms_loess_peakgroups_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        file_pattern=file_pattern,
        blank_pattern=blank_pattern,
        n_cores=n_cores,
        ppm=ppm,
        peakwidth=peakwidth,
        snthresh=snthresh,
        prefilter=prefilter,
        span=span,
        peakgroups_min_fraction=peakgroups_min_fraction,
        extra_peaks=extra_peaks,
        family=family,
        bw=bw,
        min_fraction=min_fraction,
        min_samples=min_samples,
        metadata_csv=metadata_csv, grouping_scope=grouping_scope,
        group_bin_size=group_bin_size, group_ppm=group_ppm,
    )
    return _format_tool_result("peak_alignment_xcms_loess_peakgroups", [output_dir])


@mcp.tool(
    name="peak_alignment_fft",
    description="""[Category: peak_alignment]
    基于 FFT 互相关的整体保留时间偏移估计与校正（numpy 实现）。
    核心结果：peak_alignment_fft_result.csv。""",
)
async def peak_alignment_fft_tool(
    input_dir: str,
    output_dir: str,
    rt_bin_width: float = 2.0,
    max_shift: float = 200.0,
    reference_file: str | None = None,
):
    peak_alignment_fft_impl(
        input_dir=input_dir, output_dir=output_dir, rt_bin_width=rt_bin_width,
        max_shift=max_shift, reference_file=reference_file,
    )
    return _format_tool_result("peak_alignment_fft", [output_dir])


@mcp.tool(
    name="peak_alignment_dtw",
    description="""[Category: peak_alignment]
    基于动态时间规整（DTW）的保留时间对齐（numpy 手写带状 DTW）。
    核心结果：peak_alignment_dtw_result.csv。""",
)
async def peak_alignment_dtw_tool(
    input_dir: str,
    output_dir: str,
    rt_bin_width: float = 2.0,
    dtw_max_shift: float = 200.0,
    reference_file: str | None = None,
):
    peak_alignment_dtw_impl(
        input_dir=input_dir, output_dir=output_dir, rt_bin_width=rt_bin_width,
        dtw_max_shift=dtw_max_shift, reference_file=reference_file,
    )
    return _format_tool_result("peak_alignment_dtw", [output_dir])


# ============================= step6 缺失值填补（新增） =============================
@mcp.tool(
    name="missing_value_imputation_missforest",
    description="""[Category: missing_value_imputation]
    基于 R missForest（随机森林迭代）的缺失值填补。
    核心结果：missing_value_imputation_missforest_result.csv。""",
)
async def missing_value_imputation_missforest_tool(
    input_dir: str,
    output_dir: str,
    maxiter: int = 10,
    ntree: int = 100,
    seed: int = 123,
):
    missing_value_imputation_missforest_impl(
        input_dir=input_dir, output_dir=output_dir,
        maxiter=maxiter, ntree=ntree, seed=seed,
    )
    return _format_tool_result("missing_value_imputation_missforest", [output_dir])


@mcp.tool(
    name="missing_value_imputation_bpca",
    description="""[Category: missing_value_imputation]
    基于 R pcaMethods::pca(method="bpca")（贝叶斯 PCA）的缺失值填补。
    核心结果：missing_value_imputation_bpca_result.csv。""",
)
async def missing_value_imputation_bpca_tool(
    input_dir: str,
    output_dir: str,
    n_components: int = 5,
    scale: str = "none",
    seed: int = 123,
):
    missing_value_imputation_bpca_impl(
        input_dir=input_dir, output_dir=output_dir,
        n_components=n_components, scale=scale, seed=seed,
    )
    return _format_tool_result("missing_value_imputation_bpca", [output_dir])


# ============================= step7 批次效应校正（新增） =============================
@mcp.tool(
    name="batch_effect_correction_waveica",
    description="""[Category: batch_effect_correction]
    WaveICA 批次效应校正（官方 R 包优先）：多批次且有 batch 标签走官方 WaveICA 1.0
    （modwt 小波多尺度分解 + JADE stICA，逐尺度按批次标签 F 检验去除相关成分，可选
    group 保护）；无批次/单批次但有进样序走官方 WaveICA2.0（GAM 平滑 r.sq>=Cutoff 判
    进样序漂移成分，无需批次标签）。两官方包已装 rlib_B；包不可用/数据不满足/失败时
    回退 Python 近似实现（FastICA 一次性分解 + ANOVA 批次相关识别；无小波分解，
    FastICA 不等于官方 JADE；log2 与 clip>=0 为非官方外围处理）。
    核心结果：batch_effect_correction_waveica_result.csv。""",
)
async def batch_effect_correction_waveica_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    n_components: int = 10,
    batch_pvalue: float = 0.05,
    seed: int = 123,
):
    batch_effect_correction_waveica_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, n_components=n_components,
        batch_pvalue=batch_pvalue, seed=seed,
    )
    return _format_tool_result("batch_effect_correction_waveica", [output_dir])


@mcp.tool(
    name="batch_effect_correction_metnormalizer",
    description="""[Category: batch_effect_correction]
    MetNormalizer 批次效应校正（官方 R 包优先）：有 QC 样本时走官方 metNor 无头调用
    （原始强度除法校正 y'=y/ypredict；逐峰以与该峰 Pearson 最相关的 top-multiple 个峰
    （multiple=5 默认）或进样序（multiple=1）为自变量，QC 样本训练 e1071 svm（RBF、
    C=1、epsilon=0.1、gamma=1/n_predictors、scale=TRUE）；dimension1 默认乘回原始 QC
    逐峰中位数保持强度量级；非正值置 0；无批次列、整表一次训练）。公共入口必须有至少3个QC、
    覆盖全部样本的metadata和有限输入。multiple=1必须提供真实、有限且唯一的进样顺序；
    multiple>=2使用相关峰、至少2个特征，不要求进样顺序或批次，不用软件行索引训练；
    缺进样顺序本身不阻塞该模式，接口中的软件行索引不等于实测顺序。无QC直接报错，不宣告校正成功。Python 路径为
    sklearn SVR 等价近似（求解器与 e1071 不同，数值非逐位一致）。
    核心结果：batch_effect_correction_metnormalizer_result.csv。""",
)
async def batch_effect_correction_metnormalizer_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    svr_c: float = 1.0,
    svr_gamma: float | None = None,
    seed: int = 123,
    multiple: int = 5,
    epsilon: float = 0.1,
    dimension1: bool = True,
    minfrac_qc: float = 0.0,
    minfrac_sample: float = 0.0,
    optimization: bool = True,
    threads: int = 3,
    qc_validation: str = "none",
    allow_backend_fallback: bool = True,
):
    batch_effect_correction_metnormalizer_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, svr_c=svr_c, svr_gamma=svr_gamma, seed=seed,
        multiple=multiple, epsilon=epsilon, dimension1=dimension1,
        minfrac_qc=minfrac_qc, minfrac_sample=minfrac_sample, optimization=optimization, threads=threads,
        qc_validation=qc_validation, allow_backend_fallback=allow_backend_fallback,
    )
    return _format_tool_result("batch_effect_correction_metnormalizer", [output_dir])


@mcp.tool(
    name="batch_effect_correction_metabogroups",
    description="""[Category: batch_effect_correction]
    MetaboGroupS 官方流程（Wang et al. 2018, Anal. Chem. 90:11124）— Python 等价实现：
    评估 median / standard / VSN / RUV-random / QC-SVR / EigenMS / QC-RLSC 七种归一化
    方法，基于组熵（PCA 分数欧氏距离分箱频率的 James–Stein 收缩熵，Eq.2/3）自动选优
    （QC 组熵相对其它组熵的 CV 最小者（Figure 4 规则）；无 QC 组时低组内熵+高组间熵
    综合评分），输出最优方法的校正数据。预处理按官方（0→NA、删 NA>50% 特征、KNN 填补、
    可选 log2/log/log10/none 变换、可选 CV>阈值删特征）。QC 依赖方法（QC-SVR/QC-RLSC/
    EigenMS）无 QC 时跳过并在摘要注明；无 group 信息时明确降级。论文未详述部分（主成分
    数、分箱数、组间熵公式）按建议假设实现并在摘要标注。官方为在线 Shiny 平台，无本地 R 包。
    核心结果：batch_effect_correction_metabogroups_result.csv。""",
)
async def batch_effect_correction_metabogroups_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    batch_column: str | None = None,
    group_column: str | None = None,
    qc_column: str | None = None,
    injection_column: str | None = None,
    method: str = "auto",
    transform: str = "log2",
    feature_cv_threshold: float | None = None,
    knn_neighbors: int = 5,
    n_pcs: int = 2,
    bins: int | None = None,
    seed: int = 123,
):
    batch_effect_correction_metabogroups_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        batch_column=batch_column, group_column=group_column, qc_column=qc_column,
        injection_column=injection_column, method=method, transform=transform,
        feature_cv_threshold=feature_cv_threshold, knn_neighbors=knn_neighbors,
        n_pcs=n_pcs, bins=bins, seed=seed,
    )
    return _format_tool_result("batch_effect_correction_metabogroups", [output_dir])


# ============================= step8 统计分析（新增） =============================
@mcp.tool(
    name="statistical_analysis_metax",
    description="""[Category: statistical_analysis]
    metaX Python 近似（官方 peakStat 字段与 ratioPairs 方向）：数据清洗 → PCA → PLS-DA(Wold VIP) → 单变量差异统计
    （Welch t / Mann-Whitney + BH-FDR）→ 火山图 → 差异特征表。
    核心结果：statistical_analysis_metax_result.csv。

    Output files (written to output_dir):
    - statistical_analysis_metax_quant_table.csv — official peakStat quant.txt field set; 2-group root file or merged multi-group pairwise output
    - statistical_analysis_metax_log2fc_pvalue_ttest.png / _ttest_fdr.png / _wilcox.png / _wilcox_fdr.png — official 4 peakStat scatter plots (raw / BH-corrected p, red significant / light-purple non-significant, no threshold lines)
    - statistical_analysis_metax_log2fc_hist.png — Python approximation of official -log2ratio-hist- (log2(ratio) distribution)
    - statistical_analysis_metax_roc.csv — per-feature univariate ROC (auroc + bootstrap 95% CI; official pROC::ci.auc bootstrap approximation)
    - statistical_analysis_metax_roc_plot.png — AUC distribution overview (official peakStat computes AUC values only)
    - statistical_analysis_metax_significance_venn.png + statistical_analysis_metax_significance_sets.csv — official significance Venn sets (t.test / wilcox.test / VIP; feature_id + flags + intersection label)
    - ratio_pairs — optional official-style case:control pairs separated by ';'; multi-group outputs are under comparisons/<case>_<control>/;
    - statistical_analysis_metax_multigroup_note.txt — pairwise comparison manifest for >2 groups""",
)
async def statistical_analysis_metax_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    test_method: str = "t",
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    seed: int = 123,
    ratio_pairs: str | None = None,
):
    statistical_analysis_metax_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        ncomp_pca=ncomp_pca, ncomp_plsda=ncomp_plsda, test_method=test_method,
        vip_threshold=vip_threshold, pvalue_threshold=pvalue_threshold,
        padj_threshold=padj_threshold, log2fc_threshold=log2fc_threshold,
        use_fdr=use_fdr, seed=seed, ratio_pairs=ratio_pairs,
    )
    return _format_tool_result("statistical_analysis_metax", [output_dir])


@mcp.tool(
    name="statistical_analysis_sklearn",
    description="""[Category: statistical_analysis]
    scikit-learn 统计实现：PCA + PLS-DA + VIP + 逐特征 t/Mann-Whitney + BH-FDR + log2FC。
    核心结果：statistical_analysis_sklearn_result.csv。""",
)
async def statistical_analysis_sklearn_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    ncomp_pca: int = 5,
    ncomp_plsda: int = 2,
    test_method: str = "t",
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    seed: int = 123,
):
    statistical_analysis_sklearn_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        ncomp_pca=ncomp_pca, ncomp_plsda=ncomp_plsda, test_method=test_method,
        vip_threshold=vip_threshold, pvalue_threshold=pvalue_threshold,
        padj_threshold=padj_threshold, log2fc_threshold=log2fc_threshold,
        use_fdr=use_fdr, seed=seed,
    )
    return _format_tool_result("statistical_analysis_sklearn", [output_dir])


@mcp.tool(
    name="statistical_analysis_dl",
    description="""[Category: statistical_analysis]
    深度学习/树模型统计：sklearn RandomForest/GradientBoosting 分层 CV 分类 +
    feature_importances_ 辅助差异筛选。核心结果：statistical_analysis_dl_result.csv。""",
)
async def statistical_analysis_dl_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str,
    model_type: str = "rf",
    n_estimators: int = 500,
    max_depth: int | None = None,
    cv_folds: int = 5,
    cv_repeats: int = 3,
    importance_threshold: float | None = None,
    top_n_features: int = 50,
    seed: int = 123,
):
    statistical_analysis_dl_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        model_type=model_type, n_estimators=n_estimators, max_depth=max_depth,
        cv_folds=cv_folds, cv_repeats=cv_repeats, importance_threshold=importance_threshold,
        top_n_features=top_n_features, seed=seed,
    )
    return _format_tool_result("statistical_analysis_dl", [output_dir])


# ============================= step13 富集分析（新增） =============================
@mcp.tool(
    name="enrichment_analysis_metaboanalyst",
    description="""[Category: enrichment_analysis]
    MetaboAnalyst 富集分析（ORA）：官方法学 Python 等价实现——超几何上尾检验 +
    Holm/BH-FDR 双校正，库 = 本地 KEGG compound_pathway.tsv（MetaboAnalystR
    未安装且官方库走网络 API，本机不可达，如实回退）。核心结果：
    enrichment_analysis_metaboanalyst_result.csv（列 pathway/total/expected/
    hits/raw_p/holm_p/fdr，官方 msea_ora_result.csv 列名逐字对应）。""",
)
async def enrichment_analysis_metaboanalyst_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    min_gs: int = 3,
    max_gs: int = 500,
):
    enrichment_analysis_metaboanalyst_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        min_gs=min_gs, max_gs=max_gs,
    )
    return _format_tool_result("enrichment_analysis_metaboanalyst", [output_dir])


@mcp.tool(
    name="enrichment_analysis_mummichog",
    description="""[Category: enrichment_analysis]
    mummichog 通路活性检验：官方实现为 Python 程序（mummichog.org，无官方 R 包）。
    首选探测官方 Python 包（pip install mummichog）并调用 v2.7 CLI；未安装/失败时
    用官方算法等价（kegg_id 注释 + Fisher 精确检验右尾 + 置换（默认 100）+
    Berriz 秩法/gamma；官方无 BH-FDR）。核心结果：
    enrichment_analysis_mummichog_result.csv（列 pathway/pathway_size/
    overlap_size/overlap_ratio/pvalue/padj/overlap_empirical_compounds/
    overlap_features）。""",
)
async def enrichment_analysis_mummichog_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    adducts: str = "pos_default",
    use_network_kegg: bool = False,
    n_perm: int = 100,
    modeling: str = "no",
):
    enrichment_analysis_mummichog_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, qvalue_cutoff=qvalue_cutoff, min_gs=min_gs,
        max_gs=max_gs, adducts=adducts, use_network_kegg=use_network_kegg,
        n_perm=n_perm, modeling=modeling,
    )
    return _format_tool_result("enrichment_analysis_mummichog", [output_dir])


@mcp.tool(
    name="enrichment_analysis_gsea",
    description="""[Category: enrichment_analysis]
    GSEA 通路富集：优先 R fgsea（官方推荐入口 fgseaMultilevel，fgsea 1.32.4；
    nperm 参数已弃用），缺失时回退 Python 官方算法等价（加权 ES + 经验置换 +
    BH）。核心结果：enrichment_analysis_gsea_result.csv。""",
)
async def enrichment_analysis_gsea_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    min_gs: int = 3,
    max_gs: int = 500,
    n_perm: int = 1000,
    use_network_kegg: bool = True,
):
    enrichment_analysis_gsea_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, min_gs=min_gs, max_gs=max_gs, n_perm=n_perm,
        use_network_kegg=use_network_kegg,
    )
    return _format_tool_result("enrichment_analysis_gsea", [output_dir])


@mcp.tool(
    name="enrichment_analysis_chemrich",
    description="""[Category: enrichment_analysis]
    ChemRICH 化学相似性富集：官方法学 Python 实现（Barupal & Fiehn, Sci Rep
    2017;7:14567——单样本 KS 检验对 Uniform(0,1) + BH-FDR；官方仓库为脚本分发，
    无 R 包接口）。核心结果：enrichment_analysis_chemrich_result.csv。""",
)
async def enrichment_analysis_chemrich_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    min_cluster_size: int = 3,
    mz_window_da: float = 0.01,
    mz_window_ppm: float = 5.0,
    category_col: str | None = None,
    use_network_kegg: bool = True,
):
    enrichment_analysis_chemrich_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, min_cluster_size=min_cluster_size,
        mz_window_da=mz_window_da, mz_window_ppm=mz_window_ppm,
        category_col=category_col, use_network_kegg=use_network_kegg,
    )
    return _format_tool_result("enrichment_analysis_chemrich", [output_dir])


# ============================= step14 通路分析（新增） =============================
@mcp.tool(
    name="pathway_analysis_kegg",
    description="""[Category: pathway_analysis]
    KEGG 通路层富集：clusterProfiler::enricher 基于 compound_pathway.tsv（或 KEGG API）
    对差异代谢物（KEGG compound ID）做通路富集。核心结果：pathway_analysis_kegg_result.csv。""",
)
async def pathway_analysis_kegg_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    compound_pathway_tsv: str | None = None,
    mass_ppm: float = 10.0,
):
    pathway_analysis_kegg_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, qvalue_cutoff=qvalue_cutoff, min_gs=min_gs,
        max_gs=max_gs, top_n=top_n, compound_pathway_tsv=compound_pathway_tsv,
        mass_ppm=mass_ppm,
    )
    return _format_tool_result("pathway_analysis_kegg", [output_dir])


# ============================= step14 HMDB / Reactome / BioCyc 通路分析（2026-08-26 新增） =============================
@mcp.tool(
    name="pathway_analysis_hmdb",
    description="""[Category: pathway_analysis]
    HMDB 通路层富集：clusterProfiler::enricher 基于官方 PathBank 数据
    （database_file/hmdb_pathway.tsv，HMDB 5.0 官方通路体系；HMDB 无官方在线富集服务）
    对差异代谢物（HMDB ID / SMILES / KEGG ID）做通路富集。
    核心结果：pathway_analysis_hmdb_result.csv。""",
)
async def pathway_analysis_hmdb_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    hmdb_pathway_tsv: str | None = None,
):
    pathway_analysis_hmdb_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, qvalue_cutoff=qvalue_cutoff, min_gs=min_gs,
        max_gs=max_gs, top_n=top_n, hmdb_pathway_tsv=hmdb_pathway_tsv,
    )
    return _format_tool_result("pathway_analysis_hmdb", [output_dir])


@mcp.tool(
    name="pathway_analysis_reactome",
    description="""[Category: pathway_analysis]
    Reactome 通路层富集：官方 Analysis Service（超几何+B-H FDR，ChEBI 官方支持）为在线主路径；
    实测 2026-08-26 生产端点 404，自动回退官方离线数据 ChEBI2Reactome release 92
    （database_file/reactome_compound_pathway.tsv）本地 ORA。
    核心结果：pathway_analysis_reactome_result.csv。""",
)
async def pathway_analysis_reactome_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    reactome_pathway_tsv: str | None = None,
    species: str = "Homo sapiens",
    use_online: bool = True,
    timeout: float = 15.0,
):
    pathway_analysis_reactome_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, qvalue_cutoff=qvalue_cutoff, min_gs=min_gs,
        max_gs=max_gs, top_n=top_n, reactome_pathway_tsv=reactome_pathway_tsv,
        species=species, use_online=use_online, timeout=timeout,
    )
    return _format_tool_result("pathway_analysis_reactome", [output_dir])


@mcp.tool(
    name="pathway_analysis_biocyc",
    description="""[Category: pathway_analysis]
    BioCyc 通路层富集（ORA）：官方富集为 Pathway Tools 本地软件功能，官方在线无公开 ORA 服务；
    本机 biocyc.org 不可达，映射文件缺失时输出空富集表并说明原因（可用 biocyc_pathway_tsv
    参数指定用户自备的官方数据文件）。核心结果：pathway_analysis_biocyc_result.csv。""",
)
async def pathway_analysis_biocyc_tool(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    biocyc_pathway_tsv: str | None = None,
):
    pathway_analysis_biocyc_impl(
        input_dir=input_dir, output_dir=output_dir, pvalue_cutoff=pvalue_cutoff,
        padj_method=padj_method, qvalue_cutoff=qvalue_cutoff, min_gs=min_gs,
        max_gs=max_gs, top_n=top_n, biocyc_pathway_tsv=biocyc_pathway_tsv,
    )
    return _format_tool_result("pathway_analysis_biocyc", [output_dir])
@mcp.tool(
    name="preprocess_feature_matrix",
    description="""[Category: missing_value_imputation]
    Explicit optional preprocessing of a real coordinate feature table on a declared linear scale.
    Order: roles/missing interpretation, biological presence (pooled or any_group),
    optional intensity/QC filters, per-feature positive-minimum fraction imputation, total_area.
    Defaults enable no filtering, imputation or normalization. Not KNN or internal-standard ratios.
    zero_as_missing requires missing_value_basis (source evidence or explicitly labelled assumption).
    declared presence is a computational proxy, never original detected; detected requires state evidence.
    min_fraction requires biological_only/all_nonblank reference scope. Unknown per-feature positive
    minima fail unless no_positive_policy=exclude is explicitly selected and audited.
    Preserve IDs/coordinates/source measurement states; exclude blank, retain QC.
    No log transform or deduplication. Output feature_table.csv, per-step method_audit,
    feature decisions, imputation events and sample denominators. Downstream reads this output,
    then explicitly selects its transform/scale; never reuses raw input or repeats normalization.""",
)
async def preprocess_feature_matrix_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    intensity_scale: Literal["unknown", "linear"] = "unknown",
    missing_value_policy: Literal["preserve_zero", "zero_as_missing"] = "preserve_zero",
    missing_value_basis: str | None = None,
    presence_basis: Literal["declared", "detected"] = "declared",
    min_presence: float | None = None,
    presence_scope: Literal["all_samples", "any_group"] = "all_samples",
    imputation_method: Literal["none", "min_fraction"] = "none",
    min_fraction: float = 0.2,
    imputation_reference_scope: Literal["biological_only", "all_nonblank"] | None = None,
    no_positive_policy: Literal["error", "exclude"] = "error",
    normalization_method: Literal["none", "total_area"] = "none",
    qc_rsd_max: float | None = None,
    min_intensity: float | None = None,
):
    runtime = preprocess_feature_matrix_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        intensity_scale=intensity_scale, missing_value_policy=missing_value_policy,
        missing_value_basis=missing_value_basis, presence_basis=presence_basis,
        min_presence=min_presence, presence_scope=presence_scope,
        imputation_method=imputation_method, min_fraction=min_fraction,
        imputation_reference_scope=imputation_reference_scope, no_positive_policy=no_positive_policy,
        normalization_method=normalization_method, qc_rsd_max=qc_rsd_max, min_intensity=min_intensity,
    )
    return _format_tool_result("preprocess_feature_matrix", [output_dir], extra_metrics=runtime)


@mcp.tool(
    name="normalize_quantitative_matrix",
    description="""[Category: matrix_normalization]
    Explicit internal-standard ratio normalization of a quantitative matrix.
    Accepts a source matrix file or directory with explicit matrix_schema or its
    quantitative_matrix.schema.json sidecar. Reads original internal standards
    before a statistical measurement-only view is materialized.
    method=internal_standard_ratio only; requires verified linear intensities and
    finite strictly positive denominator values. One mapped standard may resolve
    uniquely; multiple standards require internal_standard_id.
    No imputation, CCMN, absolute concentrations, model fitting or group changes.
    Missing standard, unknown/log scale and conflicting schemas fail.
    Outputs feature_table.csv, its own quantitative_matrix.schema.json and audited
    feature views with signal_ratio/linear quantity. Downstream statistics must use
    the output sidecar, not reuse the source column mapping. SIMCA itself never
    performs this normalization. Selection requires scientific review.""",
)
async def normalize_quantitative_matrix_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    matrix_schema: dict | str | None = None,
    method: Literal["internal_standard_ratio"] = "internal_standard_ratio",
    internal_standard_id: str | None = None,
):
    runtime = normalize_quantitative_matrix_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        matrix_schema=matrix_schema, method=method,
        internal_standard_id=internal_standard_id,
    )
    return _format_tool_result("normalize_quantitative_matrix", [output_dir],
                               extra_metrics=runtime or {})


@mcp.tool(
    name="statistical_analysis_simca",
    description="""[Category: statistical_analysis]
    Open-source R/ropls adapter (NOT commercial SIMCA14.1).
    model_type=auto with ortho_components=0 selects true R PLS-DA; otherwise effective
    analysis groups select true R PLS-DA for >2 groups and legacy OPLS-DA for binary.
    Default planning for >2 biological groups is one full-group PLS-DA followed by
    every unordered pair's OPLS-DA as separate sequential invocations; exactly two
    groups default to OPLS-DA only. Explicit user model/comparison requests override.
    comparison_groups is an optional list of exactly two original biological Group
    labels for one real OPLS-DA fit. It subsets raw matrix columns, never merges groups.
    BK and QC groups are always controls. A single invocation still fits one model.
    model_type=plsda supports explicitly selected pred_components, n_permutations, group_mapping,
    pca_sample_scope=sample/sample_qc, transform_method=log2p1/none/log10 (strict positive input),
    scale_method=autoscale/pareto/center/none, vip_strict (strict > versus >= threshold), cv_folds and seed.
    component_selection=fixed (default) uses pred_components exactly; cv selects capacity
    by internal out-of-fold Q2 over 1..max_components (None: feasible fold/rank maximum).
    CV writes plsda_component_selection.csv; chosen Q2 is selection-biased internal evidence,
    NOT independent predictive validation. Permutations repeat capacity selection with permuted
    labels. Displaying two score axes does not restrict fitted model capacity.
    PLS-DA never silently falls back to Python or reduces to two components. OPLS-DA binary
    approximation requires explicit allow_python_fallback=True. Unknown paper scaling/CV must be disclosed.
    input_type=feature_table (default, real coordinates required) or quantitative_matrix
    (explicit matrix_schema/sidecar, no invented coordinates; fixed_matrix validation only).
    matrix_schema accepts an object, JSON object text, or an existing local JSON file path;
    all forms share validation. Invalid/missing explicit mappings or sidecar conflicts fail.
    Schema only maps axes/roles and excludes internal-standard features; it does NOT
    normalize by an internal standard, perform KNN imputation or silently repair invalid values.
    This is NOT a PCA-only/preprocessing-only tool and does not output a normalized input
    matrix for another fit. One OPLS invocation does NOT also fit or output PLS-DA.
    Binary true OPLS also supports these transforms/scales and PCA including QC; supervised
    fitting excludes QC/blank, one predictive component, fixed orthogonal capacity and native
    ropls native crossvalI default recorded from the installed R function formals in the audit.
    PLS cv_folds and nested/fold_preprocessing are not OPLS capabilities.
    test_method=legacy/welch_t/mannwhitney_u/one_way_anova: explicit tests never switch
    by group count; two-sample tests require two groups, ANOVA >=3 groups. Explicit tests use
    transformed, unscaled biological values. use_fc_threshold=None keeps legacy branch defaults,
    False omits only the FC gate; True requires two groups. effect_size_method=legacy preserves
    transformed-mean differences; log2_mean_ratio requires proven linear source and positive means.
    New matrix/transform combinations require explicit linear-ratio FC or use_fc_threshold=False.
    PLS-DA outputs: pca_scores.csv, pca_explained_variance.csv, plsda_scores.csv,
    plsda_explained_variance.csv, vip_scores.csv, vip_selected_features.csv (VIP-only),
    statistical_analysis_simca_result.csv and differential_feature_table.csv (full statistics),
    statistical_analysis_simca_differential.csv (significance AND VIP; empty valid),
    heatmap_differential_matrix.csv, plsda_metrics.csv, plsda_permutation.csv and model audit.
    Multiclass ANOVA has no single log2FC (that column is NA); permutation p-values
    are defined on the final component only. Do not require every statistics cell to be non-NA.
    Legacy binary OPLS-DA outputs below remain supported:

    Output files (written to output_dir):
    - statistical_analysis_simca_score_plot.png — official plot.opls "x-score" (predictive t1 vs orthogonal to1)
    - statistical_analysis_simca_permutation.csv — full ropls @suppLs$permMN (perm_i + R2X(cum), R2Y(cum), Q2(cum), RMSEE, pre, ort, sim; row 1 = real model)
    - statistical_analysis_simca_permutation_plot.png — official permutation plot (R path only; pR2Y/pQ2 title, R2Y/Q2 vs similarity)
    - statistical_analysis_simca_outlier_distances.csv — official outlier diagnostics (sample, score_distance, orthogonal_distance, sd_threshold, od_threshold, is_outlier)
    - statistical_analysis_simca_outlier_plot.png — official "Observation diagnostics" SD vs OD plot
    - statistical_analysis_simca_ortho_scores.csv / _ortho_loadings.csv — official orthoScoreMN / orthoLoadingMN slots""",
)
async def statistical_analysis_simca_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    pred_components: int = 1,
    ortho_components: int | None = None,
    n_permutations: int = 100,
    vip_threshold: float = 1.0,
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    scale_method: str = "autoscale",
    seed: int = 123,
    model_type: str = "auto",
    group_mapping: dict | str | None = None,
    pca_sample_scope: str = "sample",
    transform_method: str = "log2p1",
    vip_strict: bool = False,
    cv_folds: int = 3,
    ncomp_pca: int = 5,
    allow_python_fallback: bool = False,
    component_selection: str = "fixed",
    max_components: int | None = None,
    validation_scope: str = "fixed_matrix",
    inner_folds: int = 2,
    preprocessing_config: dict | None = None,
    preprocessing_input_dir: str | None = None,
    input_type: str = "feature_table",
    matrix_schema: dict | str | None = None,
    test_method: str = "legacy",
    use_fc_threshold: bool | None = None,
    effect_size_method: str = "legacy",
    comparison_groups: list[str] | None = None,
):
    runtime = statistical_analysis_simca_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        pred_components=pred_components, ortho_components=ortho_components,
        n_permutations=n_permutations, vip_threshold=vip_threshold,
        pvalue_threshold=pvalue_threshold, padj_threshold=padj_threshold,
        log2fc_threshold=log2fc_threshold, use_fdr=use_fdr,
        scale_method=scale_method, seed=seed,
        model_type=model_type,
        group_mapping=group_mapping,
        pca_sample_scope=pca_sample_scope,
        transform_method=transform_method,
        vip_strict=vip_strict,
        cv_folds=cv_folds,
        ncomp_pca=ncomp_pca,
        allow_python_fallback=allow_python_fallback,
        component_selection=component_selection, max_components=max_components,
        validation_scope=validation_scope, inner_folds=inner_folds,
        preprocessing_config=preprocessing_config, preprocessing_input_dir=preprocessing_input_dir,
        input_type=input_type, matrix_schema=matrix_schema,
        test_method=test_method, use_fc_threshold=use_fc_threshold,
        effect_size_method=effect_size_method,
        comparison_groups=comparison_groups,
    )
    return _format_tool_result("statistical_analysis_simca", [output_dir], extra_metrics={
        "commercial_software": False,
        "backend": (runtime or {}).get("backend", "unavailable"),
        "component_selection": component_selection,
        "components_used": (runtime or {}).get("components_used"),
        "parameters": {"pred_components": pred_components, "ortho_components": ortho_components,
                       "model_type": model_type, "comparison_groups": comparison_groups, "scale_method": scale_method,
                       "n_permutations": n_permutations, "seed": seed,
                       "allow_python_fallback": allow_python_fallback},
        "method_correspondence": "SIMCA 14.1 OPLS/PLS-DA workflow mapped to open-source ropls/Python implementation",
        "differences": "Commercial SIMCA identity is not claimed; VIP, permutation and diagnostics may differ by backend.",
        "validation": "Output contract and backend declaration are recorded; scientific equivalence requires data-level validation.",
    })


@mcp.tool(
    name="statistical_analysis_metaboanalyst",
    description="""[Category: statistical_analysis]
    MetaboAnalystR 官方路径 + Python 受限近似回退：优先 MetaboAnalystR（Bioconductor），依赖缺失时
    回退 Python（t 检验/ANOVA + BH-FDR + 火山图 + PCA/PLS-DA + 富集通路示意），summary 中显式
    标注 backend/limitations。核心结果：statistical_analysis_metaboanalyst_result.csv。
    下列 VIP/热图/富集说明文件属于 Python 回退路径；R 成功时本次调用写入 input/result/summary，
    不创建这些 Python-only 文件。请为每次运行使用空的独立 output_dir，避免混入历史产物。

    Output files (written to output_dir):
    - statistical_analysis_metaboanalyst_vip.csv — Python fallback only: PLS-DA VIP approximation (feature_id, mz, rt_med, VIP, descending)
    - statistical_analysis_metaboanalyst_heatmap.png — Python fallback only: top-20 significant-feature heatmap (matplotlib approx of official PlotHeatMap; rows=features z-scored, cols=samples)
    - statistical_analysis_metaboanalyst_enrichment_note.txt — Python fallback only: why real pathway enrichment is unavailable (no kegg_id annotation in input)""",
)
async def statistical_analysis_metaboanalyst_tool(
    input_dir: str,
    output_dir: str,
    metadata_csv: str | None = None,
    test_method: str = "t",
    pvalue_threshold: float = 0.05,
    padj_threshold: float = 0.05,
    log2fc_threshold: float = 0.58,
    use_fdr: bool = True,
    enrichment_pvalue: float = 0.1,
    compound_pathway_tsv: str | None = None,
    seed: int = 123,
):
    statistical_analysis_metaboanalyst_impl(
        input_dir=input_dir, output_dir=output_dir, metadata_csv=metadata_csv,
        test_method=test_method, pvalue_threshold=pvalue_threshold,
        padj_threshold=padj_threshold, log2fc_threshold=log2fc_threshold,
        use_fdr=use_fdr, enrichment_pvalue=enrichment_pvalue,
        compound_pathway_tsv=compound_pathway_tsv, seed=seed,
    )
    return _format_tool_result("statistical_analysis_metaboanalyst", [output_dir])


# ============================= step10 谱库匹配（MS3，7 工具） =============================
@mcp.tool(
    name="library_match_jaccard",
    description="""[Category: library_matching]
    Jaccard 谱库匹配（纯 Python，分箱后峰集合交并比，强度加权，无外部依赖）。核心结果：
    library_match_jaccard_result.csv。""",
)
async def library_match_jaccard_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.01,
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_power: float = 1.0,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_jaccard_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        mz_tol_da=mz_tol_da, min_match_peaks=min_match_peaks, min_score=min_score,
        top_k=top_k, intensity_power=intensity_power,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_jaccard", [output_dir])



@mcp.tool(
    name="library_match_cosine",
    description="""[Category: library_matching]
    Cosine（modified-cosine）谱库匹配（纯 Python，m/z 分箱 + 强度加权）。核心结果：
    library_match_cosine_result.csv。reference_path接受单个MSP/MGF，或schema_version=1的JSON多谱库清单
    （ion_mode和libraries[{id,path,sha256?}]）。清单模式按指定离子模式过滤、完全重复谱去重、全库top_k；
    输出reference_library_audit.json及ref_library/ref_accession/ref_sources用于来源追踪。
    无效清单/缺库/哈希不符显式失败，不回退演示库。候选匹配不等于确证鉴定。""",
)
async def library_match_cosine_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    mz_power: float = 0.0,
    intensity_power: float = 0.5,
    precursor_mz_tol_da: float | None = 0.02,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_cosine_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        mz_tol_da=mz_tol_da, min_match_peaks=min_match_peaks, min_score=min_score,
        top_k=top_k, mz_power=mz_power, intensity_power=intensity_power,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_cosine", [output_dir])



@mcp.tool(
    name="library_match_spectral_entropy",
    description="""[Category: library_matching]
    谱熵相似度谱库匹配（纯 Python，Li 2021 谱熵，对峰覆盖度不敏感，不要求最小共享峰数）。
    核心结果：library_match_spectral_entropy_result.csv。""",
)
async def library_match_spectral_entropy_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.3,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_spectral_entropy_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        mz_tol_da=mz_tol_da, min_score=min_score, top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_spectral_entropy", [output_dir])



@mcp.tool(
    name="library_match_spec2vec",
    description="""[Category: library_matching]
    Spec2Vec 谱库匹配（matchms/gensim 生态）：优先加载官方预训练权重，权重缺失/加载失败时
    回退 cosine，实际模式写入结果与 mode.txt。核心结果：library_match_spec2vec_result.csv。""",
)
async def library_match_spec2vec_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    spec2vec_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_weighting_power: float = 0.5,
    allowed_missing_percentage: float = 5.0,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_spec2vec_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        spec2vec_model_path=spec2vec_model_path, mz_tol_da=mz_tol_da,
        min_score=min_score, top_k=top_k,
        intensity_weighting_power=intensity_weighting_power,
        allowed_missing_percentage=allowed_missing_percentage,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_spec2vec", [output_dir])



@mcp.tool(
    name="library_match_ms2deepscore",
    description="""[Category: library_matching]
    MS2DeepScore 谱库匹配（matchms 生态）：优先加载官方预训练权重，缺失或加载失败时回退
    spectral_entropy，实际模式写入结果与 mode.txt。核心结果：
    library_match_ms2deepscore_result.csv。""",
)
async def library_match_ms2deepscore_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    ms2deepscore_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    ion_mode: str = "positive",
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_ms2deepscore_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        ms2deepscore_model_path=ms2deepscore_model_path, mz_tol_da=mz_tol_da,
        ion_mode=ion_mode, min_score=min_score, top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_ms2deepscore", [output_dir])



@mcp.tool(
    name="library_match_blink",
    description="""[Category: library_matching]
    BLINK（REM-BLINK）谱库匹配：优先集成官方预训练 RandomForest 权重（全对全批量打分）；
    包或权重缺失、权重与当前 sklearn 不兼容时回退 cosine，实际模式写入结果与 mode.txt。
    核心结果：library_match_blink_result.csv。""",
)
async def library_match_blink_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    blink_pos_model: str | None = None,
    blink_neg_model: str | None = None,
    ion_mode: str = "positive",
    min_predicted_score: float = 0.005,
    top_k: int = 3,
    mz_tol_da: float = 0.01,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_blink_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        blink_pos_model=blink_pos_model, blink_neg_model=blink_neg_model,
        ion_mode=ion_mode, min_predicted_score=min_predicted_score,
        top_k=top_k, mz_tol_da=mz_tol_da, precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_blink", [output_dir])



@mcp.tool(
    name="library_match_msbert",
    description="""[Category: library_matching]
    MS-BERT 谱库匹配：官方权重托管于 HuggingFace（本环境不可达）。提供本地 checkpoint
    （models/msbert/ 或 msbert_model_dir）时以嵌入余弦匹配，否则回退 spectral_entropy 并
    记录受限原因。核心结果：library_match_msbert_result.csv。""",
)
async def library_match_msbert_tool(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    msbert_model_dir: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
):
    library_match_msbert_impl(
        input_dir=input_dir, output_dir=output_dir, reference_path=reference_path,
        msbert_model_dir=msbert_model_dir, mz_tol_da=mz_tol_da,
        min_score=min_score, top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
    return _format_tool_result("library_match_msbert", [output_dir])



# ============================= step11 从头鉴定（MS3） =============================
@mcp.tool(
    name="sirius_annotation",
    description="""[Category: library_matching]
    SIRIUS 从头鉴定（分子式 + 结构注释）：探测可执行文件 → 生成参数 → 子进程运行 → 解析
    write-summaries 输出。SIRIUS 未安装时抛出清晰 FileNotFoundError（含安装指引）；
    6.x 需登录（免费账户）才能运行。核心结果：sirius_annotation_result.csv。""",
)
async def sirius_annotation_tool(
    input_dir: str,
    output_dir: str,
    profile: str = "orbitrap",
    database: str = "pubchem",
    timeout: int = 7200,
    sirius_bin: str | None = None,
):
    sirius_annotation_impl(
        input_dir=input_dir, output_dir=output_dir, profile=profile,
        database=database, timeout=timeout, sirius_bin=sirius_bin,
    )
    return _format_tool_result("sirius_annotation", [output_dir])


@mcp.tool(
    name="cfm_id_annotation",
    description="""[Category: library_matching]
    CFM-ID 从头鉴定（候选结构评分）：通过 Docker 子进程调用官方镜像 wishartlab/cfmid，
    对未知 MS/MS 谱图逐一与候选结构做碎片谱预测 + 匹配评分。无候选结构的特征被跳过并在
    结果中记录。Docker 镜像未安装时抛出 FileNotFoundError（含 docker pull 指引）。
    核心结果：cfm_id_annotation_result.csv。""",
)
async def cfm_id_annotation_tool(
    input_dir: str,
    output_dir: str,
    ionization: str = "[M+H]+",
    top_k: int = 5,
    candidate_csv: str | None = None,
    timeout: int = 3600,
):
    cfm_id_annotation_impl(
        input_dir=input_dir, output_dir=output_dir, ionization=ionization,
        top_k=top_k, candidate_csv=candidate_csv, timeout=timeout,
    )
    return _format_tool_result("cfm_id_annotation", [output_dir])


@mcp.tool(
    name="csu_ms2_annotation",
    description="""[Category: library_matching]
    CSU-MS2 跨模态对比学习化合物鉴定（有公开实现，依赖外部安装）：CSUMS2_HOME 配置完成
    （git clone + 预训练权重 + SSFDB）后启用；未配置时按 FR-T3/FR-7.5 显式报受限，
    不静默跳过。核心结果：csu_ms2_annotation_result.csv。""",
)
async def csu_ms2_annotation_tool(
    input_dir: str,
    output_dir: str,
    repo_home: str | None = None,
    timeout: int = 7200,
):
    csu_ms2_annotation_impl(
        input_dir=input_dir, output_dir=output_dir, repo_home=repo_home,
        timeout=timeout,
    )
    return _format_tool_result("csu_ms2_annotation", [output_dir])


@mcp.tool(
    name="metdna_annotation",
    description="""[Category: library_matching]
    MetDNA 代谢网络注释（受限未实现，FR-T3/FR-7.5）：公开 R 源码（ZhuMSLab/MetDNA）但专有
    谱库 zhuMetLib 等因版权未随包发布，完整功能需注册网页端。显式报受限，不静默跳过。
    核心结果：metdna_annotation_result.csv。""",
)
async def metdna_annotation_tool(
    input_dir: str,
    output_dir: str,
):
    metdna_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
    )
    return _format_tool_result("metdna_annotation", [output_dir])


@mcp.tool(
    name="e_sgmn_annotation",
    description="""[Category: library_matching]
    E-SGMN 增强结构引导分子网络注释（受限未实现，FR-T3/FR-7.5）：2025 年论文方法
    （Anal. Chem.，中科院大连化物所），未检索到公开代码或预训练权重。显式报受限，
    不静默跳过。核心结果：e_sgmn_annotation_result.csv。""",
)
async def e_sgmn_annotation_tool(
    input_dir: str,
    output_dir: str,
):
    e_sgmn_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
    )
    return _format_tool_result("e_sgmn_annotation", [output_dir])


@mcp.tool(
    name="neims_annotation",
    description="""[Category: library_matching]
    NEIMS 神经网络 EI 质谱预测（受限未实现，FR-T3/FR-7.5）：面向 GC/MS 的 EI 谱预测，与
    本系统 LC-MS/MS 的 ESI-MS/MS 场景不匹配，且需 TensorFlow 预训练权重。显式报受限，
    不静默跳过。核心结果：neims_annotation_result.csv。""",
)
async def neims_annotation_tool(
    input_dir: str,
    output_dir: str,
):
    neims_annotation_impl(
        input_dir=input_dir,
        output_dir=output_dir,
    )
    return _format_tool_result("neims_annotation", [output_dir])


# 用于挂起服务器，而非测试。这段代码的存在是必要的，不能注释掉
if __name__ == "__main__":
    _run_stdio_server()
