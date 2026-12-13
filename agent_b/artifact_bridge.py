"""A→B 产物交接：按工具类型把上一阶段目录整理成下一工具要的文件名。

B 工具多数硬编码文件名；网页编排器在调用 MCP 前做一次落盘，不把 A/B/C 合成一个 Agent。
实现复用本仓库 B 的 ``src.tools._artifact_resolve``。
"""
from __future__ import annotations

import csv
import json
import types
from pathlib import Path
from typing import Any

_PEAK_TABLE_TOOLS = frozenset(
    {
        "redundant_feature_filtering_camera",
        "redundant_feature_filtering_ramclust",
        "redundant_feature_filtering_mzannotation",
        "feature_filtering_and_missing_value_imputation_knn",
        "preprocess_feature_matrix",
        "missing_value_imputation_missforest",
        "missing_value_imputation_bpca",
        "isotope_identification_isoxpress",
        "isotope_identification_tarmet",
        "isotope_identification_assayr",
        "peak_alignment_xcms_loess",
        "peak_alignment_fft",
        "peak_alignment_dtw",
        "batch_effect_correction_waveica",
        "batch_effect_correction_metnormalizer",
        "batch_effect_correction_metabogroups",
    }
)
_STATS_TOOLS = frozenset(
    {
        "statistical_analysis_mixomics",
        "statistical_analysis_metax",
        "statistical_analysis_sklearn",
        "statistical_analysis_simca",
        "statistical_analysis_dl",
        "statistical_analysis_metaboanalyst",
    }
)
_ID_TOOLS = frozenset(
    {
        "sirius_annotation",
        "deepmass_annotation",
        "csu_ms2_annotation",
        "cfm_id_annotation",
        "library_match_jaccard",
        "library_match_cosine",
        "library_match_spectral_entropy",
        "library_match_spec2vec",
        "library_match_ms2deepscore",
        "library_match_blink",
        "library_match_msbert",
        "spectral_annotation",
    }
)
_NETWORK_TOOLS = frozenset(
    {
        "molecular_networking_gnps",
        "molecular_networking_fbmn",
        "molecular_networking_ms2lda",
    }
)
_MOLNET_ENHANCER_TOOLS = frozenset({"molecular_networking_molnetenhancer"})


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
) -> dict[str, Any]:
    """按工具类型整理 input_dir / input_mgf；缺失或歧义时显式失败。"""
    from src.tools._artifact_resolve import (
        materialize_identification_dir,
        materialize_peak_table_dir,
        materialize_stats_dir,
        resolve_named_file,
        resolve_spectra_mgf,
        run_search_roots,
    )

    out = dict(args)
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route

    frontdoor = next((entry for entry in CATALOG_ENTRIES
                      if tool_name in entry["mcp_tools"] and entry.get("dispatch")), None)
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
        prepared = prepare_tool_args(route["legacy_tool"], {**nested, **fixed},
                                     run_output_dir=run_output_dir)
        # Only the chosen operation's public endpoints remain top-level.
        top_level = {*fixed, "output_dir", route["primary_input"]["parameter"],
                     *(item["parameter"] for item in route.get("additional_inputs", []))}
        if "input_mgf" not in top_level and "input_mgf" not in nested:
            # Legacy normalization may synthesize this convenience argument;
            # directory-owned producers read the materialized MGF by filename.
            prepared.pop("input_mgf", None)
        result = {name: out[name] for name in selectors if name in out}
        result.update({name: value for name, value in prepared.items() if name in top_level})
        result["parameters"] = {name: value for name, value in prepared.items() if name not in top_level}
        return result
    run_dir = str(Path(run_output_dir).resolve()) if run_output_dir else ""
    extras: list[str] = []
    if run_dir:
        extras.append(run_dir)
    input_dir = str(out.get("input_dir") or "").strip()
    if input_dir:
        extras.extend(str(p) for p in run_search_roots(input_dir))
    dest = Path(run_dir or ".") / "_abc_handoff" / tool_name

    if tool_name == "normalize_quantitative_matrix" and input_dir:
        # This operation needs the original internal-standard values. The stats
        # materializer deliberately excludes them, so never route through it.
        from src.quantitative_matrix import resolve_quantitative_matrix
        resolve_quantitative_matrix(input_dir, matrix_schema=out.get("matrix_schema"),
                                    metadata_path=out.get("metadata_csv"))
    elif tool_name in _PEAK_TABLE_TOOLS and input_dir:
        per_run = tool_name in {"peak_alignment_xcms_loess", "peak_alignment_fft", "peak_alignment_dtw"}
        redundant = tool_name.startswith("redundant_feature_filtering_")
        out["input_dir"] = materialize_peak_table_dir(
            input_dir, dest / "peaks", extra_roots=extras,
            require_samples=not redundant, allow_multiple=per_run or redundant, per_run=per_run,
        )
    elif input_dir and (tool_name in _STATS_TOOLS or _module_matrix_consumer(tool_name)):
        input_type = out.get("input_type", "feature_table")
        if input_type == "quantitative_matrix" and tool_name != "statistical_analysis_simca":
            raise ValueError(f"unsupported_capability: {tool_name} does not accept quantitative_matrix")
        view = out.get("view")
        if view is None:
            view = "linear" if out.get("linear_view") else "linear"
        sample_names = None
        metadata_path = out.get("metadata_csv") or out.get("metadata_path")
        if metadata_path:
            from src.metadata_roles import resolve_metadata_roles
            from src.table_contracts import read_table, sample_name

            metadata = read_table(metadata_path)
            roles, sample_column, _ = resolve_metadata_roles(
                metadata, [], role_column=out.get("role_column"))
            sample_names = [sample_name(value) for value in metadata[sample_column]]
            if roles is not None and (
                tool_name in _STATS_TOOLS
                or _module_matrix_consumer(tool_name, module="03_statistics")
            ):
                sample_names = [sample for sample in sample_names if roles.get(sample) != "blank"]
            if tool_name in {"statistics_univariate_two_group", "statistics_univariate_multi_group"}:
                if roles is None:
                    raise ValueError("group statistics requires explicit sample/qc/blank roles")
                sample_names = [sample for sample in sample_names if roles.get(sample) == "sample"]
                if len(sample_names) < 2:
                    raise ValueError("group statistics requires at least two biological samples")
        out["input_dir"] = materialize_stats_dir(
            input_dir, dest / "stats", extra_roots=extras,
            input_type=input_type, matrix_schema=out.get("matrix_schema"),
            metadata_path=out.get("metadata_path") or out.get("metadata_csv"),
            view=view, sample_names=sample_names,
        )
        if input_type == "quantitative_matrix":
            # The executable now consumes the canonical view, whose mapping is
            # bound to that view; the source mapping remains in its audit.
            from src.quantitative_matrix import SCHEMA_FILE
            out["matrix_schema"] = json.loads((Path(out["input_dir"]) / SCHEMA_FILE).read_text(encoding="utf-8"))
    elif (tool_name in _ID_TOOLS or tool_name.startswith("library_match_")) and input_dir:
        input_path = Path(input_dir)
        if input_path.is_file() and input_path.suffix.lower() == ".mgf":
            out["input_dir"] = str(input_path.parent)
            out["input_mgf"] = str(input_path.resolve())
            input_dir = out["input_dir"]
            extras = [str(input_path.parent)]
            if run_dir:
                extras.append(run_dir)
        out["input_dir"] = materialize_identification_dir(
            input_dir, dest / "id", input_mgf=out.get("input_mgf")
        )
    elif tool_name in _NETWORK_TOOLS:
        mgf = str(out.get("input_mgf") or "").strip()
        if not mgf or not Path(mgf).is_file():
            search = mgf if mgf and Path(mgf).is_dir() else (input_dir or run_dir)
            out["input_mgf"] = resolve_spectra_mgf(search, extra_roots=extras)
        feat = str(out.get("input_feature_table") or "").strip()
        needs_table = tool_name.endswith("_fbmn") or bool(feat)
        if needs_table and (not feat or not Path(feat).is_file()):
            search = feat if feat and Path(feat).is_dir() else (input_dir or run_dir)
            matrix_dir = materialize_stats_dir(search, dest / "matrix", extra_roots=extras)
            out["input_feature_table"] = str(Path(matrix_dir) / "feature_table.csv")
    elif tool_name in _MOLNET_ENHANCER_TOOLS:
        from src.result_tables import resolve_result_table
        search_root = input_dir or run_dir
        edge = str(out.get("network_edges_csv") or "").strip()
        node = str(out.get("network_nodes_csv") or "").strip()
        annotation = str(out.get("annotation_csv") or "").strip()
        out["network_edges_csv"] = resolve_named_file(
            edge or search_root,
            ("enhanced_edges.csv", "fbmn_edges.csv", "network_edges.csv", "edges.csv"),
            extra_roots=() if edge else extras,
        )
        out["network_nodes_csv"] = resolve_named_file(
            node or search_root,
            ("enhanced_nodes.csv", "fbmn_nodes.csv", "network_nodes.csv", "nodes.csv"),
            extra_roots=() if node else extras,
        )
        if annotation:
            out["annotation_csv"] = resolve_result_table(annotation, role="annotation")
    elif tool_name == "extract_differential_features":
        from src.result_tables import resolve_result_table

        if out.get("differential_csv"):
            out["differential_csv"] = resolve_result_table(out["differential_csv"], role="differential")
    return out


