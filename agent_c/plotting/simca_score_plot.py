"""SIMCA-style PCA / PLS-DA score plot drawn with matplotlib.

This is a layout, not a call to SIMCA: two centred title lines, ``t[1]`` /
``t[2]`` axes, light grey grid with a full frame, one origin-free Hotelling's
T2 95% ellipse, sample names in the group colour, a colour-block legend on the
right and the R2X / ellipse note below the axes.  No SIMCA watermark is drawn.

Only the plotting layout is reproduced; the score values, group mapping,
explicit palette and explained-variance numbers come from the caller.
"""
from __future__ import annotations

from agent_c.plotting import plot_language as pl

import math
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Ellipse  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

from agent_c.plotting.paper_plot_helpers import (  # noqa: E402
    ellipse_enabled,
    save_figure_png_svg,
    show_grid_enabled,
)
from agent_c.plotting.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk  # noqa: E402

configure_matplotlib_cjk()

SIMCA_GRID = "#D9D9D9"
SIMCA_FRAME = "#7F7F7F"
SIMCA_ELLIPSE = "#9A9A9A"
SIMCA_FIGSIZE = (6.6, 4.4)
SIMCA_STYLE = "simca"


def _font(size: float, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def simca_group_colors(groups: list[str], palette: dict[str, str] | None) -> dict[str, str]:
    from agent_c.plotting.plot_theme import semantic_color_map

    return semantic_color_map(groups, palette=palette)


def _darken(color: str, factor: float) -> tuple[float, float, float]:
    r, g, b = to_rgb(color)
    return (r * factor, g * factor, b * factor)


def _label_color(color: str) -> tuple[float, float, float]:
    r, g, b = to_rgb(color)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return _darken(color, 0.78) if luminance > 0.62 else (r, g, b)


def f_quantile_2(alpha: float, df2: int) -> float:
    """Upper ``alpha`` quantile of F(2, df2); p=2 has a closed form (no scipy)."""
    d = float(df2)
    return d / 2.0 * ((1.0 - alpha) ** (-2.0 / d) - 1.0)


def hotelling_semi_axes(
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    alpha: float = 0.95,
) -> tuple[float, float, float, float] | None:
    """Hotelling T2 ellipse for a score plot: centred on the score means.

    Semi-axes are ``sqrt(T2crit * s²)`` with the T2 critical value from the
    F distribution.  ``None`` when the group is too small or has no spread, so
    a degenerate case is never drawn as a valid T2 region.
    """
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    n = int(x.size)
    a = 2
    if n <= a + 1:
        return None
    t2crit = a * (n * n - 1) / (n * (n - a)) * f_quantile_2(alpha, n - a)
    sx = float(np.var(x, ddof=1))
    sy = float(np.var(y, ddof=1))
    if not (sx > 0 and sy > 0 and t2crit > 0):
        return None
    return float(x.mean()), float(y.mean()), math.sqrt(t2crit * sx), math.sqrt(t2crit * sy)


def component_axis_label(index: int, plot_type: str) -> str:
    return f"t[{index + 1}]"


def model_tag(plot_type: str) -> str:
    return {"plsda": "PLS-DA", "oplsda": "OPLS-DA"}.get(plot_type, "PCA-X")


def simca_title_lines(plot_config: dict[str, Any], plot_type: str, legend_title: str) -> tuple[str, str]:
    """Two title lines in the SIMCA wording; a user title is kept, never dropped."""
    title = str(plot_config.get("title") or "").strip()
    model = str(plot_config.get("model_name") or "M1").strip() or "M1"
    tag = model_tag(plot_type)
    if not title or title.casefold() == "figure" or pl.generic_title(plot_type, title):
        line1 = f"{model} ({tag})"
    else:
        line1 = title
    if plot_config.get("ungrouped"):
        return line1, ""
    color_by = str(legend_title or "").strip()
    zh = pl.language_of(plot_config) == "zh"
    if color_by.casefold() in {"", "group", "class", "classes", "分组"}:
        line2 = f"按 {model} 的分组着色" if zh else f"Colored according to classes in {model}"
    else:
        line2 = f"按 {color_by} 着色" if zh else f"Colored according to {color_by}"
    return line1, line2


def _nice_limits(lo: float, hi: float) -> tuple[float, float]:
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        return lo - 1.0, hi + 1.0
    ticks = MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]).tick_values(lo, hi)
    below = [t for t in ticks if t <= lo + 1e-12]
    above = [t for t in ticks if t >= hi - 1e-12]
    return (below[-1] if below else lo), (above[0] if above else hi)


