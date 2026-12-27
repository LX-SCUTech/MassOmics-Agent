"""Inspect input files and prepare shared facts for CLI and Web planning."""
import argparse
import csv
import gzip
import json
import os
import re
from pathlib import Path

from plan.sample_facts import (
    _scan_facts, inspect_planning_metadata, metadata_facts,
)

from src.tools.shared.acquisition import acquisition_sample_facts
from src.acquisition_inputs import is_internal_input, acquisition_root, is_acquisition_container, is_acquisition_file

MZML_EXTS = {"mzml", "mzxml"}
TABLE_EXTS = {"csv", "txt", "tsv", "tab"}
SHEET_EXTS = {"xlsx", "xls"}

INT_KEYS = ["intensity", "abundance", "area", "signal"]
ANN_KEYS = ["name", "metabolite", "inchikey", "kegg", "hmdb"]

PLATFORM_HINTS = {
    "lcms": ["lc", "uplc", "hplc", "esi", "ms2", "orbitrap", "qtof", "ms/ms"],
    "gcms": ["gc", "ei", "ri", "amdis", "deconvolution", "gc-ms"],
    "nmr": ["nmr", "fid", "acqus", "ppm", "1h", "13c", "shift"],
}


def _ext(path: str) -> str:
    base = os.path.basename(path).lower()
    if base.endswith(".gz"):
        base = base[:-3]
    _, dot, ext = base.rpartition(".")
    return ext


def _read_head(path: str, n: int = 4096, *, strict: bool = False) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read(n)
    except OSError:
        if strict:
            raise
        return ""
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.open(path, "rb") as f:
                data = f.read(n)
        except (OSError, EOFError):
            if strict:
                raise
            return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="ignore")


def _hits(text: str, keys) -> int:
    low = (text or "").lower()
    return sum(1 for k in keys if k.lower() in low)


def _guess_platform(text: str) -> str | None:
    if not text:
        return None
    low = text.lower()
    scores = {name: sum(k in low for k in keys)
              for name, keys in PLATFORM_HINTS.items()}
    best = max(scores, key=lambda k: (scores[k], -len(k)))
    return best if scores[best] >= 1 else None


def _frame(kind, stage, platform, note):
    return {"kind": kind, "stage": stage, "platform": platform, "note": note}


