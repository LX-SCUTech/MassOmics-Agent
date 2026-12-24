"""Read the exact heatmap matrix and verify evidence for an empty selection."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any

import numpy as np
import pandas as pd


DIFFERENTIAL_HEATMAP_SOURCE = "heatmap_differential_matrix.csv"
DIFFERENTIAL_SUMMARY_FILE = "statistical_analysis_mixomics_summary.txt"
DIFFERENTIAL_FULL_TABLE = "differential_feature_table.csv"
EMPTY_SELECTION_MESSAGE = "No features meet the configured selection criteria"

# 零命中「同源证据」必须带真实统计列，单列/残缺文件不能算合法证据。
_DIFFERENTIAL_FULL_COLUMNS = (
    "feature_id", "mz", "rt_med", "vip", "statistic", "pvalue", "padj", "log2fc", "significant",
)
_DIFFERENTIAL_NATIVE_SUBSET_COLUMNS = (
    "Feature", "log2FC", "pvalue", "padj", "neglog10p", "Significant", "VIP", "mz", "rt",
)


def _parse_summary_fields(path) -> dict[str, str]:
    """把 producer summary 的 `key: value` 行解析成字典（拒绝相互矛盾的重复字段）。"""
    fields: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = raw.partition(":")
        key = key.strip()
        if sep and key:
            if fields.setdefault(key, value.strip()) != value.strip():
                raise ValueError(f"统计摘要字段 {key} 重复且不一致")
    return fields


def _summary_int(fields: dict[str, str], key: str, name: str) -> int:
    """读取精确非负整数计数字段；`0.5`/`1e0`/负数等一律拒绝，不做取整掩盖。"""
    raw = fields.get(key)
    if raw is None:
        raise ValueError(f"{name} 的统计摘要缺少 {key}，无法确认矩阵数量")
    text = raw.strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"统计摘要 {key}={raw!r} 不是精确非负整数，无法确认 {name} 的零命中")
    return int(text)


def _require_columns(frame: pd.DataFrame, required, label: str, name: str) -> None:
    """拒绝单列/残缺文件：必须带真实 feature 与统计列。"""
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(f"{label} 缺少必要列 {missing}，无法确认 {name} 的零命中")


def _local_file(root: Path, name: str) -> Path:
    if not isinstance(name, str):
        raise ValueError("热图文件名必须是文字")
    path = root / name
    if not name or Path(name).name != name or "\\" in name or path.is_symlink() or path.resolve().parent != root:
        raise ValueError("热图及其依据必须是本次结果目录内的文件")
    return path


def _check_count(data, field, expected):
    if field in data and (type(data[field]) is not int or data[field] != expected):
        raise ValueError(f"热图与统计 counts.{field} 不一致")


def _empty_differential_evidence(root, name, audit, fields):
    """Require an explicit zero, an empty selected subset and a nonempty full table."""
    quantitative = audit.get("input_type") == "quantitative_matrix"
    counts = audit.get("counts", {})
    if fields:
        subset_name = fields.get("subset_file")
        if not subset_name:
            raise ValueError("统计摘要缺少 subset_file，无法确认零命中")
    elif audit.get("backend") == "R/ropls" and "n_selected" in counts and "n_features" in counts:
        # Older exports with counts but no matrix summary have a fixed subset name.
        subset_name = "statistical_analysis_simca_differential.csv"
    else:
        raise ValueError(f"{name} 为空且缺少同源零命中证据")
    subset_path = _local_file(root, subset_name)
    full_path = _local_file(root, DIFFERENTIAL_FULL_TABLE)
    if not subset_path.is_file() or not full_path.is_file():
        raise ValueError(f"零命中证据缺失，请核对 {subset_name} 和 {DIFFERENTIAL_FULL_TABLE}")
    subset = pd.read_csv(subset_path, keep_default_na=False)
    full = pd.read_csv(full_path, dtype=str, keep_default_na=False)
    required = [c for c in _DIFFERENTIAL_FULL_COLUMNS if not quantitative or c not in {"mz", "rt_med"}]
    _require_columns(full, required, "全量统计表", name)
    if "Feature" in subset and "feature_id" not in subset:
        required = [c for c in _DIFFERENTIAL_NATIVE_SUBSET_COLUMNS if not quantitative or c not in {"mz", "rt"}]
    _require_columns(subset, required, "筛选子集", name)
    ids = full["feature_id"]
    if full.empty or ids.duplicated().any() or ids.str.strip().eq("").any() or not subset.empty:
        raise ValueError("全量统计表或筛选子集与零命中不一致")
    for source in (counts, audit):
        for key in ("n_features", "n_features_total"):
            _check_count(source, key, len(full))
    if "n_features" in fields and _summary_int(fields, "n_features", name) != len(full):
        raise ValueError("全量统计表与摘要数量不一致")
    if "selected" in full and not full["selected"].str.strip().str.lower().isin({"false", "0", "no", "n"}).all():
        raise ValueError("全量表入选标记与零命中不一致")
    return {"source_file": name, "message": EMPTY_SELECTION_MESSAGE, "selected_count": 0,
            "subset_file": subset_name, "threshold_text": fields.get("selection_rule"),
            "evidence_source": "summary + full/subset/matrix" if fields else "method_audit.json counts + full/subset/matrix"}


def _read_matrix(content, differential):
    rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    header = next(rows, [])
    if differential and (not header or header[0] != "feature_id"):
        raise ValueError("差异热图索引名必须是 feature_id")
    samples = header[1:]
    if not samples or any(not col.strip() for col in samples) or len(set(samples)) != len(samples):
        raise ValueError("热图样本名缺失或重复")
    ids, values = [], []
    for row in rows:
        if not row:
            continue
        if len(row) != len(header) or not row[0].strip():
            raise ValueError(f"热图第 {rows.line_num} 行缺少特征编号或列数不符")
        ids.append(row[0])
        values.append(row[1:])
    if len(set(ids)) != len(ids):
        raise ValueError("热图 feature_id 重复")
    frame = pd.DataFrame(values, columns=samples, index=pd.Index(ids, name=header[0] or None))
    frame = frame.apply(pd.to_numeric, errors="raise")
    if not np.isfinite(frame.to_numpy(dtype=float)).all():
        raise ValueError("热图矩阵存在缺失或无效数值")
    return frame


def _bound_subset(root, fields, audit):
    name = fields.get("subset_file")
    if not name and not fields and audit.get("backend") == "R/ropls":
        name = "statistical_analysis_simca_differential.csv"
    if name:
        path = _local_file(root, name)
        if path.is_file():
            return path
    return None


def differential_companions(data_dir):
    """Include the same producer evidence in the web preview/save fingerprints."""
    root = Path(data_dir).resolve()
    summary = _local_file(root, DIFFERENTIAL_SUMMARY_FILE)
    audit_path = _local_file(root, "method_audit.json")
    audit = json.loads(audit_path.read_text(encoding="utf-8-sig")) if audit_path.is_file() else {}
    if not isinstance(audit, dict):
        raise ValueError("热图统计记录格式错误")
    fields = _parse_summary_fields(summary) if summary.is_file() else {}
    subset = _bound_subset(root, fields, audit)
    return {p.name for p in (summary, subset) if p and p.is_file()}


def _verify_selected_ids(frame, subset):
    if subset is None:
        return
    with subset.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        header = next(rows, [])
        keys = [i for i, col in enumerate(header) if col in ("feature_id", "Feature")]
        if len(keys) != 1:
            raise ValueError("差异入选表缺少唯一的特征编号列")
        ids = set()
        for row in rows:
            if not row:
                continue
            if len(row) != len(header) or not row[keys[0]].strip() or row[keys[0]] in ids:
                raise ValueError("差异入选表的特征编号缺失、重复或列数不符")
            ids.add(row[keys[0]])
    if ids != set(frame.index):
        raise ValueError("差异热图与入选表的特征编号集合不一致")


def load_heatmap_frame(data_dir, config):
    root = Path(data_dir).resolve()
    name = str(config.get("source_file") or "heatmap_top_vip_matrix.csv")
    content = _local_file(root, name).read_bytes()
    differential = name == DIFFERENTIAL_HEATMAP_SOURCE
    frame = _read_matrix(content, differential)
    audit_path = _local_file(root, "method_audit.json")
    audit = json.loads(audit_path.read_text(encoding="utf-8-sig")) if audit_path.is_file() else {}
    if not isinstance(audit, dict) or not isinstance(audit.get("counts", {}), dict):
        raise ValueError("热图统计记录格式错误")
    fields = {}
    if differential:
        for source in (audit, audit.get("counts", {})):
            _check_count(source, "n_selected", len(frame))
        summary = _local_file(root, DIFFERENTIAL_SUMMARY_FILE)
        if (not summary.is_file() and audit.get("backend") == "R/ropls" and frame.empty
                and "n_selected" not in audit.get("counts", {})):
            summary = _local_file(root, "statistical_analysis_simca_summary.txt")
        if summary.is_file():
            fields = _parse_summary_fields(summary)
            if fields.get("heatmap_matrix_file") != name:
                raise ValueError("热图与摘要中的矩阵来源不一致")
            for key in ("selected features", "heatmap_matrix_features"):
                if _summary_int(fields, key, name) != len(frame):
                    raise ValueError(f"热图与摘要 {key} 不一致")
            if ("heatmap_matrix_samples" in fields and
                    _summary_int(fields, "heatmap_matrix_samples", name) != len(frame.columns)):
                raise ValueError("热图样本数与摘要不一致")
        if frame.empty:
            frame.attrs["empty_differential_evidence"] = _empty_differential_evidence(root, name, audit, fields)
        else:
            _verify_selected_ids(frame, _bound_subset(root, fields, audit))
    elif frame.empty:
        raise ValueError(f"{name} has no selected features")
    labels = {"log2p1": "log2(x+1)", "log10": "log10(x)", "none": "Input measurement scale"}
    methods = [method for method in (audit.get("transform_method"), fields.get("transform_method"),
                                     fields.get("heatmap_matrix_transform")) if method and method != "unknown"]
    units = {labels.get(method, method) for method in methods}
    if len(units) > 1:
        raise ValueError("热图数据转换记录不一致")
    frame.attrs.update(producer_dir=str(root), source_path=str(root / name),
                       source_sha256=hashlib.sha256(content).hexdigest(),
                       producer_transform=methods[0] if methods else "unknown")
    if units:
        frame.attrs["value_label"] = units.pop()
    return frame
