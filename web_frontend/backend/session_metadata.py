"""只读预览当前会话的样本分组，解析着色标签。"""
from __future__ import annotations
import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))



import re
from typing import Any

import pandas as pd

from agent_c.plotting.metadata_csv import (
    infer_color_type, list_metadata_columns, load_metadata_frame,
    match_color_by_column, normalize_sample_key, resolve_color_labels,
)
from src.platform_utils import normalize_display_path
from src.table_contracts import FEATURE_ALIASES, column_key, normalize_feature_table, read_table, read_table_header


def metadata_candidates(upload_dir: str | Path) -> dict[str, Path]:
    from src.metadata_roles import METADATA_SAMPLE_COL_ALIASES

    root = Path(upload_dir).resolve()
    columns = {name.casefold() for name in METADATA_SAMPLE_COL_ALIASES}
    matches = {}
    for folder in (root, root / "raw", root / "metadata"):
        if folder.is_symlink():
            raise ValueError("样本目录指向其他位置，请重新导入")
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or path.suffix.lower() != ".csv":
                continue
            if path.is_symlink():
                raise ValueError("样本表不属于当前会话，请重新导入")
            if not path.is_file():
                continue
            if path.name.casefold() != "metadata.csv":
                import csv
                with path.open(encoding="utf-8-sig", newline="") as stream:
                    header = {c.strip().casefold() for c in next(csv.reader(stream), [])}
                if not (columns & header and {"group", "role", "sampletype", "sample_type"} & header):
                    continue
            matches[path.relative_to(root).as_posix()] = path
    return matches


def metadata_source(upload_dir, candidates, selection=None):
    root = Path(upload_dir).resolve()
    marker = root / "metadata.user_locked"
    if marker.is_symlink():
        raise ValueError("分组确认记录指向其他位置，请重新确认")
    if selection is not None:
        if selection not in candidates:
            raise ValueError("所选分组表已变化，请刷新后重新选择")
        return candidates[selection]
    if marker.is_file():
        if "metadata.csv" not in candidates:
            raise ValueError("已确认的分组表缺失，请重新选择并确认")
        return candidates["metadata.csv"]
    if len(candidates) > 1:
        raise ValueError("请在分组编辑器中选择一份样本表并确认（Multiple metadata CSVs）")
    return next(iter(candidates.values()), None)


def uploaded_metadata(upload_dir):
    source = metadata_source(upload_dir, metadata_candidates(upload_dir))
    if source and (Path(upload_dir) / "metadata.user_locked").is_file():
        from web_frontend.backend.metadata_editor import verify_saved_metadata
        verify_saved_metadata(source)
    return str(source) if source else ""



_SAMPLE_EXT_RE = re.compile(r"\.(mzml|mzXML|mzxml|raw|mgf|MSP|msp|csv|tsv|txt)$", re.IGNORECASE)


def resolve_metadata_csv(upload_dir: str | Path) -> str:
    """只读取当前会话明确提供的样本表。"""
    upload = Path(upload_dir).resolve()
    source = uploaded_metadata(upload)
    if source:
        return normalize_display_path(source)

    raise FileNotFoundError(
        f"未找到 metadata.csv。请在上传目录放置 metadata.csv（Sample,Group 列）：{upload}"
    )


def sample_ids_from_feature_table(feature_table: str | Path) -> list[str]:
    """Use the same measurement columns and sample names as the executor."""
    path = Path(feature_table)
    if not path.is_file():
        return []
    frame = read_table(path, nrows=32)
    _, samples = normalize_feature_table(frame, require_coordinates=False, require_samples=False)
    return samples


def infer_group_label(sample: str) -> str:
    """从样本文件名启发式推断 Group。

    规则（按优先级）：
    - QC / Blank
    - 末尾为重复编号：Control_01、GJ-2、Treat_A3 → 前缀为组
    - 字母+数字一体：GJ1、HY2 → 字母部分
    - 多段名末尾为数字：Treat_Control_01 → Control
    """
    stem = Path(str(sample).strip()).name
    stem = _SAMPLE_EXT_RE.sub("", stem)
    upper = stem.upper()
    if re.search(r"(^|[^A-Za-z0-9])QC([^A-Za-z0-9]|$)", stem, re.IGNORECASE) or upper.startswith("QC"):
        return "QC"
    if re.search(r"(^|[^A-Za-z0-9])BLANK([^A-Za-z0-9]|$)", stem, re.IGNORECASE) or upper.startswith("BLANK"):
        return "Blank"

    tokens = [t for t in re.split(r"[_\-]+", stem) if t]
    if len(tokens) >= 3 and tokens[-1].isdigit() and tokens[-2].isdigit():
        # DY-1-1、Grade_2_03 → 去掉末尾重复号，保留等级 DY-1
        return "-".join(tokens[:-1])
    if len(tokens) >= 2 and (tokens[-1].isdigit() or re.fullmatch(r"[A-Za-z]?\d+", tokens[-1])):
        # Sample_Control_01 / Treat-A-3 → 取倒数第二段或首段
        for candidate in (tokens[-2], tokens[0]):
            if candidate and not candidate.isdigit() and not re.fullmatch(r"[A-Za-z]?\d+", candidate):
                return candidate

    last = tokens[-1] if tokens else stem
    m = re.match(r"^([A-Za-z]+)(\d*)$", last)
    if m and m.group(1):
        token = m.group(1)
        return token.upper() if len(token) <= 4 else token

    m2 = re.match(r"^(.*?)[_-]?(\d+)$", stem)
    if m2 and m2.group(1):
        prefix = m2.group(1).rstrip("-_")
        if prefix:
            return prefix

    if len(tokens) >= 2 and tokens[1][:1].isdigit():
        return tokens[0]
    return "Unknown"