def _place_labels(ax, points: list[dict[str, Any]], size: float) -> None:
    """Put sample names right of the point; try left/up/down when they collide."""
    if not points:
        return
    fig = ax.figure
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    candidates = tuple(
        (dx, dy, ha, va)
        for distance in (8.0, 12.0, 18.0, 26.0, 36.0, 48.0, 64.0, 80.0, 100.0)
        for dx, dy, ha, va in (
            (distance, 0.0, "left", "center"),
            (-distance, 0.0, "right", "center"),
            (0.0, distance, "center", "bottom"),
            (0.0, -distance, "center", "top"),
            (distance, distance, "left", "bottom"),
            (distance, -distance, "left", "top"),
            (-distance, distance, "right", "bottom"),
            (-distance, -distance, "right", "top"),
        )
    )
    # Dense clusters can exhaust the eight radial directions while nearby gaps
    # remain free. Search those gaps deterministically before declaring failure.
    candidates += tuple(
        (dx, dy, "center", "center")
        for dx, dy in sorted(
            ((dx, dy) for dx in range(-120, 121, 12) for dy in range(-120, 121, 12)),
            key=lambda offset: (offset[0] ** 2 + offset[1] ** 2, offset),
        )
    )
    marker_boxes = []
    points_to_pixels = fig.dpi / 72.0
    for point in points:
        px, py = ax.transData.transform((point["x"], point["y"]))
        radius = point.get("radius_px", 4.0) + points_to_pixels
        marker_boxes.append((px - radius, py - radius, px + radius, py + radius))
    placed: list[tuple[float, float, float, float]] = []
    stroke_boxes = []
    for patch in ax.patches:
        if isinstance(patch, Ellipse):
            # The ellipse is a visible stroke too; labels must not cross its boundary.
            vertices = patch.get_verts()
            for first, second in zip(vertices, vertices[1:]):
                margin = points_to_pixels
                stroke_boxes.append((min(first[0], second[0]) - margin,
                                     min(first[1], second[1]) - margin,
                                     max(first[0], second[0]) + margin,
                                     max(first[1], second[1]) + margin))

    def _overlaps(box, others) -> bool:
        x0, y0, x1, y1 = box
        for ox0, oy0, ox1, oy1 in others:
            if x0 < ox1 and x1 > ox0 and y0 < oy1 and y1 > oy0:
                return True
        return False

    for point in points:
        ann = ax.annotate(
            point["text"],
            (point["x"], point["y"]),
            textcoords="offset points",
            xytext=candidates[0][:2],
            ha=candidates[0][2],
            va=candidates[0][3],
            fontproperties=_font(size),
            color=point["color"],
            zorder=6,
            annotation_clip=False,
        )
        chosen = None
        for dx, dy, ha, va in candidates:
            ann.set_position((dx, dy))
            ann.set_ha(ha)
            ann.set_va(va)
            ext = ann.get_window_extent(renderer)
            # Embedded PDF fonts can have taller text boxes than Agg's ink extent.
            # Reserve that vertical space before export, as well as a small horizontal gap.
            pad_x = 1.5 * points_to_pixels
            pad_y = size * points_to_pixels
            box = (ext.x0 - pad_x, ext.y0 - pad_y, ext.x1 + pad_x, ext.y1 + pad_y)
            inside = (box[0] >= ax.bbox.x0 and box[1] >= ax.bbox.y0
                      and box[2] <= ax.bbox.x1 and box[3] <= ax.bbox.y1)
            if (inside and not _overlaps(box, placed) and not _overlaps(box, marker_boxes)
                    and not _overlaps(box, stroke_boxes)):
                chosen = box
                break
        if chosen is None:
            raise ValueError(f"No collision-free score label position for {point['text']}; enlarge figure_size")
        placed.append(chosen)