# ── 表格判定 ─────────────────────────────────────────────────────
def _classify_table(head: str):
    """据表头返回 (kind, stage, note)。"""
    if not head.strip():
        return "table_empty", "table", "空表格"
    sep = "\t" if "\t" in head.split("\n", 1)[0] else ","
    rows = [r for r in csv.reader(head.splitlines(), delimiter=sep) if r][:20]
    if not rows:
        return "table_empty", "table", "空表格"
    header = " ".join(c.strip().lower() for c in rows[0])
    cells = [c.strip().lower() for c in rows[0]]
    ncol = len(set(cells))

    # Statistical and annotation columns describe a different artifact role
    # even when the same table also contains m/z and retention time.
    normalized = {re.sub(r"[^a-z0-9]", "", cell) for cell in cells}
    if {"featurenamespace", "featureid"} <= normalized and normalized & {"tool", "source", "platform"}:
        return "table_candidates", "table", "结构鉴定候选表，执行时核对来源与特征编号"
    if {"featureid", "chebiid", "ishit"} <= normalized:
        return "table_pathway_hits", "table", "通路分析观测集合和命中标记"
    factors = normalized & {"factora", "factorb", "group", "condition", "treatment", "time", "dose", "batch"}
    if ncol >= 3 and (normalized & {"outcome", "response", "measurement", "abundance", "value"}
                      or (len(factors) >= 2 and normalized & {"intensity", "area", "height"})):
        return "table_observations", "table", "可能包含实测值和研究因素，执行时核实列和对象编号"
    if normalized & {"sample", "samplename", "sampleid", "runid"} and normalized & {
        "intensity", "area", "height", "into", "maxo",
    }:
        return "table_long_peaks", "table", "逐样本峰表，尚非跨样本对齐矩阵"
    pvalues = {"pvalue", "pval", "p"}
    fold_changes = {"log2fc", "logfc", "log2foldchange"}
    annotations = {
        "compoundname", "match", "smiles", "refsmiles", "canonicalsmiles",
        "inchikey", "keggid", "kegg", "hmdbid", "hmdb", "chebiid", "chebi",
        "biocycid", "biocyc", "metacycid", "chemicalclass", "netidclass", "category",
    }
    has_annotation = bool(normalized & annotations)
    if normalized & pvalues and has_annotation:
        return "table_annotated_statistics", "table", "已关联统计值的注释表（映射字段仍需校验）"
    if normalized & pvalues:
        return "table_statistics", "table", "统计结果表（需确认包含全量背景）"
    if normalized & fold_changes:
        return "table_ranked", "table", "log2FC 排序表（需确认包含全量背景）"
    if "importance" in normalized and "significant" in normalized:
        return "table_importance", "table", "模型重要度筛选表，不等价于差异统计值"
    has_mz = "m/z" in header or "mz" in header or "m/z" in cells
    has_rt = "rt" in header or "retention" in header
    has_int = _hits(header, INT_KEYS) > 0
    has_ann = _hits(header, ANN_KEYS) > 0
    # 元数据列：分组/条件列（名称为纯分组词，不随样本编号变化）
    meta_cols = [c for c in cells
                 if c in ("group", "condition", "batch", "class", "sample_id",
                          "sampleid", "subject", "treatment", "time", "dose")]
    # 样本列：形如 组名_编号 / ctrl1 / treat_2 等
    sample_like = [c for c in cells if re.fullmatch(r"[a-z_]*\d{1,3}", c) or
                   re.fullmatch(r"(ctrl|treat|case|control)\d*", c)]

    if has_annotation:
        if has_mz and has_rt and sample_like:
            return "table_annotated_matrix", "table", "带注释的定量特征矩阵（样本列仍需校验）"
        return "table_annotation", "table", "注释表（通路数据库 ID/结构需进一步校验）"

    # 先按丰度类数据判定（避免样本列名含分类词时误判为元数据表）
    if has_mz and (has_rt or has_int):
        return "table_peak", "table", "特征峰表(m/z + RT/强度)"
    if has_int and len(set(cells)) >= 5:
        return "table_matrix", "table", f"样本×特征矩阵({ncol} 列)"
    if has_int:
        return "table_spectrum", "table", "质谱/色谱数据表"
    if has_ann and has_mz:
        return "table_annotation", "table", "已注释特征表"
    # 特征行 + 多数值样本列 → 样本×特征矩阵
    is_feature_row = ("feature" in header or "metabolite" in header
                      or "peak_id" in header)
    n_sample_cols = len([c for c in cells if re.fullmatch(r"[a-z_]+[\d_]+", c)])
    if is_feature_row and n_sample_cols >= 2:
        return "table_matrix", "table", f"样本×特征矩阵({ncol} 列)"
    # Mixed tables and transposed matrices are candidates, never auto-select all
    # numeric clinical columns as measurements. Exact axes/roles require schema.
    numeric_columns = []
    for index in range(len(cells)):
        observed = [r[index].strip() for r in rows[1:] if index < len(r) and r[index].strip()]
        if observed:
            try:
                [float(value) for value in observed]
            except ValueError:
                continue
            numeric_columns.append(index)
    if ncol >= 3 and not meta_cols and len(numeric_columns) == 1 and cells[numeric_columns[0]] not in {
            "subject", "time", "dose", "sample", "sample_id", "group", "batch", "id", "order"}:
        return "table_observations", "table", "待核对测量值和研究因素的表格"
    if len(numeric_columns) >= 2 and len(rows) >= 3:
        return "table_quantitative_matrix", "table", "数值矩阵候选；轴方向、临床列/内标/测量特征角色需显式映射"
    if meta_cols and not sample_like:
        return "table_metadata", "metadata", "样本分组/设计表"
    return "table_other", "table", "未明表格"


# ── 目录 / 单文件探测 ───────────────────────────────────────────
def _sniff_dir(path: str) -> dict:
    try:
        entries = " ".join(os.listdir(path)).lower()
    except OSError:
        entries = ""
    if ("fid" in entries and "acq" in entries) or "procs" in entries:
        return _frame("nmr_vendor_dir", "raw", "nmr",
                      "NMR 供应商原始目录(fid/acqus)")
    if is_acquisition_container(path):
        return _frame("lcms_vendor_dir", "raw", None,
                      "供应商原始数据目录；LC/GC 分离平台尚未观测")
    return _frame("folder", "folder", None, "普通目录")


