"""inspect_data.py - 输入数据探测。

设计分析计划前先"读"数据文件本身，不依赖用户文字描述：
- 判定文件类型、阶段(raw/converted/table/metadata/library)、平台(LC-MS/GC-MS/NMR)
- 汇总整体阶段,并结合目标给出定制化流程与工具推荐
- 结果打印给用户确认,并注入 planner 的 user prompt

判定优先级: 目录结构 > 扩展名 > 文件头 > CSV 表头。metadata 角色复用共享解析器。
"""
import argparse
import csv
import gzip
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

MZML_EXTS = {"mzml", "mzxml"}
RAW_DIR_EXT = (".d", ".raw", ".wiff")
TABLE_EXTS = {"csv", "txt", "tsv", "tab"}
SHEET_EXTS = {"xlsx", "xls"}

PK_KEYS = ["feature", "peak", "mz", "rt", "compound"]
INT_KEYS = ["intensity", "abundance", "area", "signal"]
META_KEYS = ["group", "condition", "batch", "class", "sample_id"]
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


def _read_head(path: str, n: int = 4096) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read(n)
    except OSError:
        return ""
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.open(path, "rb") as f:
                data = f.read(n)
        except OSError:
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
    if len(numeric_columns) >= 2 and len(rows) >= 3:
        return "table_quantitative_matrix", "table", "数值矩阵候选；轴方向、临床列/内标/测量特征角色需显式映射"
    if meta_cols and not sample_like:
        return "table_metadata", "metadata", "样本分组/设计表"
    return "table_other", "table", "未明表格"


# ── 目录 / 单文件探测 ───────────────────────────────────────────
def _sniff_dir(path: str) -> dict:
    base = os.path.basename(path).lower()
    try:
        entries = " ".join(os.listdir(path)).lower()
    except OSError:
        entries = ""
    if ("fid" in entries and "acq" in entries) or "procs" in entries:
        return _frame("nmr_vendor_dir", "raw", "nmr",
                      "NMR 供应商原始目录(fid/acqus)")
    if base.endswith(RAW_DIR_EXT):
        return _frame("lcms_vendor_dir", "raw", None,
                      "供应商原始数据目录；LC/GC 分离平台尚未观测")
    return _frame("folder", "folder", None, "普通目录")


def _scan_facts(path: str) -> dict:
    """Read spectrum CV terms; binary arrays are neither decoded nor inferred."""
    values = {"ms1_ms2": set(), "profile_centroid": set(), "polarity": set()}
    terms = {"MS:1000127": ("profile_centroid", "centroid"),
             "MS:1000128": ("profile_centroid", "profile"),
             "MS:1000130": ("polarity", "positive"),
             "MS:1000129": ("polarity", "negative")}
    spectrum_counts = {}
    acquisition_start = None
    try:
        opener = gzip.open if path.lower().endswith(".gz") else open
        with opener(path, "rb") as stream:
            for event, element in ET.iterparse(stream, events=("start", "end")):
                local = element.tag.rsplit("}", 1)[-1]
                if event == "start" and local == "run":
                    acquisition_start = element.get("startTimeStamp")
                if event == "end" and local == "cvParam":
                    accession = element.get("accession")
                    if accession in terms:
                        key, value = terms[accession]
                        values[key].add(value)
                    if accession == "MS:1000511":
                        level = element.get("value", "")
                        values["ms1_ms2"].add(level)
                        spectrum_counts[level] = spectrum_counts.get(level, 0) + 1
                if event == "end":
                    element.clear()
    except (OSError, ET.ParseError) as exc:
        return {key: {"status": "unavailable", "value": None, "source": path,
                      "reason": f"scan metadata unreadable: {type(exc).__name__}"} for key in values}
    facts = {key: {"status": "observed" if value else "unavailable",
                  "value": sorted(value) if value else None, "source": path,
                  "method": "mzML CV terms", "reason": "" if value else "CV term absent"}
            for key, value in values.items()}
    for key, value, method in (("spectrum_counts", spectrum_counts or None, "mzML MS-level CV term counts"),
                               ("acquisition_start", acquisition_start, "mzML run.startTimeStamp")):
        facts[key] = {"status": "observed" if value else "unavailable", "value": value,
                      "source": path, "method": method,
                      "reason": "" if value else "explicit acquisition field absent"}
    for key, record in facts.items():
        record["unit"] = ("spectra per MS level" if key == "spectrum_counts" else
                          "ISO8601 timestamp" if key == "acquisition_start" else "CV categories")
        record["scope"] = "this converted acquisition file"
    return facts


