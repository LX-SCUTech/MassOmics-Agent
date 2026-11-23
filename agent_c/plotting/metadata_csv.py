"""metadata.csv 解析：着色列、样本对齐。不依赖网页会话或全局 inputspace。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

_COLOR_BY_ALIASES: dict[str, tuple[str, ...]] = {
    "group": ("group", "分组", "组别", "class", "类别", "treatment", "处理"),
    "time": ("time", "timepoint", "time_point", "day", "days", "时间", "时点", "时间点"),
    "batch": ("batch", "批次", "run", "plate"),
    "cluster": ("cluster", "聚类", "kmeans"),
    "sample": ("sample", "样本"),
}

_SAMPLE_EXT_RE = re.compile(r"\.(mzml|mzXML|mzxml|raw|mgf|MSP|msp|csv|tsv|txt)$", re.IGNORECASE)


def resolve_metadata_csv(upload_dir: str | Path) -> str:
    """``upload_dir`` 可以是文件本身，或含 ``metadata.csv`` 的目录。"""
    path = Path(upload_dir).expanduser()
    if path.is_file():
        return str(path.resolve())
    if not path.exists():
        raise FileNotFoundError(f"metadata 路径不存在：{path}")
    for cand in (path / "metadata.csv", path.parent / "metadata.csv"):
        if cand.is_file():
            return str(cand.resolve())
    raise FileNotFoundError(
        f"未找到 metadata.csv。请在结果目录或数据目录放置 Sample,Group 列：{path}"
    )


def load_metadata_frame(metadata_csv: str | Path) -> pd.DataFrame:
    path = Path(metadata_csv)
    if not path.is_file():
        raise FileNotFoundError(f"metadata 不存在：{path}")
    frame = pd.read_csv(path)
    if "Sample" not in frame.columns:
        raise ValueError("metadata.csv 需包含 Sample 列")
    return frame


def list_metadata_columns(metadata_csv: str | Path) -> list[dict[str, Any]]:
    frame = load_metadata_frame(metadata_csv)
    columns: list[dict[str, Any]] = []
    for name in frame.columns:
        if str(name) == "Sample":
            continue
        series = frame[name]
        columns.append(
            {
                "name": str(name),
                "color_type": infer_color_type(series),
                "n_unique": int(series.nunique(dropna=True)),
            }
        )
    return columns


def infer_color_type(series: pd.Series) -> str:
    cleaned = series.dropna()
    if cleaned.empty:
        return "nominal"
    nunique = int(cleaned.nunique())
    if pd.api.types.is_bool_dtype(cleaned):
        return "nominal"
    if pd.api.types.is_numeric_dtype(cleaned):
        if nunique <= 12 and set(cleaned.astype(float)) <= set(range(-50, 51)):
            return "nominal"
        return "quantitative"
    if nunique > max(20, int(len(cleaned) * 0.6)):
        try:
            numeric = pd.to_numeric(cleaned, errors="coerce")
            if numeric.notna().mean() >= 0.8:
                return "quantitative"
        except Exception:
            pass
    return "nominal"


def match_color_by_column(
    requested: str | None,
    metadata_csv: str | Path | None = None,
    *,
    default: str = "Group",
    columns: list[str] | None = None,
    fallback: bool = True,
) -> str | None:
    if columns is None:
        if metadata_csv is None or (isinstance(metadata_csv, str) and not str(metadata_csv).strip()):
            if not (requested and str(requested).strip()):
                return default if fallback else None
            return str(requested).strip()
        frame = load_metadata_frame(metadata_csv)
        columns = [str(c) for c in frame.columns if str(c) != "Sample"]
    else:
        columns = [str(c) for c in columns if str(c) != "Sample"]

    if not columns:
        return default if fallback else None

    if not requested or not str(requested).strip():
        if default in columns:
            return default
        if "Group" in columns:
            return "Group"
        return columns[0] if fallback else None

    req = str(requested).strip()
    for col in columns:
        if col == req:
            return col
    lower_map = {c.lower(): c for c in columns}
    if req.lower() in lower_map:
        return lower_map[req.lower()]

    req_lower = req.lower()
    for _canon, aliases in _COLOR_BY_ALIASES.items():
        if req_lower in aliases or any(a in req_lower for a in aliases):
            for alias in aliases:
                for col in columns:
                    if alias.lower() == col.lower() or alias.lower() in col.lower():
                        return col

    for col in columns:
        if req_lower in col.lower() or col.lower() in req_lower:
            return col

    if not fallback:
        return None
    if default in columns:
        return default
    return columns[0]


def resolve_color_labels(
    sample_ids: list[str],
    metadata_csv: str | Path,
    *,
    color_by: str | None = "Group",
) -> tuple[list[Any], str, str]:
    frame = load_metadata_frame(metadata_csv)
    column = match_color_by_column(color_by, metadata_csv)
    if not column or column not in frame.columns:
        raise ValueError(f"metadata 中不存在着色列：{color_by}")

    series = frame.set_index(frame["Sample"].astype(str))[column]
    color_type = infer_color_type(series)
    values: list[Any] = []
    for sample in sample_ids:
        key = str(sample)
        if key not in series.index:
            stem = _SAMPLE_EXT_RE.sub("", key)
            if stem in series.index:
                key = stem
            else:
                values.append("Unknown" if color_type == "nominal" else float("nan"))
                continue
        raw = series.loc[key]
        if isinstance(raw, pd.Series):
            raw = raw.iloc[0]
        if pd.isna(raw):
            values.append("Unknown" if color_type == "nominal" else float("nan"))
        elif color_type == "quantitative":
            try:
                values.append(float(raw))
            except (TypeError, ValueError):
                values.append(float("nan"))
        else:
            values.append(str(raw))
    return values, column, color_type