def ensure_aligned_metadata_csv(
    upload_dir: str | Path, sample_ids: list[str],
) -> tuple[str, dict[str, Any]]:
    """预览分组。仅返回已经确认且与当前样本一致的文件路径。"""
    from web_frontend.backend.metadata_editor import _normalize_rows

    upload = Path(upload_dir).resolve()
    samples = [str(s).strip() for s in sample_ids if str(s).strip()]
    keys = [normalize_sample_key(sample) for sample in samples]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("样本名缺失或重复，请核对输入")
    source = uploaded_metadata(upload)
    confirmed = (upload / "metadata.user_locked").is_file()
    groups, extras = {}, []
    if source:
        frame = pd.read_csv(source, dtype=str, keep_default_na=False)
        rows = _normalize_rows(frame.to_dict("records"))
        groups = {normalize_sample_key(row["Sample"]): row["Group"] for row in rows}
        extras = [col for col in rows[0] if col not in ("Sample", "Group") and col in frame]
    if confirmed and (set(keys) != set(groups) or any(
            not g or g.casefold() == "unknown" for g in groups.values())):
        raise ValueError("已确认分组与输入样本不一致或分组缺失，请核对后重新确认")
    inferred = [s for s, k in zip(samples, keys) if not groups.get(k)]
    labels = {groups.get(k) or infer_group_label(s) for s, k in zip(samples, keys)}
    return (normalize_display_path(source) if confirmed else ""), {
        "action": "regenerate" if len(inferred) == len(samples) else "partial_fill" if inferred else "normalize",
        "source": "session" if source else "none", "confirmed": confirmed,
        "n_samples": len(samples), "n_matched": len(samples) - len(inferred),
        "n_inferred": len(inferred), "inferred_samples": inferred,
        "groups": sorted(labels), "extra_columns": extras,
    }


def collect_input_sample_ids(upload_dir: str | Path, *, paths: dict[str, str] | None = None) -> list[str]:
    from src.acquisition_inputs import acquisition_inputs, acquisition_root
    from src.table_contracts import sample_name
    from plan.inspect_data import detect

    upload = Path(upload_dir).resolve()
    names = {}
    for item in acquisition_inputs(acquisition_root(upload)):
        if item.is_symlink():
            raise ValueError("样本文件不属于当前会话，请重新导入")
        key = normalize_sample_key(sample_name(item.name))
        if key in names:
            raise ValueError(f"采集文件样本名重复，请核对输入：{names[key].name}、{item.name}")
        names[key] = item
    if names:
        return [sample_name(item.name) for item in names.values()]

    tables = {}
    if not upload.is_dir():
        return []
    excluded = set(metadata_candidates(upload).values())
    for directory in (upload, upload / "raw"):
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if (path.name.startswith(".") or path.suffix.lower() not in {".csv", ".tsv"}
                    or path in excluded or not path.is_file()):
                continue
            if path.is_symlink():
                raise ValueError("特征表不属于当前会话，请重新导入")
            _, header = read_table_header(path)
            if not FEATURE_ALIASES["feature_id"].intersection(map(column_key, header)):
                continue
            files, _ = detect(str(path), strict=True)
            if files[0]["kind"] in {"table_statistics", "table_annotated_statistics", "table_ranked",
                                    "table_importance", "table_long_peaks", "table_candidates",
                                    "table_pathway_hits", "table_observations"}:
                continue
            samples = sample_ids_from_feature_table(path)
            if samples:
                tables[path.relative_to(upload).as_posix()] = samples
    cohorts = {frozenset(samples) for samples in tables.values()}
    if len(cohorts) > 1:
        raise ValueError("特征表的样本范围不同，请只导入本次要分析的矩阵：" + "、".join(tables))
    return next(iter(tables.values()), [])



def ensure_metadata_from_inputs(
    upload_dir: str | Path,
    *,
    paths: dict[str, str] | None = None,
    sample_ids: list[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """只读预览输入样本与分组表的对应关系。

    无样本可解析时抛出 FileNotFoundError。
    """
    upload = Path(upload_dir).resolve()
    samples = [str(s).strip() for s in (sample_ids or []) if str(s).strip()]
    if not samples:
        samples = collect_input_sample_ids(upload, paths=paths)
    if not samples:
        raise FileNotFoundError(
            f"无法从输入文件推断样本列表，请上传 mzML/raw 或提供 metadata.csv：{upload}"
        )
    return ensure_aligned_metadata_csv(upload, samples)


def format_metadata_report_summary(report: dict[str, Any] | None) -> str:
    """将 metadata 对齐报告格式化为 Agent/用户可读摘要。"""
    if not report:
        return ""
    groups = report.get("groups") or []
    action = str(report.get("action") or "")
    n_samples = report.get("n_samples", 0)
    n_inferred = report.get("n_inferred", 0)
    parts = [
        f"样本数 {n_samples}",
        f"分组 {', '.join(groups) if groups else '(无)'}",
    ]
    if action == "regenerate":
        parts.append("分组根据文件名推断，请核对并确认")
    elif action == "partial_fill":
        parts.append(f"推断出 {n_inferred} 个缺失样本的分组，请核对并确认")
    elif action == "normalize":
        parts.append("当前样本表与输入样本名匹配")
    return "；".join(parts)


__all__ = [
    "resolve_metadata_csv",
    "load_metadata_frame",
    "list_metadata_columns",
    "infer_color_type",
    "match_color_by_column",
    "resolve_color_labels",
    "normalize_sample_key",
    "sample_ids_from_feature_table",
    "infer_group_label",
    "ensure_aligned_metadata_csv",
    "collect_input_sample_ids",
    "ensure_metadata_from_inputs",
    "format_metadata_report_summary",
]
