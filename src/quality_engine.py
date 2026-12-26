"""M5 通用 QC 规则引擎。检查工具结果，返回质检记录和重试建议。

规则集（design §3 M5）：
  R1 错误检查    errors 为空 且 MCP isError=false 且 success=true
  R2 文件存在    files_created 每个文件磁盘存在、数量一致
  R3 非零大小    关键文件 size > 0（零字节文件判失败）
  R4 CSV 行数    目标 csv 数据行数 ≥ N（去表头）
  R5 CSV 列名    期望列名 ⊆ 实际列名（"contains column 'X'" 表述）
  R6 无缺失      目标 csv 无 NA/NaN
  R7 摘要关键行  summary txt 含关键统计行

阈值优先级（FR-4.3）：① quality_check 文本解析 → ② 模块默认阈值 → ③ 保守默认（≥1 行）。
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from src.result_tables import (
    MUMMICHOG_RESULT_NAME,
    PRIMARY_CSV_NAMES,
    NATIVE_TEXT_EXPORTS,
)

# 仅在明确要求无缺失时检查这些值。
_NA_SENTINELS = {"nan", "na", "null", "none", "#n/a", "#num!", ""}

# 兼容在用统计结果的特征标识列。
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "feature_id": ("feature_id", "Feature"),
}

# 规则缺失时的保守默认阈值（FR-4.3 ③）
_DEFAULT_MIN_ROWS = 1

# 生产者在摘要中记录的方法名与目录中的公开入口名不同。
_MUMMICHOG_TOOL = "enrichment_analysis_mummichog"
_PUBLIC_MUMMICHOG_TOOL = "pathway_enrichment_mummichog"
_GSEA_TOOL = "pathway_enrichment_gsea"
_GSEA_TABLE = "enrichment_analysis_gsea_result.csv"
_GSEA_SUMMARY = "enrichment_analysis_gsea_summary.txt"
_ORA_TOOL = "pathway_enrichment_ora"
_ORA_DATABASE_COLUMNS = {"kegg": "kegg_id", "hmdb": "hmdb_id", "biocyc": "biocyc_id", "reactome": "chebi_id"}
_DIFFERENTIAL_TOOL = "statistics_differential_selection"
_DIFFERENTIAL_SELECTED = "differential_selection_selected.csv"
_DIRECTIONS = {"differential_selection_up.csv": "up", "differential_selection_down.csv": "down"}
_DIFFERENTIAL_SUBSETS = {_DIFFERENTIAL_SELECTED, *_DIRECTIONS}
_DIFFERENTIAL_STATISTICS = "differential_selection_statistics.csv"
_DIFFERENTIAL_AUDIT = "differential_selection_audit.json"
_DIFFERENTIAL_COLUMNS = frozenset({
    "feature_id", "pvalue", "padj", "fc", "significant", "selection_status",
    "selected", "contrast_id", "fc_definition", "fdr_method",
})
_MUMMICHOG_SUMMARY_NAME = "enrichment_analysis_mummichog_summary.txt"
_MUMMICHOG_DIAGNOSTIC_NAME = "mummichog_sig_mz.txt"
_MUMMICHOG_RESULT_COLUMNS = frozenset({
    "pathway", "pathway_size", "overlap_size", "overlap_ratio", "pvalue", "padj",
    "overlap_empirical_compounds", "overlap_features",
})
_MUMMICHOG_CLI_COLUMNS = frozenset({
    "pathway", "overlap_size", "pathway_size", "p-value",
    "overlap_EmpiricalCompounds (id)", "overlap_features (id)",
})


def _norm_col(value: object) -> str:
    return str(value).strip().lstrip("\ufeff").casefold().replace(" ", "_")


def _is_mummichog_result(structured_result: dict, rel: str) -> bool:
    """仅当产物来自 mummichog 生产工具时，才把该文件名当富集结果角色。"""
    return (structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL
            and os.path.basename(str(rel)) == MUMMICHOG_RESULT_NAME)


def _published_method_file(structured_result: dict, name: str, output_dir: str) -> Path | None:
    """Resolve one actual, consistently recorded file in this execution root."""
    try:
        root = Path(output_dir).resolve()
        entries = [entry for entry in structured_result.get("files_created") or []
                   if Path(str(entry.get("path") or "")).name == name]
        if not root.is_dir() or len(entries) != 1:
            return None
        entry = entries[0]
        if not entry.get("directory") or Path(entry["directory"]).resolve() != root:
            return None
        path = (root / entry["path"]).resolve()
        if path.parent != root or path.name != name or not path.is_file():
            return None
        if entry.get("relative_path", name) != name:
            return None
        if entry.get("size_bytes") != path.stat().st_size:
            return None
        if entry.get("sha256") is not None:
            if entry["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
                return None
        return path
    except (OSError, TypeError, ValueError):
        return None


def _published_mummichog_file(structured_result: dict, name: str) -> Path | None:
    result = structured_result.get("result")
    if not isinstance(result, dict) or not result.get("output_dir"):
        return None
    return _published_method_file(structured_result, name, result["output_dir"])


def _published_differential_file(structured_result: dict, name: str) -> Path | None:
    result = structured_result.get("result")
    audit = result.get("audit") if isinstance(result, dict) else None
    if not isinstance(audit, dict) or not audit.get("output_dir"):
        return None
    return _published_method_file(structured_result, name, audit["output_dir"])


def _differential_selection_evidence(structured_result: dict, target: str = _DIFFERENTIAL_SELECTED) -> tuple[Path, int] | None:
    """Verify the actual selected subset against its full background and audit."""
    if structured_result.get("tool") != _DIFFERENTIAL_TOOL:
        return None
    selected_path = _published_differential_file(structured_result, _DIFFERENTIAL_SELECTED)
    background_path = _published_differential_file(structured_result, _DIFFERENTIAL_STATISTICS)
    audit_path = _published_differential_file(structured_result, _DIFFERENTIAL_AUDIT)
    if selected_path is None or background_path is None or audit_path is None:
        return None
    try:
        import numpy as np
        import pandas as pd
        from src.table_contracts import read_table

        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        if audit != structured_result["result"]["audit"] or audit.get("status") != "ok":
            return None
        from src.tools.statistics.differential.feature_selection import IMPLEMENTATIONS
        if any(audit.get(key) != value for key, value in IMPLEMENTATIONS.items()):
            return None
        raw_primary = structured_result.get("primary_artifact") or ""
        primary_path = Path(raw_primary)
        if raw_primary and not primary_path.is_absolute():
            primary_path = selected_path.parent / primary_path
        if not raw_primary or primary_path.resolve() != selected_path:
            return None
        for key, path in (("selected", selected_path), ("statistics", background_path)):
            if Path(audit.get("outputs", {}).get(key, "")).resolve() != path:
                return None
        frames = []
        for path in (selected_path, background_path):
            with path.open(encoding="utf-8-sig", newline="") as handle:
                columns = next(csv.reader(handle), [])
            if len(set(columns)) != len(columns) or not _DIFFERENTIAL_COLUMNS.issubset(columns):
                return None
            frame = read_table(path)
            summary = (structured_result.get("csv_summaries") or {}).get(path.name)
            if (not isinstance(summary, dict) or summary.get("row_count") != len(frame)
                    or summary.get("columns") != columns):
                return None
            ids = frame["feature_id"]
            if ids.isna().any() or ids.astype(str).str.strip().eq("").any() or ids.duplicated().any():
                return None
            for column in ("contrast_id", "fc_definition", "fdr_method"):
                if not audit.get(column) or not frame[column].astype(str).eq(str(audit[column])).all():
                    return None
            frames.append(frame)
        selected, background = frames
        if background.empty or list(selected.columns) != list(background.columns):
            return None
        flags = {}
        for column in ("selected", "significant"):
            values = background[column].astype(str).str.casefold()
            if not values.isin(["true", "false"]).all():
                return None
            flags[column] = values.eq("true")
        status = background["selection_status"].astype(str)
        if not status.isin(["significant", "not_significant", "untestable"]).all():
            return None
        tested = np.isfinite(pd.to_numeric(background["pvalue"], errors="raise").to_numpy(dtype=float))
        if (not np.array_equal(status.ne("untestable").to_numpy(), tested)
                or not status.eq("significant").equals(flags["significant"])
                or (flags["selected"] & ~flags["significant"]).any()):
            return None
        selection_rule = audit.get("selection_rule")
        if selection_rule not in {"statistics", "statistics_and_vip"}:
            return None
        if selection_rule == "statistics" and not flags["selected"].equals(flags["significant"]):
            return None
        counts = {"n_features_total": len(background), "n_features_tested": int(tested.sum()),
                  "multiplicity_family_size": int(tested.sum()), "n_selected": len(selected),
                  "n_significant": int(status.eq("significant").sum()),
                  "n_not_significant": int(status.eq("not_significant").sum()),
                  "n_untestable": int(status.eq("untestable").sum())}
        for name, actual in counts.items():
            if type(audit.get(name)) is not int or audit[name] != actual:
                return None
        if (audit.get("selected_features_are_testable") is not True
                or audit.get("all_features_retained_in_background") is not True
                or audit.get("untestable_feature_ids") != background.loc[status.eq("untestable"), "feature_id"].astype(str).tolist()):
            return None
        expected = background.loc[flags["selected"]].set_index("feature_id").sort_index()
        actual = selected.set_index("feature_id").sort_index()
        pd.testing.assert_frame_equal(actual, expected, check_dtype=False, check_exact=True)
        if target in _DIRECTIONS:
            direction = _DIRECTIONS[target]
            path = _published_differential_file(structured_result, target)
            if not path or Path(audit["outputs"][direction]).resolve() != path:
                return None
            subset = read_table(path)
            summary = structured_result["csv_summaries"][target]
            if (summary.get("columns") != list(selected.columns) or summary.get("row_count") != len(subset)
                    or _read_csv(path)[1] != list(selected.columns)):
                return None
            effects = pd.to_numeric(selected["fc"], errors="raise")
            if audit["fc_definition"] == "not_applicable" and effects.notna().any():
                return None
            matching = selected.loc[effects.gt(0) if direction == "up" else effects.lt(0)]
            pd.testing.assert_frame_equal(subset.reset_index(drop=True), matching.reset_index(drop=True),
                                          check_dtype=False, check_exact=True)
            return path, len(subset)
        return selected_path, len(selected)
    except (OSError, TypeError, ValueError, KeyError, AssertionError, UnicodeError, csv.Error):
        return None


def _gsea_zero_evidence(result: dict) -> Path | None:
    """Verify a completed zero-row GSEA run and return its published pathway list."""
    if result.get("tool") != _GSEA_TOOL or result.get("success") is not True or result.get("errors"):
        return None
    try:
        payload = result["result"]
        root = payload["output_dir"]
        table = _published_method_file(result, _GSEA_TABLE, root)
        summary = _published_method_file(result, _GSEA_SUMMARY, root)
        ranks = _published_method_file(result, "gsea_ranks.tsv", root)
        pathways = _published_method_file(result, "gsea_pathways.tsv", root)
        if not all((table, summary, ranks, pathways)):
            return None
        columns = ["pathway", "size", "ES", "NES", "pvalue", "padj"]
        info = result["csv_summaries"][_GSEA_TABLE]
        if info.get("columns") != columns or info.get("row_count") != 0:
            return None
        with table.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            if next(reader, None) != columns or next(reader, None) is not None:
                return None
        text = summary.read_text(encoding="utf-8")
        lines = text.splitlines()
        if (result["summary_contents"].get(_GSEA_SUMMARY) != text[:3000]
                or len(lines) not in (4, 5) or lines[0] != "tool: enrichment_analysis_gsea"
                or lines[2] != "result_rows: 0" or not lines[3].startswith("note: ")
                or re.findall(r"status:\s*(\w+)", text) != ["no_hit"]
                or re.search(r"(?i)\b(error|failed|failure|exception|interrupted|aborted|traceback)\b|失败|报错|中断", text)):
            return None
        if len(lines) == 5 and (not lines[4].startswith("resource: ")
                                or not isinstance(json.loads(lines[4][10:]), dict)):
            return None
        version = re.fullmatch(r"implementation: R fgsea ([\d.]+) \(fgseaMultilevel\)", lines[1])
        if version:
            backend = _published_method_file(result, "gsea_backend_version.txt", root)
            if not backend or backend.read_text().strip() != version[1]:
                return None
        elif lines[1] != "implementation: Python algorithm-equivalent GSEA (weighted ES + permutation)":
            return None
        seen = set()
        previous = math.inf
        with ranks.open(encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t", strict=True)
            if next(reader, None) != ["feature", "log2fc"]:
                return None
            for feature, raw in reader:
                score = float(raw)
                if not feature.strip() or feature in seen or not math.isfinite(score) or score > previous:
                    return None
                seen.add(feature)
                previous = score
        if not seen:
            return None
        with pathways.open(encoding="utf-8", newline="") as handle:
            for pathway, members in csv.reader(handle, delimiter="\t", strict=True):
                if not pathway.strip() or not all(member.strip() for member in members.split("|")):
                    return None
        audit_name = "pathway_input_audit.json"
        if ((payload.get("forwarded_parameters") or {}).get("annotation_candidates_dir")
                or (Path(root) / audit_name).exists()):
            audit_path = _published_method_file(result, audit_name, root)
            if not audit_path:
                return None
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            if (not isinstance(audit, dict) or audit.get("status") != "success"
                    or audit.get("background_scope") != "feature" or audit.get("mapping_error")
                    or audit.get("errors") or audit.get("error")
                    or audit != (payload.get("summaries") or {}).get(audit_name)):
                return None
        return pathways
    except (OSError, KeyError, TypeError, AttributeError, ValueError, csv.Error):
        return None


def _public_mummichog_zero_evidence(structured_result: dict) -> tuple[Path, str] | None:
    """Prove this public producer's zero result using actual published artifacts."""
    if structured_result.get("tool") != _PUBLIC_MUMMICHOG_TOOL:
        return None
    summary = _published_mummichog_file(structured_result, _MUMMICHOG_SUMMARY_NAME)
    table = _published_mummichog_file(structured_result, MUMMICHOG_RESULT_NAME)
    diagnostic = _published_mummichog_file(structured_result, _MUMMICHOG_DIAGNOSTIC_NAME)
    if summary is None or table is None or diagnostic is None:
        return None
    try:
        if summary.stat().st_size == 0 or table.stat().st_size == 0:
            return None
        with table.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            columns = next(reader, [])
            if len(set(columns)) != len(columns) or next(reader, None) is not None:
                return None
        text = summary.read_text(encoding="utf-8")
        if re.search(r"(?im)^\s*(?:status|execution_status)\s*[:=]\s*"
                     r"(?:failed|failure|error|blocked|aborted|interrupted|incomplete)\b", text):
            return None
        official = re.search(r"(?m)^implementation: Official Python mummichog CLI ", text)
        schema = _MUMMICHOG_CLI_COLUMNS if official else _MUMMICHOG_RESULT_COLUMNS
        if not schema.issubset(columns):
            return None
        tools = re.findall(r"(?m)^tool:[^\r\n]*", text)
        rows = re.findall(r"(?m)^result_rows:[^\r\n]*", text)
        if ([line.partition(":")[2].strip() for line in tools] != [_MUMMICHOG_TOOL]
                or [line.partition(":")[2].strip() for line in rows] != ["0"]):
            return None
        if (structured_result.get("summary_contents") or {}).get(_MUMMICHOG_SUMMARY_NAME) != text[:3000]:
            return None
        counts = re.findall(r"(?<![\w])sig_mz\s*=\s*([^,;\s]+)", text)
        if len(counts) != 1 or not counts[0].isdigit():
            return None
        actual = diagnostic.read_text(encoding="utf-8").splitlines()
        if (len(actual) != int(counts[0]) or any(not math.isfinite(float(x)) for x in actual)
                or (not actual and diagnostic.stat().st_size != 0)):
            return None
        return diagnostic, text
    except (OSError, UnicodeError, csv.Error, ValueError):
        return None


