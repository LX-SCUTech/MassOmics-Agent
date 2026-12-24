"""两个数据转换入口和七个统一入口共用的结构化产物收集器。"""

import csv as _csv
import json as _json
import os


def _format_tool_result(tool_name, output_dirs, extra_metrics=None, *, include_files=None):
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
        "output_dirs": [os.fspath(path) if isinstance(path, os.PathLike) else path for path in output_dirs],
        "files_created": [],
        "total_files": 0,
        "total_size_bytes": 0,
        "file_type_counts": {},
        "csv_summaries": {},
        "summary_contents": {},
        "metrics": dict(extra_metrics or {}),
        "warnings": [],
        "errors": [],
    }

    from src.result_tables import NATIVE_TEXT_EXPORTS

    native_text, _ = NATIVE_TEXT_EXPORTS.get(tool_name, (None, None))
    total_size = 0
    ext_counts = {}
    allowed_files = None if include_files is None else {os.path.normpath(os.fspath(path)) for path in include_files}

    for output_dir in result["output_dirs"]:
        if not isinstance(output_dir, str) or not output_dir.strip():
            result["errors"].append("Invalid output directory")
            continue
        if not os.path.isdir(output_dir):
            result["errors"].append(f"Output directory not found: {output_dir}")
            continue

        from src.measurement_provenance import load_feature_views

        views = load_feature_views(output_dir, strict=True)
        if views:
            result.setdefault("feature_views", []).extend(views)

        for root, dirs, files in os.walk(output_dir, onerror=lambda exc: result["errors"].append(str(exc))):
            dirs[:] = sorted(directory for directory in dirs if directory != "_diagnostic_inputs")
            for fname in sorted(files):
                fpath = os.path.join(root, fname)
                relpath = os.path.relpath(fpath, output_dir)
                if allowed_files is not None and os.path.normpath(relpath) not in allowed_files:
                    continue
                try:
                    size = os.path.getsize(fpath)
                except OSError as exc:
                    result["errors"].append(f"{fpath}: {exc}")
                    continue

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
                        with open(fpath, encoding="utf-8") as sf:
                            result["summary_contents"][relpath] = sf.read(3000)
                        from src.tool_quality import collect_quality_summary
                        collect_quality_summary(fpath, result["metrics"], result["warnings"])
                    except Exception as exc:
                        result["warnings"].append(f"{fpath}: {exc}")

                # — 解析关键 CSV —
                if fname.lower().endswith(".csv") and size > 0 and relpath != native_text:
                    try:
                        with open(fpath, encoding="utf-8-sig", newline="") as cf:
                            reader = _csv.reader(cf, strict=True)
                            headers = next(reader, [])
                            if not headers:
                                raise ValueError("CSV 缺少列名")
                            rows = 0
                            for row in reader:
                                if len(row) != len(headers):
                                    raise ValueError(f"CSV 第 {reader.line_num} 行列数不符")
                                rows += 1
                        result["csv_summaries"][relpath] = {
                            "columns": headers,
                            "column_count": len(headers),
                            "row_count": rows,
                        }
                    except (OSError, ValueError, _csv.Error) as exc:
                        result["errors"].append(f"{fpath}: {exc}")

    result["total_files"] = len(result["files_created"])
    result["total_size_bytes"] = total_size
    result["file_type_counts"] = ext_counts

    result["success"] = not result["errors"]
    if not result["total_files"]:
        result["warnings"].append("No output files generated")

    # — 告警：空文件 —
    empty_files = [f["path"] for f in result["files_created"] if f["is_empty"]]
    if empty_files:
        result["warnings"].append(f"Zero-byte files: {empty_files}")

    return _json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
