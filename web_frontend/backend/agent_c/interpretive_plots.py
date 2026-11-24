"""用已有代谢组表画解释图。不新做统计，不编倍数变化方向。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from web_frontend.backend.paper_plot_helpers import GRADE_ORDER, grade_sort_key, group_color
from web_frontend.backend.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk

configure_matplotlib_cjk()

INTERPRETIVE_PLOT_TYPES = frozenset(
    {"feature_group_plot", "ordered_group_trend", "class_subset_bar"}
)

_ID_COLUMNS = {"compound", "feature", "feature_id", "metabolite", "name", "id"}


def _cjk(size: float | int | None = None, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def _save(fig, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(output_path, dpi=200, bbox_inches="tight", facecolor="white")
    if output_path.suffix.lower() == ".png":
        with plt.rc_context({"svg.fonttype": "none"}):
            fig.savefig(output_path.with_suffix(".svg"), bbox_inches="tight", facecolor="white")
    plt.close(fig)


def _read_feature_table(data_dir: Path) -> tuple[pd.DataFrame, str]:
    for name in (
        "differential_metabolites_abundance.csv",
        "heatmap_top_vip_matrix.csv",
        "volatile_differential_abundance.csv",
    ):
        path = data_dir / name
        if path.is_file():
            frame = pd.read_csv(path)
            return frame, name
    raise FileNotFoundError("缺少差异丰度表或 top VIP 矩阵")


def _split_id(frame: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    first = str(frame.columns[0])
    if first.lower() in _ID_COLUMNS or not pd.api.types.is_numeric_dtype(frame[first]):
        ident = frame[first].astype(str)
        values = frame.drop(columns=[first])
        return ident, values
    ident = pd.Series([str(i) for i in frame.index], index=frame.index)
    return ident, frame


def _numeric_columns(frame: pd.DataFrame) -> list[str]:
    skip = {c for c in frame.columns if str(c).lower() in {"vip", "class", "name", "pvalue", "padj", "fdr", "log2fc"}}
    cols = []
    for column in frame.columns:
        if column in skip:
            continue
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if numeric.notna().any():
            cols.append(str(column))
    return cols


def _ordered_columns(columns: list[str]) -> list[str] | None:
    known = [col for col in GRADE_ORDER if col in columns]
    if len(known) >= 2:
        return known
    tokens = []
    for col in columns:
        text = str(col)
        if len(text) >= 4 and text.upper().startswith("DY-") and text[3:].isdigit():
            tokens.append(text)
    if len(tokens) >= 2:
        return sorted(tokens, key=grade_sort_key)
    return None


def _metadata_groups(data_dir: Path) -> dict[str, str]:
    for candidate in (
        data_dir / "metadata.csv",
        data_dir.parent / "metadata.csv",
        data_dir.parent.parent / "metadata.csv",
    ):
        if not candidate.is_file():
            continue
        meta = pd.read_csv(candidate)
        if not {"Sample", "Group"} <= set(meta.columns):
            continue
        return {
            str(row.Sample).replace(".mzML", "").replace(".mzml", ""): str(row.Group)
            for row in meta.itertuples(index=False)
        }
    return {}


def _select_rows(ident: pd.Series, values: pd.DataFrame, data_dir: Path, top_n: int) -> pd.DataFrame:
    table = values.copy()
    table.insert(0, "feature", ident.to_numpy())
    vip_path = data_dir / "vip_scores.csv"
    if vip_path.is_file() and "VIP" not in table.columns:
        vip = pd.read_csv(vip_path)
        if {"Feature", "VIP"} <= set(vip.columns):
            vip = vip.copy()
            vip["Feature"] = vip["Feature"].astype(str)
            table = table.merge(vip[["Feature", "VIP"]], left_on="feature", right_on="Feature", how="left")
    if "VIP" in table.columns:
        table["_rank"] = pd.to_numeric(table["VIP"], errors="coerce")
        table = table.sort_values("_rank", ascending=False, na_position="last")
        rule = "按已有 VIP 从高到低取前若干行"
    else:
        table["_rank"] = np.arange(len(table))
        rule = "表里没有 VIP 列，按原表顺序取前若干行"
    table.attrs["selection_rule"] = rule
    return table.head(max(1, top_n))


def _sample_groups(columns: list[str], data_dir: Path) -> dict[str, list[str]] | None:
    mapping = _metadata_groups(data_dir)
    if not mapping:
        return None
    grouped: dict[str, list[str]] = {}
    for column in columns:
        key = str(column).replace(".mzML", "").replace(".mzml", "")
        group = mapping.get(key)
        if not group:
            return None
        grouped.setdefault(group, []).append(column)
    return grouped if len(grouped) >= 2 else None


def render_feature_group_plot(data_dir: Path, output_path: Path, plot_config: dict[str, Any]) -> None:
    """样本列按 metadata 画箱线；组别列只画表里的数值，不假装有重复。"""
    raw, source_name = _read_feature_table(data_dir)
    ident, values = _split_id(raw)
    columns = _numeric_columns(values)
    if len(columns) < 2:
        raise ValueError("分组图至少需要两个数值列")
    top_n = int(plot_config.get("display_top_n") or plot_config.get("top_n") or 6)
    chosen = _select_rows(ident, values[columns], data_dir, top_n)
    grouped = None if _ordered_columns(columns) else _sample_groups(columns, data_dir)
    palette = plot_config.get("palette") if isinstance(plot_config.get("palette"), dict) else {}
    if grouped:
        order = _ordered_columns(list(grouped)) or sorted(grouped, key=grade_sort_key)
        fig, axes = plt.subplots(1, len(chosen), figsize=(2.3 * len(chosen), 3.8), squeeze=False)
        for ax, (_, row) in zip(axes[0], chosen.iterrows()):
            data = [[float(v) for v in pd.to_numeric(row[grouped[group]], errors="coerce").dropna()] for group in order]
            box = ax.boxplot(data, patch_artist=True, widths=0.6)
            for patch, group in zip(box["boxes"], order):
                patch.set_facecolor(palette.get(group) or group_color(group, palette, order.index(group)))
            ax.set_xticks(range(1, len(order) + 1))
            ax.set_xticklabels(order, rotation=30, ha="right", fontproperties=_cjk(7))
            ax.set_title(str(row["feature"]), fontproperties=_cjk(8))
        note = "Boxes use sample columns grouped by metadata. No fold-change direction is assigned."
    else:
        show_cols = _ordered_columns(columns) or columns
        fig, ax = plt.subplots(figsize=(max(6.4, len(show_cols) * 0.45 + 2), 0.55 * len(chosen) + 1.8))
        y = np.arange(len(chosen))
        width = 0.8 / max(len(show_cols), 1)
        for index, column in enumerate(show_cols):
            offset = (index - (len(show_cols) - 1) / 2) * width
            color = palette.get(column) or group_color(column, palette, index)
            ax.barh(y + offset, pd.to_numeric(chosen[column], errors="coerce"), height=width * 0.9, color=color, label=column)
        ax.set_yticks(y)
        ax.set_yticklabels(chosen["feature"], fontproperties=_cjk(8))
        ax.set_xlabel("stored table value", fontproperties=_cjk(9))
        ax.legend(frameon=False, prop=_cjk(7), loc="lower right")
        note = "Columns are stored group values, not replicate boxes, and no fold change is invented."
        ax.text(0.0, -0.16, f"Source: {source_name}. {chosen.attrs.get('selection_rule')}. {note}", transform=ax.transAxes, fontproperties=_cjk(7), color="#555555")
        ax.set_title(plot_config.get("title") or "Features by group", fontproperties=_cjk(12, bold=True))
        _save(fig, output_path)
        return
    fig.suptitle(plot_config.get("title") or "Features by group", fontproperties=_cjk(12, bold=True))
    fig.text(0.01, 0.01, f"Source: {source_name}. {chosen.attrs.get('selection_rule')}. {note}", fontproperties=_cjk(7), color="#555555")
    _save(fig, output_path)


def render_ordered_group_trend(data_dir: Path, output_path: Path, plot_config: dict[str, Any]) -> None:
    """组别有顺序时画折线。没有顺序就拒绝，避免把无关组别连成趋势。"""
    raw, source_name = _read_feature_table(data_dir)
    ident, values = _split_id(raw)
    columns = _numeric_columns(values)
    ordered = _ordered_columns(columns)
    grouped = None if ordered else _sample_groups(columns, data_dir)
    if grouped:
        ordered = _ordered_columns(list(grouped))
    if not ordered:
        raise ValueError("组别没有可识别的顺序，不画趋势图")
    top_n = int(plot_config.get("display_top_n") or plot_config.get("top_n") or 6)
    chosen = _select_rows(ident, values[columns], data_dir, top_n)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    x = np.arange(len(ordered))
    for _, row in chosen.iterrows():
        if grouped:
            means, errors = [], []
            for group in ordered:
                series = pd.to_numeric(row[grouped[group]], errors="coerce").dropna()
                means.append(float(series.mean()) if len(series) else np.nan)
                errors.append(float(series.std(ddof=1)) if len(series) > 1 else 0.0)
            ax.errorbar(x, means, yerr=errors, marker="o", linewidth=1.2, capsize=3, label=str(row["feature"]))
            note = "Points are means of metadata groups; bars are the sample SD already in the table."
        else:
            y = [float(pd.to_numeric(row[col], errors="coerce")) for col in ordered]
            ax.plot(x, y, marker="o", linewidth=1.2, label=str(row["feature"]))
            note = "One stored value per group, so no within-group SD is drawn."
    ax.set_xticks(x)
    ax.set_xticklabels(ordered, rotation=30, ha="right", fontproperties=_cjk(8))
    ax.set_ylabel("stored table value", fontproperties=_cjk(9))
    ax.set_title(plot_config.get("title") or "Ordered group trend", fontproperties=_cjk(12, bold=True))
    ax.legend(frameon=False, prop=_cjk(7), loc="best")
    ax.text(
        0.0,
        -0.22,
        f"Source: {source_name}. {chosen.attrs.get('selection_rule')}. {note}",
        transform=ax.transAxes,
        fontproperties=_cjk(7),
        color="#555555",
    )
    _save(fig, output_path)


def render_class_subset_bar(data_dir: Path, output_path: Path, plot_config: dict[str, Any]) -> None:
    """化学分类计数。能按特征 ID 对上 VIP 或差异表时才取子集。"""
    class_path = data_dir / "chemical_class_distribution.csv"
    if not class_path.is_file():
        raise FileNotFoundError("缺少 chemical_class_distribution.csv")
    classes = pd.read_csv(class_path)
    id_col = next((c for c in classes.columns if str(c).lower() in _ID_COLUMNS | {"feature_id"}), None)
    class_col = next((c for c in classes.columns if str(c).lower() in {"class", "chemical_class", "category", "superclass"}), None)
    note = "class table has no feature id; counts are plotted as stored and were not restricted"
    if id_col and class_col:
        allowed = _subset_ids(data_dir, plot_config)
        if allowed:
            classes = classes[classes[id_col].astype(str).isin(allowed)]
            note = f"restricted to {len(allowed)} features from the VIP or differential table"
        counts = classes[class_col].astype(str).value_counts()
    elif class_col and "count" not in {str(c).lower() for c in classes.columns}:
        counts = classes[class_col].astype(str).value_counts()
    else:
        label = class_col or classes.columns[0]
        value = next((c for c in classes.columns if str(c).lower() == "count"), classes.columns[-1])
        counts = pd.Series(pd.to_numeric(classes[value], errors="coerce").to_numpy(), index=classes[label].astype(str))
    counts = counts.sort_values(ascending=True).tail(12)
    fig, ax = plt.subplots(figsize=(7.0, max(3.2, 0.38 * len(counts) + 1.2)))
    ax.barh(counts.index.astype(str), counts.to_numpy(dtype=float), color="#4C72B0")
    ax.set_xlabel("count", fontproperties=_cjk(9))
    ax.set_title(plot_config.get("title") or "Chemical class subset", fontproperties=_cjk(12, bold=True))
    ax.text(0.0, -0.12, note, transform=ax.transAxes, fontproperties=_cjk(7), color="#555555")
    _save(fig, output_path)


def _subset_ids(data_dir: Path, plot_config: dict[str, Any]) -> set[str]:
    threshold = plot_config.get("vip_threshold")
    vip_path = data_dir / "vip_scores.csv"
    if vip_path.is_file():
        vip = pd.read_csv(vip_path)
        if {"Feature", "VIP"} <= set(vip.columns):
            values = pd.to_numeric(vip["VIP"], errors="coerce")
            if threshold is not None:
                keep = vip.loc[values >= float(threshold), "Feature"]
            else:
                keep = vip.sort_values("VIP", ascending=False)["Feature"].head(50)
            return {str(v) for v in keep.tolist()}
    abundance = data_dir / "differential_metabolites_abundance.csv"
    if abundance.is_file():
        frame = pd.read_csv(abundance)
        return {str(v) for v in frame.iloc[:, 0].tolist()}
    return set()


def render_interpretive_plot(
    plot_type: str,
    data_dir: str | Path,
    output_path: str | Path,
    plot_config: dict[str, Any] | None = None,
) -> None:
    if plot_type not in INTERPRETIVE_PLOT_TYPES:
        raise ValueError(f"非解释图: {plot_type}")
    root = Path(data_dir)
    out = Path(output_path)
    cfg = plot_config or {}
    dispatch = {
        "feature_group_plot": render_feature_group_plot,
        "ordered_group_trend": render_ordered_group_trend,
        "class_subset_bar": render_class_subset_bar,
    }
    dispatch[plot_type](root, out, cfg)