def metadata_facts(path: str) -> dict:
    keys = ("sample_roles", "replicates", "batches", "injection_order")
    facts = {key: {"status": "unavailable", "value": None, "source": path,
                   "reason": "explicit metadata field not observed"} for key in keys}
    try:
        with open(path, encoding="utf-8-sig", newline="") as stream:
            rows = [{k.strip().lower(): v for k, v in row.items()} for row in csv.DictReader(stream)]
    except (OSError, AttributeError, csv.Error):
        return facts
    if not rows:
        return facts
    def observed(key, value):
        facts[key] = {"status": "observed", "value": value, "source": path,
                      "method": "explicit metadata columns"}
    import pandas as pd
    from src.metadata_roles import resolve_metadata_roles
    from src.table_contracts import sample_name

    try:
        roles, sample_col, _ = resolve_metadata_roles(pd.DataFrame(rows), [])
    except ValueError as exc:
        facts["sample_roles"]["reason"] = str(exc)
        roles = None
    if roles is not None:
        observed("sample_roles", roles)
    if "group" in rows[0] and roles is not None:
        counts = {}
        for row in rows:
            if roles.get(sample_name(row[sample_col])) == "sample":
                counts[row["group"]] = counts.get(row["group"], 0) + 1
        observed("replicates", counts)
    for key, aliases in (("batches", ("batch",)), ("injection_order", ("injection_order", "run_order", "order"))):
        field = next((k for k in aliases if k in rows[0]), None)
        if field:
            observed(key, {r.get("sample", r.get("sample_id", "")): r[field] for r in rows})
    return facts


_ISO_TIMESTAMP = re.compile(
    r"^(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})[T ]"
    r"(?P<h>\d{2}):(?P<mi>\d{2}):(?P<s>\d{2})(?P<frac>\.\d+)?"
    r"(?P<tz>Z|[+-]\d{2}:?\d{2})?$"
)


def statistical_numeric_facts(data_path: str, metadata_path: str = "", mapping: dict | None = None,
                              *, inspection: dict | None = None) -> dict:
    """Read only mapped matrices or strict standard peak tables, never raw spectra."""
    from src.table_contracts import matrix_numeric_facts
    declared = mapping or {}
    if declared.get("status") != "declared":
        # Initial acquisition discovery is not a producer-table resolver. A raw
        # directory may contain unrelated historical CSVs; never borrow them.
        peak_kinds = {"table_peak", "table_annotated_matrix"}
        if os.path.isfile(data_path):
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


