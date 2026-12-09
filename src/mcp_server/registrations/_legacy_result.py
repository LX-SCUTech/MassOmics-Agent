"""旧 MCP 入口共用的结构化产物收集器。"""

import csv as _csv
import json as _json
import os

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