def draw_simca_scores(
    ax,
    xs: np.ndarray,
    ys: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    *,
    plot_type: str,
    palette: dict[str, str] | None = None,
    x_index: int = 0,
    y_index: int = 1,
    show_labels: bool = True,
    show_ellipse: bool = True,
    show_legend: bool = True,
    show_grid: bool = True,
    compact: bool = False,
    axes_cfg: dict[str, Any] | None = None,
    quantitative: bool = False,
    legend_title: str = "",
) -> dict[str, Any]:
    """Draw the SIMCA-style score body on ``ax`` and return legend/ellipse info."""
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    tick_size = 7 if compact else 8
    axis_size = 8 if compact else 9
    label_size = 6 if compact else 7
    point_size = 24 if compact else 40

    ax.set_facecolor("white")
    if show_grid:
        ax.grid(True, color=SIMCA_GRID, linewidth=0.6, linestyle="-")
        ax.set_axisbelow(True)
    else:
        ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color(SIMCA_FRAME)
        spine.set_linewidth(0.8)
    ax.tick_params(
        axis="both",
        direction="out",
        length=3,
        width=0.6,
        colors="#000000",
        labelsize=tick_size,
    )

    ellipse = hotelling_semi_axes(xs, ys) if show_ellipse else None
    if ellipse:
        cx, cy, semi_x, semi_y = ellipse
        ax.add_patch(
            Ellipse(
                (cx, cy),
                2 * semi_x,
                2 * semi_y,
                angle=0.0,
                facecolor="none",
                edgecolor=SIMCA_ELLIPSE,
                linewidth=0.9,
                zorder=2,
            )
        )

    handles: list[Any] = []
    label_points: list[dict[str, Any]] = []
    radius_px = math.sqrt(point_size) / 2.0 * ax.figure.dpi / 72.0
    if quantitative:
        try:
            values = np.array([float(g) for g in groups], dtype=float)
        except (TypeError, ValueError):
            values = np.full(len(groups), np.nan)
        scatter = ax.scatter(
            xs,
            ys,
            c=values,
            cmap="viridis",
            s=point_size,
            edgecolors="#333333",
            linewidths=0.5,
            zorder=4,
        )
        colorbar = ax.figure.colorbar(scatter, ax=ax, fraction=0.04, pad=0.02)
        colorbar.set_label(legend_title, fontproperties=_font(axis_size))
        colorbar.ax.tick_params(labelsize=tick_size)
        for j in range(len(xs)):
            label_points.append(
                {
                    "x": xs[j],
                    "y": ys[j],
                    "text": sample_names[j],
                    "color": "#1f1f1f",
                    "radius_px": radius_px,
                }
            )
    else:
        ordered = list(dict.fromkeys(str(g) for g in groups))
        colors = simca_group_colors(ordered, palette)
        for group in ordered:
            mask = np.array([str(g) == group for g in groups], dtype=bool)
            color = colors[group]
            ax.scatter(
                xs[mask],
                ys[mask],
                s=point_size,
                c=[color],
                edgecolors=[_darken(color, 0.62)],
                linewidths=0.6,
                zorder=4,
            )
            handles.append(
                Line2D(
                    [0],
                    [0],
                    marker="s",
                    linestyle="",
                    markersize=7 if not compact else 5.5,
                    markerfacecolor=color,
                    markeredgecolor=_darken(color, 0.62),
                    markeredgewidth=0.5,
                    label=group,
                )
            )
            for j in np.flatnonzero(mask):
                label_points.append(
                    {
                        "x": xs[j],
                        "y": ys[j],
                        "text": sample_names[j],
                        "color": _label_color(color),
                        "radius_px": radius_px,
                    }
                )

    xs_ext = [float(np.nanmin(xs)), float(np.nanmax(xs))]
    ys_ext = [float(np.nanmin(ys)), float(np.nanmax(ys))]
    if ellipse:
        cx, cy, semi_x, semi_y = ellipse
        xs_ext += [cx - semi_x, cx + semi_x]
        ys_ext += [cy - semi_y, cy + semi_y]
    x_lo, x_hi = min(xs_ext), max(xs_ext)
    y_lo, y_hi = min(ys_ext), max(ys_ext)
    pad_x = 0.04 * (x_hi - x_lo or 1.0)
    pad_y = 0.06 * (y_hi - y_lo or 1.0)
    xlim = _nice_limits(x_lo - pad_x, x_hi + pad_x)
    ylim = _nice_limits(y_lo - pad_y, y_hi + pad_y)
    axes_cfg = axes_cfg or {}
    if axes_cfg.get("x_min") is not None:
        xlim = (float(axes_cfg["x_min"]), xlim[1])
    if axes_cfg.get("x_max") is not None:
        xlim = (xlim[0], float(axes_cfg["x_max"]))
    if axes_cfg.get("y_min") is not None:
        ylim = (float(axes_cfg["y_min"]), ylim[1])
    if axes_cfg.get("y_max") is not None:
        ylim = (ylim[0], float(axes_cfg["y_max"]))
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 2.5, 5, 10]))

    x_title = str(axes_cfg.get("x_title") or "").strip() or component_axis_label(x_index, plot_type)
    y_title = str(axes_cfg.get("y_title") or "").strip() or component_axis_label(y_index, plot_type)
    ax.set_xlabel(x_title, fontproperties=_font(axis_size), labelpad=2)
    ax.set_ylabel(y_title, fontproperties=_font(axis_size), labelpad=12)
    for tick in ax.get_xticklabels() + ax.get_yticklabels():
        tick.set_fontproperties(_font(tick_size))

    if show_legend and handles:
        if compact:
            # In a composite the next panel sits right next to this one.
            legend = ax.legend(
                handles=handles,
                loc="upper right",
                frameon=True,
                framealpha=0.9,
                edgecolor="#cccccc",
                fancybox=False,
                prop=_font(6),
                handlelength=0.8,
                handletextpad=0.4,
                labelspacing=0.3,
                borderpad=0.35,
            )
        else:
            legend = ax.legend(
                handles=handles,
                loc="upper left",
                bbox_to_anchor=(1.015, 1.0),
                frameon=False,
                prop=_font(tick_size),
                handlelength=0.9,
                handletextpad=0.5,
                labelspacing=0.55,
                borderaxespad=0.0,
            )
        legend.set_zorder(7)

    if show_labels:
        _place_labels(ax, label_points, label_size)
    return {"ellipse": ellipse, "handles": handles, "label_points": label_points}