_REUSE_MZML_TOOLS = frozenset(
    {
        "convert_raw_to_mzml_ThermoRawFileParser",
        "convert_raw_to_mzml_msconvert",
        "convert_raw_to_mzml_OpenMS_FileConverter",
        "data_transformation_proteowizard",
    }
)
_REUSE_NAMED_FILES: dict[str, tuple[str, ...]] = {
    "preprocess_feature_matrix": ("feature_table.csv", "method_audit.json", "feature_decisions.csv",
                                  "imputation_events.csv", "normalization_denominators.csv"),
    "data_preprocessing_xcms": ("feature_table.csv",),
    "redundant_feature_filtering_camera": ("feature_table.csv", "all_camera_annotated.csv"),
    "feature_filtering_and_missing_value_imputation_knn": (
        "feature_table_filtered_imputed.csv",
    ),
    "statistical_analysis_mixomics": ("pca_scores.csv",),
    "sirius_annotation": ("sirius_annotation_result.csv",),
}
_PREFERRED_CSV = {
    "data_preprocessing_xcms": "feature_table.csv",
    "statistical_analysis_mixomics": "pca_scores.csv",
    "sirius_annotation": "sirius_annotation_result.csv",
}


def stage_output_reusable(tool_name: str, output_dir: str) -> bool:
    """已有完整产物时跳过重跑（空目录 / 失败残留不算成功）。"""
    root = Path(output_dir) if output_dir else Path()
    if not output_dir or not root.is_dir():
        return False
    if tool_name in _REUSE_MZML_TOOLS:
        hits = [
            p
            for p in root.iterdir()
            if p.is_file() and p.suffix.lower() == ".mzml" and p.stat().st_size > 0
        ]
        return len(hits) >= 1
    names = _REUSE_NAMED_FILES.get(tool_name)
    if names:
        return all(
            (root / name).is_file() and (root / name).stat().st_size > 0 for name in names
        )
    return False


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


