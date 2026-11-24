"""基于 matplotlib 的轻量作图重绘（避免 Plotly 后端开销）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from agent_c.plotting.paper_plot_helpers import save_figure_png_svg
from agent_c.plotting.volcano_data import (
    attach_statistics_audit,
    audited_use_fdr,
    feature_label_column,
    normalize_volcano_columns,
    prepare_volcano_frame,
    read_volcano_frame,
    significant_label_rows,
    volcano_label_top_n,
)

from agent_c.plotting import plot_language as pl
from agent_c.plotting.plot_fonts import cjk_fontproperties, configure_matplotlib_cjk
from agent_c.plotting.plot_theme import (
    DEFAULT_PALETTE,
    echarts_config_path_for_png,
    plot_config_path_for_png,
    resolve_score_style,
    resolve_volcano_thresholds,
    scores_filename,
    semantic_color_map,
)

configure_matplotlib_cjk()


def _cjk(size: float | int | None = None, *, bold: bool = False):
    return cjk_fontproperties(size=size, bold=bold)


def _group_color(palette: dict[str, str], group: str, index: int) -> str:
    """保留用户 palette；缺省时按标签稳定取色，避免子图内重新索引导致跨图异色。"""
    resolved = semantic_color_map([str(group)], palette=palette)
    return resolved[str(group)]


def score_component_indices(scores: np.ndarray, plot_config: dict[str, Any]) -> tuple[int, int]:
    """A two-dimensional score view needs two distinct measured model axes."""
    components = plot_config.get("components", [1, 2])
    indices = [int(component) - 1 for component in components[:2]]
    if (scores.ndim != 2 or len(indices) != 2 or indices[0] == indices[1]
            or min(indices) < 0 or max(indices) >= scores.shape[1]):
        raise ValueError("Two-dimensional score plot requires two distinct existing components")
    return indices[0], indices[1]


def build_echarts_option(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    """生成 ECharts option，供前端轻量预览（不依赖 Plotly）。"""
    language = pl.language_of(plot_config)
    if scores.ndim == 2 and scores.shape[1] == 1 and str(plot_config.get("plot_type") or "").casefold() == "plsda":
        palette = plot_config.get("palette") or {}
        groups_order = list(dict.fromkeys(str(group) for group in groups))
        series = []
        for index, group in enumerate(groups_order):
            points = [
                {
                    "name": str(sample_names[row]).replace(".mzML", "").replace(".mzml", ""),
                    "value": [float(scores[row, 0]), group],
                }
                for row, value in enumerate(groups)
                if str(value) == group
            ]
            series.append({
                "name": group,
                "type": "scatter",
                "symbolSize": 11,
                "itemStyle": {"color": _group_color(palette, group, index)},
                "data": points,
            })
        group_axis_title = (
            "组别（显示分行，不是模型得分轴）" if language.startswith("zh")
            else "Group (display lanes; not a model score axis)"
        )
        return {
            "title": {"text": pl.title_for("plsda", plot_config.get("title", ""), language)},
            "tooltip": {"trigger": "item"},
            "legend": {"top": 10},
            "xAxis": {"name": pl.axis_text(axis_names[0], language)},
            "yAxis": {"type": "category", "name": group_axis_title, "data": groups_order},
            "series": series,
        }
    x_idx, y_idx = score_component_indices(scores, plot_config)

    palette = plot_config.get("palette") or {}
    legend_title, color_type = score_color_meta(plot_config)
    ordered_groups: list[str] = []
    seen: set[str] = set()
    for group in groups:
        g = str(group)
        if g not in seen:
            seen.add(g)
            ordered_groups.append(g)

    series = []
    if color_type == "quantitative":
        points = []
        for j, group in enumerate(groups):
            try:
                val = float(group)
            except (TypeError, ValueError):
                val = None
            points.append(
                {
                    "name": sample_names[j].replace(".mzML", "").replace(".mzml", ""),
                    "value": [float(scores[j, x_idx]), float(scores[j, y_idx]), val],
                }
            )
        series.append(
            {
                "name": pl.legend_text(legend_title, language),
                "type": "scatter",
                "symbolSize": 11,
                "data": points,
            }
        )
    else:
        for i, group in enumerate(ordered_groups):
            mask = np.array([str(g) == group for g in groups], dtype=bool)
            points = [
                {
                    "name": sample_names[j].replace(".mzML", "").replace(".mzml", ""),
                    "value": [float(scores[j, x_idx]), float(scores[j, y_idx])],
                }
                for j, m in enumerate(mask)
                if m
            ]
            series.append(
                {
                    "name": group,
                    "type": "scatter",
                    "symbolSize": 11,
                    "itemStyle": {"color": _group_color(palette, group, i)},
                    "label": {
                        "show": bool(plot_config.get("show_sample_labels", True)),
                        "position": "top",
                        "fontSize": plot_config.get("font_size", {}).get("label", 10),
                    },
                    "data": points,
                }
            )

    if (plot_config.get("publication_style") or plot_config.get("score_region")) and not resolve_score_style(
        plot_config, plot_type=str(plot_config.get("plot_type") or "")
    ):
        from agent_c.plotting.score_regions import score_regions

        regions, _ = score_regions(scores[:, [x_idx, y_idx]], groups,
                                   plot_config.get("score_region") or {"global": "covariance"})
        for region in regions:
            group = region["group"]
            series.insert(0, {"name": pl.text("descriptive_score_region", language),
                              "type": "line",
                              "data": region["vertices"], "showSymbol": False, "silent": True,
                              "lineStyle": {"color": "#9BA3AA" if group is None else _group_color(palette, group, 0),
                                            "width": 1}, "z": 0})
    fs = plot_config.get("font_size") or {}
    return {
        "title": {
            "text": pl.title_for(plot_config.get("plot_type"), plot_config.get("title", ""), language),
            "textStyle": {"fontSize": fs.get("title", 16)},
        },
        "tooltip": {"trigger": "item"},
        "legend": {
            "top": 10,
            "textStyle": {"fontSize": fs.get("legend", 11)},
        },
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {
            "name": pl.axis_text(axis_names[x_idx], language),
            "nameTextStyle": {"fontSize": fs.get("axis", 12)},
            "axisLabel": {"fontSize": fs.get("axis", 12)},
            "splitLine": {"lineStyle": {"color": "#ebebeb"}},
        },
        "yAxis": {
            "name": pl.axis_text(axis_names[y_idx], language),
            "nameTextStyle": {"fontSize": fs.get("axis", 12)},
            "axisLabel": {"fontSize": fs.get("axis", 12)},
            "splitLine": {"lineStyle": {"color": "#ebebeb"}},
        },
        "series": series,
    }


_AXIS_PERCENT_RE = re.compile(r"\(([\d.]+)\s*%\)")


def _component_number(label: Any) -> int | None:
    match = re.search(r"(\d+)\s*$", str(label or ""))
    return int(match.group(1)) - 1 if match else None


def explained_variance_ratios(data_dir: str | Path | None, plot_type: str) -> list[float]:
    """Per-component explained variance in component order (percent values).

    Reads only the producer's own explained-variance file, and only a column
    whose name states a per-component X variance.  Gaps are ``NaN`` and an
    empty list means "unknown", so the score figure omits the R2X note rather
    than inventing a number.
    """
    name = scores_filename(plot_type)
    if not name or data_dir is None:
        return []
    source = Path(data_dir) / name
    if not source.is_file():
        return []
    try:
        variance = load_explained_variance(source, plot_type=plot_type)
    except Exception:
        return []
    indexed: dict[int, float] = {}
    for label, value in (variance.get("values") or {}).items():
        index = _component_number(label)
        if index is not None and index >= 0:
            indexed[index] = float(value)
    if not indexed:
        return []
    return [indexed.get(i, float("nan")) for i in range(max(indexed) + 1)]


def _ratios_from_axis_names(axis_names: list[str]) -> list[float]:
    """Fallback: recover explained variance already written into axis names."""
    ratios: list[float] = []
    for name in axis_names:
        match = _AXIS_PERCENT_RE.search(str(name))
        ratios.append(float(match.group(1)) if match else float("nan"))
    return ratios


def _infer_score_plot_type(axis_names: list[str], plot_config: dict[str, Any]) -> str:
    declared = str((plot_config or {}).get("plot_type") or "").strip().casefold()
    if declared in {"pca", "plsda", "oplsda"}:
        return declared
    joined = " ".join(str(name) for name in axis_names).casefold()
    if "predictive" in joined or "orthogonal" in joined:
        return "oplsda"
    if joined.strip().upper().startswith("PC"):
        return "pca"
    return "plsda"


def render_score_style_png(
    *,
    style: str,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
    plot_type: str,
    ratios: list[Any] | None = None,
    metadata_csv: str | Path | None = None,
    write_svg: bool = True,
) -> Path:
    """Render a PCA / PLS-DA score figure through one shared style core."""
    from agent_c.plotting.ggplot_score_plot import GGPLOT_STYLE, render_ggplot_score_png
    from agent_c.plotting.simca_score_plot import render_simca_score_png

    legend_title, color_type = score_color_meta(plot_config)
    common = dict(
        scores=np.asarray(scores, dtype=float),
        groups=[str(g) for g in groups],
        sample_names=[str(name) for name in sample_names],
        axis_names=[str(name) for name in axis_names],
        plot_config=plot_config,
        output_path=output_path,
        plot_type=plot_type,
        ratios=ratios,
        legend_title=legend_title,
        quantitative=color_type == "quantitative",
        write_svg=write_svg,
    )
    if style == GGPLOT_STYLE:
        return render_ggplot_score_png(**common, metadata_csv=metadata_csv)
    return render_simca_score_png(**common)


def render_single_component_score_png(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
    plot_type: str = "plsda",
    write_svg: bool = True,
) -> Path:
    """Render one measured PLS-DA component against categorical display lanes."""
    if scores.ndim != 2 or scores.shape[1] != 1:
        raise ValueError("single-component score rendering requires exactly one measured component")
    if len(groups) != len(scores) or len(sample_names) != len(scores):
        raise ValueError("score groups/samples do not match score rows")

    language = pl.language_of(plot_config)
    ordered_groups = list(dict.fromkeys(str(group) for group in groups))
    group_y = {group: float(index) for index, group in enumerate(ordered_groups)}
    palette = plot_config.get("palette") or {}
    marks = plot_config.get("marks") or {}
    fs = plot_config.get("font_size") or {}
    axes = plot_config.get("axes") or {}
    labels = bool(plot_config.get("show_sample_labels", True))
    xs = np.asarray(scores[:, 0], dtype=float)
    score_midpoint = float((np.nanmin(xs) + np.nanmax(xs)) / 2)
    fig_w, fig_h = plot_config.get("figure_size") or [7.2, 4.8]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    ax.set_facecolor("white")

    for index, group in enumerate(ordered_groups):
        positions = [row for row, value in enumerate(groups) if str(value) == group]
        # The offset separates coincident samples within a categorical lane only;
        # it is explicitly labelled as display layout, never a second score axis.
        offsets = np.linspace(-0.12, 0.12, len(positions)) if len(positions) > 1 else np.zeros(len(positions))
        ys = group_y[group] + offsets
        color = _group_color(palette, group, index)
        ax.scatter(xs[positions], ys, s=marks.get("size", 70), color=color,
                   alpha=marks.get("opacity", 0.88), edgecolors="white", linewidths=0.7,
                   label=group, zorder=3)
        if labels:
            for local_index, (row, y) in enumerate(zip(positions, ys)):
                name = str(sample_names[row]).replace(".mzML", "").replace(".mzml", "")
                side_right = (local_index % 2 == 0) == (xs[row] < score_midpoint)
                dx = 30 if side_right else -30
                dy = 12 if local_index % 2 == 0 else -12
                ax.annotate(name, (xs[row], y), xytext=(dx, dy), textcoords="offset points",
                            ha="left" if side_right else "right",
                            va="bottom" if dy > 0 else "top",
                            fontproperties=_cjk(fs.get("label", 8)), color="#111827")

    ax.set_yticks([group_y[group] for group in ordered_groups])
    ax.set_yticklabels(ordered_groups, fontproperties=_cjk(fs.get("axis", 10)))
    ax.set_ylim(-0.42, max(0.42, len(ordered_groups) - 0.58))
    x_title = str(axes.get("x_title") or (axis_names[0] if axis_names else "comp1"))
    ax.set_xlabel(pl.axis_text(x_title, language), fontproperties=_cjk(fs.get("axis", 11)))
    group_title = ("组别（显示分行，不是模型得分轴）" if language.startswith("zh")
                   else "Group (display lanes; not a model score axis)")
    ax.set_ylabel("组别" if language.startswith("zh") else "Group",
                  fontproperties=_cjk(fs.get("axis", 10)))
    ax.set_title(pl.title_for(plot_type, plot_config.get("title", "PLS-DA"), language),
                 fontproperties=_cjk(fs.get("title", 14), bold=True))
    if plot_config.get("show_grid", True):
        ax.grid(True, axis="x", color="#e5e5e5", linewidth=0.65)
    else:
        ax.grid(False)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    fig.text(0.5, 0.015, group_title, ha="center", va="bottom",
             fontproperties=_cjk(fs.get("label", 8)), color="#555555")
    fig.tight_layout(rect=(0, 0.045, 1, 1))

    out = Path(output_path)
    save_figure_png_svg(fig, out, dpi=300, write_svg=write_svg)
    plt.close(fig)
    audit = {
        "view_mode": "single_component_group_strip",
        "n_score_components": 1,
        "available_score_axes": [axis_names[0] if axis_names else "comp1"],
        "score_axis": axis_names[0] if axis_names else "comp1",
        "display_only_group_axis": True,
        "groups": ordered_groups,
        "samples": [str(sample) for sample in sample_names],
        "coordinates": [[float(score), str(group)] for score, group in zip(xs, groups)],
    }
    out.with_suffix(".render_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def render_score_plot_png_from_payload(
    *,
    payload: dict[str, Any],
    plot_config: dict[str, Any],
    output_path: str | Path,
    write_svg: bool = True,
) -> Path:
    """Render the final score PNG/SVG from the payload stored in a Vega-Lite spec.

    The semantic renderers use this so the interactive preview and the final
    PNG/SVG share one score core instead of diverging implementations.
    """
    plot_type = str(payload.get("plot_type") or "").strip().casefold()
    scores = np.asarray(payload.get("scores") or [], dtype=float)
    if payload.get("view_mode") == "single_component_group_strip" or (
        scores.ndim == 2 and scores.shape[1] == 1 and plot_type == "plsda"
    ):
        return render_single_component_score_png(
            scores=scores,
            groups=[str(g) for g in payload.get("groups") or []],
            sample_names=[str(s) for s in payload.get("samples") or []],
            axis_names=[str(name) for name in payload.get("axis_names") or ["comp1"]],
            plot_config=plot_config,
            output_path=output_path,
            plot_type=plot_type or "plsda",
            write_svg=write_svg,
        )
    style = resolve_score_style(plot_config, plot_type=plot_type)
    if not style:
        raise ValueError("score payload requires pca/plsda with a resolved score style")
    if scores.ndim != 2 or scores.shape[1] < 2:
        raise ValueError("score payload requires two measured score components")
    groups = [str(g) for g in payload.get("groups") or []]
    samples = [str(s) for s in payload.get("samples") or []]
    if len(groups) != scores.shape[0] or len(samples) != scores.shape[0]:
        raise ValueError("score payload groups/samples do not match score rows")
    axis_names = [str(name) for name in payload.get("axis_names") or ["", ""]]
    return render_score_style_png(
        style=style,
        scores=scores,
        groups=groups,
        sample_names=samples,
        axis_names=axis_names,
        plot_config=plot_config,
        output_path=output_path,
        plot_type=plot_type,
        ratios=payload.get("ratios"),
        metadata_csv=payload.get("metadata_csv"),
        write_svg=write_svg,
    )


def render_score_plot_png(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
    data_dir: str | Path | None = None,
    plot_type: str = "",
    metadata_csv: str | Path | None = None,
    ratios: list[Any] | None = None,
    write_svg: bool = True,
) -> Path:
    """重绘得分图：PCA / PLS-DA 用共享 SIMCA 或 ggplot 风格核心。

    显式 ``score_style`` 优先；未指定时新图默认 SIMCA。显式要求
    ``publication_style`` 科研审计面板时保留原渲染器，OPLS-DA 不改。
    """
    resolved_type = str(plot_type or (plot_config or {}).get("plot_type") or "").strip().casefold()
    if resolved_type not in {"pca", "plsda", "oplsda"}:
        resolved_type = _infer_score_plot_type(axis_names, plot_config)
    if scores.ndim == 2 and scores.shape[1] == 1 and resolved_type == "plsda":
        return render_single_component_score_png(
            scores=scores,
            groups=groups,
            sample_names=sample_names,
            axis_names=axis_names,
            plot_config=plot_config,
            output_path=output_path,
            plot_type=resolved_type,
            write_svg=True,
        )
    style = resolve_score_style(plot_config, plot_type=resolved_type)
    if style:
        if ratios is None:
            ratios = explained_variance_ratios(data_dir, resolved_type) or _ratios_from_axis_names(axis_names)
        return render_score_style_png(
            style=style,
            scores=scores,
            groups=groups,
            sample_names=sample_names,
            axis_names=axis_names,
            plot_config=plot_config,
            output_path=output_path,
            plot_type=resolved_type,
            ratios=ratios,
            metadata_csv=metadata_csv,
            write_svg=write_svg,
        )
    if plot_config.get("publication_style"):
        from agent_c.plotting.publication_scores import render_publication_scores

        return render_publication_scores(scores=scores, groups=groups, sample_names=sample_names,
                                         axis_names=axis_names, plot_config=plot_config, output_path=output_path)
    return _render_default_score_png(
        scores=scores,
        groups=groups,
        sample_names=sample_names,
        axis_names=axis_names,
        plot_config=plot_config,
        output_path=output_path,
    )


def _render_default_score_png(
    *,
    scores: np.ndarray,
    groups: list[str],
    sample_names: list[str],
    axis_names: list[str],
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """Legacy score layout (kept for OPLS-DA and configs without a score style)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    language = pl.language_of(plot_config)
    plot_title = pl.title_for(plot_config.get("plot_type"), plot_config.get("title", ""), language)

    x_idx, y_idx = score_component_indices(scores, plot_config)

    palette = plot_config.get("palette") or {}
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [10.0, 8.0]

    legend_title, color_type = score_color_meta(plot_config)
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")

    if color_type == "quantitative":
        try:
            nums = np.array([float(g) if g == g else np.nan for g in groups], dtype=float)
        except (TypeError, ValueError):
            nums = np.full(len(groups), np.nan)
        sc = ax.scatter(
            scores[:, x_idx],
            scores[:, y_idx],
            c=nums,
            s=70,
            cmap="viridis",
            alpha=0.9,
            edgecolors="white",
            linewidths=0.8,
        )
        cbar = fig.colorbar(sc, ax=ax)
        cbar.set_label(pl.legend_text(legend_title, language),
                       fontproperties=_cjk(fs.get("legend", 11)))
        if plot_config.get("show_sample_labels", True):
            for j in range(len(groups)):
                label = sample_names[j].replace(".mzML", "").replace(".mzml", "")
                ax.annotate(
                    label,
                    (scores[j, x_idx], scores[j, y_idx]),
                    textcoords="offset points",
                    xytext=(0, 6),
                    ha="center",
                    fontproperties=_cjk(fs.get("label", 10)),
                    color="#111827",
                )
    else:
        ordered_groups: list[str] = []
        seen: set[str] = set()
        for group in groups:
            g = str(group)
            if g not in seen:
                seen.add(g)
                ordered_groups.append(g)

        for i, group in enumerate(ordered_groups):
            mask = np.array([str(g) == group for g in groups], dtype=bool)
            xs = scores[mask, x_idx]
            ys = scores[mask, y_idx]
            color = _group_color(palette, group, i)
            ax.scatter(
                xs,
                ys,
                s=70,
                c=color,
                alpha=0.9,
                edgecolors="white",
                linewidths=0.8,
                label=group,
            )
            if plot_config.get("show_sample_labels", True):
                for j, m in enumerate(mask):
                    if not m:
                        continue
                    label = sample_names[j].replace(".mzML", "").replace(".mzml", "")
                    ax.annotate(
                        label,
                        (scores[j, x_idx], scores[j, y_idx]),
                        textcoords="offset points",
                        xytext=(0, 6),
                        ha="center",
                        fontproperties=_cjk(fs.get("label", 10)),
                        color="#111827",
                    )
        legend = ax.legend(title=pl.legend_text(legend_title, language),
                           prop=_cjk(fs.get("legend", 11)), framealpha=0.9)
        if legend and legend.get_title():
            legend.get_title().set_fontproperties(_cjk(fs.get("legend", 11), bold=True))

    ax.set_title(
        plot_title,
        fontproperties=_cjk(fs.get("title", 16), bold=True),
    )
    ax.set_xlabel(pl.axis_text(axis_names[x_idx], language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel(pl.axis_text(axis_names[y_idx], language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.tick_params(labelsize=fs.get("axis", 12))
    ax.grid(True, color="#ebebeb", linewidth=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False, write_svg=write_svg)
    plt.close(fig)
    return out

def save_plot_sidecars(
    *,
    png_path: str | Path,
    plot_config: dict[str, Any],
    echarts_option: dict[str, Any],
    instruction: str | None = None,
    source_rel: str | None = None,
) -> tuple[Path, Path]:
    png = Path(png_path)
    config_path = Path(plot_config_path_for_png(png))
    echarts_path = Path(echarts_config_path_for_png(png))

    payload = dict(plot_config)
    if instruction:
        payload["last_instruction"] = instruction
    if source_rel:
        payload["source_rel"] = source_rel

    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    echarts_path.write_text(json.dumps(echarts_option, ensure_ascii=False), encoding="utf-8")
    return config_path, echarts_path


def load_score_matrix(scores_csv: str | Path) -> tuple[np.ndarray, list[str], list[str]]:
    """Read real fitted score axes without adding display or grouping dimensions."""
    df = pd.read_csv(scores_csv, index_col=0)
    if df.empty:
        raise ValueError("scores CSV 为空")

    samples = df.index.astype(str).tolist()
    if df.index.has_duplicates:
        raise ValueError("scores CSV contains duplicate sample IDs")
    score_frame = df.drop(columns=[name for name in
        ("Sample", "Group", "AnalysisGroup", "OriginalGroup", "Role") if name in df])
    axis_names = score_frame.columns.astype(str).tolist()
    if Path(scores_csv).name == "oplsda_scores.csv":
        if not {"t1", "to1"} <= set(score_frame.columns):
            raise ValueError("OPLS-DA predictive/orthogonal score view is not applicable: no real to1 component")
        score_frame = score_frame[["t1", "to1"]]
        axis_names = ["t1 (predictive)", "to1 (orthogonal)"]
    variance = load_explained_variance(scores_csv)
    axis_names = annotate_axis_names_with_explained_variance(axis_names, variance)
    scores = score_frame.to_numpy(dtype=float)
    if not scores.shape[1] or not np.isfinite(scores).all():
        raise ValueError("scores CSV requires at least one finite fitted score component")
    return scores, samples, axis_names


def load_scores_and_groups(
    scores_csv: str | Path,
    metadata_csv: str | Path,
    *,
    plot_config: dict[str, Any] | None = None,
) -> tuple[np.ndarray, list[Any], list[str], list[str]]:
    """加载得分矩阵与着色标签；只用真实分量作图或聚类。"""
    from agent_c.plotting.metadata_csv import resolve_color_labels

    scores, samples, axis_names = load_score_matrix(scores_csv)
    # Embedded analysis groups remain distinct from original metadata groups.
    df = pd.read_csv(scores_csv, index_col=0)
    cfg = plot_config if isinstance(plot_config, dict) else {}
    if Path(scores_csv).name == "pca_scores.csv":
        from src.plot_contract import pca_requested_scope, require_pca_score_scope
        required = pca_requested_scope(cfg)["scope"]
        if required is not None:
            from src.table_contracts import sample_name
            from src.tool_capabilities import normalize_statistical_role

            def role(value):
                normalized = normalize_statistical_role(value)
                # Missing/unknown values are not evidence for a sample role.
                return normalized if str(value).strip().casefold() not in {"", "nan", "none", "na"} and normalized in {"sample", "qc", "blank"} else None

            embedded_role = next((column for column in df if str(column).casefold() == "role"), None)
            embedded = df[embedded_role].map(role).tolist() if embedded_role else [None] * len(samples)
            metadata_roles = {}
            if Path(metadata_csv).is_file():
                metadata = pd.read_csv(metadata_csv)
                columns = {str(column).strip().casefold(): column for column in metadata}
                sample_column = next((columns[key] for key in ("sample", "sample_id") if key in columns), None)
                role_column = next((columns[key] for key in ("sampletype", "sample_type", "role", "type", "class") if key in columns), None)
                if sample_column is not None and role_column is not None:
                    names = metadata[sample_column].map(sample_name)
                    if names.duplicated().any():
                        raise ValueError("PCA metadata sample-role binding contains duplicate sample IDs")
                    metadata_roles = dict(zip(names, metadata[role_column].map(role)))
            actual_roles = []
            for sample, embedded_value in zip(samples, embedded):
                declared = metadata_roles.get(sample_name(sample))
                if declared is not None and embedded_value is not None and declared != embedded_value:
                    raise ValueError(f"PCA score Role contradicts metadata for sample {sample}")
                actual_roles.append(declared if declared is not None else embedded_value)
            require_pca_score_scope(required, actual_roles, source=str(scores_csv))
    if Path(scores_csv).name == "pca_scores.csv":
        from agent_c.compat.plot_contract import pca_requested_scope, require_pca_score_scope
        required = pca_requested_scope(cfg)["scope"]
        if required is not None:
            from agent_c.compat.table_contracts import sample_name
            from agent_c.compat.tool_capabilities import normalize_statistical_role

            def role(value):
                normalized = normalize_statistical_role(value)
                # Missing/unknown values are not evidence for a sample role.
                return normalized if str(value).strip().casefold() not in {"", "nan", "none", "na"} and normalized in {"sample", "qc", "blank"} else None

            embedded_role = next((column for column in df if str(column).casefold() == "role"), None)
            embedded = df[embedded_role].map(role).tolist() if embedded_role else [None] * len(samples)
            metadata_roles = {}
            if Path(metadata_csv).is_file():
                metadata = pd.read_csv(metadata_csv)
                columns = {str(column).strip().casefold(): column for column in metadata}
                sample_column = next((columns[key] for key in ("sample", "sample_id") if key in columns), None)
                role_column = next((columns[key] for key in ("sampletype", "sample_type", "role", "type", "class") if key in columns), None)
                if sample_column is not None and role_column is not None:
                    names = metadata[sample_column].map(sample_name)
                    if names.duplicated().any():
                        raise ValueError("PCA metadata sample-role binding contains duplicate sample IDs")
                    metadata_roles = dict(zip(names, metadata[role_column].map(role)))
            actual_roles = []
            for sample, embedded_value in zip(samples, embedded):
                declared = metadata_roles.get(sample_name(sample))
                if declared is not None and embedded_value is not None and declared != embedded_value:
                    raise ValueError(f"PCA score Role contradicts metadata for sample {sample}")
                actual_roles.append(declared if declared is not None else embedded_value)
            require_pca_score_scope(required, actual_roles, source=str(scores_csv))
    cluster = cfg.get("cluster") if isinstance(cfg.get("cluster"), dict) else None

    if cluster and str(cluster.get("method") or "").lower() in {"kmeans", "k-means", "cluster"}:
        n_clusters = int(cluster.get("n") or cluster.get("k") or 3)
        n_clusters = max(2, min(12, n_clusters))
        n_features = min(scores.shape[1], max(2, n_clusters))
        try:
            from sklearn.cluster import KMeans

            model = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
            labels = model.fit_predict(scores[:, :n_features])
            groups = [f"Cluster_{int(i) + 1}" for i in labels]
            if isinstance(plot_config, dict):
                plot_config["color_by"] = "Cluster"
                plot_config["color_type"] = "nominal"
                plot_config["cluster"] = {"method": "kmeans", "n": n_clusters}
            return scores, groups, samples, axis_names
        except Exception:
            # sklearn 不可用时退回 metadata 列
            pass

    color_by = str(cfg.get("color_by") or "Group")
    embedded = {str(col).casefold(): col for col in df.columns
                if col in {"Group", "AnalysisGroup", "OriginalGroup", "Role"}}
    requested = color_by.casefold()
    if requested == "group" and Path(scores_csv).name == "pca_scores.csv" and "originalgroup" in embedded:
        requested = "originalgroup"
    if requested == "analysisgroup" and requested not in embedded and "group" in embedded:
        requested = "group"
    if requested in embedded:
        resolved_col = embedded[requested]
        if df[resolved_col].isna().any():
            raise ValueError(f"scores CSV contains missing {resolved_col} labels")
        groups = df[resolved_col].astype(str).tolist()
        if isinstance(plot_config, dict):
            plot_config.update(color_by=resolved_col, color_type="nominal", cluster=None)
        return scores, groups, samples, axis_names
    mapping_path = Path(scores_csv).parent / "_canonical_inputs/statistical_input_group_map.csv"
    analysis_view = Path(scores_csv).name in {"plsda_scores.csv", "oplsda_scores.csv"} and mapping_path.is_file()
    if analysis_view and color_by.casefold() in {"group", "analysisgroup", "originalgroup"}:
        groups, _, ctype = resolve_color_labels(samples, metadata_csv, color_by="Group")
        if color_by.casefold() == "originalgroup":
            resolved_col = "OriginalGroup"
        else:
            mapping_frame = pd.read_csv(mapping_path, dtype=str)
            if not {"Group", "AnalysisGroup"} <= set(mapping_frame) or mapping_frame["Group"].duplicated().any():
                raise ValueError("Supervised score analysis group mapping is malformed")
            mapping = dict(zip(mapping_frame["Group"], mapping_frame["AnalysisGroup"]))
            if any(str(group) not in mapping for group in groups):
                raise ValueError("Supervised score analysis group mapping does not cover plotted samples")
            groups = [mapping[str(group)] for group in groups]
            resolved_col = "AnalysisGroup"
    else:
        groups, resolved_col, ctype = resolve_color_labels(samples, metadata_csv, color_by=color_by)
    if isinstance(plot_config, dict):
        plot_config["color_by"] = resolved_col
        plot_config["color_type"] = ctype
        plot_config["cluster"] = None
    return scores, groups, samples, axis_names


def format_feature_token(value: Any) -> str:
    """Numeric feature IDs print as integers; ``21733.0`` is an ID, not a mass."""
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float) and np.isfinite(value) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        return text[:-2]
    return text


def _first_present(columns: list[str] | pd.Index, names: tuple[str, ...]) -> str | None:
    folded = {str(col).casefold(): str(col) for col in columns}
    for name in names:
        if name.casefold() in folded:
            return folded[name.casefold()]
    return None


def _annotation_lookup(data_dir: Path) -> dict[str, dict[str, Any]]:
    """Join feature ID to compound name / m/z / RT from tables next to the VIP file."""
    roots = [data_dir, data_dir.parent, data_dir.parent.parent]
    names = (
        "differential_feature_table.csv",
        "feature_annotations.csv",
        "feature_definitions.csv",
        "chemical_classes.csv",
        "library_match_cosine_result.csv",
        "feature_table.csv",
    )
    lookup: dict[str, dict[str, Any]] = {}
    seen: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for name in names:
            path = root / name
            if not path.is_file() or path in seen:
                continue
            seen.add(path)
            try:
                frame = pd.read_csv(path)
            except Exception:
                continue
            id_col = _first_present(frame.columns, ("feature_id", "Feature", "feature", "id"))
            if id_col is None:
                continue
            name_col = _first_present(
                frame.columns, ("compound_name", "CompoundName", "metabolite", "name", "annotation")
            )
            mz_col = _first_present(frame.columns, ("mz", "precursor_mz", "precursor mz"))
            rt_col = _first_present(frame.columns, ("rt_med", "rt", "retention_time", "RT"))
            for _, row in frame.iterrows():
                key = format_feature_token(row[id_col])
                slot = lookup.setdefault(key, {})
                if name_col and key:
                    text = str(row[name_col]).strip()
                    if text and text.casefold() not in {"nan", "none", "null"} and "name" not in slot:
                        slot["name"] = text
                if mz_col and "mz" not in slot:
                    mz = pd.to_numeric(row[mz_col], errors="coerce")
                    if pd.notna(mz):
                        slot["mz"] = float(mz)
                if rt_col and "rt" not in slot:
                    rt = pd.to_numeric(row[rt_col], errors="coerce")
                    if pd.notna(rt):
                        slot["rt"] = float(rt)
    return lookup


def vip_axis_labels(data_dir: str | Path, features: pd.Series) -> list[str]:
    """Y-axis text that can be traced back to a peak, not a bare float ID."""
    lookup = _annotation_lookup(Path(data_dir))
    labels = []
    for value in features:
        token = format_feature_token(value)
        rec = lookup.get(token, {})
        parts = []
        if rec.get("name"):
            parts.append(str(rec["name"]))
        if rec.get("mz") is not None:
            parts.append(f"m/z {rec['mz']:.4f}")
        if rec.get("rt") is not None:
            parts.append(f"RT {rec['rt']:.2f}")
        parts.append(token)
        labels.append(" | ".join(parts))
    return labels


def drop_pca_blank_samples(
    scores: np.ndarray,
    groups: list[Any],
    sample_names: list[str],
) -> tuple[np.ndarray, list[Any], list[str]]:
    """PCA display excludes blank/BK. QC and biological grades stay."""
    keep = []
    for index, (group, sample) in enumerate(zip(groups, sample_names)):
        group_text = str(group).strip()
        sample_text = str(sample).strip()
        if group_text.casefold() in {"bk", "blank", "blanks"} or group_text.upper().startswith("BK"):
            continue
        if re.match(r"(?i)^(BK|blank)([-_].*)?$", sample_text):
            continue
        keep.append(index)
    if not keep or len(keep) == len(sample_names):
        return scores, groups, sample_names
    chosen = np.asarray(keep)
    return scores[chosen], [groups[i] for i in keep], [sample_names[i] for i in keep]


def load_vip_display_frame(data_dir: str | Path, plot_config: dict[str, Any]) -> pd.DataFrame:
    """Rank a display copy; preserve the original complete VIP result file."""
    from agent_c.plotting.plot_theme import vip_display_top_n
    top_n = vip_display_top_n(plot_config)
    frame = pd.read_csv(Path(data_dir) / "vip_scores.csv")
    if not {"Feature", "VIP"} <= set(frame):
        raise ValueError("vip_scores.csv 缺少 Feature / VIP 列")
    frame["VIP"] = pd.to_numeric(frame["VIP"], errors="raise")
    valid = frame.dropna(subset=["VIP"])
    if not np.isfinite(valid["VIP"].to_numpy(float)).all():
        raise ValueError("VIP display values must be finite")
    return valid.sort_values("VIP", ascending=False, kind="mergesort").head(top_n)


def score_color_meta(plot_config: dict[str, Any] | None) -> tuple[str, str]:
    """返回 (legend_title, color_type)。"""
    cfg = plot_config if isinstance(plot_config, dict) else {}
    cluster = cfg.get("cluster") if isinstance(cfg.get("cluster"), dict) else None
    if cluster and str(cluster.get("method") or "").lower() in {"kmeans", "k-means", "cluster"}:
        return "Cluster", "nominal"
    color_by = str(cfg.get("color_by") or "Group")
    color_type = str(cfg.get("color_type") or "nominal")
    if color_type not in {"nominal", "quantitative"}:
        color_type = "nominal"
    return color_by, color_type


# R2Y/Q2/cumulative 不是某个成分的单成分解释率；没有明确解释率列时宁可为空。
# R2X 是 X 解释率，允许；裸 R2、R2Y、Q2 一律排除。
_EXPLAINED_VARIANCE_EXCLUDED_TOKENS = ("cumulative", "cum.", "cum_", "r2y", "q2")
_EXPLAINED_VARIANCE_PERCENT_TOKENS = ("percent", "pct", "%", "ratio_percent")
_EXPLAINED_VARIANCE_VALUE_TOKENS = ("explain", "variance", "r2x")


def _excluded_variance_column(name: str) -> bool:
    if any(token in name for token in _EXPLAINED_VARIANCE_EXCLUDED_TOKENS):
        return True
    # 裸 R2 含义不清（可能是 R2Y），只有 R2X 才接受为 X 解释率。
    return "r2" in name and "r2x" not in name


def _scores_plot_type(scores_csv: str | Path) -> str:
    name = Path(scores_csv).name.lower()
    if name.startswith("oplsda"):
        return "oplsda"
    if name.startswith("plsda"):
        return "plsda"
    if name.startswith("pca"):
        return "pca"
    return ""


def load_explained_variance(
    scores_csv: str | Path,
    *,
    plot_type: str | None = None,
) -> dict[str, Any]:
    """读取真实解释率 CSV，按列名判定单位，不用数值大小猜测。

    - 列名含 percent/pct/% → 数值即百分数；
    - 列名只含 explain/variance 而不含 percent → 视为比例并 ×100；
    - 列名含 cumulative/cum/R2Y/R2/Q2 → 明确排除，不得冒充单成分解释率；
    - 找不到明确解释率列时返回空 values，调用方不得编造。
    """
    pt = plot_type or _scores_plot_type(scores_csv)
    if not pt:
        return {"plot_type": "", "source": None, "values": {}, "unit": None, "components": [], "rejected_columns": []}
    path = Path(scores_csv).with_name(f"{pt}_explained_variance.csv")
    out: dict[str, Any] = {
        "plot_type": pt,
        "source": str(path) if path.is_file() else None,
        "values": {},
        "unit": None,
        "components": [],
        "rejected_columns": [],
    }
    if not path.is_file():
        return out
    try:
        frame = pd.read_csv(path)
    except Exception as exc:
        out["error"] = str(exc)
        return out
    if frame.empty:
        return out

    lower = {str(col).casefold(): str(col) for col in frame.columns}

    rejected = [orig for name, orig in lower.items() if _excluded_variance_column(name)]
    out["rejected_columns"] = rejected

    candidates = [
        (name, orig)
        for name, orig in lower.items()
        if any(token in name for token in _EXPLAINED_VARIANCE_VALUE_TOKENS)
        and not _excluded_variance_column(name)
    ]
    if not candidates:
        return out
    percent_candidates = [item for item in candidates if any(t in item[0] for t in _EXPLAINED_VARIANCE_PERCENT_TOKENS)]
    value_col = percent_candidates[0][1] if percent_candidates else candidates[0][1]
    is_percent = bool(percent_candidates)

    component_col = None
    for col in frame.columns:
        if col == value_col:
            continue
        if re.match(r"^(pc|comp|component)", str(col), flags=re.IGNORECASE):
            component_col = col
            break
    if component_col is None:
        for col in frame.columns:
            if col != value_col and not any(
                t in str(col).casefold() for t in _EXPLAINED_VARIANCE_EXCLUDED_TOKENS
            ):
                component_col = col
                break
    if component_col is None:
        return out

    values: dict[str, float] = {}
    for _, row in frame.iterrows():
        label = str(row[component_col]).strip()
        raw = pd.to_numeric(row[value_col], errors="coerce")
        if not label or pd.isna(raw):
            continue
        number = float(raw)
        if not np.isfinite(number) or not 0 <= number <= (100 if is_percent else 1):
            continue
        values[label] = number if is_percent else number * 100.0
    out["values"] = values
    out["components"] = list(values)
    out["unit"] = "percent" if is_percent else "fraction_to_percent"
    out["value_column"] = value_col
    out["component_column"] = str(component_col)
    return out


def annotate_axis_names_with_explained_variance(
    axis_names: list[str],
    variance: dict[str, Any],
) -> list[str]:
    """把真实解释率接入轴名；PLS-DA 明确标注为 X 解释率，绝不用 R2Y 冒充。"""
    values = variance.get("values") if isinstance(variance, dict) else None
    if not values:
        return list(axis_names)
    is_pls = str((variance or {}).get("plot_type") or "") == "plsda"
    out: list[str] = []
    for name in axis_names:
        pct = values.get(str(name))
        if pct is None:
            out.append(str(name))
            continue
        suffix = f"X {pct:.2f}%" if is_pls else f"{pct:.2f}%"
        out.append(f"{name} ({suffix})")
    return out

def _color_from_config(plot_config: dict[str, Any], key: str, fallback: str) -> str:
    colors = plot_config.get("colors") or {}
    if key in colors:
        return colors[key]
    palette = plot_config.get("palette") or {}
    if key in palette:
        return palette[key]
    return fallback


def render_volcano_plot_png(
    volcano_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    df = read_volcano_frame(volcano_csv)
    attach_statistics_audit(df, Path(volcano_csv).parent)
    prefer_adjusted = audited_use_fdr(df.attrs.get("statistics_audit")) is True
    explicit_y = (plot_config.get("field_mapping") or {}).get("y")
    df, y_title, p_cut, fc_cut = prepare_volcano_frame(
        normalize_volcano_columns(df, prefer_adjusted=prefer_adjusted, explicit_y=explicit_y),
        plot_config,
    )
    from agent_c.plotting.volcano_data import compact_volcano_config
    from matplotlib.ticker import MaxNLocator

    plot_config = compact_volcano_config(df, plot_config, p_cut, fc_cut)
    language = pl.language_of(plot_config)
    df["neglog10p"] = df["_y"]
    df["log2FC"] = df["_x"]
    sig_mask = df["_status"] != "Not significant"

    up_mask = sig_mask & df["log2FC"].gt(0)
    down_mask = sig_mask & df["log2FC"].lt(0)
    nonsig_mask = ~sig_mask
    up_color = _color_from_config(
        plot_config,
        "upregulated",
        _color_from_config(plot_config, "significant", "#E64B35"),
    )
    down_color = _color_from_config(plot_config, "downregulated", "#4DBBD5")
    nonsig_color = _color_from_config(plot_config, "nonsignificant", "#B0B0B0")
    selected_color = _color_from_config(plot_config, "selected_color", "#111827")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#666666")
    fs = plot_config.get("font_size") or {}
    marks = plot_config.get("marks") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, 6.5]
    size_sig = max(20, int(marks.get("size") or 55))
    size_ns = max(10, size_sig - 20)
    alpha_sig = float(marks.get("opacity") or 0.85)
    top_n = volcano_label_top_n(plot_config)

    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    # Reserve the plot area; an external legend must not squeeze the scatter panel.
    fig.subplots_adjust(left=.14, right=.98, bottom=.16, top=.90)
    position = ax.get_position()
    label_config = {**plot_config, "figure_size": [
        float(fig_w) * position.width * 72 / 90,
        float(fig_h) * position.height * 72 / 90,
    ]}
    if nonsig_mask.any():
        ax.scatter(
            df.loc[nonsig_mask, "log2FC"],
            df.loc[nonsig_mask, "neglog10p"],
            c=nonsig_color,
            s=size_ns,
            alpha=0.55,
            linewidths=0,
            label=pl.counted(pl.value_text("Not significant", language),
                             int(nonsig_mask.sum()), language),
            zorder=1,
        )
    if up_mask.any():
        ax.scatter(
            df.loc[up_mask, "log2FC"],
            df.loc[up_mask, "neglog10p"],
            c=up_color,
            s=size_sig,
            alpha=alpha_sig,
            linewidths=0.4,
            edgecolors="white",
            label=pl.counted(pl.value_text("Upregulated", language),
                             int(up_mask.sum()), language),
            zorder=3,
        )
    if down_mask.any():
        ax.scatter(
            df.loc[down_mask, "log2FC"],
            df.loc[down_mask, "neglog10p"],
            c=down_color,
            s=size_sig,
            alpha=alpha_sig,
            linewidths=0.4,
            edgecolors="white",
            label=pl.counted(pl.value_text("Downregulated", language),
                             int(down_mask.sum()), language),
            zorder=3,
        )
    # 联合 VIP 筛选只加描边环，颜色仍按单变量显著性，FDR-only 命中保持可见。
    if "_selected" in df.columns:
        selected_mask = sig_mask & df["_selected"].fillna(False).astype(bool)
        if selected_mask.any():
            ax.scatter(
                df.loc[selected_mask, "log2FC"],
                df.loc[selected_mask, "neglog10p"],
                facecolors="none",
                edgecolors=selected_color,
                s=size_sig * 2.2,
                linewidths=0.9,
                label=pl.counted(pl.value_text("Joint VIP selected", language),
                                 int(selected_mask.sum()), language),
                zorder=4,
            )
    # x=0 永远是有效参考线，与是否启用可选的 |FC| 阈值无关。
    zero_color = _color_from_config(plot_config, "zero_line_color", "#6b7280")
    ax.axvline(0.0, color=zero_color, linewidth=1.0, zorder=2)
    if fc_cut is not None and fc_cut > 0:
        ax.axvline(-fc_cut, color=threshold_color, linestyle="--", linewidth=1.2, zorder=2)
        ax.axvline(fc_cut, color=threshold_color, linestyle="--", linewidth=1.2, zorder=2)
    if p_cut is not None:
        y_thr = -np.log10(max(p_cut, 1e-300))
        ax.axhline(y_thr, color=threshold_color, linestyle="--", linewidth=1.2, zorder=2)

    # 标注 top 显著特征（代谢物 ID）；与 Vega 共用同一套确定性避让锚点。
    if top_n > 0 and feature_label_column(df) and sig_mask.any():
        for label in significant_label_rows(df, top_n, label_config):
            ax.plot(
                [float(label["x"]), float(label["leader_x"])],
                [float(label["y"]), float(label["leader_y"])],
                color="#999999", linewidth=.6, zorder=3,
            )
            ax.text(
                float(label["label_x"]), float(label["label_y"]), str(label["text"]),
                ha="center",
                va="center",
                fontsize=max(8, int(fs.get("label") or 10)),
                fontproperties=_cjk(fs.get("label", 10)),
                color="#333333",
                zorder=4,
            )

    thr_parts: list[str] = []
    if p_cut is not None:
        statistics = (df.attrs.get("statistics_audit") or {}).get("differential_statistics") or {}
        use_fdr = statistics.get("use_fdr")
        if not isinstance(use_fdr, bool):
            use_fdr = "padj" in (plot_config.get("thresholds") or {})
        thr_parts.append(f"{'padj' if use_fdr else 'p'}<{p_cut:g}")
    if fc_cut is not None:
        thr_parts.append(f"|{df.attrs.get('effect_label', 'log2FC')}|≥{fc_cut:g}")
    if thr_parts:
        ax.text(
            0.02,
            0.02,
            pl.thresholds_note(thr_parts, language),
            transform=ax.transAxes,
            fontsize=max(9, int(fs.get("label") or 10)),
            fontproperties=_cjk(fs.get("label", 10)),
            color="#555555",
            va="bottom",
        )

    legend = plot_config.get("legend") or {}
    if legend.get("show", True):
        position = legend.get("position", "right")
        legend_positions = {
            "right": {"loc": "upper left", "bbox_to_anchor": (1.02, 1.0)},
            "left": {"loc": "upper right", "bbox_to_anchor": (-.16, 1.0)},
            "top": {"loc": "lower center", "bbox_to_anchor": (.5, 1.14), "ncol": 2},
            "bottom": {"loc": "upper center", "bbox_to_anchor": (.5, -.18), "ncol": 2},
        }
        ax.legend(prop=_cjk(fs.get("legend", 10)), frameon=False,
                  **legend_positions.get(position, legend_positions["right"]))
    ax.set_title(
        pl.title_for("volcano", plot_config.get("title", "Volcano Plot"), language),
        fontproperties=_cjk(fs.get("title", 16), bold=True),
        pad=12,
        loc=plot_config.get("title_align", "left"),
    )
    ax.set_xlabel(pl.axis_text(df.attrs.get("effect_label") or "Effect size", language),
                  fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel(pl.axis_text(y_title, language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.tick_params(labelsize=fs.get("axis", 12))
    axes = plot_config["axes"]
    ax.set_xlim(axes["x_min"], axes["x_max"])
    ax.set_ylim(axes["y_min"], axes["y_max"])
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.grid(False)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#888888")
    ax.spines["bottom"].set_color("#888888")
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def build_echarts_volcano(volcano_csv: str | Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    df = read_volcano_frame(volcano_csv)
    attach_statistics_audit(df, Path(volcano_csv).parent)
    prefer_adjusted = audited_use_fdr(df.attrs.get("statistics_audit")) is True
    explicit_y = (plot_config.get("field_mapping") or {}).get("y")
    df, y_title, p_cut, fc_cut = prepare_volcano_frame(
        normalize_volcano_columns(df, prefer_adjusted=prefer_adjusted, explicit_y=explicit_y),
        plot_config,
    )
    df["neglog10p"] = df["_y"]
    df["log2FC"] = df["_x"]
    language = pl.language_of(plot_config)
    sig_mask = df["_status"] != "Not significant"
    label_col = feature_label_column(df)

    up_color = _color_from_config(
        plot_config,
        "upregulated",
        _color_from_config(plot_config, "significant", "#E64B35"),
    )
    down_color = _color_from_config(plot_config, "downregulated", "#4DBBD5")
    nonsig_color = _color_from_config(plot_config, "nonsignificant", "#B0B0B0")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    fs = plot_config.get("font_size") or {}
    series = []
    for label, mask, color in (
        ("Not significant", ~sig_mask, nonsig_color),
        ("Upregulated", sig_mask & df["log2FC"].gt(0), up_color),
        ("Downregulated", sig_mask & df["log2FC"].lt(0), down_color),
    ):
        if mask.any():
            points = []
            for _, row in df.loc[mask].iterrows():
                name = str(row[label_col]) if label_col else ""
                points.append({"value": [float(row["log2FC"]), float(row["neglog10p"])], "name": name})
            series.append(
                {
                    "name": pl.value_text(label, language),
                    "type": "scatter",
                    "symbolSize": 8,
                    "itemStyle": {"color": color},
                    "data": points,
                }
            )
    # x=0 参考线始终存在；|FC| 阈值线只在 producer 启用时出现。
    mark_lines: list[dict[str, Any]] = [{"xAxis": 0.0}]
    if fc_cut is not None and fc_cut > 0:
        mark_lines.extend([{"xAxis": -fc_cut}, {"xAxis": fc_cut}])
    if p_cut is not None:
        mark_lines.append({"yAxis": float(-np.log10(max(p_cut, 1e-300)))})
    if mark_lines and series:
        series[0]["markLine"] = {
            "silent": True,
            "symbol": ["none", "none"],
            "lineStyle": {"color": threshold_color, "type": "dashed", "width": 1.5},
            "label": {"show": False},
            "data": mark_lines,
        }
    return {
        "title": {"text": pl.title_for("volcano", plot_config.get("title", ""), language),
                  "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "item"},
        "legend": {"top": 10},
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {"name": pl.axis_text(df.attrs.get("effect_label") or "Effect size", language),
                  "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "yAxis": {"name": pl.axis_text(y_title, language),
                  "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "series": series,
    }


def _family_size_payload(
    nodes_csv: str | Path, *, language: str | None = None
) -> tuple[list[str], list[int], list[str]]:
    df = pd.read_csv(nodes_csv)
    col = "molecular_family" if "molecular_family" in df.columns else None
    if not col:
        raise ValueError("network_nodes.csv 缺少 molecular_family 列")
    counts: dict[str, int] = {}
    for fam in df[col].astype(str):
        counts[fam] = counts.get(fam, 0) + 1
    n_singletons = counts.pop("singleton", 0)
    sorted_fams = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    labels, sizes, colors = [], [], []
    for i, (fam, size) in enumerate(sorted_fams):
        labels.append(fam)
        sizes.append(size)
        colors.append(DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)])
    if n_singletons > 0:
        labels.append("singleton")
        sizes.append(n_singletons)
        colors.append("#cccccc")
    max_display = 30
    if len(sizes) > max_display:
        others = sum(sizes[max_display:])
        labels = labels[:max_display] + [pl.others_label(len(sizes) - max_display, language)]
        sizes = sizes[:max_display] + [others]
        colors = colors[:max_display] + ["#999999"]
    return labels, sizes, colors


def render_family_size_png(
    nodes_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    language = pl.language_of(plot_config)
    labels, sizes, colors = _family_size_payload(nodes_csv, language=language)
    palette = plot_config.get("palette") or {}
    for i, label in enumerate(labels):
        if label in palette:
            colors[i] = palette[label]
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [10.0, 5.0]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    bars = ax.bar(range(len(labels)), sizes, color=colors, edgecolor="white", linewidth=0.5)
    for bar, val in zip(bars, sizes):
        if val > 0:
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max(sizes) * 0.01,
                str(val),
                ha="center",
                va="bottom",
                fontproperties=_cjk(fs.get("label", 9)),
            )
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontproperties=_cjk(fs.get("label", 8)))
    ax.set_ylabel(pl.axis_text("Number of Nodes", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_xlabel(pl.axis_text("Molecular Family", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(pl.title_for("family_size", plot_config.get("title", ""), language),
                 fontproperties=_cjk(fs.get("title", 16), bold=True))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def build_echarts_bar(labels: list[str], sizes: list[int], colors: list[str], plot_config: dict[str, Any]) -> dict[str, Any]:
    fs = plot_config.get("font_size") or {}
    language = pl.language_of(plot_config)
    return {
        "title": {"text": pl.title_for(plot_config.get("plot_type"), plot_config.get("title", ""), language),
                  "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 60, "right": 20, "top": 70, "bottom": 100},
        "xAxis": {
            "type": "category",
            "data": labels,
            "axisLabel": {"rotate": 45, "fontSize": fs.get("label", 9)},
        },
        "yAxis": {"type": "value", "name": pl.text("count", language),
                  "nameTextStyle": {"fontSize": fs.get("axis", 12)}},
        "series": [
            {
                "type": "bar",
                "data": [{"value": s, "itemStyle": {"color": c}} for s, c in zip(sizes, colors)],
                "label": {"show": True, "position": "top", "fontSize": fs.get("label", 9)},
            }
        ],
    }


def render_degree_hist_png(
    nodes_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    df = pd.read_csv(nodes_csv)
    if "degree" in df.columns:
        degrees = df["degree"].dropna().astype(int).tolist()
    else:
        degrees = [1] * len(df)
    hist_color = _color_from_config(plot_config, "histogram_color", "#2ca02c")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    fs = plot_config.get("font_size") or {}
    language = pl.language_of(plot_config)
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, 5.0]
    avg_deg = float(np.mean(degrees)) if degrees else 0.0
    max_deg = max(degrees) if degrees else 0

    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    bins = range(0, max_deg + 2) if max_deg <= 20 else min(30, max_deg)
    ax.hist(degrees, bins=bins, color=hist_color, edgecolor="white", alpha=0.8, linewidth=0.5)
    ax.axvline(x=avg_deg, color=threshold_color, linestyle="--", linewidth=1.5,
               label=pl.rule_label("Mean", avg_deg, language, precision=1))
    ax.set_xlabel(pl.axis_text("Degree", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel(pl.axis_text("Number of Nodes", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(pl.title_for("degree_hist", plot_config.get("title", ""), language),
                 fontproperties=_cjk(fs.get("title", 16), bold=True))
    ax.legend(prop=_cjk(fs.get("legend", 10)))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out


def build_echarts_histogram(
    values: list[float],
    plot_config: dict[str, Any],
    *,
    x_name: str,
    vlines: list[tuple[float, str, str]] | None = None,
) -> dict[str, Any]:
    fs = plot_config.get("font_size") or {}
    language = pl.language_of(plot_config)
    hist_color = _color_from_config(plot_config, "histogram_color", "#4c72b0")
    series: list[dict[str, Any]] = [
        {
            "name": pl.text("distribution", language),
            "type": "bar",
            "data": list(np.histogram(values, bins=40)[0].astype(int)),
            "itemStyle": {"color": hist_color},
        }
    ]
    # 简化：用 bar 近似直方图 counts
    counts, edges = np.histogram(values, bins=40)
    centers = [(edges[i] + edges[i + 1]) / 2 for i in range(len(counts))]
    mark_lines = []
    if vlines:
        for x, name, color in vlines:
            mark_lines.append({"xAxis": x, "name": name, "lineStyle": {"color": color, "type": "dashed"}})
    return {
        "title": {"text": pl.title_for(plot_config.get("plot_type"), plot_config.get("title", ""), language),
                  "textStyle": {"fontSize": fs.get("title", 16)}},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 60, "right": 30, "top": 70, "bottom": 60},
        "xAxis": {"type": "category", "data": [f"{c:.2f}" for c in centers[:20]],
                  "name": pl.axis_text(x_name, language)},
        "yAxis": {"type": "value"},
        "series": [
            {
                "type": "bar",
                "data": counts.tolist(),
                "itemStyle": {"color": hist_color},
                "markLine": {"data": mark_lines} if mark_lines else None,
            }
        ],
    }


def render_cosine_hist_png(
    edges_csv: str | Path,
    plot_config: dict[str, Any],
    output_path: str | Path,
) -> Path:
    df = pd.read_csv(edges_csv)
    if "cosine" not in df.columns:
        raise ValueError("network_edges.csv 缺少 cosine 列")
    cosines = df["cosine"].dropna().to_numpy(dtype=float)
    hist_color = _color_from_config(plot_config, "histogram_color", "#4c72b0")
    threshold_color = _color_from_config(plot_config, "threshold_color", "#d62728")
    median_color = _color_from_config(plot_config, "median_color", "#ff7f0e")
    fs = plot_config.get("font_size") or {}
    language = pl.language_of(plot_config)
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, 5.0]
    median = float(np.median(cosines)) if len(cosines) else 0.0

    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), facecolor="white")
    ax.hist(cosines, bins=40, color=hist_color, edgecolor="white", alpha=0.8, linewidth=0.5)
    ax.axvline(x=0.7, color=threshold_color, linestyle="--", linewidth=1.5,
               label=f"{pl.text('threshold', language)} 0.7")
    ax.axvline(x=median, color=median_color, linestyle=":", linewidth=1.5,
               label=pl.rule_label("Median", median, language, precision=3))
    ax.set_xlabel(pl.axis_text("Cosine Similarity", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_ylabel(pl.axis_text("Frequency", language), fontproperties=_cjk(fs.get("axis", 12)))
    ax.set_title(pl.title_for("cosine_hist", plot_config.get("title", ""), language),
                 fontproperties=_cjk(fs.get("title", 16), bold=True))
    ax.legend(prop=_cjk(fs.get("legend", 10)))
    fig.tight_layout()
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    save_figure_png_svg(fig, out, bbox_inches="tight", write_pdf=False)
    plt.close(fig)
    return out
