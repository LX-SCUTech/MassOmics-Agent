"""ggplot-style PCA / PLS-DA score plot.

The layout follows a common ``ggplot2`` score panel: no grid, a black panel
frame, per-group 95% covariance/chi-square ellipses, coloured points, sample
names and a right-hand legend.  "ggplot style" names the *look*; the ellipse
definition is stated explicitly and is not claimed to be identical to
``stat_ellipse``'s bivariate-t default.

Point size comes from metadata only when the caller names a column
(``size_by``); otherwise every point keeps the fixed default size.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Ellipse  # noqa: E402

from agent_c.plotting.paper_plot_helpers import (  # noqa: E402
    DEFAULT_ELLIPSE_LEVEL,
    confidence_ellipse_params,
    ellipse_axis_bounds,
    ellipse_enabled,
    is_qc_label,
    save_figure_png_svg,
    show_grid_enabled,
)
from agent_c.plotting.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk  # noqa: E402
from agent_c.plotting.plot_theme import semantic_color_map  # noqa: E402

configure_matplotlib_cjk()

GGPLOT_STYLE = "ggplot"
GGPLOT_FIGSIZE = (6.4, 5.6)
_SAMPLE_EXT_RE = re.compile(r"\.(mzml|mzxml|raw|wiff)$", re.IGNORECASE)

_DEFAULT_TITLES = {
    "",
    "pca",
    "pca plot",
    "pca score plot",
    "pca scores plot",
    "pls-da",
    "plsda",
    "pls-da score plot",
    "pls-da scores plot",
    "plsda score plot",
    "plsda scores plot",
    "主成分分析（pca）得分图",
    "主成分分析(pca)得分图",
    "偏最小二乘判别分析（pls-da）得分图",
    "偏最小二乘判别分析(pls-da)得分图",
    "m1 (pca-x)",
    "m1 (pls-da)",
    "figure",
}


def _font(size: float, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def ggplot_title(plot_config: dict[str, Any], plot_type: str) -> str:
    """Left-aligned title; generic/default titles are replaced, user titles kept."""
    title = str(plot_config.get("title") or "").strip()
    if title.casefold() in _DEFAULT_TITLES or re.fullmatch(r"(figure|fig|图)\s*\d+", title, re.I):
        return "PLS-DA plot" if plot_type == "plsda" else "PCA plot"
    return title


def ggplot_axis_name(index: int, plot_type: str) -> str:
    if plot_type == "plsda":
        return f"t[{index + 1}]"
    return f"PC{index + 1}"


def ggplot_group_ellipse_bounds(
    xs: np.ndarray,
    ys: np.ndarray,
    groups: list[str],
    *,
    level: float = DEFAULT_ELLIPSE_LEVEL,
) -> list[tuple[float, float, float, float]]:
    """Bounding ranges of the per-group ellipses actually drawable.

    QC/Blank/Pool groups and groups with fewer than three points are skipped,
    and a degenerate (collinear) group is skipped rather than widened.
    """
    bounds: list[tuple[float, float, float, float]] = []
    ordered = list(dict.fromkeys(str(g) for g in groups))
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    for group in ordered:
        if is_qc_label(group):
            continue
        mask = np.array([str(g) == group for g in groups])
        if int(mask.sum()) < 3:
            continue
        params = confidence_ellipse_params(x[mask], y[mask], level=level)
        if params is None:
            continue
        cx, cy, width, height, angle = params
        bounds.append(ellipse_axis_bounds(cx, cy, width, height, angle))
    return bounds


def padded_axis_limits(
    lo: float,
    hi: float,
    *,
    pad_lo: float,
    pad_hi: float,
    cfg_lo: Any = None,
    cfg_hi: Any = None,
) -> tuple[float, float]:
    """Pad the data range first, then let explicit limits widen it (never clip)."""
    span = max(float(hi) - float(lo), 1e-6)
    left = float(lo) - pad_lo * span
    right = float(hi) + pad_hi * span
    if cfg_lo is not None:
        left = min(left, float(cfg_lo))
    if cfg_hi is not None:
        right = max(right, float(cfg_hi))
    return left, right


def _normalize_sample_key(name: Any) -> str:
    stem = Path(str(name).strip()).name
    return _SAMPLE_EXT_RE.sub("", stem).casefold()


def _read_metadata_frame(path: str | Path):
    import pandas as pd

    frame = pd.read_csv(path)
    if "Sample" not in frame.columns:
        raise ValueError("metadata.csv 缺少 Sample 列，无法按 size_by 映射点大小")
    return frame


def _size_breaks(lo: float, hi: float) -> list[float]:
    raw = np.linspace(lo, hi, 3)
    span = hi - lo
    if span >= 2:
        rounded = np.unique(np.round(raw).astype(int))
        if rounded.size >= 2:
            raw = rounded.astype(float)
    return [float(v) for v in raw]


def _point_area(value: float, lo: float, hi: float) -> float:
    """Scatter area for a size value; the legend marker diameter matches it."""
    span = max(hi - lo, 1e-9)
    t = 0.5 if not math.isfinite(value) else min(1.0, max(0.0, (value - lo) / span))
    diameter = 6.0 + t * 8.0
    return diameter * diameter


def _format_size_break(value: float) -> str:
    if abs(value - round(value)) < 1e-6:
        return str(int(round(value)))
    return f"{value:.3g}"


def resolve_ggplot_point_sizes(
    sample_names: list[str],
    metadata_csv: str | Path | None,
    plot_config: dict[str, Any] | None,
) -> tuple[np.ndarray, str, list[float]] | None:
    """Map an explicitly chosen metadata column to point sizes.

    ``None`` means "keep the fixed default size".  A numeric metadata column is
    never selected automatically (age, batch, run order are not point sizes),
    and an explicit ``size_by`` that cannot be honoured raises instead of
    silently falling back to a size that is not what the user asked for.
    """
    import pandas as pd

    cfg = plot_config if isinstance(plot_config, dict) else {}
    requested = cfg.get("size_by")
    if requested is None:
        return None
    if not isinstance(requested, str):
        raise ValueError("size_by must be a metadata column name")
    column = requested.strip()
    if not column:
        return None
    if metadata_csv is None or not Path(metadata_csv).is_file():
        raise ValueError(f"size_by={column!r} 需要 metadata.csv，但当前没有可读的 metadata 文件")
    frame = _read_metadata_frame(metadata_csv)
    match = next(
        (col for col in frame.columns if str(col).casefold() == column.casefold() and str(col) != "Sample"),
        None,
    )
    if match is None:
        raise ValueError(f"size_by={column!r} 不在 metadata 列中，无法映射点大小")
    series = pd.to_numeric(frame[match], errors="coerce")
    if float(series.notna().mean()) < 0.8 or int(series.nunique(dropna=True)) < 2:
        raise ValueError(f"size_by={column!r} 的数值缺失过多或没有差异，无法映射点大小")
    by_key: dict[str, float] = {}
    for sample, value in zip(frame["Sample"].astype(str), series):
        if pd.notna(value):
            by_key[_normalize_sample_key(sample)] = float(value)
    values = np.array(
        [by_key.get(_normalize_sample_key(name), np.nan) for name in sample_names],
        dtype=float,
    )
    finite = values[np.isfinite(values)]
    if finite.size < 2 or float(np.nanmax(finite)) <= float(np.nanmin(finite)):
        raise ValueError(f"size_by={column!r} 在已绘制样本上没有可用的数值范围")
    lo, hi = float(np.nanmin(finite)), float(np.nanmax(finite))
    return values, str(match), _size_breaks(lo, hi)


def render_ggplot_score_png(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
    plot_type: str,
    ratios: list[Any] | None = None,
    legend_title: str = "Group",
    quantitative: bool = False,
    metadata_csv: str | Path | None = None,
    write_svg: bool = True,
    svg_path: str | Path | None = None,
) -> Path:
    """Render one ggplot-style score figure (PNG + optional same-source SVG)."""
    del axis_names, ratios  # ggplot style keeps explained variance off the axes
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    comps = plot_config.get("components") or [1, 2]
    ncol = scores.shape[1]
    x_idx = min(max(0, int(comps[0]) - 1), ncol - 1)
    y_idx = min(max(0, int(comps[1]) - 1), ncol - 1)
    if x_idx == y_idx and ncol >= 2:
        y_idx = 1 if x_idx != 1 else 0
    xs = np.asarray(scores[:, x_idx], dtype=float)
    ys = np.asarray(scores[:, y_idx], dtype=float)
    names = [_SAMPLE_EXT_RE.sub("", str(s)) for s in sample_names]
    groups = [str(g) for g in groups]
    palette = plot_config.get("palette") or {}
    fs = plot_config.get("font_size") or {}
    axes_cfg = plot_config.get("axes") or {}
    show_labels = bool(plot_config.get("show_sample_labels", True))
    draw_ellipse = ellipse_enabled(plot_config) and not quantitative

    fig, ax = plt.subplots(figsize=GGPLOT_FIGSIZE, facecolor="white")
    ax.set_facecolor("white")
    if show_grid_enabled(plot_config, default=False):
        ax.grid(True, color="#e5e5e5", linewidth=0.6)
        ax.set_axisbelow(True)
    else:
        ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color("#111111")
        spine.set_linewidth(1.0)

    ordered = list(dict.fromkeys(groups))
    colors = semantic_color_map(ordered, palette=palette)
    size_spec = None if quantitative else resolve_ggplot_point_sizes(names, metadata_csv, plot_config)
    size_values = size_title = size_breaks = None
    if size_spec is not None:
        size_values, size_title, size_breaks = size_spec
        finite_sizes = size_values[np.isfinite(size_values)]
        size_lo = float(finite_sizes.min())
        size_hi = float(finite_sizes.max())
    else:
        size_lo = size_hi = 0.0

    handles: list[Any] = []
    extent_x = [float(np.nanmin(xs)), float(np.nanmax(xs))]
    extent_y = [float(np.nanmin(ys)), float(np.nanmax(ys))]
    for group in ordered:
        mask = np.array([g == group for g in groups])
        color = colors[group]
        qc = is_qc_label(group)
        if draw_ellipse and not qc and int(mask.sum()) >= 3:
            params = confidence_ellipse_params(xs[mask], ys[mask], level=DEFAULT_ELLIPSE_LEVEL)
            if params:
                cx, cy, width, height, angle = params
                ax.add_patch(
                    Ellipse(
                        (cx, cy),
                        width,
                        height,
                        angle=angle,
                        facecolor=color,
                        edgecolor=color,
                        alpha=0.16,
                        linewidth=1.15,
                        zorder=1,
                    )
                )
                xmin, xmax, ymin, ymax = ellipse_axis_bounds(cx, cy, width, height, angle)
                extent_x += [xmin, xmax]
                extent_y += [ymin, ymax]
        if size_values is None:
            areas = np.full(int(mask.sum()), 54.0 if qc else 78.0)
        else:
            areas = np.array(
                [_point_area(float(v), size_lo, size_hi) for v in size_values[mask]],
                dtype=float,
            )
        ax.scatter(
            xs[mask],
            ys[mask],
            s=areas,
            c=color,
            marker="D" if qc else "o",
            edgecolors="#222222",
            linewidths=0.45,
            zorder=3,
        )
        handles.append(
            Line2D(
                [0],
                [0],
                marker="s",
                linestyle="",
                markersize=8,
                markerfacecolor=color,
                markeredgecolor=color,
                label=group,
            )
        )
        if show_labels and not quantitative:
            for j in np.flatnonzero(mask):
                ax.annotate(
                    names[j],
                    (xs[j], ys[j]),
                    textcoords="offset points",
                    xytext=(5, 4),
                    ha="left",
                    va="bottom",
                    fontproperties=_font(float(fs.get("label", 8))),
                    color=color,
                    zorder=4,
                )

    if quantitative:
        try:
            numbers = np.array([float(g) for g in groups], dtype=float)
        except (TypeError, ValueError):
            numbers = np.full(len(groups), np.nan)
        scatter = ax.scatter(
            xs,
            ys,
            c=numbers,
            cmap="viridis",
            s=78,
            edgecolors="#222222",
            linewidths=0.45,
            zorder=3,
        )
        colorbar = fig.colorbar(scatter, ax=ax, fraction=0.046, pad=0.04)
        colorbar.set_label(legend_title, fontproperties=_font(float(fs.get("legend", 10))))
        handles = []

    x_lo, x_hi = min(extent_x), max(extent_x)
    y_lo, y_hi = min(extent_y), max(extent_y)
    xlim = padded_axis_limits(
        x_lo,
        x_hi,
        pad_lo=0.12,
        pad_hi=0.16,
        cfg_lo=axes_cfg.get("x_min"),
        cfg_hi=axes_cfg.get("x_max"),
    )
    ylim = padded_axis_limits(
        y_lo,
        y_hi,
        pad_lo=0.12,
        pad_hi=0.14,
        cfg_lo=axes_cfg.get("y_min"),
        cfg_hi=axes_cfg.get("y_max"),
    )
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)

    x_title = str(axes_cfg.get("x_title") or "").strip() or ggplot_axis_name(x_idx, plot_type)
    y_title = str(axes_cfg.get("y_title") or "").strip() or ggplot_axis_name(y_idx, plot_type)
    ax.set_xlabel(x_title, fontproperties=_font(float(fs.get("axis", 12)), bold=True))
    ax.set_ylabel(y_title, fontproperties=_font(float(fs.get("axis", 12)), bold=True))
    ax.tick_params(labelsize=float(fs.get("axis", 11)), colors="#111111", width=0.8, length=3.5)
    ax.set_title(
        ggplot_title(plot_config, plot_type),
        loc="left",
        fontproperties=_font(float(fs.get("title", 16)), bold=True),
        color="#111111",
        pad=10,
    )
    legend_cfg = plot_config.get("legend") if isinstance(plot_config.get("legend"), dict) else {}
    if handles and legend_cfg.get("show", True):
        legend = ax.legend(
            handles=handles,
            title=legend_title or "Group",
            loc="upper left" if size_breaks else "center left",
            bbox_to_anchor=(1.02, 1.0 if size_breaks else 0.55),
            frameon=False,
            prop=_font(float(fs.get("legend", 11))),
            handletextpad=0.4,
            borderaxespad=0.0,
        )
        if legend.get_title():
            legend.get_title().set_fontproperties(_font(float(fs.get("legend", 12)), bold=True))
        if size_breaks and size_title:
            ax.add_artist(legend)
            size_handles = [
                Line2D(
                    [0],
                    [0],
                    marker="o",
                    linestyle="",
                    markersize=math.sqrt(_point_area(value, size_lo, size_hi)),
                    markerfacecolor="#6e6e6e",
                    markeredgecolor="#4a4a4a",
                    markeredgewidth=0.4,
                    label=_format_size_break(value),
                )
                for value in size_breaks
            ]
            size_legend = ax.legend(
                handles=size_handles,
                title=size_title,
                loc="upper left",
                bbox_to_anchor=(1.02, 0.46),
                frameon=False,
                prop=_font(float(fs.get("legend", 11))),
                labelspacing=0.9,
                handletextpad=0.6,
                borderaxespad=0.0,
            )
            if size_legend.get_title():
                size_legend.get_title().set_fontproperties(_font(float(fs.get("legend", 12)), bold=True))

    fig.tight_layout()
    save_figure_png_svg(fig, out, dpi=600, write_svg=bool(write_svg) or svg_path is not None)
    if svg_path is not None and Path(svg_path) != out.with_suffix(".svg"):
        source = out.with_suffix(".svg")
        if source.is_file():
            Path(svg_path).parent.mkdir(parents=True, exist_ok=True)
            Path(svg_path).write_bytes(source.read_bytes())
    plt.close(fig)
    return out


__all__ = [
    "GGPLOT_FIGSIZE",
    "GGPLOT_STYLE",
    "ggplot_axis_name",
    "ggplot_group_ellipse_bounds",
    "ggplot_title",
    "padded_axis_limits",
    "render_ggplot_score_png",
    "resolve_ggplot_point_sizes",
]