def statistical_numeric_facts(data_path: str, metadata_path: str = "", mapping: dict | None = None,
                              *, inspection: dict | None = None) -> dict:
    """Read only mapped matrices or strict standard peak tables, never raw spectra."""
    from src.table_contracts import matrix_numeric_facts
    declared = mapping or {}
    if declared.get("status") != "declared":
        # Initial acquisition discovery is not a producer-table resolver. A raw
        # directory may contain unrelated historical CSVs; never borrow them.
        peak_kinds = {"table_peak", "table_annotated_matrix"}
        if inspection is None and os.path.isfile(data_path):
            eligible = (_ext(data_path) in TABLE_EXTS
                        and _classify_table(_read_head(data_path))[0] in peak_kinds)
        else:
            profile = inspection or {}
            kinds = set(profile.get("kinds") or [])
            acquisition = any(kind.endswith("raw") or kind.startswith(("raw_", "converted_"))
                              or kind in {"lcms_vendor_file", "lcms_vendor_dir", "nmr_vendor_dir"}
                              for kind in kinds)
            eligible = profile.get("stage") == "table" and bool(kinds & peak_kinds) and not acquisition
        if not eligible:
            return {"matrix_numeric_facts": {"status": "unavailable",
                    "reason": "initial input is not an inspected measurement table or explicit matrix mapping"}}
    numeric = matrix_numeric_facts(
        data_path, metadata_path=metadata_path or None,
        input_type="quantitative_matrix" if declared.get("status") == "declared" else "feature_table",
        matrix_schema=declared.get("matrix_schema") if declared.get("status") == "declared" else None)
    from src.measurement_provenance import matrix_measurement_state_facts
    return {"matrix_numeric_facts": numeric,
            "measurement_state": matrix_measurement_state_facts(data_path,
                metadata_path=metadata_path or None, numeric_facts=numeric)}


def quantitative_matrix_facts(data_path: str, metadata_path: str = "", *, sample_ids=None, kind=None) -> dict:
    """Expose explicit mappings or metadata-supported axis candidates to A.

    Discovery never converts numerical columns into measurements by heuristic.
    A supplied/sidecar mapping remains validated by the quantitative reader.
    """
    source = data_path
    directory = data_path if os.path.isdir(data_path) else os.path.dirname(data_path)
    sidecar = os.path.join(directory, "quantitative_matrix.schema.json")
    if os.path.isfile(sidecar):
        try:
            with open(sidecar, encoding="utf-8-sig") as stream:
                schema = json.load(stream)
            return {"matrix_mapping": {"status": "declared", "source": sidecar,
                                       "matrix_schema": schema, "input_type": "quantitative_matrix"}}
        except (OSError, ValueError) as exc:
            return {"matrix_mapping": {"status": "invalid_input", "source": sidecar,
                                       "reason": str(exc)}}
    if not os.path.isfile(source) or _ext(source) not in TABLE_EXTS:
        return {}
    kind = kind or _classify_table(_read_head(source))[0]
    if kind in {"table_peak", "table_annotated_matrix", "table_long_peaks", "table_statistics",
                "table_annotated_statistics", "table_annotation", "table_ranked", "table_importance"}:
        return {}
    try:
        with open(source, encoding="utf-8-sig", newline="") as stream:
            sample = stream.read(4096)
            stream.seek(0)
            if not sample.strip():
                return {"matrix_mapping": {"status": "invalid_input", "source": source,
                                           "reason": "matrix input is empty or has no header"}}
            sep = "\t" if "\t" in sample.splitlines()[0] else ","
            rows = [row for row in csv.reader(stream, delimiter=sep) if row]
        if len(rows) < 2:
            return {}
        if sample_ids is None and metadata_path:
            sample_ids = inspect_planning_metadata(metadata_path, strict=True)[0].get("sample_ids")
        if not sample_ids:
            return {"matrix_mapping": {"status": "mapping_required", "source": source,
                                       "reason": "explicit matrix_schema required; no unique metadata file"}}
        ids = set(sample_ids)
        header = rows[0]
        matching_columns = [column for column in header if column.strip() in ids]
        matching_rows = [header[index] for index in range(len(header))
                         if ids and ids.issubset({row[index].strip() for row in rows[1:] if index < len(row)})]
        candidates = []
        if ids and ids.issubset(set(matching_columns)):
            candidates.append({"orientation": "feature_by_sample", "sample_columns": matching_columns,
                               "feature_id_column_candidates": [column for column in header if column not in matching_columns]})
        for column in matching_rows:
            candidates.append({"orientation": "sample_by_feature", "sample_id_column": column,
                               "unclassified_columns": [name for name in header if name != column]})
        return {"matrix_mapping": {"status": "mapping_required", "source": source,
                                   "method": "exact metadata sample ID coverage", "axis_candidates": candidates,
                                   "reason": "confirm feature identities and measurement/internal_standard/metadata roles; numerical type alone is insufficient"}}
    except (OSError, ValueError, IndexError, csv.Error) as exc:
        return {"matrix_mapping": {"status": "invalid_input", "source": source, "reason": str(exc)}}