def quantitative_matrix_facts(data_path: str, metadata_path: str = "") -> dict:
    """Expose explicit mappings or metadata-supported axis candidates to A.

    Discovery never converts numerical columns into measurements by heuristic.
    A supplied/sidecar mapping remains validated by the quantitative reader.
    """
    source = data_path
    if os.path.isfile(source) and _ext(source) in TABLE_EXTS:
        kind, _, _ = _classify_table(_read_head(source))
        if kind in {"table_peak", "table_annotated_matrix", "table_long_peaks", "table_statistics",
                    "table_annotated_statistics", "table_annotation", "table_ranked", "table_importance"}:
            return {}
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
        meta_file = metadata_path
        if os.path.isdir(meta_file):
            paths = [os.path.join(meta_file, name) for name in os.listdir(meta_file)
                     if name.lower().endswith((".csv", ".tsv"))]
            meta_file = paths[0] if len(paths) == 1 else ""
        if not os.path.isfile(meta_file):
            return {"matrix_mapping": {"status": "mapping_required", "source": source,
                                       "reason": "explicit matrix_schema required; no unique metadata file"}}
        with open(meta_file, encoding="utf-8-sig", newline="") as stream:
            text = stream.read()
        if not text.strip():
            return {"matrix_mapping": {"status": "invalid_input", "source": meta_file,
                                       "reason": "metadata input is empty or has no header"}}
        sep = "\t" if "\t" in text.splitlines()[0] else ","
        metadata = list(csv.DictReader(text.splitlines(), delimiter=sep))
        sample_keys = [key for key in (metadata[0] if metadata else {})
                       if re.sub(r"[^a-z0-9]", "", key.lower()) in {"sample", "sampleid", "samplename"}]
        if len(sample_keys) != 1:
            return {"matrix_mapping": {"status": "mapping_required", "source": source,
                                       "reason": "metadata has no unique explicit sample identifier"}}
        ids = {row[sample_keys[0]].strip() for row in metadata}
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


def _parse_acquisition_timestamp(value):
    """解析 mzML run.startTimeStamp；时区缺失/不可解析时诚实返回状态，不猜。"""
    text = "" if value is None else str(value).strip()
    unparsed = {"timestamp_utc": None, "utc_offset_minutes": None,
                "timezone_status": "unparsed", "timestamp_raw": text or None,
                "_sort_key": None}
    match = _ISO_TIMESTAMP.match(text)
    if not match:
        return unparsed
    fraction = match.group("frac")
    microsecond = int(fraction[1:][:6].ljust(6, "0")) if fraction else 0
    try:
        base = datetime(int(match.group("y")), int(match.group("mo")), int(match.group("d")),
                        int(match.group("h")), int(match.group("mi")), int(match.group("s")),
                        microsecond)
    except ValueError:
        return unparsed
    tz = match.group("tz")
    if tz is None:
        return {"timestamp_utc": None, "utc_offset_minutes": None,
                "timezone_status": "timezone_unknown", "timestamp_raw": text,
                "_sort_key": None}
    if tz.upper() == "Z":
        offset = 0
    else:
        sign = 1 if tz[0] == "+" else -1
        digits = tz[1:].replace(":", "")
        offset = sign * (int(digits[:2]) * 60 + int(digits[2:4]))
    utc = base - timedelta(minutes=offset)
    return {
        "timestamp_utc": utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "utc_offset_minutes": offset,
        "timezone_status": "explicit",
        "timestamp_raw": text,
        "_sort_key": (utc, text),
    }