def _is_ora_result(result: dict, rel: str) -> bool:
    return result.get("tool") == _ORA_TOOL and bool(re.fullmatch(
        r"(?:pathway_analysis_(?:kegg|hmdb|biocyc|reactome)|enrichment_analysis_metaboanalyst)_result\.csv",
        Path(rel).name))


def _library_zero_evidence(result, params):
    """Only a completed search with two matching, header-only tables is a zero hit."""
    from src.table_contracts import read_table, table_sha256

    try:
        root, = result["output_dirs"]
        if params.get("output_dir") and Path(params["output_dir"]).resolve() != Path(root).resolve():
            return None
        audit, search, raw, candidates = (
            _published_method_file(result, name, root) for name in (
                "annotation_candidates_audit.json", "library_search_audit.csv",
                "library_matches_all.csv", "annotation_candidates.csv"))
        if not all((audit, search, raw, candidates)):
            return None
        evidence = json.loads(audit.read_text(encoding="utf-8"))
        if (not isinstance(evidence, dict) or evidence.get("tool") != "GNPS"
                or type(evidence.get("n_candidate_rows")) is not int or evidence["n_candidate_rows"] != 0
                or evidence.get("candidate_source") != str(raw) or evidence.get("source_sha256") != table_sha256(raw)):
            return None
        libraries = read_table(search)
        if (libraries.empty or libraries.library_path.isna().any()
                or not all(libraries[key].dtype == bool for key in ("available", "searched"))
                or not libraries.searched.any() or (libraries.searched & ~libraries.available).any()):
            return None
        requested = params.get("library_paths")
        if requested and (not libraries.searched.all() or set(libraries.library_path) != {
                os.path.abspath(path) for path in requested}):
            return None
        for path, required in ((raw, {"feature_id", "score"}),
                               (candidates, {"feature_id", "tool", "score", "feature_namespace"})):
            table = read_table(path, nrows=1)
            if not table.empty or not required.issubset(table.columns):
                return None
        return {"status": "no_hit", "audit": str(search), "candidate_audit": str(audit)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error):
        return None