def _sniff_file(path: str, *, strict: bool = False) -> dict:
    ext = _ext(path)
    head = _read_head(path, strict=strict)
    low = head.lower()

    # Thermo/Waters 等厂商的单文件原始数据通常以 .raw 结尾，
    # 与供应商目录不同，不能依赖目录探测逻辑识别。
    if ext in {"wiff", "d"}:
        return _frame("lcms_vendor_file", "raw", None, f"厂商原始数据文件(.{ext})")
    if ext == "raw":
        platform = _guess_platform(head) or None
        item = _frame("lcms_vendor_file", "raw", platform,
                      "LC-MS 厂商原始数据文件(.raw)，需先转换为 mzML")
        item["vendor"] = (
            "thermo" if head.startswith("\x01\xa1F\x00i\x00n\x00n\x00i\x00g\x00a\x00n\x00") else "unknown"
        )
        return item

    if ext == "msp" or ("name:" in low and "num" in low and "peaks" in low):
        return _frame("library_msp", "library", "gcms", "NIST MSP 谱库")
    if ext == "mgf" or "begin ions" in low:
        from src.artifact_manifest import is_valid_mgf

        if is_valid_mgf(path):
            return _frame("library_mgf", "library", "lcms", "已验证 MGF 谱图")
        return _frame("invalid_mgf", "other", "lcms", "MGF 内容无有效前体及碎片峰")
    if ext == "sdf":
        return _frame("library_sdf", "library", None, "SDF 结构库")
    if ext == "json":
        return _frame("library_json", "library", None, "JSON 谱/注释数据")

    if ext in MZML_EXTS or "<mzml" in low or "<mzxml" in low:
        kind = "converted_mzml" if ext == "mzml" or "<mzml" in low else "converted_mzxml"
        try:
            facts = _scan_facts(path, strict=strict)
        except ValueError as exc:
            return {**_frame("invalid_input", "other", None, "转换数据无法解析"), "error": str(exc)}
        return {**_frame(kind, "converted", None, "mzML/mzXML 已转格式；分离平台未观测"), "scan_facts": facts}
    if ext in ("cdf", "nc") or head[:4].startswith("CDF"):
        return _frame("converted_cdf", "converted", "gcms", "netCDF(Andi-MS)")
    if ext in TABLE_EXTS or ext in SHEET_EXTS:
        kind, stage, note = _classify_table(head)
        return _frame(kind, stage, None, note + "；测量/分离平台不从表头或化合物名推断")
    if not head.strip():
        return _frame("raw_binary", "raw", None,
                      "纯二进制原始数据")
    return _frame("unknown", "other", _guess_platform(low),
                  f"未识别({ext or '无扩展名'})")


