"""A→B 产物交接：按工具类型把上一阶段目录整理成下一工具要的文件名。

B 工具多数硬编码文件名；网页编排器在调用 MCP 前做一次落盘，不把 A/B/C 合成一个 Agent。
实现复用本仓库 B 的 ``src.tools.shared.artifact_resolve``。
"""
from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path
from typing import Any


def _module_matrix_consumer(tool_name: str, *, module: str | None = None) -> bool:
    """Resolve new preprocessing/statistics consumers from their catalog contract."""
    from src.tool_catalog import CATALOG_ENTRIES

    return any(
        entry.get("module") in {"02_pre_statistics", "03_statistics"}
        and (module is None or entry.get("module") == module)
        and entry["primary_input"].get("parameter") == "input_dir"
        and entry["primary_input"].get("artifact_type") == "feature_table_directory"
        and tool_name in entry["mcp_tools"]
        for entry in CATALOG_ENTRIES
    )


def prepare_tool_args(
    tool_name: str,
    args: dict[str, Any],
    *,
    run_output_dir: str,
    matrix_input=None, metadata_path=None, manifest=None, paired_table=None,
) -> dict[str, Any]:
    """按工具类型整理 input_dir / input_mgf；缺失或歧义时显式失败。"""
    from src.tools.shared.artifact_resolve import (
        materialize_identification_dir,
        materialize_stats_dir,
        resolve_named_file,
        resolve_spectra_mgf,
    )

    out = dict(args)
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route
    from src.artifact_manifest import is_valid_mgf

    frontdoor = next((entry for entry in CATALOG_ENTRIES
                      if tool_name in entry["mcp_tools"] and entry.get("dispatch")), None)
    route = None
    if frontdoor is not None:
        route = resolve_dispatch_route(frontdoor, out)
        nested = out.get("parameters") or {}
        if not isinstance(nested, dict):
            raise ValueError("producer parameters must be an object")
        selectors = set(frontdoor["dispatch"]["selector_parameters"])
        fixed = {name: value for name, value in out.items()
                 if name not in selectors | {"parameters"} and value is not None}
        if set(nested) & set(fixed):
            raise ValueError("producer parameters cannot override bound inputs")
        # Select the method once. Bound paths stay outside the scientific options.
        if not route.get("input_preparation") and route["primary_input"]["artifact_type"] == "mzml_directory":
            return out
    run_dir = str(Path(run_output_dir).resolve()) if run_output_dir else ""
    input_dir = str(out.get("input_dir") or "").strip()

    def new_input_dir(kind):
        parent = Path(run_dir or ".") / "_abc_handoff" / tool_name
        parent.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=f"{kind}_", dir=parent))

    if input_dir and _module_matrix_consumer(tool_name):
        input_type = out.get("input_type", "feature_table")
        port = next((entry["primary_input"] for entry in CATALOG_ENTRIES
                     if tool_name in entry["mcp_tools"]), {})
        if input_type == "quantitative_matrix":
            if "quantitative_matrix" not in port.get("alternative_artifact_types", ()):
                raise ValueError(f"unsupported_capability: {tool_name} does not accept quantitative_matrix")
        elif out.get("matrix_schema") is not None:
            raise ValueError("matrix_schema 需要显式选择 input_type=quantitative_matrix")
        view = out.get("view")
        if "view" in (out.get("parameters") or {}):
            from src.module_handoff import ViewSelectionError
            raise ViewSelectionError("view 是外层选表字段，不能放在 parameters 内")
        statistics = _module_matrix_consumer(tool_name, module="03_statistics")
        out["input_dir"] = materialize_stats_dir(
            input_dir, new_input_dir("stats"),
            input_type=input_type, matrix_schema=out.get("matrix_schema"),
            metadata_path=out.get("metadata_csv") or out.get("metadata_path") or metadata_path,
            view=view, role_column=out.get("role_column"), exclude_blanks=statistics,
            allow_missing_blanks=True, matrix_input=matrix_input,
        )
        if input_type == "quantitative_matrix":
            # The executable now consumes the canonical view, whose mapping is
            # bound to that view; the source mapping remains in its audit.
            from src.quantitative_matrix import SCHEMA_FILE
            out["matrix_schema"] = json.loads((Path(out["input_dir"]) / SCHEMA_FILE).read_text(encoding="utf-8"))
    elif route and route.get("input_preparation") == "spectra_with_features":
        if not input_dir:
            raise ValueError("缺少已绑定的谱图来源")
        path = Path(input_dir)
        explicit = path.is_file() and path.suffix.lower() == ".mgf"
        mgf = str(path.resolve()) if explicit else resolve_spectra_mgf(path)
        record = manifest.identity(mgf) if manifest else None
        if record:
            source = "artifact://" + record["logical_name"]
            tables = list(manifest.file_options(source, "input_feature_table").values())
            if paired_table is not None and paired_table not in tables:
                raise ValueError("所选特征表与谱图不属于同一来源")
            if paired_table is None and len(tables) > 1:
                raise ValueError("同一谱图来源包含多张特征表，请选择配套表")
            paired_table = paired_table or next(iter(tables), None)
        out["input_dir"] = materialize_identification_dir(
            str(Path(mgf).parent), new_input_dir("id"), input_mgf=mgf,
            registered_tables=([paired_table] if paired_table else []) if record else None)
    elif route:
        for port in [route["primary_input"], *route["additional_inputs"]]:
            name, kind = port["parameter"], port["artifact_type"]
            if not out.get(name):
                continue
            path = Path(out[name])
            if kind == "mgf_file":
                out[name] = resolve_spectra_mgf(path)
                if not is_valid_mgf(out[name]):
                    raise ValueError("所选 MGF 缺少完整谱图")
            elif kind == "feature_table_csv" and not path.is_file():
                if not path.is_dir():
                    raise FileNotFoundError(path)
                matrix_dir = materialize_stats_dir(path, new_input_dir("matrix"))
                out[name] = str(Path(matrix_dir) / "feature_table.csv")
            elif kind in {"network_edges_csv", "network_nodes_csv"}:
                if not path.exists():
                    raise FileNotFoundError(path)
                role = kind.split("_")[1]
                out[name] = resolve_named_file(path, tuple(
                    f"{prefix}{role}.csv" for prefix in ("enhanced_", "fbmn_", "network_", "")))
            elif kind in {"annotation_csv", "annotation_candidates"}:
                from src.result_tables import resolve_result_table
                from src.annotation_contracts import normalize_annotations, resolve_seed_annotations
                from src.table_contracts import read_table

                out[name] = resolve_result_table(str(path), role="annotation")
                resolution = resolve_seed_annotations(read_table(out[name]))
                candidates = resolution.selected
                usable = [c for c in ("compound_name", "smiles", "chemical_class", "chemical_category", "classyfire_class") if c in candidates]
                ids = (
                    candidates.loc[candidates[usable].notna().any(axis=1), "feature_id"]
                    if usable and not candidates.empty
                    else candidates.iloc[0:0]["feature_id"]
                )
                if ids.empty:
                    unresolved_n = (
                        int((resolution.audit["status"] == "unresolved").sum())
                        if not resolution.audit.empty
                        else 0
                    )
                    if unresolved_n:
                        raise ValueError(f"登记注释未解析出任何唯一可用的传播种子（未决特征 {unresolved_n} 个）")
                    raise ValueError("登记注释缺少可用化合物名称或结构")
                nodes = normalize_annotations(read_table(out["network_nodes_csv"]))
                if not ids.isin(nodes.feature_id).any() and not out.get("id_mapping_csv"):
                    raise ValueError("可用注释的特征编号与网络节点不匹配")
    return out


