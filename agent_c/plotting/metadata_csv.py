"""metadata.csv 解析：着色列、样本对齐。不依赖网页会话或全局 inputspace。"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pandas as pd

_COLOR_BY_ALIASES: dict[str, tuple[str, ...]] = {
    "group": ("group", "分组", "组别", "class", "类别", "category", "treatment", "处理"),
    "time": ("time", "timepoint", "time_point", "day", "days", "时间", "时点", "时间点"),
    "batch": ("batch", "批次", "run", "plate"),
    "cluster": ("cluster", "聚类", "kmeans"),
    "sample": ("sample", "样本"),
}

_SAMPLE_EXT_RE = re.compile(r"\.(mzml|mzxml|raw|mgf|msp|csv|tsv|txt)$", re.IGNORECASE)


def resolve_metadata_csv(upload_dir: str | Path) -> str:
    """``upload_dir`` 可以是文件本身，或含 ``metadata.csv`` 的目录。"""
    if not upload_dir or not str(upload_dir).strip():
        raise FileNotFoundError("未指定样本表位置")
    path = Path(upload_dir).expanduser()
    if path.is_file():
        return str(path.resolve())
    if not path.exists():
        raise FileNotFoundError(f"metadata 路径不存在：{path}")
    cand = path / "metadata.csv"
    if cand.is_file() and not cand.is_symlink():
        return str(cand.resolve())
    raise FileNotFoundError(
        f"未找到 metadata.csv。请在结果目录或数据目录放置 Sample,Group 列：{path}"
    )


def load_metadata_frame(metadata_csv: str | Path) -> pd.DataFrame:
    from src.metadata_roles import read_sample_sheet, resolve_metadata_roles

    frame, _ = read_sample_sheet(metadata_csv)
    _, sample_column, _ = resolve_metadata_roles(frame)
    frame = frame.rename(columns={sample_column: "Sample"})
    frame["Sample"] = frame["Sample"].str.strip()
    return frame.replace(r"^\s*$", pd.NA, regex=True)


def normalize_sample_key(name: str, *, for_plot: bool = False) -> str:
    """网页确认记录沿用原有样本键，扩展匹配只用于绘图对齐。"""
    text = str(name).strip()
    if not for_plot:
        return _SAMPLE_EXT_RE.sub("", Path(text).name).lower()
    stem = Path(text.replace("\\", "/")).name
    if _SAMPLE_EXT_RE.search(stem):
        return _SAMPLE_EXT_RE.sub("", stem).casefold()
    return re.sub(r"\.(wiff|cdf|nc|d|mzml\.gz|mzxml\.gz)$", "", stem, flags=re.IGNORECASE).casefold()


def align_metadata(frame: pd.DataFrame, sample_ids: list[str]) -> pd.DataFrame:
    """先按原名匹配，去掉路径和后缀后仍须一一对应。"""
    rows = frame.set_index("Sample")
    if not rows.index.is_unique:
        raise ValueError("metadata 样本名重复")
    aliases: dict[str, list[str]] = {}
    for name in rows.index:
        aliases.setdefault(normalize_sample_key(name, for_plot=True), []).append(name)
    matched = []
    for sample in sample_ids:
        name = str(sample).strip()
        if name not in rows.index:
            candidates = aliases.get(normalize_sample_key(name, for_plot=True), [])
            if len(candidates) != 1:
                raise ValueError(f"样本 {sample} 在 metadata 中无法唯一匹配")
            name = candidates[0]
        matched.append(name)
    if len(set(matched)) != len(matched):
        raise ValueError("多个得分样本对应同一行 metadata，请核对样本名")
    return rows.loc[matched]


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
    labels = series.dropna().astype(str).str.strip()
    categorical = (*_COLOR_BY_ALIASES["group"], *_COLOR_BY_ALIASES["batch"],
                   *_COLOR_BY_ALIASES["cluster"], "role", "sampletype", "sample_type",
                   "originalgroup", "analysisgroup")
    name = str(series.name).casefold()
    if labels.empty or name in categorical or name.endswith(("id", "编号", "_code")):
        return "nominal"
    if labels.str.match(r"^[+-]?0\d").any():
        return "nominal"
    numbers = pd.to_numeric(labels, errors="coerce")
    if numbers.isna().any() or not numbers.map(math.isfinite).all() or numbers.nunique() != labels.nunique():
        return "nominal"
    if numbers.nunique() <= 12 and set(numbers) <= set(range(-50, 51)):
        return "nominal"
    return "quantitative"


def match_color_by_column(
    requested: str | None,
    metadata_csv: str | Path | None = None,
    *,
    default: str = "Group",
    columns: list[str] | None = None,
    fallback: bool = True,
) -> str | None:
    if columns is None:
        if not metadata_csv:
            return None
        frame = load_metadata_frame(metadata_csv)
        columns = [str(c) for c in frame.columns if str(c) != "Sample"]
    else:
        columns = [str(c) for c in columns if str(c) != "Sample"]

    req = str(requested or "").strip()
    if not req:
        return default if fallback and default in columns else None
    if req in columns:
        return req if columns.count(req) == 1 else None
    matches = [c for c in columns if c.casefold() == req.casefold()]
    if not matches:
        aliases = next((values for values in _COLOR_BY_ALIASES.values()
                        if req.casefold() in values), ())
        matches = [c for c in columns if c.casefold() in aliases]
    return matches[0] if len(matches) == 1 else None


def resolve_color_labels(
    sample_ids: list[str],
    metadata_csv: str | Path | None,
    *,
    color_by: str | None = "Group",
) -> tuple[list[Any], str, str]:
    return color_labels_from_frame(load_metadata_frame(metadata_csv) if metadata_csv else None, sample_ids, color_by)


def color_labels_from_frame(frame: pd.DataFrame | None, sample_ids: list[str], color_by: str | None):
    if frame is None:
        raise ValueError(f"得分表未提供 {color_by}，请指定当前样本表")
    column = match_color_by_column(color_by, columns=list(frame.columns), fallback=False)
    if not column or column not in frame.columns:
        raise ValueError(f"无法唯一确定着色列 {color_by}，请指定列名：" +
                         "、".join(c for c in frame.columns if c != "Sample"))

    series = align_metadata(frame, sample_ids)[column]
    if series.isna().any() or series.str.strip().str.casefold().eq("unknown").any():
        raise ValueError(f"样本表 {column} 存在缺失或未确认的标签")
    color_type = infer_color_type(frame[column])
    values = series.astype(float) if color_type == "quantitative" else series
    return values.tolist(), column, color_type