def acquisition_sample_facts(entries) -> dict:
    """把 ``(source_path, startTimeStamp)`` 绑定到样本并派生可追溯采集顺序。

    - 样本身份只来自文件名绑定，不改写 metadata；
    - 时区缺失/无法解析/重复时间都显式记录，绝不产生“已观测唯一顺序”；
    - 不推断 batch、独立受试对象或重复类型。
    """
    records = []
    for source, raw in entries or []:
        sample = _ext_path_sample(source)
        info = _parse_acquisition_timestamp(raw)
        records.append({
            "sample_id": sample,
            "source": str(source),
            "timestamp_raw": info.get("timestamp_raw"),
            "timestamp_utc": info.get("timestamp_utc"),
            "utc_offset_minutes": info.get("utc_offset_minutes"),
            "timezone_status": info.get("timezone_status"),
            "_sort_key": info.get("_sort_key"),
        })
    if not records:
        return {
            "status": "unavailable",
            "method": "mzML run.startTimeStamp + file-name sample binding",
            "samples": [],
            "order_source": None,
            "order_conflicts": [],
            "reason": "no explicit startTimeStamp observed",
            "note": "acquisition order is never inferred from file names; batch/group untouched",
        }

    conflicts = []
    sample_counts = {}
    for record in records:
        sample_counts[record["sample_id"]] = sample_counts.get(record["sample_id"], 0) + 1
    for sample, count in sample_counts.items():
        if count > 1:
            conflicts.append({"type": "duplicate_sample_binding", "sample_id": sample,
                              "count": count})
    timestamp_map = {}
    for record in records:
        if record["timestamp_utc"]:
            timestamp_map.setdefault(record["timestamp_utc"], []).append(record["sample_id"])
    for timestamp_utc, samples in timestamp_map.items():
        if len(samples) > 1:
            conflicts.append({"type": "duplicate_timestamp", "timestamp_utc": timestamp_utc,
                              "sample_ids": sorted(samples)})
    for record in records:
        if record["timezone_status"] not in ("explicit",):
            conflicts.append({"type": "timestamp_status", "sample_id": record["sample_id"],
                              "status": record["timezone_status"]})

    can_order = not conflicts and all(record["_sort_key"] is not None for record in records)
    order_by_id = {}
    if can_order:
        for index, record in enumerate(sorted(records, key=lambda item: item["_sort_key"]), 1):
            order_by_id[id(record)] = index

    for record in records:
        if can_order:
            record["acquisition_order"] = order_by_id[id(record)]
            record["order_status"] = "observed_from_timestamp"
            record["reason"] = ""
        else:
            record["acquisition_order"] = None
            if record["timezone_status"] != "explicit":
                record["order_status"] = record["timezone_status"]
                record["reason"] = "explicit timezone required for acquisition order"
            elif sample_counts.get(record["sample_id"], 0) > 1:
                record["order_status"] = "duplicate_sample_binding"
                record["reason"] = "same sample bound to multiple acquisition files"
            else:
                record["order_status"] = "unavailable_conflicting_evidence"
                record["reason"] = "duplicate/missing timestamps prevent a unique order"
        record.pop("_sort_key", None)

    return {
        "status": "observed" if can_order else "partial",
        "method": "mzML run.startTimeStamp + file-name sample binding",
        "samples": records,
        "order_source": "explicit acquisition timestamp" if can_order else None,
        "order_conflicts": conflicts,
        "reason": "" if can_order else "order not uniquely derivable; see order_conflicts",
        "note": "batch/subject/replicate types are not inferred from timestamps or file names",
    }


def _ext_path_sample(source) -> str:
    base = os.path.basename(str(source))
    _, _, ext = base.rpartition(".")
    if ext.lower() in {"mzml", "mzxml", "raw", "cdf", "csv", "tsv", "d"}:
        base = base[: -(len(ext) + 1)]
    return base


def write_acquisition_samples_csv(output_dir: str, records) -> str:
    """写 ``_provenance/acquisition_samples.csv``（采集事实，不覆盖 metadata）。"""
    from src.measurement_provenance import write_acquisition_samples

    return write_acquisition_samples(output_dir, records)