def wrap_mcp_text_result(payload: dict[str, Any]) -> Any:
    text = json.dumps(payload, ensure_ascii=False)
    return types.SimpleNamespace(
        isError=False,
        content=[types.SimpleNamespace(type="text", text=text)],
    )


def adopt_legacy_output_dir(
    tool_name: str,
    new_output_dir: str,
    run_output_dir: str,
) -> str:
    """把旧的 <category>/<mcp_tool>/ 迁到 <工具名称>/结果/，便于跳过重跑。"""
    import shutil

    from src.output_layout import find_legacy_output_dir

    if not new_output_dir:
        return new_output_dir
    new = Path(new_output_dir)
    if stage_output_reusable(tool_name, str(new)):
        return str(new)
    legacy = find_legacy_output_dir(run_output_dir, tool_name)
    if legacy is None or not stage_output_reusable(tool_name, str(legacy)):
        return str(new)
    new.parent.mkdir(parents=True, exist_ok=True)
    if new.exists():
        try:
            next(new.iterdir())
        except StopIteration:
            new.rmdir()
        except OSError:
            return str(new)
        else:
            return str(new)
    shutil.move(str(legacy), str(new))
    try:
        legacy.parent.rmdir()
    except OSError:
        pass
    print(f"[Agent B] 已迁移旧产物 {legacy} → {new}", flush=True)
    return str(new.resolve())


def inspect_metadata_design(path: str) -> dict:
    """Read the observed biological groups and roles used by planning."""
    from pathlib import Path as P

    file = P(path)
    if not file.is_file():
        return {"note": ""}
    try:
        import pandas as pd

        df = pd.read_csv(file)
    except Exception as exc:
        return {"note": f"[metadata] 无法读取 {file.name}: {exc}"}
    cols = {str(c).strip().lower(): c for c in df.columns}
    if "sample" not in cols or "group" not in cols:
        return {"note": f"[metadata] {file.name} 列={list(df.columns)}（需要 Sample, Group）"}
    from src.metadata_roles import resolve_metadata_roles
    from src.table_contracts import sample_name

    role_map, sample_col, _ = resolve_metadata_roles(df, [])
    roles = (df[sample_col].map(sample_name).map(role_map).fillna("unknown")
             if role_map is not None else pd.Series("unknown", index=df.index))
    # The statistical workflow reserves these exact group labels as controls,
    # including metadata which incorrectly labels BK/QC as biological samples.
    reserved = df[cols["group"]].astype(str).str.strip().str.casefold().map({"bk": "blank", "qc": "qc"})
    roles = roles.where(reserved.isna() | roles.eq("unknown"), reserved)
    control_mask = roles.isin({"qc", "blank"})
    counts = df.loc[roles.eq("sample"), cols["group"]].astype(str).value_counts().to_dict()
    control_groups = sorted(set(df.loc[control_mask, cols["group"]].astype(str)) - set(counts))
    return {"filename": file.name, "columns": list(df.columns), "n_samples": len(df),
            "biological_groups": counts, "roles": roles.value_counts().to_dict(),
            "control_groups": control_groups}


def inspect_metadata_csv(path: str) -> str:
    """给 Agent A 规划用的 metadata 摘要（组内 n）。"""
    design = inspect_metadata_design(path)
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