def _labels_enabled(plot_config: dict[str, Any]) -> bool:
    return bool(plot_config.get("show_sample_labels", True))


SIMCA_SUBTITLE_SIZE = 9.5


def _score_axes(fig, plot_config, plot_type, legend_title):
    """Measure both lines before placing the axes and sample labels."""
    from agent_c.plotting.plot_theme import DEFAULT_FONT_SIZES

    title, subtitle = simca_title_lines(plot_config, plot_type, legend_title)
    title_size = (plot_config.get("font_size") or {}).get("title", DEFAULT_FONT_SIZES["title"])
    renderer = fig.canvas.get_renderer()
    width = fig.bbox.width * 0.90

    def wrap(text, font):
        lines = []
        for paragraph in text.splitlines():
            while paragraph:
                lo, hi = 1, len(paragraph)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if renderer.get_text_width_height_descent(paragraph[:mid], font, False)[0] <= width:
                        lo = mid
                    else:
                        hi = mid - 1
                split = paragraph.rfind(" ", 0, lo + 1) if lo < len(paragraph) else lo
                end = split if split > 0 else lo
                lines.append(paragraph[:end])
                paragraph = paragraph[end:].lstrip()
        return "\n".join(lines)

    blocks = []
    for index, (text, size) in enumerate(((title, title_size), (subtitle, SIMCA_SUBTITLE_SIZE))):
        if text:
            font = _font(size)
            artist = fig.text(0.49, 1, wrap(text, font), ha="center", va="top",
                              fontproperties=font, parse_math=False)
            artist.set_gid(f"paper-panel-title-{index}")
            blocks.append((artist, artist.get_window_extent(renderer).height / fig.dpi))
    gap = 8 / 72
    header = sum(height + gap for _, height in blocks) + gap
    height = fig.get_figheight()
    # Keep the original minimum plot area for a long or large title.
    bottom = height * 0.24
    height = max(height, bottom + height * 0.56 + header)
    fig.set_figheight(height)
    offset = gap
    for artist, block_height in blocks:
        artist.set_y(1 - offset / height)
        offset += block_height + gap
    return fig.add_axes((0.14, bottom / height, 0.70, 1 - (header + bottom) / height))