def _sniff_file(path: str) -> dict:
    ext = _ext(path)
    head = _read_head(path)
    low = head.lower()

    # Thermo/Waters 等厂商的单文件原始数据通常以 .raw 结尾，
    # 与供应商目录不同，不能依赖目录探测逻辑识别。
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
        return {**_frame(kind, "converted", None, "mzML/mzXML 已转格式；分离平台未观测"),
                "scan_facts": _scan_facts(path)}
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

    # 新增：提取文件名模式和样本分组（用于Skill匹配）
    file_patterns = []
    sample_groups = set()

    for f in files[:30]:  # 取前30个文件
        path = f.get("path", "")
        if path:
            # 提取文件名（去除路径）
            basename = os.path.basename(path)
            file_patterns.append(basename)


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
    acquisition_entries = []
    for record in (scan_facts.get("acquisition_start", {}).get("value") or []):
        if isinstance(record, dict):
            acquisition_entries.append((record.get("source"), record.get("value")))
    acquisition_samples = acquisition_sample_facts(acquisition_entries)
    return {"stage": stage, "platform": platform, "n_files": len(files),
            "n_stages": stages, "n_platforms": plats,
            "kinds": sorted({f["kind"] for f in files}),
            "raw_vendors": sorted({f.get("vendor", "unknown") for f in files if f["stage"] == "raw"}),
            "file_patterns": file_patterns,
            "sample_groups": sorted(list(sample_groups)),
            "sample_roles": {"status": "unavailable", "reason": "requires metadata roles; filenames are not evidence"},
            "injection_order": {"status": "unavailable", "reason": "requires explicit metadata or acquisition log"},
            "profile_centroid": {"status": "unavailable", "reason": "requires parsed mzML scan metadata"},
            "polarity": {"status": "unavailable", "reason": "requires parsed scan metadata"},
            "ms1_ms2": {"status": "unavailable", "reason": "requires parsed scan metadata"},
            "acquisition_samples": acquisition_samples,
            **scan_facts}


def detect(data_path: str, recursive: bool = False, skip_hidden: bool = True):
    """扫描文件或目录,返回 (files, overall)。目录体本身也会被探测。"""
    files = []
    if os.path.isfile(data_path):
        d = _sniff_file(data_path)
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

    for root, dirs, names in os.walk(data_path):
        dirs.sort(); names.sort()
        if not recursive and root != data_path:
            dirs[:] = []
            continue
        if skip_hidden:
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            names = [n for n in names if not n.startswith(".")]
        kept = []
        for d in dirs:
            full = os.path.join(root, d)
            if add_dir_marker(full):
                continue
            kept.append(d)
        dirs[:] = kept
        for name in names:
            full = os.path.join(root, name)
            d = _sniff_file(full)
            d["path"] = os.path.relpath(full, data_path)
            try:
                d["size_kb"] = round(os.path.getsize(full) / 1024, 1)
            except OSError:
                d["size_kb"] = None
            files.append(d)
    return files, _overall(files)