def _ora_empty_summary(text: str, requested_query: int, matched: int) -> bool:
    """核对四库零行原因与实际查询计数，并保留旧摘要的读取能力。"""
    lines = text.splitlines()
    codes = [line.partition(":")[2].strip() for line in lines if line.startswith("EMPTY_REASON:")]
    if not codes:
        return ("无显著通路（或富集结果为空）" in lines
                or (matched == 0 and "# 原因: 没有输入化合物落在统计背景中" in lines))
    if len(codes) != 1 or not any(line.startswith("# 原因: ") for line in lines):
        return False
    if matched:
        return codes[0] == "no_significant"
    if not requested_query:
        return codes[0] == "no_compound"
    return codes[0] in {"no_mapping_match", "no_query_in_universe"}


def _ora_zero_evidence(result: dict, rel: str, info: dict, params: dict) -> dict | None:
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route

    identity = result.get("backend_identity")
    if result.get("success") is not True or result.get("errors") or not isinstance(identity, dict):
        return None
    entry = next(item for item in CATALOG_ENTRIES if _ORA_TOOL in item["mcp_tools"])
    route = resolve_dispatch_route(entry, identity, strict=False)
    if not route or any(params.get(key, value) != value for key, value in route["when"].items()):
        return None
    implementation = route["implementation"]
    files = route.get("result_files")
    if not files:
        return None
    name = files["table"].removesuffix("_result.csv")
    if (rel != files["table"] or identity.get("backend_tool") != route["backend_tool"]
            or result.get("implementation") != f"{implementation['module']}.{implementation['callable']}"):
        return None
    try:
        root, = result["output_dirs"]
        if params.get("output_dir") and Path(params["output_dir"]).resolve() != Path(root).resolve():
            return None
        table = _published_method_file(result, rel, root)
        summary = _published_method_file(result, files["summary"], root)
        audit_file = _published_method_file(result, "pathway_input_audit.json", root)
        if not table or not summary:
            return None
        metabo = identity["backend"] == "metaboanalyst_style"
        required = {"pathway", "total", "hits", "raw_p"} if metabo else {"ID", "Description", "pvalue"}
        with table.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            columns = next(reader, [])
            if (len(columns) != len(set(columns)) or not required.issubset(columns)
                    or info.get("columns") != columns or next(reader, None) is not None):
                return None
        if audit_file is None:
            # Single-input ORA has no statistics/annotation join audit. Require its
            # actual input, complete output schema and a coherent completion summary.
            options = params.get("parameters") or {}
            if (not isinstance(options, dict) or options.get("annotation_candidates_dir")
                    or result.get("input_connection") is not None or not params.get("input_dir")):
                return None
            from src.result_tables import resolve_result_table
            source = resolve_result_table(params["input_dir"], role="enrichment_query" if metabo else "annotation")
            if not Path(source).is_file():
                return None
            expected_columns = (["pathway", "total", "expected", "hits", "raw_p", "holm_p", "fdr"]
                                if metabo else ["ID", "Description", "GeneRatio", "BgRatio", "pvalue",
                                                "p.adjust", "qvalue", "geneID", "Count"])
            if columns != expected_columns or info.get("row_count") != 0:
                return None
            text = summary.read_text(encoding="utf-8").strip()
            if re.search(r"(?i)\b(?:error|failed|failure|exception|interrupted|aborted|traceback)\b|失败|报错|中断", text):
                return None
            counts = re.findall(
                r"background_mode=(term2gene|observed_universe|selected_library), "
                r"background_requested=(\d+|not_supplied), background_mapped=(\d+), "
                r"query_requested=(\d+), query_in_background=(\d+), query_outside_background=(\d+)(?!\d)", text)
            if len(counts) != 1 or text.count("background_mode=") != 1:
                return None
            mode, requested, background, query, matched, outside = counts[0]
            background, query, matched, outside = map(int, (background, query, matched, outside))
            if not (background > 0 and 0 <= matched <= min(background, query) and matched + outside == query):
                return None
            if requested == "not_supplied":
                if mode != "selected_library":
                    return None
            elif background > int(requested):
                return None
            if metabo:
                if not text.startswith(f"tool: {name}\n") or re.findall(r"(?m)^result_rows: (.*)$", text) != ["0"]:
                    return None
            elif (not text.startswith(f"# {name} 摘要\n")
                  or not _ora_empty_summary(text, query, matched)):
                return None
            minimum = options.get("min_gs")
            if minimum is not None and (type(minimum) is not int or minimum < 1):
                return None
            reason = ("no_query_in_background" if matched == 0 else
                      "insufficient_background" if minimum and background < minimum else
                      "query_equals_background" if matched == background else "no_reportable_pathways")
            return {"reason": reason, "database": identity["database"], "background_mapped": background,
                    "query_in_background": matched, "min_gs": minimum,
                    "input": source, "summary": str(summary)}
        audit = json.loads(audit_file.read_text(encoding="utf-8"))
        if (not isinstance(audit, dict) or audit.get("status") != "success"
                or audit.get("mapping_error") or audit.get("error") or audit.get("errors")
                or audit.get("mapping_status") not in {"mapped", "no_mapping", "no_query_hits"}
                or audit.get("database_id_column") != _ORA_DATABASE_COLUMNS[identity["database"]]
                or audit.get("background_scope") != "mapped_compound"
                or result.get("input_connection", audit) != audit):
            return None
        mapped, query = audit["n_mapped_compounds"], audit["n_query_compounds"]
        if identity["database"] == "kegg" and audit["mapping_status"] != ("mapped" if query else "no_query_hits"):
            return None
        universe, hits = audit["observed_universe"], audit["query_compounds"]
        if (type(mapped) is not int or type(query) is not int or mapped < 1 or not 0 <= query <= mapped
                or not isinstance(universe, list) or not isinstance(hits, list)
                or not all(isinstance(value, str) and value.strip() for value in universe + hits)
                or len(universe) != mapped or len(set(universe)) != mapped or len(hits) != query
                or len(set(hits)) != query or not set(hits).issubset(universe)):
            return None
        text = summary.read_text(encoding="utf-8").strip()
        if re.search(r"(?i)\b(?:error|failed|failure|exception|interrupted|aborted|traceback)\b|失败|报错|中断", text):
            return None
        counts = re.findall(
            r"background_mode=observed_universe, background_requested=(\d+), background_mapped=(\d+), "
            r"query_requested=(\d+), query_in_background=(\d+), query_outside_background=(\d+)(?!\d)", text)
        if len(counts) != 1 or text.count("background_mode=") != 1:
            return None
        requested, background, requested_query, matched, outside = map(int, counts[0])
        if not (0 < background <= requested and matched <= background and matched + outside == requested_query
                and requested_query <= requested and outside <= requested - background):
            return None
        expected = (background, matched) if identity["database"] == "kegg" and not metabo else (requested, requested_query)
        if (mapped, query) != expected:
            return None
        if metabo:
            if not text.startswith(f"tool: {name}\n") or re.findall(r"(?m)^result_rows: (.*)$", text) != ["0"]:
                return None
        elif (not text.startswith(f"# {name} 摘要\n") or "富集通路数:" in text
              or not _ora_empty_summary(text, requested_query, matched)):
            return None
        options = params.get("parameters") or {}
        if not isinstance(options, dict):
            return None
        minimum = options.get("min_gs")
        if minimum is not None and (type(minimum) is not int or minimum < 1):
            return None
        reason = ("no_query_in_background" if not matched else
                  "insufficient_background" if minimum and background < minimum else
                  "query_equals_background" if matched == background else "no_reportable_pathways")
        return {"reason": reason, "database": identity["database"], "background_mapped": background,
                "query_in_background": matched, "min_gs": minimum, "audit": str(audit_file),
                "summary": str(summary)}
    except (KeyError, TypeError, ValueError, OSError, csv.Error):
        return None