_PREFERRED_CSV = {
    "data_preprocessing_xcms": "feature_table.csv",
    "statistical_analysis_mixomics": "pca_scores.csv",
    "sirius_annotation": "sirius_annotation_result.csv",
}


def scan_output_as_tool_result(tool_name: str, output_dir: str) -> dict[str, Any]:
    """把已有目录扫成 MCP 结构化结果，满足 QC R1–R3（有 CSV 时也填 R4）。"""
    root = Path(output_dir)
    files_created: list[dict[str, Any]] = []
    csv_summaries: dict[str, Any] = {}
    skip = {"_handoff_input", "_abc_handoff", "__pycache__"}
    for path in sorted(root.iterdir()):
        if path.name in skip or not path.is_file():
            continue
        size = path.stat().st_size
        files_created.append(
            {
                "path": path.name,
                "directory": str(root),
                "size_bytes": size,
            }
        )
        if path.suffix.lower() == ".csv" and size > 0:
            header: list[str] = []
            rows = 0
            try:
                with path.open(newline="", encoding="utf-8-sig") as handle:
                    reader = csv.reader(handle)
                    header = next(reader, [])
                    rows = sum(1 for _ in reader)
            except OSError:
                header, rows = [], 0
            csv_summaries[path.name] = {
                "row_count": rows,
                "columns": header,
            }
    if tool_name in _PREFERRED_CSV and _PREFERRED_CSV[tool_name] in csv_summaries:
        key = _PREFERRED_CSV[tool_name]
        csv_summaries = {key: csv_summaries[key]}
    return {
        "tool": tool_name,
        "success": True,
        "files_created": files_created,
        "total_files": len(files_created),
        "total_size_bytes": sum(int(f["size_bytes"]) for f in files_created),
        "csv_summaries": csv_summaries,
        "summary_contents": {},
        "metrics": {"reused_existing_output": True},
        "warnings": ["skipped: existing complete output reused"],
        "errors": [],
    }


def inspect_metadata_design(path: str) -> dict:
    """Read the observed biological groups and roles used by planning."""
    from plan.inspect_data import inspect_planning_metadata

    return inspect_planning_metadata(path)[0]


def inspect_metadata_csv(path: str) -> str:
    """给 Agent A 规划用的 metadata 摘要（组内 n）。"""
    return format_metadata_summary(inspect_metadata_design(path))


def format_metadata_summary(design: dict) -> str:
    if "note" in design:
        return design["note"]
    counts = design["biological_groups"]
    min_n = min(counts.values()) if counts else 0
    note = (
        f"[metadata] 文件={design['filename']} 实际列={design['columns']} 样本数={design['n_samples']} "
        f"生物样本分组={counts} 角色={design['roles']} 最小组内n={min_n}。"
    )
    if min_n < 2:
        note += (
            " 组内 n<2 时不要规划 PLS-DA/OPLS/mixOmics 监督模型；"
            "可做 PCA。QC 样本若未列入表，请补进 metadata 或不要当生物学组。"
        )
    return note