# ── 推荐流程(结合目标) ─────────────────────────────────────────
def recommend(overall: dict, goal: str, files: list | None = None) -> list[dict]:
    """依**实际探测到的数据证据 + 目标意图**动态推荐步骤，而非固定分支。

    每步附 evidence：写明"因为探测到 X / 缺少 Y"才推荐/跳过该步，
    使流程可溯源、可被 planner 依据数据裁剪。
    """
    stage, platform = overall["stage"], overall["platform"]
    kinds = set(overall.get("kinds", []) or [])
    files = files or []
    g = goal.lower()

    # ── 数据证据（实际看到的文件）──
    has_raw = stage == "raw" or any(k.endswith("raw") for k in kinds)
    has_converted = any(k.startswith("converted_") for k in kinds)
    has_peak_table = any(k in kinds for k in ("table_peak", "table_matrix",
                                              "table_spectrum", "table_chrom",
                                              "table_annotation", "table_statistics",
                                              "table_annotated_statistics", "table_ranked",
                                              "table_annotated_matrix", "table_quantitative_matrix"))
    has_library = any(k.startswith("library_") for k in kinds)
    has_metadata = "table_metadata" in kinds
    has_targets = any(f.get("path", "").lower().endswith("targets.csv") for f in files)
    has_diff = any(f.get("path", "").lower().endswith("diff.csv") for f in files)

    # ── 目标意图 ──
    # 注意“非靶向/非靶/untargeted”不是靶向；靶向要精确匹配表格里存在 targets 或
    # 目标用词明确(靶向/定量/绝对定量/standard curve)，避免“非靶向”误匹配“靶向”。
    clearly_untargeted = any(k in g for k in ("非靶向", "非靶", "untargeted",
                                              "untarget", "全谱", "差异筛选",
                                              "差异代谢物", "biomarker", "标志物"))
    targeted = (any(k in g for k in ("靶向定量", "绝对定量", "标准曲线", "standard curve"))
                or has_targets or bool(re.search(r"靶向(?!照)", g)))
    untrg = clearly_untargeted
    want_annot = any(k in g for k in ("注释", "定性", "identif", "结构", "annotation"))
    want_path = any(k in g for k in ("通路", "enrich", "富集", "pathway", "代谢途径"))
    want_plot = any(k in g for k in ("图", "可视化", "plot", "report", "报告"))

    steps: list[dict] = []

    def add(key, tools, note, evidence=""):
        steps.append({"key": key, "tools": [], "note": note, "evidence": evidence,
                      "selection": "unresolved; A compares executable catalog candidates"})

    # ── 按证据推导：入口步骤 ──
    library_only = has_library and not any(k.startswith(("table_", "converted_", "raw"))
                                           for k in kinds)
    if has_raw and not has_converted:
        add("转换/特征提取", ["run_pipeline", "xcms_cli"],
            "供应商原始数据 → 需先转换(mzML)或直接峰检测",
            "探测到原始数据目录/文件，无现成特征表")
    elif has_converted and not has_peak_table:
        add("特征检测", ["run_pipeline", "xcms_cli"],
            "mzML/mzXML → 峰检测/对齐/特征矩阵",
            "探测到已转换 mzML，但尚无峰表")
    elif has_peak_table:
        numeric = overall.get("matrix_numeric_facts") or {}
        if numeric.get("status") == "verified":
            values = numeric.get("all_measurements") or {}
            count = values.get("n_nonfinite")
            note = ("程序已完成只读矩阵契约与数值域检查，这是已有 host 观察，"
                    "无需另建结构验证执行步骤。")
            if count == 0:
                note += "该矩阵测量值全有限，无需为消除缺失安排插补占位步骤。"
            elif isinstance(count, int) and count > 0:
                note += f"该矩阵有 {count} 个非有限测量，需明确选择适用的处理方法后再统计。"
            else:
                note += "有限性尚未明确，不得视为统计输入已就绪。"
            note += ("有限值不证明已检出或已完成质控；按真实测量来源与QC证据决定必要处理。"
                     "归一化需独立的方法依据及适用输入，不是所有矩阵的必经步骤，"
                     "归一化工具不能充当只读检查或原值透传。")
        else:
            note = ("先确认矩阵映射、样本身份与缺失/非有限状态；已有只读检查可直接复用。"
                    "未核验不等于就绪，归一化需有适用方法与科学依据，不能代替结构检查。")
        add("读表/质控", ["norm"],
            note,
            f"探测到特征表: {', '.join(sorted(k for k in kinds if k.startswith('table_')))}")
    elif not library_only:
        add("读表/质控", ["norm"],
            "表格数据 → 先看结构/缺失/重复性",
            "探测到表格数据，需先确认列与样本布局")
    else:
        add("谱库浏览/准备", [],
            "只有谱库 → 确认本地库的范围、格式与平台/离子模式适配性",
            f"仅探测到谱库: {', '.join(sorted(k for k in kinds if k.startswith('library_')))}")

    # GC-MS 解卷积：仅当原始 GC 数据且未特征化
    if platform == "gcms" and (has_raw or has_converted) and not has_peak_table:
        add("解卷积", ["deconv_gc"],
            "GC-MS 原始/已转数据 → 解卷积 + RI 校准",
            f"平台=gcms 且探测到原始/已转换数据({stage}阶段)")

    # ── 靶向定量：目标含定量且探测到 targets.csv ──
    if targeted and (has_targets or has_peak_table):
        add("靶向定量", ["quant_targeted"],
            "标准曲线/内标校正浓度",
            f"目标含定量，探测到{'targets.csv' if has_targets else '峰表'}")

    # ── 统计/多元：需要分组信息或多样本 ──
    has_multi_sample = overall["n_files"] >= 3 and (has_metadata or has_peak_table)
    if has_multi_sample or has_metadata:
        if targeted and not untrg:
            pass  # 靶向定量已覆盖，不强制差异统计
        else:
            add("统计差异", ["diff_stats"], "分组比较(p/FC)",
                "探测到多样本且含分组信息/峰表")
        add("多元统计", ["opls", "plots"], "PCA/OPLS-DA + 载荷图",
            "多组样本可做降维观察组间分离")

    # ── 定性注释：目标涉及注释/定性，或有谱库 ──
    if want_annot or (not targeted and has_peak_table):
        add("谱库匹配", ["libmatch"],
            "使用适配的本地可读MSP/MGF或清单进行候选注释，记录替代限制；未命中不等于不存在",
            "输入目录是否包含谱库不代表程序资源是否缺失；结合宿主发现的本地资源与实际平台/离子模式选择。"
            "无适配本地库时报告缺口，不自动下载、不使用演示谱图冒充参考库。")
        add("结构确认", ["pubchem_annotate"], "PubChem CID/SMILES/结构图",
            "匹配命中后做结构附件")

    # ── 通路富集：目标含通路 或 非靶向 ──
    if want_path or (not targeted and has_peak_table):
        add("通路富集", ["pathway"], "KEGG REST 富集",
            "目标含通路/非靶向需了解代谢途径")

    # ── 可视化/报告：目标含出图/报告，或默认附一张总图 ──
    if want_plot or want_annot or untrg:
        add("可视化", ["plots"], "产出图表并汇入报告",
            "目标涉及出图/报告/注释")

    return steps