def _is_known_role(structured_result: dict, rel: str) -> bool:
    return ((structured_result.get("tool") == _DIFFERENTIAL_TOOL
             and os.path.basename(str(rel)) in _DIFFERENTIAL_SUBSETS)
            or (structured_result.get("tool") == _GSEA_TOOL and rel == _GSEA_TABLE)
            or _is_ora_result(structured_result, rel)
            or _is_mummichog_result(structured_result, rel))


def _default_empty_allowed(structured_result: dict, rel: str, info: dict, *,
                           ora_zero: dict | None = None, gsea_zero: Path | None = None) -> tuple[bool, str | None]:
    """合法零命中判定：只有已知生产工具角色且证据完整时才允许 0 行。

    返回 (是否允许为空, 不允许时的原因)。默认对其他目标保持 ≥1 行。
    """
    if structured_result.get("tool") == _GSEA_TOOL and rel == _GSEA_TABLE:
        if gsea_zero is not None:
            return True, None
        return False, "GSEA 缺少一致的真实结果、排序、通路集与 no_hit 完成摘要"
    if _is_ora_result(structured_result, rel):
        if info.get("row_count") == 0 and ora_zero:
            return True, None
        return False, "ORA 空表缺少一致的实际结果、输入审计或完成摘要"
    if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
            and os.path.basename(str(rel)) in _DIFFERENTIAL_SUBSETS):
        evidence = _differential_selection_evidence(structured_result, os.path.basename(rel))
        if evidence is None or evidence[1] != 0:
            return False, "差异筛选缺少一致的真实主表、完整背景与子集审计"
        return True, None
    if _is_mummichog_result(structured_result, rel):
        if _public_mummichog_zero_evidence(structured_result) is None:
            return False, "现役 mummichog 缺少一致的真实零结果、摘要与诊断证据"
        return True, None
    return False, None


def _decide_min_rows(
    thresholds: dict[str, Any], structured_result: dict, rel: str, info: dict, *,
    ora_zero: dict | None = None, gsea_zero: Path | None = None,
) -> tuple[int, str, str | None]:
    """决定 R4 的行数下限。

    取显式数值下限与显式非空要求中更严格者；显式 `≥0`/允许为空不得跳过已知生产
    工具角色的证据校验（证据由 `_default_empty_allowed` 决定），但不放宽它。
    """
    explicit = thresholds.get("min_rows")
    require_nonempty = bool(thresholds.get("require_nonempty"))
    allow_empty = bool(thresholds.get("allow_empty"))

    if explicit is not None:
        bound = int(explicit)
        if require_nonempty:
            bound = max(bound, 1)
        if bound > 0:
            source = ("quality_check 文本（要求非空）"
                      if require_nonempty and int(explicit) < 1 else "quality_check 文本")
            return bound, source, None
    elif require_nonempty:
        return 1, "quality_check 文本（要求非空）", None
    else:
        bound = None

    # bound 为 0 或 None：可能出现合法空表，但已知生产工具角色必须先满足证据。
    if _is_known_role(structured_result, rel):
        empty_ok, blocked_reason = _default_empty_allowed(
            structured_result, rel, info, ora_zero=ora_zero, gsea_zero=gsea_zero)
        if not empty_ok:
            return _DEFAULT_MIN_ROWS, "保守默认 (≥1 行)", blocked_reason
        source = ("quality_check 文本（允许为空）" if (bound == 0 or allow_empty)
                  else "工具角色默认（合法零命中）")
        return 0, source, None
    if bound == 0 or allow_empty:
        return 0, "quality_check 文本（允许为空）", None
    return _DEFAULT_MIN_ROWS, "保守默认 (≥1 行)", None


def _detect_allow_empty(text: str) -> bool:
    return bool(re.search(
        r"允许为空|可为空|可以为空|允许空|无匹配结果|没有匹配结果|"
        r"(?:may|can|might)\s+be\s+empty|empty\s+(?:is\s+)?(?:allowed|acceptable|ok|fine)|"
        r"allow(?:ed)?\s+(?:an?\s+)?empty|zero[-\s]?rows?\b", text, re.I))