# ── 整体汇总 / 探测入口 ─────────────────────────────────────────
def _overall(files: list[dict]) -> dict:
    stages, plats = {}, {}
    for f in files:
        stages[f["stage"]] = stages.get(f["stage"], 0) + 1
        p = f.get("platform")
        if p:
            plats[p] = plats.get(p, 0) + 1
    stage = max(stages, key=lambda k: (stages[k], -len(k))) if stages else "none"
    platform = max(plats, key=lambda k: (plats[k], -len(k))) if plats else None
    if "raw" in stages and stage not in ("library", "raw"):
        stage = "raw"

    file_patterns = [os.path.basename(f["path"]) for f in files[:30] if f.get("path")]
    scan_facts = {}
    for key in ("ms1_ms2", "profile_centroid", "polarity"):
        records = [f["scan_facts"][key] for f in files if "scan_facts" in f]
        observed = [r for r in records if r.get("status") == "observed"]
        scan_facts[key] = {"status": "observed" if observed else "unavailable",
                           "value": sorted({v for r in observed for v in r["value"]}) if observed else None,
                           "sources": [r["source"] for r in observed],
                           "reason": "" if observed else "scan metadata not observed"}
    for key in ("spectrum_counts", "acquisition_start"):
        observed = [f["scan_facts"][key] for f in files
                    if "scan_facts" in f and f["scan_facts"].get(key, {}).get("status") == "observed"]
        scan_facts[key] = {"status": "observed" if observed else "unavailable",
                           "value": [{"source": r["source"], "value": r["value"]} for r in observed] or None,
                           "reason": "" if observed else "explicit acquisition field absent"}
    acquisition_samples = acquisition_sample_facts([
        (file["path"], file.get("scan_facts", {}).get("acquisition_start", {}).get("value"))
        for file in files if "scan_facts" in file
    ])
    return {"stage": stage, "platform": platform, "n_files": len(files),
            "n_stages": stages, "n_platforms": plats,
            "kinds": sorted({f["kind"] for f in files}),
            "raw_vendors": sorted({f.get("vendor", "unknown") for f in files if f["stage"] == "raw"}),
            "file_patterns": file_patterns,
            "sample_roles": {"status": "unavailable", "reason": "requires metadata roles; filenames are not evidence"},
            "injection_order": {"status": "unavailable", "reason": "requires explicit metadata or acquisition log"},
            "acquisition_samples": acquisition_samples,
            **scan_facts}


def detect(data_path: str, recursive: bool = False, skip_hidden: bool = True, *, strict: bool = False,
           metadata_path="", metadata_sources=()):
    """扫描文件或目录,返回 (files, overall)。目录体本身也会被探测。"""
    files = []
    if os.path.isfile(data_path):
        d = _sniff_file(data_path, strict=strict)
        d["path"] = os.path.basename(data_path)
        d["size_kb"] = round(os.path.getsize(data_path) / 1024, 1)
        files.append(d)
        return files, _overall(files)
    if not os.path.isdir(data_path):
        raise FileNotFoundError(data_path)

    def add_dir_marker(root: str) -> bool:
        """若 root 是供应商/NMR 原始目录,记录为文件条目并返回 True(不再下钻)。"""
        marker = _sniff_dir(root)
        strong = marker["kind"] in ("nmr_vendor_dir", "lcms_vendor_dir")
        if strong:
            md = dict(marker)
            md["path"] = os.path.relpath(root, data_path)
            md["stage"] = "raw"
            files.append(md)
            return True
        return False

    if add_dir_marker(data_path):
        return files, _overall(files)

    def on_walk_error(exc):
        if strict:
            raise exc

    scope = acquisition_root(data_path)
    metadata = {Path(p).resolve() for p in metadata_sources}
    if metadata_path:
        metadata.add(Path(metadata_path).resolve())
    for root, dirs, names in os.walk(data_path, onerror=on_walk_error):
        dirs.sort(); names.sort()
        if not recursive and root != data_path and Path(root) != scope:
            dirs[:] = []
            continue
        if skip_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            names = [n for n in names if not n.startswith(".")]
        kept = []
        for d in dirs:
            full = os.path.join(root, d)
            if is_acquisition_container(full) and (Path(root) != scope or d.startswith(".")):
                continue
            if add_dir_marker(full):
                continue
            kept.append(d)
        dirs[:] = kept
        for name in names:
            full = os.path.join(root, name)
            if is_acquisition_file(Path(full)) and (Path(root) != scope or name.startswith(".")):
                continue
            if is_internal_input(Path(full)) or (metadata and Path(full).resolve() in metadata):
                continue
            d = _sniff_file(full, strict=strict)
            if d["stage"] in {"raw", "converted"} and Path(root) != scope:
                continue
            d["path"] = os.path.relpath(full, data_path)
            try:
                d["size_kb"] = round(os.path.getsize(full) / 1024, 1)
            except OSError:
                d["size_kb"] = None
            files.append(d)
    return files, _overall(files)