def render(files: list[dict], overall: dict, steps: list[dict]) -> str:
    lines = [
        "[数据探测] 文件 {o} 个 | 阶段: {s} | 平台: {p}".format(
            o=overall["n_files"], s=overall["stage"],
            p=overall["platform"] or "未知")]
    if overall["n_stages"]:
        lines.append("  阶段分布: " + ", ".join(
            "{0}:{1}".format(k, v) for k, v in
            sorted(overall["n_stages"].items(), key=lambda kv: -kv[1])))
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
    visible_files = files[:12]
    for f in visible_files:
        frag = "  - {p} [{k}]{s}".format(
            p=f["path"], k=f["kind"],
            s=(" {0}KB".format(f["size_kb"]) if f.get("size_kb") else ""))
        lines.append(frag)
        if f.get("note"):
            lines.append("      " + f["note"])
    if len(files) > len(visible_files):
        lines.append(f"  - 其余 {len(files) - len(visible_files)} 个文件已由机器预检，详情保存在结构化探测结果中。")
    if steps:
        lines.append("  推荐流程(依据实际探测到的数据 + 目标,供规划参考):")
        for i, s in enumerate(steps, 1):
            ev = f"  [{s['evidence']}]" if s.get("evidence") else ""
            lines.append(f"    {i}. [{'、'.join(s['tools'])}] {s['key']} — {s['note']}{ev}")
    return "\n".join(lines)


def build_report(data_path: str, goal: str = "", recursive: bool = False) -> dict:
    files, overall = detect(data_path, recursive=recursive)
    return {"data_path": os.path.abspath(data_path), "overall": overall,
            "files": files, "recommended": recommend(overall, goal, files)}


def main():
    ap = argparse.ArgumentParser(description="代谢组学输入数据探测")
    ap.add_argument("path", nargs="?", default="./data")
    ap.add_argument("--goal", default="", help="分析目标,用于工具推荐")
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    files, overall = detect(args.path, recursive=args.recursive)
    steps = recommend(overall, args.goal, files)
    if args.json:
        print(json.dumps({"files": files, "overall": overall,
                          "recommended": steps}, ensure_ascii=False, indent=2))
    else:
        print(render(files, overall, steps))


if __name__ == "__main__":
    main()