def parse_quality_thresholds(quality_check_text: str) -> dict[str, Any]:
    """从 quality_check 文本解析数字阈值与列名要求（FR-4.3 ①）。

    解析不出静默回退，不报错；返回 dict 含：
      - min_rows: int | None（明确指向行数的整数下限）
      - allow_empty: bool（明确允许空表；`non-empty`/`not empty` 不算）
      - require_nonempty: bool（明确要求非空）
      - required_columns: list[str]（`contains column 'X'`、`column 'X'`、`含 ... 列`）
      - key_summary_line: str | None（`'...'` 引号包裹的关键行片段）
      - target_csv: str | None（quality_check 里点名的 csv 文件名）
      - allow_missing: bool（允许缺失值表述，如 `允许缺失` / `允许 NA`）
    """
    text = (quality_check_text or "").strip()
    # allow_missing 默认 True（容忍缺失）：代谢组学特征表在缺失值插补前天然含 NA/NaN，
    # 仅当 quality_check 明确要求无缺失时才严格判定。
    out: dict[str, Any] = {
        "min_rows": None,
        "allow_empty": False,
        "require_nonempty": False,
        "required_columns": [],
        "key_summary_line": None,
        "target_csv": None,
        "allow_missing": True,
    }
    if not text:
        return out

    # 先识别显式非空要求（non-empty / not empty / 非空 / 不能为空），
    # 再识别显式允许为空；冲突时更严格的“非空”优先，`non-empty` 不再匹配成空表。
    nonempty = bool(re.search(
        r"non[-\s]?empty|not\s+empty|must\s+not\s+be\s+empty|"
        r"empty\s+is\s+not\s+(?:allowed|acceptable|permitted)|"
        r"不能为空|不得为空|不可为空|不允许为空|非空",
        text,
        re.IGNORECASE,
    ))
    out["require_nonempty"] = nonempty
    out["allow_empty"] = (not nonempty) and _detect_allow_empty(text)

    # 只有数字和行数直接关联时才解析，避免将评分、百分比等当作行数。
    unit = r"(?:行|rows?\b|features?\b|个?特征)"
    bounds = []
    for pattern in (
        rf"(?:行数|row\s*count|rows?)\s*(>=|≥|>|至少|at least)\s*(\d+)(?![\d.%])",
        rf"(?<![\d.<])(?:(>=|≥|>|至少|at least)\s*)?(\d+)\s*{unit}",
    ):
        for match in re.finditer(pattern, text, re.I):
            if re.search(r"(?:<|<=|≤|少于|至多|最多|at most)\s*$", text[:match.start()], re.I):
                continue
            bounds.append(int(match[2]) + (match[1] == ">"))
    if bounds:
        out["min_rows"] = max(bounds)
        out["allow_empty"] = not nonempty and not max(bounds)

    # 列表仅在列名要求中解析，保留引号内的空格和标点。
    names = r"""(?:['"][^'"\n]+['"]|[A-Za-z_]\w*)"""
    group = rf"{names}(?:\s*[,，、]\s*{names})*"
    for pattern in (
        rf"(?:\bcolumns?\b|列)\s*[:：]?\s*\(?\s*({group})",
        rf"(?:包含|含有?|\bcontains?\b)\s*({group})\s*(?:列|\bcolumns?\b)",
        r"""(['"][^'"]+['"])\s+column\b""",
    ):
        for match in re.finditer(pattern, text, re.I):
            for raw in re.findall(names, match[1]):
                name = raw.strip("'\"")
                if name not in out["required_columns"]:
                    out["required_columns"].append(name)

    # 跳过已识别为列名的引号片段；再跳过逗号分隔列名清单中的成员，
    # 避免把列名清单里的项（'Feature', 'log2FC'…）误当关键行。
    for m in re.finditer(r"['\"]([^'\"]{3,80})['\"]", text):
        frag = m.group(1)
        if frag in out["required_columns"]:
            continue
        if frag.lower().endswith(".csv"):
            continue  # A quoted filename is an artifact reference, not a summary sentence.
        before = text[max(0, m.start() - 3):m.start()]
        after = text[m.end():m.end() + 4]
        if re.search(r",\s*['\"]", before):          # 前面是 '…',  → 列表中间项
            continue
        if re.search(r"^\s*['\"]?\s*,", after):      # 后面是 ', …  → 列表首项/中间项
            continue
        out["key_summary_line"] = frag
        break

    # — 点名的目标 csv —
    # Unicode \w also absorbs adjacent Chinese instructions such as
    # "检查输出目录中是否存在result.csv". Preserve explicit quoted Unicode names;
    # unquoted pipeline filenames use an ASCII token boundary.
    m = re.search(r"['\"`“]([^'\"`“”\r\n]+\.csv)['\"`”]", text, re.IGNORECASE)
    if m is None:
        m = re.search(r"([A-Za-z0-9_./&-]+\.csv)", text, re.IGNORECASE)
    if m:
        out["target_csv"] = m.group(1)

    # — 明确要求无缺失（zero NA/NaN、无缺失、no missing、不允许缺失/NA/NaN）→ 严格 —
    if re.search(
        r"(zero\s+(?:NA|NaN)|无\s*(?:缺失|NA|NaN)|no\s+missing|"
        r"不允许\s*(?:缺失|NA|NaN)|不含\s*(?:NA|NaN)|(?:NA|NaN)[-\s]*(?:free|frei))",
        text,
        re.IGNORECASE,
    ):
        out["allow_missing"] = False

    return out


# 只保留经目录核验的现役产物别名。
_QC_TARGET_ALIASES = {
    ("identification_gnps/fbmn", "network.edges.csv"): "fbmn_edges.csv",
    ("identification_gnps/fbmn", "network.nodes.csv"): "fbmn_nodes.csv",
    ("identification_gnps/classical_network", "network.edges.csv"): "network_edges.csv",
    ("identification_gnps/classical_network", "network.nodes.csv"): "network_nodes.csv",
    (_PUBLIC_MUMMICHOG_TOOL, "pathway_enrichment.csv"): MUMMICHOG_RESULT_NAME,
    (_GSEA_TOOL, "pathway_enrichment.csv"): _GSEA_TABLE,
}


def _qc_producer_tool(structured_result: dict, params: dict | None = None) -> str:
    """Recover only the catalog-verified QC roles of these public frontdoors."""
    tool = str(structured_result.get("tool") or "")
    if tool not in {"ms_preprocessing_mzmine", "identification_gnps"}:
        return "" if tool.startswith("identification_gnps/") else tool
    identity = structured_result.get("backend_identity")
    if not isinstance(identity, dict):
        return ""
    selectors = {}
    if tool == "identification_gnps":
        operation = identity.get("operation")
        if operation not in {"classical_network", "fbmn", "library_search", "annotation_propagation"}:
            return tool
        if (params or {}).get("operation", operation) != operation:
            return tool
        selectors["operation"] = operation
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route

    entry = next(item for item in CATALOG_ENTRIES if tool in item["mcp_tools"])
    route = resolve_dispatch_route(entry, selectors)
    implementation = route["implementation"]
    expected = f"{implementation['module']}.{implementation['callable']}"
    if (structured_result.get("implementation") != expected
            or identity.get("backend_tool") != route["backend_tool"]):
        return ""
    return f"{tool}/{operation}" if selectors else tool


def _registered_path(result: dict, rel: str) -> Path:
    """仅按登记目录和完整相对路径匹配，兼容两种收集器的 path 格式。"""
    matches = []
    for item in result.get("files_created") or []:
        if not item.get("directory") or not item.get("path"):
            continue
        root = Path(item["directory"]).resolve()
        path = (root / item["path"]).resolve()
        if path.is_relative_to(root) and path == (root / rel).resolve() and path.is_file():
            matches.append(path)
    if len(matches) != 1:
        raise ValueError(f"{rel} 未对应本次登记的唯一文件")
    return matches[0]


