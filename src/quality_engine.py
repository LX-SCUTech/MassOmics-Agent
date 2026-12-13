"""M5 通用 QC 规则引擎：程序化成败判定（R1–R7）+ 纯程序化修正重试。

纯代码规则（D4/D9），不调用 LLM：
- `run_quality_checks(structured_result, quality_check_text, params) -> QCResult`
- `apply_retry_fix(qc_result, params, stage_output_dirs) -> 修正动作`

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
    FULL_STATISTICS_NAMES,
    MIXOMICS_SELECTED_ALIASES,
    MIXOMICS_SELECTED_SUBSET_NAMES,
    MUMMICHOG_RESULT_NAME,
)

# 目标 csv 候选文件名（按质量检查文本 / 预期输出匹配的关键文件）
_NA_SENTINELS = {"nan", "na", "null", "none", "#n/a", "#num!", ""}

# 管道特征标识列在不同阶段命名不一致（Stage5+ 差分表用 'Feature'，
# Stage7 QC 文本要求 'feature_id'），R5 判定时把别名视为满足。
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "feature_id": ("feature_id", "Feature"),
}

# 规则缺失时的保守默认阈值（FR-4.3 ③）
_DEFAULT_MIN_ROWS = 1

# ---- D2：受控产物角色（mixOmics 统计、mummichog 富集、library_match_cosine） ----
#
# mixOmics 的 QC 旧点名 `diff_metabolites.csv` / `differential_metabolites.csv` 是
# “筛选子集”的已知旧称，必须解析到当前工具真实生成的两组或多组子集，
# **不能**回退到全量统计表 `differential_feature_table.csv`。
_MIXOMICS_TOOL = "statistical_analysis_mixomics"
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
_MIXOMICS_SELECTED_ALIAS_SET = frozenset(a.lower() for a in MIXOMICS_SELECTED_ALIASES)
_MIXOMICS_SELECTED_SUBSET_SET = frozenset(MIXOMICS_SELECTED_SUBSET_NAMES)
_FULL_STATISTICS_SET = frozenset(FULL_STATISTICS_NAMES)

# library_match_cosine 的真实零命中：查询谱与参考谱库可能全部低于 min_score /
# min_match_peaks，生产代码 `_run_library_match` 仍会写出合规结果 CSV 表头
# （`library_match_cosine_result.csv`，恒含 _RESULT_COLUMNS 核心列）与模式记录
# `library_match_cosine_mode.txt`（`actual_mode=cosine`）。故以「磁盘真实 CSV 表头
# 合规 + 磁盘真实非空 mode.txt 证据」允许该角色的空结果；空字节/错表头/工具 errors
# 仍由 R1/R3/R5 判失败。证据只信 files_created 登记且在磁盘真实存在的文件，
# summary_contents 元数据不能伪装。仅对该生产工具与该结果名生效：其他工具或自定义
# 点名保持保守默认（≥1 行），非空匹配不要求 mode.txt。
_LIBRARY_MATCH_COSINE_TOOL = "library_match_cosine"
_LIBRARY_MATCH_COSINE_RESULT_NAME = "library_match_cosine_result.csv"
_COSINE_ACTUAL_MODE = "cosine"
_COSINE_RESULT_CORE_COLUMNS = frozenset({
    "feature_id", "match", "ref_id", "score", "n_matched_peaks", "mode",
})

_STATISTICS_COLUMN_HINTS = frozenset({
    "pvalue", "p_value", "p-value", "pval", "p", "padj", "p.adjust", "p_adjust",
    "fdr", "log2fc", "logfc", "log2_fc", "log2foldchange", "statistic",
})
_FEATURE_ID_COLUMN_HINTS = frozenset({
    "feature_id", "featureid", "feature", "id", "peak_id", "row_id", "compound",
})
_ENRICHMENT_PATHWAY_HINTS = frozenset({
    "pathway", "pathways", "pathway_name", "pathway_id", "term", "term_name",
    "term_id", "name", "feature_id", "compound", "compound_name",
})
_ENRICHMENT_SIGNIFICANCE_HINTS = frozenset({
    "pvalue", "p_value", "p-value", "pval", "p", "pv", "padj", "p.adjust", "p_adjust",
    "fdr", "qvalue", "q_value", "qval", "significant", "overlap", "overlap_size",
    "enrichment_factor", "enrichment_score", "enrichment",
})


def _norm_col(value: object) -> str:
    return str(value).strip().lstrip("\ufeff").casefold().replace(" ", "_")


def _has_statistics_schema(columns: list) -> bool:
    return bool({_norm_col(c) for c in columns} & _STATISTICS_COLUMN_HINTS)


def _has_selected_schema(columns: list, rel: str = "") -> bool:
    keys = {_norm_col(c) for c in columns}
    statistical = {"vip"} if os.path.basename(rel) == "vip_selected_features.csv" else _STATISTICS_COLUMN_HINTS
    return bool(keys & _FEATURE_ID_COLUMN_HINTS) and bool(keys & statistical)


def _has_enrichment_schema(columns: list) -> bool:
    keys = {_norm_col(c) for c in columns}
    if not keys:
        return False
    significance_like = keys & _ENRICHMENT_SIGNIFICANCE_HINTS
    pathway_like = keys & _ENRICHMENT_PATHWAY_HINTS
    path_prefix = {k for k in keys if k.startswith(("path", "term")) or "pathway" in k}
    return bool(significance_like) and bool(pathway_like or path_prefix)


def _is_selected_statistics(structured_result: dict, rel: str) -> bool:
    """Recognize selected subsets only for their actual statistical producer."""
    tool = str(structured_result.get("tool") or "")
    name = os.path.basename(str(rel))
    if tool == "statistical_analysis_simca":
        return name in {"statistical_analysis_simca_differential.csv", "vip_selected_features.csv"}
    return tool == _MIXOMICS_TOOL and name in _MIXOMICS_SELECTED_SUBSET_SET


def _is_mummichog_result(structured_result: dict, rel: str) -> bool:
    """仅当产物来自 mummichog 生产工具时，才把该文件名当富集结果角色。"""
    return (str(structured_result.get("tool") or "") in {_MUMMICHOG_TOOL, _PUBLIC_MUMMICHOG_TOOL}
            and os.path.basename(str(rel)) == MUMMICHOG_RESULT_NAME)


def _is_library_match_cosine_result(structured_result: dict, rel: str) -> bool:
    """仅当产物来自 library_match_cosine 生产工具时，才把结果名当合法零命中角色。"""
    return (str(structured_result.get("tool") or "") == _LIBRARY_MATCH_COSINE_TOOL
            and os.path.basename(str(rel)) == _LIBRARY_MATCH_COSINE_RESULT_NAME)


def _has_cosine_result_schema(columns: list) -> bool:
    """结果 CSV 表头是否含生产契约的核心列（`_write_result_csv` 恒写全部列）。"""
    return _COSINE_RESULT_CORE_COLUMNS <= {_norm_col(c) for c in columns}


def _derive_mode_artifact_name(rel: str) -> str:
    """由 `<name>_result.csv` 推导生产代码同目录写出的 `<name>_mode.txt`。"""
    name = os.path.basename(str(rel))
    if name.endswith("_result.csv"):
        return name[: -len("_result.csv")] + "_mode.txt"
    return ""


def _locate_real_file(structured_result: dict, name: str) -> str | None:
    """在 files_created 中按 basename 定位**磁盘真实存在**的文件路径。

    与 `_locate_file` 不同：只认 files_created 登记且磁盘实际存在的文件，避免仅凭
    csv_summaries / summary_contents 元数据把不存在的产物当作证据。
    """
    target = os.path.basename(str(name))
    if not target:
        return None
    for entry in structured_result.get("files_created") or []:
        rel = str(entry.get("path") or "")
        if os.path.basename(rel) != target:
            continue
        directory = entry.get("directory") or ""
        path = os.path.join(directory, rel) if directory else rel
        if path and os.path.isfile(path):
            return path
    return None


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
        if (audit.get("statistics_implementation") != "src.tools.step8_statistical_analysis._ropls_differential_stats"
                or audit.get("significance_implementation") != "src.tools.step8_statistical_analysis._significance"):
            return None
        if Path(structured_result.get("primary_artifact") or "").resolve() != selected_path:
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
                    or _peek_csv_columns(str(path)) != list(selected.columns)):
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
            reader = csv.reader(handle)
            columns = next(reader, [])
            if (len(set(columns)) != len(columns)
                    or not _MUMMICHOG_RESULT_COLUMNS.issubset(columns)
                    or any(row for row in reader)):
                return None
        text = summary.read_text(encoding="utf-8")
        tools = re.findall(r"(?m)^tool:[^\r\n]*", text)
        rows = re.findall(r"(?m)^result_rows:[^\r\n]*", text)
        if ([line.partition(":")[2].strip() for line in tools] != [_MUMMICHOG_TOOL]
                or [line.partition(":")[2].strip() for line in rows] != ["0"]):
            return None
        if (structured_result.get("summary_contents") or {}).get(_MUMMICHOG_SUMMARY_NAME) != text[:3000]:
            return None
        counts = re.findall(r"(?<![\w])sig_mz\s*=\s*([^,;\s]+)", text)
        if counts:
            if len(counts) != 1 or not counts[0].isdigit():
                return None
            actual = [line for line in diagnostic.read_text(encoding="utf-8").splitlines() if line.strip()]
            if len(actual) != int(counts[0]) or (counts[0] == "0" and diagnostic.stat().st_size != 0):
                return None
        return diagnostic, text
    except (OSError, UnicodeError, csv.Error, ValueError):
        return None


def _library_match_cosine_zero_evidence(structured_result: dict, rel: str) -> bool:
    """空 cosine 结果的执行证据：磁盘真实存在且非空的 mode.txt 记录 actual_mode=cosine。

    只信磁盘实物（files_created 登记 + 文件存在 + 非零字节 + 内容匹配），
    summary_contents 中的同名文本不构成证据，避免元数据伪装「工具已执行」。
    """
    mode_name = _derive_mode_artifact_name(rel)
    if not mode_name:
        return False
    path = _locate_real_file(structured_result, mode_name)
    if not path or os.path.getsize(path) == 0:
        return False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except OSError:
        return False
    return bool(re.search(
        rf"(?mi)^\s*actual_mode\s*=\s*{re.escape(_COSINE_ACTUAL_MODE)}\s*$", content
    ))


def _is_ora_result(result: dict, rel: str) -> bool:
    return result.get("tool") == _ORA_TOOL and bool(re.fullmatch(
        r"(?:pathway_analysis_(?:kegg|hmdb|biocyc|reactome)|enrichment_analysis_metaboanalyst)_result\.csv",
        Path(rel).name))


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
    name = route["legacy_tool"]
    if (rel != f"{name}_result.csv" or identity.get("backend_tool") != route["backend_tool"]
            or result.get("implementation") != f"{implementation['module']}.{implementation['callable']}"):
        return None
    try:
        root, = result["output_dirs"]
        if params.get("output_dir") and Path(params["output_dir"]).resolve() != Path(root).resolve():
            return None
        table = _published_method_file(result, rel, root)
        summary = _published_method_file(result, f"{name}_summary.txt", root)
        audit_file = _published_method_file(result, "pathway_input_audit.json", root)
        if not table or not summary or not audit_file:
            return None
        metabo = identity["backend"] == "metaboanalyst_style"
        required = {"pathway", "total", "hits", "raw_p"} if metabo else {"ID", "Description", "pvalue"}
        with table.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            columns = next(reader, [])
            if (len(columns) != len(set(columns)) or not required.issubset(columns)
                    or info.get("columns") != columns or next(reader, None) is not None):
                return None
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
        expected = (background, matched) if name == "pathway_analysis_kegg" else (requested, requested_query)
        if (mapped, query) != expected:
            return None
        if metabo:
            if not text.startswith(f"tool: {name}\n") or re.findall(r"(?m)^result_rows: (.*)$", text) != ["0"]:
                return None
        elif (not text.startswith(f"# {name} 摘要\n") or "富集通路数:" in text
              or not ("无显著通路（或富集结果为空）" in text.splitlines()
                      or (matched == 0 and "# 原因: 没有输入化合物落在统计背景中" in text))):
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
            or _is_selected_statistics(structured_result, rel)
            or _is_mummichog_result(structured_result, rel)
            or _is_library_match_cosine_result(structured_result, rel))


def _has_valid_full_statistics(structured_result: dict) -> bool:
    """同一工具结果里是否存在**真实可读、非空**的全量统计背景。

    只信磁盘上的真实文件：必须能定位、非零字节、有真实数据行（>0）、表头含统计列。
    仅 csv_summaries 元数据（无实际文件）或只有表头的全量表都不算有效背景。
    """
    def _validate(path: str) -> bool:
        if not path or not os.path.isfile(path) or os.path.getsize(path) == 0:
            return False
        if not _has_statistics_schema(_peek_csv_columns(path)):
            return False
        return _count_csv_rows(path) >= 1

    for entry in structured_result.get("files_created") or []:
        rel = str(entry.get("path") or "")
        if os.path.basename(rel) not in _FULL_STATISTICS_SET:
            continue
        directory = entry.get("directory") or ""
        if _validate(os.path.join(directory, rel) if directory else rel):
            return True
    for rel in (structured_result.get("csv_summaries") or {}):
        if os.path.basename(str(rel)) not in _FULL_STATISTICS_SET:
            continue
        if _validate(_locate_file(structured_result, rel) or ""):
            return True
    return False


def _mummichog_zero_evidence(structured_result: dict) -> bool:
    """空富集结果必须有针对性证据：result_rows=0、显式 0 命中，或来自 mummichog 的摘要。"""
    zero_units = r"(?:pathways?|terms?|hits?|compounds?|annotations?)"
    for name, content in (structured_result.get("summary_contents") or {}).items():
        text = f"{name}\n{content or ''}".lower()
        if re.search(r"result[_ ]?rows?\s*[:=]\s*0(?!\d)", text):
            return True
        if re.search(r"\b0\b\s*(?:enriched\s+|significant\s+|matched\s+|found\s+)?" + zero_units, text):
            return True
        if re.search(zero_units + r"\s*[:=]?\s*0\b", text):
            return True
        if re.search(r"(?:no|zero)\s+(?:significant\s+|enriched\s+)?" + zero_units, text):
            return True
        if "mummichog" in text:
            return True
    return False


def _default_empty_allowed(structured_result: dict, rel: str, info: dict, *,
                           ora_zero: dict | None = None, gsea_zero: Path | None = None) -> tuple[bool, str | None]:
    """合法零命中判定：只有已知生产工具角色且证据完整时才允许 0 行。

    返回 (是否允许为空, 不允许时的原因)。默认对其他目标保持 ≥1 行。
    """
    columns = info.get("columns") or []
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
    if _is_selected_statistics(structured_result, rel):
        if not _has_valid_full_statistics(structured_result):
            return False, "缺少可读且有效的全量统计背景，空筛选子集不能判为合法零命中"
        if not _has_selected_schema(columns, rel):
            return False, "筛选子集缺少特征/统计列，空表不能判为合法零命中"
        return True, None
    if _is_mummichog_result(structured_result, rel):
        if structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL:
            if _public_mummichog_zero_evidence(structured_result) is None:
                return False, "现役 mummichog 缺少一致的真实零结果、摘要与诊断证据"
            return True, None
        if not _has_enrichment_schema(columns):
            return False, "富集结果缺少通路/显著性列，空表不能判为合法零命中"
        if not _mummichog_zero_evidence(structured_result):
            return False, "富集结果为空且缺少针对 mummichog 的执行摘要证据"
        return True, None
    if _is_library_match_cosine_result(structured_result, rel):
        # 非空匹配沿用保守默认，不要求旧产物没有的 mode.txt；合法零命中证明仅在真实
        # 0 行时采用，且必须核验磁盘实物（存在/非零字节/真实表头/真实 mode 记录）。
        if int(info.get("row_count", 0)) > 0:
            return False, None
        csv_path = _locate_real_file(structured_result, rel)
        if not csv_path or os.path.getsize(csv_path) == 0:
            return False, "谱库匹配结果 CSV 不存在或为零字节，空表不能判为合法零命中"
        if not _has_cosine_result_schema(_peek_csv_columns(csv_path)):
            return False, "谱库匹配结果实际 CSV 表头缺少 feature_id/match/score 等核心列，空表不能判为合法零命中"
        if not _library_match_cosine_zero_evidence(structured_result, rel):
            return False, "空谱库匹配结果缺少 library_match_cosine 模式记录（actual_mode=cosine）证据"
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
    if bound == 0:
        return 0, "quality_check 文本（允许为空）", None
    if allow_empty:
        return 0, "quality_check 文本（允许为空）", None
    return _DEFAULT_MIN_ROWS, "保守默认 (≥1 行)", None


def _detect_allow_empty(text: str) -> bool:
    """判断文本是否明确允许空表（排除 non-empty / not empty 等否定写法）。"""
    if re.search(r"允许为空|可为空|可以为空|允许空|无匹配结果|没有匹配结果", text):
        return True
    if re.search(
        r"(?:may|can|might)\s+be\s+empty|empty\s+(?:is\s+)?(?:allowed|acceptable|ok|fine)|"
        r"allow(?:ed)?\s+(?:an?\s+)?empty|zero[-\s]?rows?\b|\b0[-\s]?rows?\b",
        text,
        re.IGNORECASE,
    ):
        return True
    # 裸 "empty"：仅在前后都不是否定要求时才算允许为空（修复 `non-empty` 被当成空表的问题）
    for match in re.finditer(r"empty", text, re.IGNORECASE):
        preceding = text[max(0, match.start() - 12):match.start()]
        if re.search(r"(?:non[-\s]?|not\s+|no\s+|without\s+|must\s+not\s+)$", preceding, re.IGNORECASE):
            continue
        following = text[match.end():match.end() + 24]
        if re.search(r"^\s+(?:is\s+)?not\s+(?:allowed|acceptable|permitted|ok|fine)",
                     following, re.IGNORECASE):
            continue
        return True
    return False


def parse_quality_thresholds(quality_check_text: str) -> dict[str, Any]:
    """从 quality_check 文本解析数字阈值与列名要求（FR-4.3 ①）。

    解析不出静默回退，不报错；返回 dict 含：
      - min_rows: int | None（`≥N`、`>=N`、`at least N`、`N rows`、`N 行`）
      - allow_empty: bool（明确允许空表；`non-empty`/`not empty` 不算）
      - require_nonempty: bool（明确要求非空）
      - required_columns: list[str]（`contains column 'X'`、`column 'X'`、`含 ... 列`）
      - key_summary_line: str | None（`'...'` 引号包裹的关键行片段）
      - target_csv: str | None（quality_check 里点名的 csv 文件名）
      - allow_missing: bool（允许缺失值表述，如 `允许缺失` / `允许 NA`）
    """
    text = (quality_check_text or "").strip()
    # allow_missing 默认 True（容忍缺失）：代谢组学特征表在缺失值插补前天然含 NA/NaN，
    # 仅当 quality_check 明确要求无缺失（如 Stage 4 插补 "zero NA/NaN values"）时才严格判定。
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

    # D2 item 7：先识别显式非空要求（non-empty / not empty / 非空 / 不能为空），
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

    # — 行数阈值 —
    m = re.search(r"([≥>=]{1,2})\s*(\d+)\s*(?:行|rows|features)?", text, re.IGNORECASE)
    if m:
        out["min_rows"] = int(m.group(2))
    else:
        m = re.search(r"(?:at least|≥)\s*(\d+)\s*(?:行|rows|features)?", text, re.IGNORECASE)
        if m:
            out["min_rows"] = int(m.group(1))
        else:
            m = re.search(r"(\d+)\s*(?:行|rows)\s*(?:以上|或更多|and more)?", text, re.IGNORECASE)
            if m:
                out["min_rows"] = int(m.group(1))

    # — 期望列名（contains column 'X' / column 'X' / 含 ... 列 / 列 'X' / contains 'a', 'b', 'c' columns） —
    for pattern in [
        r"contains?\s+(?:the\s+)?column[s]?\s+(?:['\"]?([A-Za-z_]\w*)['\"]?|['\"]([^'\"]+)['\"])",
        r"['\"]([A-Za-z_]\w*)['\"]\s+column",
        r"列[s]?\s*['\"]?([A-Za-z_]\w*)['\"]?",
        r"含\s*(?:有)?\s*['\"]?([A-Za-z_]\w*)['\"]?\s*列",
        r"column[s]?\s*[^()]*\(\s*((?:['\"][^'\"]*['\"]\s*,?\s*)+)\)",  # columns ('a', 'b', 'c')
        r"contains?\s+['\"]([A-Za-z_]\w*)['\"]",
    ]:
        for pm in re.finditer(pattern, text, re.IGNORECASE):
            cols = [g for g in pm.groups() if g]
            for col in cols:
                if "'" in col or '"' in col:
                    # 列表/引号场景只提取带引号的列名，避免把解释性括号里的词当列名
                    found = re.findall(r"['\"]([A-Za-z_]\w*)['\"]", col)
                else:
                    found = re.findall(r"['\"]?([A-Za-z_]\w*)['\"]?", col)
                for cand in found:
                    if cand and cand not in out["required_columns"]:
                        out["required_columns"].append(cand)

    # — 关键摘要行（引号包裹的片段，如 'Total differential metabolites:'） —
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
        m = re.search(r"([A-Za-z0-9_.&-]+\.csv)", text, re.IGNORECASE)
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
    # — 显式允许缺失（允许缺失 / 允许 NA / 允许 NaN）→ 覆盖严格判定 —
    if re.search(r"允许\s*(?:缺失|NA|NaN)", text, re.IGNORECASE):
        out["allow_missing"] = True

    return out


# MZmine 系工具：使用**动态导出名**（如 feature_table_mzmine_*_grouped_gapfilled.csv）。
# 旧计划里的角色名 `feature_table.csv` 解析为原生导出名（见 _pick_target_csv）。
# 不含 XCMS/OpenMS：它们真实产出 feature_table.csv，点名即精确匹配，无需别名。
_FEATURE_TABLE_PRODUCERS = frozenset({
    "data_preprocessing_mzmine", "peak_detection_mzmine_adap",
    "peak_detection_mzmine_gridmass", "align_features_mzmine_joint_aligner",
})

# 允许"点名未命中 → 按 FEATURE_TABLE_CANDIDATES 角色解析回退"的工具。
# 仅限**产出固定文件名**特征表的矩阵级工具（run_20260917_115618 的 CAMERA 场景：
# LLM 写 filtered_feature_table.csv，真实契约名是 feature_table_filtered.csv）。
# 不含：
#   - MZmine 系：由上面的角色别名分支专门处理；其点名（如 required_custom.csv）
#     必须精确匹配
#     （tests/test_quality_engine.py::test_native_alias_does_not_override_other_contracts）；
#   - XCMS/OpenMS：真实产出 feature_table.csv，点名即精确匹配，无需回退。
_FEATURE_TABLE_ROLE_FALLBACK = frozenset({
    "redundant_feature_filtering_camera",
    "redundant_feature_filtering_pipeline",
    "feature_filtering_and_missing_value_imputation_knn",
    "missing_value_imputation_missforest",
    "missing_value_imputation_bpca",
    "batch_effect_correction_metnormalizer",
    "batch_effect_correction_metabogroups",
    "batch_effect_correction_waveica",
})

# 质检点名 → 工具真实产物名。
#
# 动机（run_20260917_122531 实测）：plan 的 quality_check 文本由 LLM 生成，而 LLM
# 只能看到 artifact_type（如 statistical_result_directory / molecular_network_directory），
# 猜出的文件名与工具契约名不一致：
#   mixOmics  点名 diff_features.csv  → 实际 differential_feature_table.csv
#   FBMN      点名 network.edges.csv  → 实际 fbmn_edges.csv
# 两者产物都完整产出（21 / 12 个文件），却因 R4"点名目标未产出"被判失败。
#
# 设计：只收录**已实测确认的**（工具, 点名, 真实产物）映射；命中且真实产物存在时才替换。
# 键用小写做大小写不敏感匹配。未收录的点名（如测试里的 required_custom.csv）
# 一律保持精确匹配语义，不做任何猜测。
_QC_TARGET_ALIASES: dict[tuple[str, str], str] = {
    ("library_match_cosine", "matched_library.csv"): "library_match_cosine_result.csv",
    ("statistical_analysis_mixomics", "diff_features.csv"): "differential_feature_table.csv",
    ("molecular_networking_fbmn", "network.edges.csv"): "fbmn_edges.csv",
    ("molecular_networking_fbmn", "network.nodes.csv"): "fbmn_nodes.csv",
    ("molecular_networking_gnps", "network.edges.csv"): "fbmn_edges.csv",
    ("molecular_networking_gnps", "network.nodes.csv"): "fbmn_nodes.csv",
    ("extract_differential_features", "diff_features.csv"): "differential_feature_table.csv",
    # D2 item 5 / F9：mummichog 已知旧称 → 真实富集结果名。仅对该生产工具生效。
    (_MUMMICHOG_TOOL, "pathway_enrichment.csv"): MUMMICHOG_RESULT_NAME,
    (_PUBLIC_MUMMICHOG_TOOL, "pathway_enrichment.csv"): MUMMICHOG_RESULT_NAME,
    (_GSEA_TOOL, "pathway_enrichment.csv"): _GSEA_TABLE,
}


def _qc_producer_tool(structured_result: dict, params: dict | None = None) -> str:
    """Recover only the catalog-verified QC roles of these public frontdoors."""
    tool = str(structured_result.get("tool") or "")
    if tool not in {"ms_preprocessing_mzmine", "identification_gnps"}:
        return tool
    identity = structured_result.get("backend_identity")
    if not isinstance(identity, dict):
        return tool
    selectors = {}
    if tool == "identification_gnps":
        operation = identity.get("operation")
        if operation not in {"classical_network", "fbmn"}:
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
        return tool
    return route["legacy_tool"]


def _resolve_mixomics_selected(
    structured_result: dict, target_name: str
) -> tuple[str, dict | None]:
    """把 mixOmics 筛选子集旧称解析为真实的两组/多组子集。

    绝不回退到全量统计表 `differential_feature_table.csv`；多个同级候选取歧义失败，
    找不到候选时返回 (target_name, None) 由 R4 判为“未产出”。
    """
    summaries = structured_result.get("csv_summaries") or {}
    hits: list[tuple[str, dict]] = []
    seen: set[str] = set()
    for rel, info in summaries.items():
        name = os.path.basename(rel)
        if name in _MIXOMICS_SELECTED_SUBSET_SET:
            hits.append((rel, info))
            seen.add(name)
    for entry in structured_result.get("files_created") or []:
        rel = str(entry.get("path") or "")
        name = os.path.basename(rel)
        if name not in _MIXOMICS_SELECTED_SUBSET_SET or name in seen:
            continue
        directory = entry.get("directory") or ""
        path = os.path.join(directory, rel) if directory else ""
        if path and os.path.isfile(path):
            hits.append((rel, {"row_count": _count_csv_rows(path),
                               "columns": _peek_csv_columns(path)}))
            seen.add(name)
    if len(hits) > 1:
        raise ValueError(f"筛选子集候选存在歧义，请指定具体 CSV: {[rel for rel, _ in hits]}")
    if hits:
        return hits[0]
    return target_name, None


def _pick_target_csv(structured_result: dict, target_name: str | None, *,
                     producer_tool: str | None = None) -> tuple[str, dict | None] | None:
    """从 csv_summaries 选取目标 csv。

    点名时优先精确匹配；MZmine 的通用 feature_table.csv 名称可解析为唯一原生表。
    未命中返回 (name, None)，候选歧义抛 ValueError；矩阵工具未点名时按特征表角色解析，
    其他工具未点名取首个，无 CSV 返回 None。
    """
    summaries = structured_result.get("csv_summaries") or {}
    tool_name = producer_tool or str(structured_result.get("tool") or "")
    if not target_name and tool_name == _GSEA_TOOL:
        return _GSEA_TABLE, summaries.get(_GSEA_TABLE)
    if not target_name and tool_name == _ORA_TOOL:
        results = [name for name in summaries if _is_ora_result(structured_result, name)]
        if len(results) != 1:
            raise ValueError("ORA 必须发布唯一的通路富集结果表")
        return results[0], summaries[results[0]]
    if not target_name and structured_result.get("tool") in {"identification_annotation_consensus", _DIFFERENTIAL_TOOL}:
        primary = structured_result.get("primary_artifact")
        if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
                and (not primary or Path(primary).name != _DIFFERENTIAL_SELECTED)):
            raise ValueError("差异筛选缺少真实 selected 主产物声明")
        if not primary:
            raise ValueError("consensus 缺少真实 candidates_long 主产物声明")
        primary_path = Path(primary).resolve()
        published = [item for item in structured_result.get("files_created") or []
                     if item.get("path") and Path(item["path"]).resolve() == primary_path]
        if (len(published) != 1 or not primary_path.is_file()
                or primary_path.suffix.lower() != ".csv"):
            raise ValueError("consensus primary_artifact 未由该工具发布为真实 CSV")
        directory = published[0].get("directory")
        if not directory or not primary_path.is_relative_to(Path(directory).resolve()):
            raise ValueError("consensus primary_artifact 越过发布目录")
        matches = [(rel, info) for rel, info in summaries.items()
                   if (Path(directory) / rel).resolve() == primary_path]
        if len(matches) != 1:
            raise ValueError("consensus primary_artifact 缺少唯一对应 CSV summary")
        return matches[0]
    if not target_name and tool_name in _FEATURE_TABLE_ROLE_FALLBACK:
        # Decision/audit CSVs can sort before the actual matrix and legitimately
        # contain blanks. Reuse the existing producer-specific matrix resolver.
        return _pick_target_csv(structured_result, "feature_table.csv", producer_tool=tool_name)
    if target_name:
        for rel, info in summaries.items():
            if os.path.basename(rel) == os.path.basename(target_name):
                return rel, info
        # D2 item 1/2：点名文件确实存在时已在上面精确命中（坏的显式文件必须胜出并失败）。
        # `diff_metabolites.csv` / `differential_metabolites.csv` 是筛选子集旧称，
        # 解析到真实两组/多组子集，绝不映射到全量统计表。
        if tool_name == _MIXOMICS_TOOL and str(target_name).lower() in _MIXOMICS_SELECTED_ALIAS_SET:
            return _resolve_mixomics_selected(structured_result, target_name)
        # 点名别名 → 工具真实产物名（仅已实测收录的映射）。
        # LLM 只能看到 artifact_type，猜的文件名常与工具契约名不符
        # （diff_features.csv → differential_feature_table.csv 等）。
        # 命中映射且真实产物存在时才替换；否则保持精确匹配语义。
        alias_target = _QC_TARGET_ALIASES.get((tool_name, str(target_name).lower()))
        if alias_target:
            for rel, info in summaries.items():
                if os.path.basename(rel) == alias_target:
                    return rel, info
            alias_path = _locate_file(structured_result, alias_target)
            if alias_path and os.path.isfile(alias_path):
                return alias_target, {"row_count": _count_csv_rows(alias_path),
                                      "columns": _peek_csv_columns(alias_path)}
        # MZmine exports the feature-list name (and, for FBMN, _quant_full).
        # Older plans call this artifact feature_table.csv. Resolve that role
        # only for this producer, within its reported outputs; never pick an
        # arbitrary CSV or borrow a table from another stage.
        if (target_name == "feature_table.csv"
                and tool_name in _FEATURE_TABLE_PRODUCERS):
            from src.tools._artifact_resolve import csv_has_mz_rt

            candidates = []
            for rel, info in summaries.items():
                name = os.path.basename(rel)
                path = _locate_file(structured_result, rel)
                if (name.startswith("feature_table_") and name.endswith(".csv")
                        and path and csv_has_mz_rt(path)):
                    candidates.append((rel, info))
            # Official MZmine MS2 export intentionally publishes two views:
            # complete MS1 and ``*_quant_full.csv`` paired with the MGF.  A
            # generic feature_table.csv QC target means the complete view when
            # exactly one exists; the paired-only view remains available to
            # explicit MS2 consumers. Keep genuine same-view ambiguity strict.
            from src.tools._artifact_resolve import complete_feature_views

            complete = {str(path) for path in complete_feature_views([Path(rel) for rel, _ in candidates])}
            candidates = [item for item in candidates if item[0] in complete]
            if len(candidates) > 1:
                raise ValueError(f"特征表候选存在歧义: {[rel for rel, _ in candidates]}")
            if candidates:
                return candidates[0]
        # 点名未命中 → 特征表**角色**回退。
        #
        # 动机（run_20260917_115618 实测）：plan 的 quality_check 文本由 LLM 生成，
        # 而 LLM 只能看到 artifact_type（如 filtered_feature_table_directory），
        # 猜出的文件名常与工具的契约名不一致（本次写 `filtered_feature_table.csv`，
        # 实际是 `feature_table_filtered.csv`）。点名未命中即判"目标 csv 未产出"，
        # 让 CAMERA 在**已成功产出 4 个文件**的情况下被判失败，下游 4 步连锁跳过。
        #
        # 回退的严格边界（不掩盖真实失败）：
        #   1. 仅对产出固定名特征表的工具生效（_FEATURE_TABLE_ROLE_FALLBACK）；其余工具的
        #      点名即契约，未命中必须失败；
        #   2. 复用项目既有的产物名清单 FEATURE_TABLE_CANDIDATES 解析，不新造列举；
        #   3. 解析结果必须通过 csv_has_mz_rt（含 mz 与 rt 列）——纯表头/结果类 CSV
        #      仍判失败（tests/test_quality_engine.py::test_mzmine_invalid_native_table_still_fails）；
        #   4. 多候选时抛歧义，保持既有严格语义，绝不猜；
        #   5. 找不到任何候选取时仍返回 (target_name, None) → 判失败。
        if tool_name in _FEATURE_TABLE_ROLE_FALLBACK:
            # 产物目录：工具结果结构里没有 output_dir 键，从 files_created 的
            # directory 字段推导（executor 在调用前就把 output_dir 注入参数，
            # _format_tool_result 会把每个文件的 directory 记为它）。
            directory = ""
            for _f in structured_result.get("files_created") or []:
                candidate_dir = _f.get("directory") or ""
                if candidate_dir and os.path.isdir(candidate_dir):
                    directory = candidate_dir
                    break
            if directory:
                from src.tools._artifact_resolve import resolve_feature_table_csv

                try:
                    resolved = resolve_feature_table_csv(directory)
                except (ValueError, FileNotFoundError, OSError):
                    resolved = None
                if resolved:
                    resolved_name = os.path.basename(resolved)
                    for rel, info in summaries.items():
                        if os.path.basename(rel) == resolved_name:
                            return rel, info
                    return resolved_name, {"row_count": _count_csv_rows(resolved)}
        # 点名未命中且无可辨识的特征表：返回目标名 + None，由调用方判为"未产出"
        return target_name, None
    if not summaries:
        return None
    rel = sorted(summaries.keys())[0]
    return rel, summaries[rel]


def _locate_file(structured_result: dict, relpath: str) -> str | None:
    """在 files_created 中定位 relpath 的绝对路径。"""
    for f in structured_result.get("files_created") or []:
        if f.get("path") == relpath:
            directory = f.get("directory", "")
            return os.path.join(directory, relpath) if directory else None
    return None


def _count_csv_rows(path: str) -> int:
    """统计 CSV 数据行数（不含表头，与 csv_summaries 的 row_count 同口径）。

    用于点名别名/回退时补齐 row_count —— 目标 csv 不在 files_created 里时没有现成的
    csv_summaries 条目，但 R4/R5/R6 仍需要行数与列信息。口径与 MCP 侧
    _summarize_csv（pandas 读表后 len(df)）保持一致，避免 ±1 行差异造成阈值边界误判。
    """
    try:
        import pandas as pd

        return int(len(pd.read_csv(path, low_memory=False)))
    except Exception:  # noqa: BLE001 — 不可读/格式异常一律记为 0，由 R4 判失败
        return 0


def _peek_csv_columns(path: str) -> list[str]:
    """读取 CSV 表头列名，供别名/回退路径补齐 csv_summaries 缺失的 schema。"""
    try:
        import pandas as pd

        return [str(c) for c in pd.read_csv(path, nrows=0).columns]
    except Exception:  # noqa: BLE001 — 不可读一律返回空，由 R5 判失败
        return []


def _csv_has_missing(filepath: str) -> list[str]:
    """读取 csv，返回包含缺失值（NA/NaN/空）的数据行号列表；不可读返回 []（视为未检查）。"""
    missing_rows: list[str] = []
    try:
        with open(filepath, encoding="utf-8", errors="replace") as f:
            rows = f.read().splitlines()
    except OSError:
        return []
    for i, line in enumerate(rows):
        if i == 0:
            continue  # 表头
        cells = [c.strip() for c in line.split(",")]
        if any(c.lower() in _NA_SENTINELS for c in cells):
            missing_rows.append(str(i + 1))
    return missing_rows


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
    tool_success = structured_result.get("success", True)

    # — R1 错误检查 —
    r1 = not errors and not mcp_is_error and tool_success
    rule_hits["R1"] = r1
    if not r1:
        if errors:
            issues.append(f"R1: 工具报告 {len(errors)} 个错误: {errors[:3]}")
        elif mcp_is_error:
            issues.append("R1: MCP 协议级错误 (isError=True)")
        else:
            issues.append("R1: 工具 success=false")

    # — R2 文件存在（磁盘交叉验证） —
    r2 = True
    if files_created:
        missing_on_disk = []
        for f in files_created:
            directory = f.get("directory", "")
            rel = f.get("path", "")
            if not directory or not os.path.exists(os.path.join(directory, rel)):
                missing_on_disk.append(rel or f)
        r2 = len(missing_on_disk) == 0
        if not r2:
            issues.append(f"R2: {len(missing_on_disk)}/{len(files_created)} 个文件磁盘缺失: {missing_on_disk[:3]}")
    else:
        r2 = False
        issues.append("R2: 无文件产出（files_created 为空）")
    rule_hits["R2"] = r2

    # — R3 非零大小 —
    r3 = True
    gsea_zero = _gsea_zero_evidence(structured_result) if r1 and r2 else None
    expected_empty = gsea_zero
    evidence = _public_mummichog_zero_evidence(structured_result)
    if evidence is not None:
        diagnostic, text = evidence
        if re.findall(r"(?<![\w])sig_mz\s*=\s*([^,;\s]+)", text) == ["0"]:
            expected_empty = diagnostic
    zero_bytes = []
    for file in files_created:
        actual = Path(str(file.get("directory") or "")) / str(file.get("path") or "")
        empty = file.get("size_bytes", 0) == 0
        if structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL and actual.is_file():
            empty = empty or actual.stat().st_size == 0
        if empty and not (expected_empty is not None and actual.resolve() == expected_empty):
            zero_bytes.append(file.get("path", "?"))
    if zero_bytes:
        r3 = False
        issues.append(f"R3: {len(zero_bytes)} 个零字节文件: {zero_bytes[:3]}")
    rule_hits["R3"] = r3

    # — R4 CSV 行数 / R5 列名 / R6 无缺失（共用目标 csv） —
    r4 = r5 = r6 = True
    if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
            and _differential_selection_evidence(structured_result) is None):
        r4 = False
        issues.append("R4: 差异筛选主表、完整背景与发布审计不一致")
    try:
        target = _pick_target_csv(structured_result, thresholds.get("target_csv"), producer_tool=producer_tool)
    except ValueError as exc:
        target = None
        r4 = False
        issues.append(f"R4: {exc}")
    if target:
        rel, info = target
        if info is None:
            # 点名的目标 csv 未产出
            r4 = False
            issues.append(f"R4: 目标 csv '{rel}' 未产出")
            metrics["target_csv"] = rel
        else:
            row_count = int(info.get("row_count", 0))
            ora_zero = None
            if structured_result.get("tool") == _GSEA_TOOL and rel == _GSEA_TABLE:
                table = _locate_real_file(structured_result, rel)
                if (not table or _count_csv_rows(table) != row_count or
                        (row_count == 0 and not (gsea_zero and r3))):
                    r4 = False
                    issues.append("R4: GSEA 真实结果与执行证据不一致")
            if _is_ora_result(structured_result, rel):
                actual = _locate_real_file(structured_result, rel)
                if not actual or _count_csv_rows(actual) != row_count:
                    r4 = False
                    issues.append("R4: ORA 结果表与真实文件行数不一致")
                if r1 and r2 and r3 and r4 and row_count == 0:
                    ora_zero = _ora_zero_evidence(structured_result, rel, info, params or {})
            if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
                    and os.path.basename(rel) in {*_DIFFERENTIAL_SUBSETS, _DIFFERENTIAL_STATISTICS}):
                if os.path.basename(rel) in _DIRECTIONS and (
                        not r1 or _differential_selection_evidence(structured_result, os.path.basename(rel)) is None):
                    r4 = False
                    issues.append("R4: 上下调子集与实际入选表、方向或审计不一致")
                actual_table = _published_differential_file(structured_result, os.path.basename(rel))
                if actual_table is not None:
                    row_count = _count_csv_rows(str(actual_table))
                    info = {**info, "row_count": row_count, "columns": _peek_csv_columns(str(actual_table))}
            if (structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL
                    and os.path.basename(rel) == MUMMICHOG_RESULT_NAME):
                actual_table = _published_mummichog_file(structured_result, MUMMICHOG_RESULT_NAME)
                if actual_table is None:
                    r4 = False
                    issues.append("R4: 现役 mummichog 主表发布信息与真实文件不一致")
                else:
                    actual_rows = _count_csv_rows(str(actual_table))
                    actual_columns = _peek_csv_columns(str(actual_table))
                    if row_count != actual_rows or info.get("columns") != actual_columns:
                        r4 = False
                        issues.append("R4: 现役 mummichog CSV summary 与真实行数或列名不一致")
                    row_count = actual_rows
                    info = {**info, "row_count": actual_rows, "columns": actual_columns}
            metrics["target_csv"] = rel
            metrics["target_csv_rows"] = row_count
            min_rows, threshold_source, blocked_reason = _decide_min_rows(
                thresholds, structured_result, rel, info, ora_zero=ora_zero, gsea_zero=gsea_zero
            )
            if row_count < min_rows:
                r4 = False
                detail = f"（{blocked_reason}）" if blocked_reason and row_count == 0 else ""
                issues.append(f"R4: {rel} 行数 {row_count} < 阈值 {min_rows}{detail}")
            metrics["min_rows"] = min_rows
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
                if producer_tool in _FEATURE_TABLE_PRODUCERS:
                    # MZmine exports wide sample-intensity columns and native
                    # coordinate names. Validate the existing table contract
                    # before accepting these semantic role names.
                    from src.table_contracts import FEATURE_ALIASES, normalize_feature_table, read_table
                    path = _locate_file(structured_result, rel)
                    if path:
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

            # D2：筛选子集即使为空也必须保留特征/统计列结构；坏文件（缺列的显式文件）
            # 必须失败，不能被同名的合法空子集或全量表掩盖。仅对已识别的统计生产工具生效。
            if (_is_selected_statistics(structured_result, rel)
                    and not _has_selected_schema(info.get("columns") or [], rel)):
                r5 = False
                issues.append(f"R5: 筛选子集 {rel} 缺少特征/统计列，不能作为有效筛选产物")

            # R6 无缺失
            if not thresholds.get("allow_missing"):
                filepath = _locate_file(structured_result, rel)
                if (structured_result.get("tool") == _PUBLIC_MUMMICHOG_TOOL
                        and os.path.basename(rel) == MUMMICHOG_RESULT_NAME):
                    published = _published_mummichog_file(structured_result, MUMMICHOG_RESULT_NAME)
                    filepath = str(published) if published is not None else None
                if (structured_result.get("tool") == _DIFFERENTIAL_TOOL
                        and os.path.basename(rel) in {*_DIFFERENTIAL_SUBSETS, _DIFFERENTIAL_STATISTICS}):
                    published = _published_differential_file(structured_result, os.path.basename(rel))
                    filepath = str(published) if published is not None else None
                if filepath and os.path.isfile(filepath):
                    matrix_artifacts = {
                        "feature_filtering_and_missing_value_imputation_knn": "feature_table_filtered_imputed.csv",
                        "preprocess_feature_matrix": "feature_table.csv",
                    }
                    matrix_artifact = matrix_artifacts.get(structured_result.get("tool"))
                    if matrix_artifact and Path(rel).name == matrix_artifact:
                        import numpy as np
                        from src.table_contracts import normalize_feature_table, read_table
                        try:
                            frame, sample_columns = normalize_feature_table(read_table(filepath))
                            values = frame[sample_columns].to_numpy(dtype=float)
                            missing_rows = [str(i + 2) for i in np.flatnonzero(~np.isfinite(values).all(axis=1))]
                            if not sample_columns:
                                missing_rows = ["no sample intensity columns"]
                        except (ValueError, OSError) as exc:
                            missing_rows = [f"invalid intensity matrix: {exc}"]
                    else:
                        missing_rows = _csv_has_missing(filepath)
                    if missing_rows:
                        r6 = False
                        issues.append(f"R6: {rel} 存在缺失值（数据行 {missing_rows[:5]}...）")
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
    metrics["total_size_bytes"] = structured_result.get("total_size_bytes", 0)
    metrics["rule_hits"] = rule_hits

    # R7 为告警级：摘要关键行是方案对工具输出的"理想标签"（如 'Total differential metabolites:'），
    # 与基线工具实际摘要标签（如 'Differential metabolites: 473'）存在文案差异，不影响数据正确性；
    # R2/R3 已保证摘要文件存在且非空。故 R7 不参与 passed，仅记录 rule_hits/issue。
    passed = all(rule_hits[r] for r in ("R1", "R2", "R3", "R4", "R5", "R6"))
    retry = _decide_retry(passed, issues, rule_hits)

    return {
        "passed": passed,
        "rule_hits": rule_hits,
        "metrics": metrics,
        "issues": issues,
        "retry": retry,
        "threshold_source": threshold_source,
    }


def _decide_retry(passed: bool, issues: list[str], rule_hits: dict[str, bool]) -> dict[str, Any]:
    """纯程序化决定重试动作（FR-4.4）。无法修正的失败返回 no_fix。"""
    if passed:
        return {"action": "none", "issues": []}
    # 工具自身报错 / 无文件产出 / 文件磁盘缺失 → 纯程序化无法修正，视为失败
    if not rule_hits.get("R1") or not rule_hits.get("R2"):
        return {"action": "no_fix", "issues": issues}
    # R3–R6 失败 → 清理重跑可能修复残留/不完整写入；
    # R7（摘要关键行）为告警级，不触发清理重跑（文案差异重跑也修复不了）
    if not all(rule_hits.get(r) for r in ("R3", "R4", "R5", "R6")):
        return {"action": "clean_output", "issues": issues}
    return {"action": "none", "issues": issues}


def apply_retry_fix(
    qc_result: dict[str, Any],
    params: dict[str, Any],
    stage_output_dirs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """按 FR-4.4 顺序生成纯程序化修正：

    1. 参数越界 → 回退模板建议值（调用方已过 validate_params_against_template，此处重查）；
    2. 输入缺失 → 按 stage_output_dirs 重定位上游文件；
    3. 输出残留 → 标记清理重跑；
    4. 无法修正 → no_fix。
    """
    from src.pipeline_template import validate_params_against_template

    corrected = dict(params or {})
    action = "none"
    issues: list[str] = []

    # ① 参数越界回退
    tool_name = str(qc_result.get("tool_name") or corrected.get("_tool_name") or "")
    if tool_name:
        validation = validate_params_against_template("", tool_name, corrected)
        for v in validation.get("violations", []):
            pname = v.get("param")
            suggested = v.get("suggested")
            if pname in corrected and suggested is not None:
                corrected[pname] = suggested
                issues.append(f"参数 {pname} 越界 → 回退建议值 {suggested}")
                action = "clamp_params"

    # ② 输入路径重定位
    if stage_output_dirs:
        for key in ("input_dir", "input_mgf", "input_feature_table", "input_csv", "differential_csv"):
            val = corrected.get(key)
            if not val or os.path.exists(str(val)):
                continue
            resolved = _relocate(stage_output_dirs, key, str(val))
            if resolved:
                corrected[key] = resolved
                issues.append(f"输入路径 '{key}' 重定位: {val} → {resolved}")
                action = "relocate_inputs"

    # ③ 传递 retry 判定：无修正时无法修正→no_fix；清理重跑覆盖到已修正之上
    retry_action = qc_result.get("retry", {}).get("action", "none")
    if retry_action == "no_fix" and action == "none":
        action = "no_fix"
        issues.append("纯程序化无法修正（工具错误或无文件产出）")
    elif retry_action == "clean_output" and action in ("none", "clamp_params", "relocate_inputs"):
        action = "clean_output"
        issues.append("清理失败阶段输出目录后重跑")

    return {"action": action, "params": corrected, "issues": issues}


def _relocate(stage_output_dirs: list[dict[str, Any]], key: str, val: str) -> str | None:
    """在已成功阶段输出目录中按 basename 探测输入文件/目录。"""
    base = os.path.basename(val.rstrip("/"))
    if key == "input_dir":
        for s in reversed(stage_output_dirs):
            d = s.get("output_dir")
            if d and os.path.isdir(d):
                return d
        return None
    for s in stage_output_dirs:
        d = s.get("output_dir")
        if not d or not os.path.isdir(d):
            continue
        for root, dirs, files in os.walk(d):
            rel = root[len(os.path.abspath(d)):]
            depth = len([p for p in rel.split(os.sep) if p])
            if depth >= 3:
                dirs[:] = []
            if base in files:
                return os.path.join(root, base)
    return None