def render_simca_score_png(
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
    write_svg: bool = True,
    svg_path: str | Path | None = None,
) -> Path:
    """Render one SIMCA-style score figure (PNG + optional same-source SVG)."""
    del axis_names  # the SIMCA layout uses t[1]/t[2] or the explicit axis titles
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    from agent_c.plotting.plot_renderer import score_component_indices
    x_idx, y_idx = score_component_indices(scores, plot_config)

    from agent_c.plotting.plot_theme import semantic_color_map

    names = [re.sub(r"\.(mzml|mzxml)$", "", str(s), flags=re.I) for s in sample_names]
    fig = plt.figure(figsize=plot_config.get("figure_size") or SIMCA_FIGSIZE, facecolor="white")
    ax = _score_axes(fig, plot_config, plot_type, legend_title)
    ellipse_on = ellipse_enabled(plot_config)
    info = draw_simca_scores(
        ax,
        scores[:, x_idx],
        scores[:, y_idx],
        [str(g) for g in groups],
        names,
        plot_type=plot_type,
        palette=semantic_color_map(groups, palette=plot_config.get("palette"), roles=plot_config.get("_score_roles")),
        x_index=x_idx,
        y_index=y_idx,
        show_labels=_labels_enabled(plot_config),
        show_ellipse=ellipse_on,
        show_legend=(plot_config.get("legend") or {}).get("show", True),
        show_grid=show_grid_enabled(plot_config, default=True),
        axes_cfg=plot_config.get("axes") or {},
        quantitative=quantitative,
        legend_title=legend_title,
    )

    box = ax.get_position()
    zh = pl.language_of(plot_config) == "zh"
    ratios = list(ratios or [])
    footer_y = 0.035
    r2x: list[tuple[int, int, float]] = []
    for slot, idx in ((1, x_idx), (2, y_idx)):
        frac = ratios[idx] if idx < len(ratios) else None
        if frac is not None:
            r2x.append((slot, idx, frac))
    positions = (box.x0 - 0.075, box.x0 + 0.30)
    for (slot, idx, frac), xpos in zip(r2x, positions):
        fig.text(
            max(0.01, xpos),
            footer_y,
            f"R2X[{idx + 1}] = {frac:.3f}",
            ha="left",
            va="bottom",
            fontproperties=_font(8),
        )
    if info.get("ellipse"):
        if "_drawn_regions" in plot_config:
            plot_config["_drawn_regions"].append(dict(group=None, method="hotelling", level=.95))
        fig.text(
            0.985,
            footer_y,
            "椭圆：Hotelling T2（95%）" if zh else "Ellipse: Hotelling's T2 (95%)",
            ha="right",
            va="bottom",
            fontproperties=_font(8),
        )
    elif ellipse_on:
        # No ellipse was drawn: say so instead of implying a T2 region exists.
        fig.text(
            0.985,
            footer_y,
            "得分数据不足或退化，未绘制椭圆" if zh else "Ellipse: not drawn (insufficient or degenerate scores)",
            ha="right",
            va="bottom",
            fontproperties=_font(8),
        )

    try:
        source = save_figure_png_svg(
            fig,
            out,
            dpi=600,
            write_svg=bool(write_svg) or svg_path is not None,
        )
        if svg_path is not None and source is not None and Path(svg_path) != source:
            Path(svg_path).parent.mkdir(parents=True, exist_ok=True)
            Path(svg_path).write_bytes(source.read_bytes())
    finally:
        plt.close(fig)
    return out


__all__ = [
    "SIMCA_ELLIPSE",
    "SIMCA_FIGSIZE",
    "SIMCA_FRAME",
    "SIMCA_GRID",
    "SIMCA_STYLE",
    "component_axis_label",
    "draw_simca_scores",
    "f_quantile_2",
    "hotelling_semi_axes",
    "model_tag",
    "render_simca_score_png",
    "simca_group_colors",
    "simca_title_lines",
]