def _directory_table(result, tool, entry):
    """目录产物按正式交接用途定位。多张消费者表分别检查，不替 B 选输入。"""
    kind = entry.get("primary_output", {}).get("artifact_type")
    summaries = result.get("csv_summaries") or {}
    if kind == "feature_table_directory":
        if tool in NATIVE_TEXT_EXPORTS:
            return NATIVE_TEXT_EXPORTS[tool][1]
        if tool == "ms_preprocessing_mzmine" or "feature_table.csv" in summaries or result.get("implementation"):
            return "feature_table.csv"
    if kind == "preprocessed_feature_table_directory":
        views = [v for v in result.get("feature_views") or []
                 if v.get("kind") in {"preprocessing_linear", "preprocessing_model"}]
        if len(views) != 2 or len({v["kind"] for v in views}) != 2:
            raise ValueError("缺少完整且唯一的线性表、建模表记录")
        targets = []
        for view in views:
            path = Path(view["path"]).resolve()
            roots = {Path(item["directory"]).resolve() for item in result["files_created"]
                     if item.get("directory") and (Path(item["directory"]) / item["path"]).resolve() == path}
            if len(roots) != 1:
                raise ValueError(f"{path.name} 与发布的消费者视图不一致")
            targets.append(str(path.relative_to(roots.pop())))
        if len(set(targets)) != 2:
            raise ValueError("线性表和建模表必须分别发布")
        return targets
    if tool == "identification_gnps/annotation_propagation":
        return "enhanced_nodes.csv"
    if (tool, "network.nodes.csv") in _QC_TARGET_ALIASES:
        return _QC_TARGET_ALIASES[tool, "network.nodes.csv"]
    if kind == "compound_annotation_directory":
        return "annotation_candidates.csv"
    if kind == "validation_result_directory":
        return "plsda_fold_validation_metrics.csv"
    if entry.get("submodule") == "supervised":
        declared = (result.get("result") or {}).get("result_path")
        if declared:
            path = Path(declared)
            if path.is_absolute() and _registered_path(result, path.name) != path.resolve():
                raise ValueError("监督模型结果与登记路径不符")
            return path.name if path.is_absolute() else str(path)
        return "differential_feature_table.csv"
    return None


def _annotation_propagation_direct_seed_count(structured_result: dict) -> int | None:
    """Count direct annotation seeds from enhanced_nodes.csv (or result dict fallback)."""
    try:
        path = _registered_path(structured_result, "enhanced_nodes.csv")
    except (OSError, ValueError, TypeError, KeyError):
        path = None
    if path is not None and path.is_file():
        try:
            with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                reader = csv.DictReader(fh)
                if reader.fieldnames and "has_direct_annotation" in reader.fieldnames:
                    return sum(
                        1
                        for row in reader
                        if str(row.get("has_direct_annotation", "")).strip().lower() in {"true", "1", "yes"}
                    )
        except OSError:
            pass
    fallback = (structured_result.get("result") or {}).get("n_direct_annotated")
    if isinstance(fallback, int) and not isinstance(fallback, bool):
        return fallback
    return None


def _pick_target_csv(structured_result: dict, target_name: str | None, *,
                     producer_tool: str, output_dir: str | None = None, params: dict | None = None):
    """显式目标优先。未点名时核对本次主产物、目录契约和已发布文件。"""
    from src.tool_catalog import CATALOG_ENTRIES

    summaries = structured_result.get("csv_summaries") or {}
    tool_name = producer_tool
    entry = next((item for item in CATALOG_ENTRIES if tool_name in item["mcp_tools"]), {})
    if not target_name and tool_name == "identification_gnps/library_search":
        return "annotation_candidates.csv", summaries.get("annotation_candidates.csv")
    if not target_name and tool_name == _PUBLIC_MUMMICHOG_TOOL:
        return MUMMICHOG_RESULT_NAME, summaries.get(MUMMICHOG_RESULT_NAME)
    if not target_name and tool_name == _GSEA_TOOL:
        return _GSEA_TABLE, summaries.get(_GSEA_TABLE)
    if not target_name and tool_name == _ORA_TOOL:
        from src.tool_catalog import resolve_dispatch_route

        results = [name for name in summaries if _is_ora_result(structured_result, name)]
        route = resolve_dispatch_route(entry, params, strict=False)
        if len(results) != 1 or (route and results[0] != route["result_files"]["table"]):
            raise ValueError("ORA 必须发布与当前路线一致的唯一通路富集结果表")
        return results[0], summaries[results[0]]
    expected = PRIMARY_CSV_NAMES.get(tool_name)
    parameter = entry.get("primary_output", {}).get("parameter")
    filename = entry.get("output_filenames", {}).get(parameter)
    primary = structured_result.get("primary_artifact") or (structured_result.get("metrics") or {}).get("primary_artifact")
    if not target_name and (expected or entry.get("primary_result") or primary):
        if not isinstance(primary, (str, Path)) or not primary:
            raise ValueError(f"{tool_name} 缺少 primary_artifact 主表声明")
        if tool_name == _DIFFERENTIAL_TOOL and Path(primary).name != _DIFFERENTIAL_SELECTED:
            raise ValueError("差异筛选缺少真实 selected 主产物声明")
        roots = {Path(item["directory"]).resolve() for item in structured_result["files_created"] if item.get("directory")}
        primary_path = Path(primary)
        if not primary_path.is_absolute() and len(roots) == 1:
            primary_path = next(iter(roots)) / primary_path
        primary_path = primary_path.resolve()
        if filename and primary_path.name != filename:
            raise ValueError(f"主表声明与正式工具目录 {filename} 不一致")
        published = [item for item in structured_result.get("files_created") or []
                     if item.get("directory") and item.get("path")
                     and (Path(item["directory"]) / item["path"]).resolve() == primary_path]
        if (len(published) != 1 or not primary_path.is_file()
                or primary_path.suffix.lower() != ".csv"):
            raise ValueError("primary_artifact 未对应本次发布的唯一 CSV 主表")
        directory = Path(published[0]["directory"]).resolve()
        if not primary_path.is_relative_to(directory) or (output_dir and directory != Path(output_dir).resolve()):
            raise ValueError("primary_artifact 越过本次输出目录")
        matches = [(rel, info) for rel, info in summaries.items() if (directory / rel).resolve() == primary_path]
        if len(matches) != 1:
            raise ValueError("primary_artifact 缺少唯一对应的 CSV 摘要")
        if expected:
            rel, info = matches[0]
            if rel != expected or primary_path != directory / expected:
                raise ValueError(f"primary_artifact 与应发布的主表 {expected} 不一致")
            if published[0].get("sha256") and _published_method_file(structured_result, expected, directory) != primary_path:
                raise ValueError(f"{expected} 与本次发布记录不一致")
        return matches[0]
    if not target_name:
        if entry.get("primary_output", {}).get("artifact_type") in {"mzml_directory", "volcano_plot_png", "heatmap_png"}:
            return None
        # 直接调用可省略文件参数，只有生产者实际返回了对应行内表时才有这一种发布形式。
        result = structured_result.get("result")
        if filename and not (params or {}).get(parameter) and isinstance(result, dict):
            field = "table" if parameter == "outputs_csv" else parameter.removesuffix("_csv")
            inline = result.get(field)
            if isinstance(inline, dict) and inline.get("type") == "table":
                filename = f"result_{field}.csv"
        target_name = filename or _directory_table(structured_result, tool_name, entry)
        if isinstance(target_name, list):
            return [(name, summaries.get(name)) for name in target_name]
        if target_name and tool_name != "ms_preprocessing_mzmine":
            return target_name, summaries.get(target_name)
    if target_name:
        if Path(target_name).name == target_name:
            matches = [rel for rel in summaries if Path(rel).name == target_name]
            if len(matches) > 1:
                raise ValueError(f"目标 {target_name} 存在多个同名文件，请指定相对路径")
            if matches:
                return matches[0], summaries[matches[0]]
        elif target_name in summaries:
            return target_name, summaries[target_name]
        alias = _QC_TARGET_ALIASES.get((tool_name, target_name.lower()))
        if alias:
            return alias, summaries.get(alias)
        if target_name == "feature_table.csv" and tool_name == "ms_preprocessing_mzmine":
            from src.tools.shared.artifact_resolve import csv_has_mz_rt, complete_feature_views
            candidates = []
            for rel, info in summaries.items():
                name = os.path.basename(rel)
                if (name.startswith("feature_table_") and name.endswith(".csv")
                        and csv_has_mz_rt(_registered_path(structured_result, rel))):
                    candidates.append((rel, info))
            # Official MZmine MS2 export intentionally publishes two views:
            # complete MS1 and ``*_quant_full.csv`` paired with the MGF.  A
            # generic feature_table.csv QC target means the complete view when
            # exactly one exists; the paired-only view remains available to
            # explicit MS2 consumers. Keep genuine same-view ambiguity strict.
            complete = {str(path) for path in complete_feature_views([Path(rel) for rel, _ in candidates])}
            candidates = [item for item in candidates if item[0] in complete]
            if len(candidates) > 1:
                raise ValueError(f"特征表候选存在歧义: {[rel for rel, _ in candidates]}")
            if candidates:
                return candidates[0]
        return target_name, None
    if not summaries:
        if any(Path(item.get("path", "")).suffix.lower() == ".csv"
               for item in structured_result.get("files_created") or []):
            raise ValueError("已登记 CSV 缺少可用的表格摘要")
        return None
    if len(summaries) != 1:
        raise ValueError("有多张 CSV 且无法确定主表，请明确指定质检目标")
    return next(iter(summaries.items()))