def render(files: list[dict], overall: dict) -> str:
    lines = [f"[数据探测] 文件 {overall['n_files']} 个 | 阶段: {overall['stage']} | 平台: {overall['platform'] or '未知'}"]
    if overall["n_stages"]:
        lines.append("  阶段分布: " + ", ".join(f"{k}:{v}" for k, v in overall["n_stages"].items()))
    lines.append("  观测事实: " + json.dumps({key: overall.get(key, {"status": "unavailable"})
                  for key in ("ms1_ms2", "profile_centroid", "polarity", "sample_roles",
                              "replicates", "batches", "injection_order")}, ensure_ascii=False))
    numeric = overall.get("matrix_numeric_facts") or {}
    if overall.get("measurement_state"):
        lines.append("  程序核验提取状态证据（有限值不代表检出）: " +
                     json.dumps(overall["measurement_state"], ensure_ascii=False))
    if numeric:
        lines.append("  程序核验数值域: " + json.dumps({key: value for key, value in numeric.items()
            if key not in {"sample_ids", "feature_ids", "matrix_schema"}}, ensure_ascii=False))
    acquisition = overall.get("acquisition_samples") or {}
    if acquisition.get("samples"):
        order = ", ".join(
            f"{item.get('sample_id')}={item.get('acquisition_order')}"
            for item in acquisition["samples"])
        lines.append(f"  采集样本/顺序(仅真实 timestamp): {order}"
                     f" [order_source={acquisition.get('order_source')}]")
    for item in files[:12]:
        size = f" {item['size_kb']}KB" if item.get("size_kb") else ""
        lines.append(f"  - {item['path']} [{item['kind']}]{size}")
        if item.get("note"):
            lines.append("      " + item["note"])
    if len(files) > 12:
        lines.append(f"  - 另有 {len(files) - 12} 个文件，详见结构化探测结果。")
    return "\n".join(lines)


def inspect_planning_inputs(data_path: str, metadata_path: str = "", *, goal: str = "",
                            user_description: str = "", recursive: bool = False, metadata_sources=()) -> dict:
    """Read the same data and metadata facts for CLI and Web planning."""

    files, overall = detect(data_path, recursive=recursive, strict=True, metadata_path=metadata_path,
                            metadata_sources=metadata_sources)
    if not files:
        raise ValueError(f"数据目录没有可读取的文件: {data_path}")
    invalid = next((item for item in files if item.get("kind") == "invalid_input"), None)
    if invalid:
        raise ValueError(f"输入文件无法读取 {invalid.get('path')}: {invalid.get('error')}")
    design, metadata = inspect_planning_metadata(metadata_path, strict=True)
    overall.update(metadata)
    matrix_path = data_path
    tables = [item for item in files if item["stage"] == "table"]
    if os.path.isdir(data_path) and len(tables) == 1 and not {"raw", "converted"} & overall["n_stages"].keys():
        matrix_path = os.path.join(data_path, tables[0]["path"])
    overall.update(quantitative_matrix_facts(matrix_path, metadata_path, sample_ids=design.pop("sample_ids", []),
                                            kind=tables[0]["kind"] if len(tables) == 1 else None))
    mapping = overall.get("matrix_mapping", {})
    if mapping.get("status") == "invalid_input":
        raise ValueError(mapping["reason"])
    if mapping.get("status") == "declared" and len(tables) > 1:
        overall["matrix_numeric_facts"] = {
            "status": "unavailable", "input_type": "quantitative_matrix",
            "reason": "有多份候选表，待执行时选定文件后核对映射和数值",
        }
    else:
        overall.update(statistical_numeric_facts(matrix_path, metadata_path, mapping, inspection=overall))
    numeric = overall.get("matrix_numeric_facts", {})
    if numeric.get("status") in {"invalid_numeric_input", "invalid_matrix_contract"}:
        raise ValueError(numeric["reason"])
    overall["biological_groups"] = overall.pop("statistical_groups", list(design.get("biological_groups", {})))
    overall["control_groups"] = design.get("control_groups", [])
    return {"files": files, "overall": overall, "design": design,
            "report": render(files, overall)}


def planning_input_facts(inspected: dict) -> str:
    """只从本次探测的文件和样本表生成事实，用户描述单独传递。"""
    from agent_b.artifact_bridge import format_metadata_summary

    files = inspected["files"]
    lines = [f"输入文件共 {len(files)} 个"]
    lines.extend(f"{item['path']} [{item['kind']}]" for item in files)
    summary = format_metadata_summary(inspected["design"])
    if summary:
        lines.append(summary)
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="代谢组学输入数据探测")
    ap.add_argument("path")
    ap.add_argument("--metadata", default="")
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    result = inspect_planning_inputs(args.path, args.metadata, recursive=args.recursive)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result["report"])


if __name__ == "__main__":
    main()
