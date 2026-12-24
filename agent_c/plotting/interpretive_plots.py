"""用已有代谢组表画解释图。不新做统计，不编倍数变化方向。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from agent_c.plotting.ordered_groups import GRADE_ORDER, grade_sort_key, group_color
from agent_c.plotting.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk

configure_matplotlib_cjk()

INTERPRETIVE_PLOT_TYPES = frozenset(
    {"feature_group_plot", "ordered_group_trend", "class_subset_bar"}
)

_ID_COLUMNS = {"compound", "feature", "feature_id", "metabolite", "name", "id"}
_DEFAULT_FEATURE_TABLES = (
    "differential_metabolites_abundance.csv",
    "heatmap_top_vip_matrix.csv",
    "volatile_differential_abundance.csv",
)
_NON_SAMPLE_COLUMNS = frozenset({
    "vip", "class", "name", "pvalue", "padj", "fdr", "log2fc",
    "mz", "m/z", "mzmin", "mzmax", "precursor_mz",
    "rt", "rt_med", "rt_min", "rt_max", "rt_mean", "rt_median",
    "rt_minutes", "rt_seconds", "retention_time",
    "fold_change", "fc", "p_value", "p.value", "qvalue", "q_value",
    "p_adj", "p.adj", "significant", "rank", "score", "intensity",
    "mean", "sd", "std", "cv", "rsd", "n", "count", "degree",
    "id", "feature_id", "feature",
})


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


def _read_feature_table(data_dir: Path, plot_config: dict[str, Any] | None = None) -> tuple[pd.DataFrame, str]:
    cfg = plot_config or {}
    explicit = cfg.get("source_file") or cfg.get("source_table")
    if explicit is not None and str(explicit).strip():
        name = str(explicit).strip()
        if Path(name).name != name or name in {".", ".."}:
            raise ValueError(f"非法的 source_file 路径：{name}")
        path = data_dir / name
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(f"找不到指定数据表：{name}")
        return pd.read_csv(path), name
    found = [
        name for name in _DEFAULT_FEATURE_TABLES
        if (data_dir / name).is_file() and not (data_dir / name).is_symlink()
    ]
    if not found:
        raise FileNotFoundError("缺少差异丰度表或 top VIP 矩阵")
    if len(found) > 1:
        raise ValueError("目录中存在多张丰度或 VIP 矩阵，请通过 source_file 明确指定数据表：" + ", ".join(found))
    name = found[0]
    return pd.read_csv(data_dir / name), name


def _split_id(frame: pd.DataFrame) -> tuple[pd.Series, pd.DataFrame]:
    first = str(frame.columns[0])
    if first.lower() in _ID_COLUMNS or not pd.api.types.is_numeric_dtype(frame[first]):
        ident = frame[first].astype(str)
        values = frame.drop(columns=[first])
        return ident, values
    ident = pd.Series([str(i) for i in frame.index], index=frame.index)
    return ident, frame


def _numeric_columns(frame: pd.DataFrame) -> list[str]:
    cols = []
    for column in frame.columns:
        if str(column).strip().lower() in _NON_SAMPLE_COLUMNS:
            continue
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if np.isfinite(numeric.dropna().to_numpy(dtype=float)).any():
            cols.append(str(column))
    return cols


def _is_dy_label(label: str) -> bool:
    text = str(label)
    return len(text) >= 4 and text.upper().startswith("DY-") and text[3:].isdigit()


def _ordered_columns(columns: list[str]) -> list[str] | None:
    known = [col for col in GRADE_ORDER if col in columns]
    if len(known) >= 2 and set(known) == set(columns):
        return known
    tokens = [str(col) for col in columns if _is_dy_label(col)]
    if len(tokens) >= 2 and set(tokens) == set(columns):
        return sorted(tokens, key=lambda label: int(label[3:]))
    return None


def _unknown_order_labels(columns: list[str]) -> list[str]:
    known_grade = [col for col in columns if col in GRADE_ORDER]
    known_dy = [col for col in columns if _is_dy_label(col)]
    if known_grade:
        return [str(col) for col in columns if col not in GRADE_ORDER]
    if known_dy:
        return [str(col) for col in columns if not _is_dy_label(col)]
    return []


def _metadata_groups(data_dir: Path, metadata_csv: str | Path | None = None) -> dict[str, str]:
    from agent_c.plotting.metadata_csv import load_metadata_frame, normalize_sample_key

    candidate = Path(metadata_csv) if metadata_csv else data_dir / "metadata.csv"
    if not candidate.is_file():
        return {}
    meta = load_metadata_frame(candidate)
    col_map = {str(col).strip().lower(): col for col in meta.columns}
    sample_col = col_map.get("sample")
    group_col = col_map.get("group")
    if sample_col is None or group_col is None:
        return {}
    return {
        normalize_sample_key(s, for_plot=True): str(g)
        for s, g in zip(meta[sample_col], meta[group_col])
    }


def _select_rows(
    ident: pd.Series,
    values: pd.DataFrame,
    data_dir: Path,
    top_n: int,
    *,
    plot_columns: list[str] | None = None,
) -> pd.DataFrame:
    cols = list(plot_columns) if plot_columns is not None else list(values.columns)
    table = values[cols].copy()
    table.insert(0, "feature", ident.to_numpy())
    vip_col = next((c for c in values.columns if str(c).strip().lower() == "vip"), None)
    if vip_col is not None:
        table["VIP"] = values[vip_col].to_numpy()
    else:
        vip_path = data_dir / "vip_scores.csv"
        if vip_path.is_file():
            vip = pd.read_csv(vip_path, dtype={"Feature": str})
            if {"Feature", "VIP"} <= set(vip.columns):
                vip = vip.copy()
                vip["Feature"] = vip["Feature"].astype(str)
                table = table.merge(vip[["Feature", "VIP"]], left_on="feature", right_on="Feature", how="left")
    if "VIP" in table.columns:
        table["_rank"] = pd.to_numeric(table["VIP"], errors="coerce")
        table = table.dropna(subset=["_rank"]).sort_values("_rank", ascending=False, kind="stable")
        if table.empty:
            raise ValueError("VIP 排名与丰度表没有匹配的特征")
        rule = "按已有 VIP 从高到低取前若干行"
    else:
        table["_rank"] = np.arange(len(table))
        rule = "表里没有 VIP 列，按原表顺序取前若干行"
    table.attrs["selection_rule"] = rule
    return table.head(max(1, top_n))


def _sample_groups(columns: list[str], data_dir: Path, metadata_csv=None) -> dict[str, list[str]] | None:
    from agent_c.plotting.metadata_csv import normalize_sample_key
    mapping = _metadata_groups(data_dir, metadata_csv)
    if not mapping:
        return None
    grouped: dict[str, list[str]] = {}
    matched = 0
    unmatched: list[str] = []
    for column in columns:
        key = normalize_sample_key(column, for_plot=True)
        group = mapping.get(key)
        if not group:
            unmatched.append(str(column))
            continue
        matched += 1
        grouped.setdefault(group, []).append(column)
    if matched and unmatched:
        raise ValueError("以下数值列无法在 metadata 中匹配样本分组：" + ", ".join(unmatched[:8]))
    if not matched:
        return None
    if len(grouped) < 2:
        raise ValueError("metadata 匹配到的有效分组少于 2 组")
    return grouped


def render_feature_group_plot(data_dir: Path, output_path: Path, plot_config: dict[str, Any], metadata_csv=None) -> None:
    """样本列按 metadata 画箱线；组别列只画表里的数值，不假装有重复。"""
    meta_path = metadata_csv or plot_config.get("metadata_csv")
    raw, source_name = _read_feature_table(data_dir, plot_config)
    ident, values = _split_id(raw)
    columns = _numeric_columns(values)
    if len(columns) < 2:
        raise ValueError("分组图至少需要两个数值列")
    top_n = _positive_top_n(plot_config)
    chosen = _select_rows(ident, values, data_dir, top_n, plot_columns=columns)
    grouped = None if _ordered_columns(columns) else _sample_groups(columns, data_dir, meta_path)
    palette = plot_config.get("palette") if isinstance(plot_config.get("palette"), dict) else {}
    if grouped:
        order = _ordered_columns(list(grouped)) or sorted(grouped, key=lambda g: (grade_sort_key(g), str(g)))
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
    fig.suptitle(plot_config.get("title") or "Features by group", fontproperties=_cjk((plot_config.get("font_size") or {}).get("title",12), bold=True))
    fig.text(0.01, 0.01, f"Source: {source_name}. {chosen.attrs.get('selection_rule')}. {note}", fontproperties=_cjk(7), color="#555555")
    _save(fig, output_path)


def render_ordered_group_trend(data_dir: Path, output_path: Path, plot_config: dict[str, Any], metadata_csv=None) -> None:
    """组别有顺序时画折线。没有顺序就拒绝，避免把无关组别连成趋势。"""
    meta_path = metadata_csv or plot_config.get("metadata_csv")
    raw, source_name = _read_feature_table(data_dir, plot_config)
    ident, values = _split_id(raw)
    columns = _numeric_columns(values)
    ordered = _ordered_columns(columns)
    grouped = None if ordered else _sample_groups(columns, data_dir, meta_path)
    if grouped:
        ordered = _ordered_columns(list(grouped))
    if not ordered:
        labels_to_check = list(grouped) if grouped else columns
        unknown = _unknown_order_labels(labels_to_check)
        if unknown:
            raise ValueError("存在无法确定顺序的组别（" + ", ".join(unknown) + "），不画趋势图")
        raise ValueError("组别没有可识别的顺序，不画趋势图")
    top_n = _positive_top_n(plot_config)
    chosen = _select_rows(ident, values, data_dir, top_n, plot_columns=columns)
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    x = np.arange(len(ordered))
    for _, row in chosen.iterrows():
        if grouped:
            means, errors = [], []
            for group in ordered:
                series = pd.to_numeric(row[grouped[group]], errors="coerce").dropna()
                means.append(float(series.mean()) if len(series) else np.nan)
                errors.append(float(series.std(ddof=1)) if len(series) > 1 else np.nan)
            ax.errorbar(x, means, yerr=errors, marker="o", linewidth=1.2, capsize=3, label=str(row["feature"]))
            note = "Points are means of metadata groups; error bars are sample SD (ddof=1) computed from the sample columns."
        else:
            y = [float(pd.to_numeric(row[col], errors="coerce")) for col in ordered]
            ax.plot(x, y, marker="o", linewidth=1.2, label=str(row["feature"]))
            note = "One stored value per group, so no within-group SD is drawn."
    ax.set_xticks(x)
    ax.set_xticklabels(ordered, rotation=30, ha="right", fontproperties=_cjk(8))
    ax.set_ylabel("stored table value", fontproperties=_cjk(9))
    ax.set_title(plot_config.get("title") or "Ordered group trend", fontproperties=_cjk((plot_config.get("font_size") or {}).get("title",12), bold=True))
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
    classes = pd.read_csv(class_path, dtype=str)
    id_col = next((c for c in classes.columns if str(c).lower() in _ID_COLUMNS | {"feature_id"}), None)
    class_col = next((c for c in classes.columns if str(c).lower() in {"class", "chemical_class", "chemical_category", "category", "superclass"}), None)
    note = "class table has no feature id; counts are plotted as stored and were not restricted"
    if id_col and class_col:
        allowed = _subset_ids(data_dir, plot_config)
        if not allowed and any((data_dir / name).is_file() for name in ("vip_scores.csv", "differential_metabolites_abundance.csv")):
            raise ValueError("没有可匹配的子集编号")
        if allowed:
            n_candidates = len(allowed)
            classes = classes[classes[id_col].astype(str).isin(allowed)]
            n_matched = int(classes[id_col].astype(str).nunique())
            note = f"candidate subset: {n_candidates} features; matched in class table: {n_matched} features ({len(classes)} rows)"
        counts = classes[class_col].dropna().astype(str).value_counts()
    elif class_col and "count" not in {str(c).lower() for c in classes.columns}:
        counts = classes[class_col].dropna().astype(str).value_counts()
    else:
        label = class_col or classes.columns[0]
        value = next((c for c in classes.columns if str(c).lower() == "count"), classes.columns[-1])
        counts = pd.Series(pd.to_numeric(classes[value], errors="coerce").to_numpy(), index=classes[label].astype(str))
    counts = counts.dropna()
    if counts.empty:
        raise ValueError("所选特征没有匹配的化学类别")
    counts = counts.sort_values(ascending=True).tail(12)
    fig, ax = plt.subplots(figsize=(7.0, max(3.2, 0.38 * len(counts) + 1.2)))
    ax.barh(counts.index.astype(str), counts.to_numpy(dtype=float), color="#4C72B0")
    ax.set_xlabel("count", fontproperties=_cjk(9))
    ax.set_title(plot_config.get("title") or "Chemical class subset", fontproperties=_cjk((plot_config.get("font_size") or {}).get("title",12), bold=True))
    ax.text(0.0, -0.12, note, transform=ax.transAxes, fontproperties=_cjk(7), color="#555555")
    _save(fig, output_path)


def _subset_ids(data_dir: Path, plot_config: dict[str, Any]) -> set[str]:
    vip_path = data_dir / "vip_scores.csv"
    if vip_path.is_file():
        vip = pd.read_csv(vip_path, dtype={"Feature": str})
        if {"Feature", "VIP"} <= set(vip.columns):
            values = pd.to_numeric(vip["VIP"], errors="coerce")
            limit = _positive_top_n(plot_config, default=50)
            keep = vip.loc[values.dropna().sort_values(ascending=False, kind="stable").head(limit).index, "Feature"]
            return {str(v) for v in keep.tolist()}
    abundance = data_dir / "differential_metabolites_abundance.csv"
    if abundance.is_file():
        frame = pd.read_csv(abundance)
        return {str(v) for v in frame.iloc[:, 0].tolist()}
    return set()


def _positive_top_n(config: dict[str, Any], *, default: int = 6) -> int:
    value = config.get("display_top_n")
    if value is None:
        value = config.get("top_n")
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value <= 0:
        raise ValueError("display_top_n 必须是严格正整数")
    return int(value)


def render_interpretive_plot(
    plot_type: str,
    data_dir: str | Path,
    output_path: str | Path,
    plot_config: dict[str, Any] | None = None,
    *, metadata_csv: str | Path | None = None,
) -> None:
    if plot_type not in INTERPRETIVE_PLOT_TYPES:
        raise ValueError(f"非解释图: {plot_type}")
    root = Path(data_dir)
    out = Path(output_path)
    cfg = plot_config or {}
    dispatch = {
        "feature_group_plot": lambda root, out, cfg: render_feature_group_plot(root, out, cfg, metadata_csv),
        "ordered_group_trend": lambda root, out, cfg: render_ordered_group_trend(root, out, cfg, metadata_csv),
        "class_subset_bar": render_class_subset_bar,
    }
    dispatch[plot_type](root, out, cfg)