def _read_csv(path: Path, *, check_missing=False):
    """按 CSV 记录读取，避免把带引号的逗号、换行或空字段读错。"""
    missing = []
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        columns = next(reader, None)
        if (not columns or any(not c.strip() for c in columns)
                or len(set(columns)) != len(columns)):
            raise ValueError(f"{path.name} 表头缺失或重复")
        for row in reader:
            if len(row) != len(columns):
                raise ValueError(f"{path.name} 第 {reader.line_num} 行列数不符")
            count += 1
            if check_missing and len(missing) < 5 and any(c.strip().casefold() in _NA_SENTINELS for c in row):
                missing.append(reader.line_num)
    return count, columns, missing


def _verify_target(result, rel, info, check_missing):
    path = _registered_path(result, rel)
    rows, columns, missing = _read_csv(path, check_missing=check_missing)
    if (not isinstance(info, dict) or type(info.get("row_count")) is not int
            or rows != info["row_count"] or columns != info.get("columns")):
        raise ValueError(f"{rel} 实际行数或列名与登记摘要不一致")
    return rows, path, missing


def run_quality_checks(
    structured_result: dict,
    quality_check_text: str = "",
    params: dict[str, Any] | None = None,
    mcp_is_error: bool = False,
) -> dict[str, Any]:
    """执行 R1–R7 规则，返回 QCResult。

    Args:
        structured_result: M8 产出的结构化结果（_format_tool_result JSON 已解析）；
        quality_check_text: 方案 quality_check 文本（阈值最高优先级）；
        params: 工具参数（含 output_dir，用于定位文件）；
        mcp_is_error: MCP 协议级 isError（工具未捕获异常时框架置 True）。

    Returns:
        dict: {
            "passed": bool, "rule_hits": {rule: bool}, "metrics": {...},
            "issues": [...], "retry": {"action": str, "issues": [...]},
            "threshold_source": str,
        }
    """
    producer_tool = _qc_producer_tool(structured_result, params)
    thresholds = parse_quality_thresholds(quality_check_text)
    threshold_source = "quality_check 文本" if quality_check_text.strip() else "保守默认"

    rule_hits: dict[str, bool] = {}
    issues: list[str] = []
    metrics: dict[str, Any] = {}

    errors = structured_result.get("errors") or []
    files_created = structured_result.get("files_created") or []
    summary_contents = structured_result.get("summary_contents") or {}
    tool_success = structured_result.get("success") is True

    # — R1 错误检查 —
    r1 = not errors and not mcp_is_error and tool_success
    rule_hits["R1"] = r1
    if not r1:
        if errors:
            issues.append(f"R1: 工具报告 {len(errors)} 个错误: {errors[:3]}")
        elif mcp_is_error:
            issues.append("R1: MCP 协议级错误 (isError=True)")
        else:
            issues.append("R1: 工具未明确返回 success=true")

    # 两种收集器分别登记相对和绝对路径。只核对本次目录内实际发布的普通文件。
    root = (params or {}).get("output_dir")
    sizes = {}
    r2 = bool(files_created)
    if not files_created:
        issues.append("R2: 无文件产出（files_created 为空）")
    count = structured_result.get("total_files", len(files_created))
    if type(count) is not int or count != len(files_created):
        r2 = False
        issues.append("R2: 文件总数与登记清单不符")
    for item in files_created:
        try:
            directory = Path(item["directory"]).resolve()
            path = (directory / item["path"]).resolve()
            if (not item["directory"] or not path.is_relative_to(directory) or not path.is_file()
                    or (root and not path.is_relative_to(Path(root).resolve())) or path in sizes
                    or ("relative_path" in item and item["relative_path"] != str(path.relative_to(directory)))):
                raise ValueError("文件不存在、重复、路径不一致或超出本次目录")
            size = path.stat().st_size
            sizes[path] = size
            if "size_bytes" in item and item["size_bytes"] != size:
                raise ValueError("文件实际大小与登记值不符")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            r2 = False
            issues.append(f"R2: 文件登记异常 {item}: {exc}")
    rule_hits["R2"] = r2

    # — R3 非零大小 —
    r3 = True
    gsea_zero = _gsea_zero_evidence(structured_result) if r1 and r2 else None
    expected_empty = gsea_zero
    evidence = _public_mummichog_zero_evidence(structured_result) if r1 and r2 else None
    if evidence is not None:
        expected_empty = evidence[0]
    zero_bytes = [str(path) for path, size in sizes.items() if not size and path != expected_empty]
    if zero_bytes:
        r3 = False
        issues.append(f"R3: {len(zero_bytes)} 个零字节文件: {zero_bytes[:3]}")
    rule_hits["R3"] = r3

    # — R4 CSV 行数 / R5 列名 / R6 无缺失（共用目标 csv） —
    r4 = r5 = r6 = True
    library_zero = None
    if producer_tool == "identification_gnps/library_search":
        summaries = structured_result.get("csv_summaries") or {}
        matches = summaries.get("library_matches_all.csv", {}).get("row_count")
        candidates = summaries.get("annotation_candidates.csv", {}).get("row_count")
        if type(matches) is not int or type(candidates) is not int or matches < 0 or matches != candidates:
            r4 = False
            issues.append("R4: 谱库原始匹配表与候选结构表缺失或行数不一致")
        elif matches == 0:
            library_zero = _library_zero_evidence(structured_result, params or {}) if r1 and r2 and r3 else None
            if not library_zero:
                r4 = False
                issues.append("R4: 缺少已完成的谱库检索记录，或候选结构与原始匹配表不一致")
    if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
            and _differential_selection_evidence(structured_result) is None):
        r4 = False
        issues.append("R4: 差异筛选主表、完整背景与发布审计不一致")
    if producer_tool == "identification_gnps/annotation_propagation" and r1 and r2 and r3:
        direct_seeds = _annotation_propagation_direct_seed_count(structured_result)
        if direct_seeds is not None and direct_seeds <= 0:
            r4 = False
            issues.append("R4: 注释传播未获得任何有效直接注释种子（直接注释节点=0），请核对注释表绑定或节点表直接注释")
    engineering = not (r1 and r2 and r3 and r4)
    try:
        target = _pick_target_csv(structured_result, thresholds.get("target_csv"), producer_tool=producer_tool,
                                  output_dir=(params or {}).get("output_dir"), params=params)
        if target is None and (thresholds["min_rows"] is not None or thresholds["required_columns"]
                               or not thresholds["allow_missing"]):
            raise ValueError("未找到需要检查的 CSV")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        target = None
        r4 = False
        engineering = True
        issues.append(f"R4: {exc}")
    targets = target if isinstance(target, list) else [target] if target else []
    for rel, info in targets:
        if len(targets) == 1:
            metrics["target_csv"] = rel
        try:
            if info is None:
                raise ValueError(f"目标 csv '{rel}' 未产出")
            row_count, path, missing_rows = _verify_target(structured_result, rel, info, not thresholds["allow_missing"])
        except (OSError, ValueError, csv.Error) as exc:
            r4 = False
            engineering = True
            issues.append(f"R4: {exc}")
            if not thresholds["allow_missing"]:
                r6 = False
                issues.append(f"R6: {rel} 无法完成缺失值检查")
            continue
        if len(targets) == 1:
            metrics["target_csv_rows"] = row_count
        else:
            metrics.setdefault("target_tables", {})[rel] = row_count
        ora_zero = None
        if structured_result.get("tool") == _GSEA_TOOL and rel == _GSEA_TABLE:
            if row_count == 0 and not (gsea_zero and r3):
                r4 = False
                issues.append("R4: GSEA 真实结果与执行证据不一致")
        if _is_ora_result(structured_result, rel):
            if r1 and r2 and r3 and r4 and row_count == 0:
                ora_zero = _ora_zero_evidence(structured_result, rel, info, params or {})
        if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
                and os.path.basename(rel) in {*_DIFFERENTIAL_SUBSETS, _DIFFERENTIAL_STATISTICS}):
            if os.path.basename(rel) in _DIRECTIONS and (
                    not r1 or _differential_selection_evidence(structured_result, os.path.basename(rel)) is None):
                r4 = False
                issues.append("R4: 上下调子集与实际入选表、方向或审计不一致")
        if (structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL
                and os.path.basename(rel) == MUMMICHOG_RESULT_NAME):
            actual_table = _published_mummichog_file(structured_result, MUMMICHOG_RESULT_NAME)
            if actual_table is None:
                r4 = False
                issues.append("R4: 现役 mummichog 主表发布信息与真实文件不一致")
        if not r4 and len(targets) == 1:
            engineering = True
        min_rows, threshold_source, blocked_reason = _decide_min_rows(
            thresholds, structured_result, rel, info, ora_zero=ora_zero, gsea_zero=gsea_zero
        )
        if (library_zero and rel in {"library_matches_all.csv", "annotation_candidates.csv"}
                and not thresholds.get("require_nonempty") and not thresholds.get("min_rows")):
            min_rows, threshold_source = 0, "谱库完成检索且未命中"
            metrics.update(valid_zero_hits=True, library_zero_evidence=library_zero)
        if row_count < min_rows:
            r4 = False
            if blocked_reason and row_count == 0:
                engineering = True
            detail = f"（{blocked_reason}）" if blocked_reason and row_count == 0 else ""
            issues.append(f"R4: {rel} 行数 {row_count} < 阈值 {min_rows}{detail}")
        metrics["min_rows"] = min_rows
        if r4 and evidence is not None and rel == MUMMICHOG_RESULT_NAME and row_count == 0:
            metrics["valid_zero_hits"] = True
            metrics["mummichog_zero_evidence"] = {"status": "no_hit", "diagnostic": str(evidence[0])}
        if r4 and gsea_zero and rel == _GSEA_TABLE:
            metrics["valid_zero_hits"] = True
            metrics["gsea_zero_evidence"] = {"status": "no_hit", "pathways": str(gsea_zero)}
        if r4 and ora_zero:
            metrics["valid_zero_hits"] = True
            metrics["ora_zero_evidence"] = ora_zero
        # R5 列名
        required_cols = thresholds.get("required_columns") or []
        if required_cols:
            actual_cols = [str(c) for c in (info.get("columns") or [])]
            feature_roles = set()
            if producer_tool == "ms_preprocessing_mzmine":
                # MZmine exports wide sample-intensity columns and native
                # coordinate names. Validate the existing table contract
                # before accepting these semantic role names.
                from src.table_contracts import FEATURE_ALIASES, normalize_feature_table, read_table
                try:
                    _, samples = normalize_feature_table(read_table(path))
                    feature_roles = set().union(*FEATURE_ALIASES.values())
                    if samples:
                        feature_roles.update({"intensity", "intensities"})
                except (OSError, ValueError, KeyError):
                    pass
            missing_cols = [
                c for c in required_cols
                if c not in actual_cols
                and not any(a in actual_cols for a in _COLUMN_ALIASES.get(c, ()))
                and _norm_col(c) not in feature_roles
            ]
            if missing_cols:
                r5 = False
                issues.append(f"R5: 目标 csv 缺少列 {missing_cols}（实际 {actual_cols[:8]}...）")
            metrics["required_columns"] = required_cols
        if missing_rows:
            r6 = False
            issues.append(f"R6: {rel} 存在缺失值（文件行 {missing_rows}）")
    rule_hits["R4"] = r4
    rule_hits["R5"] = r5
    rule_hits["R6"] = r6

    # — R7 摘要关键行（仅当点名关键行或 quality_check 提及 summary 时启用） —
    r7 = True
    key_line = thresholds.get("key_summary_line")
    mentions_summary = re.search(r"summary|总结|摘要", quality_check_text or "", re.IGNORECASE)
    if key_line:
        found = any(key_line in (content or "") for content in summary_contents.values())
        if not found:
            r7 = False
            issues.append(f"R7: 摘要未包含关键行 '{key_line}'")
    elif mentions_summary and not summary_contents:
        r7 = False
        issues.append("R7: 无摘要文件产出（summary_contents 为空）")
    rule_hits["R7"] = r7

    metrics["total_files"] = len(files_created)
    metrics["total_size_bytes"] = sum(sizes.values())
    metrics["rule_hits"] = rule_hits

    # R7 只记录文案差异。零命中必需的摘要已由对应产物检查核验。
    passed = all(rule_hits[r] for r in ("R1", "R2", "R3", "R4", "R5", "R6"))
    if not passed:
        for name in list(metrics):
            if name == "valid_zero_hits" or name.endswith("_zero_evidence"):
                del metrics[name]
    # 零字节写入可能是临时中断，其余失败交由 B 重新决策。
    action = "clean_output" if r1 and r2 and not r3 else "no_fix"
    retry = {"action": "none" if passed else action, "issues": [] if passed else issues}

    return {
        "passed": passed,
        **({"failure_kind": "engineering"} if engineering else {}),
        "rule_hits": rule_hits,
        "metrics": metrics,
        "issues": issues,
        "retry": retry,
        "threshold_source": threshold_source,
    }
