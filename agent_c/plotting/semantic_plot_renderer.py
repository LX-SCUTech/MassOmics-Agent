"""Data-driven Vega-Lite rendering for semantically editable plots."""
from __future__ import annotations

import json
import hashlib
import math
import re
from pathlib import Path
from src.network_plot_data import (
    classification_sources, displayed_mass_differences, fbmn_group_stats,
    motif_peaks, recorded_limit, pearson_mask,
)
from typing import Any

import numpy as np
import pandas as pd

from agent_c.plotting import plot_language as pl
from agent_c.plotting.rank_axis import rank_spec
from agent_c.plotting.plot_edit_registry import TABLE_PLOT_TYPES, get_plot_spec, resolve_plot_data_file
from agent_c.plotting.plot_renderer import (
    _family_size_payload, volcano_point_areas,
    explained_variance_ratios,
    load_scores_and_groups,
    network_degrees,
    score_component_indices, single_score_axis,
)
from agent_c.plotting.plot_theme import (
    plot_config_path_for_png,
    publication_regions_requested,
    score_region_config,
    semantic_color_map,
)

VEGA_LITE_SCHEMA = "https://vega.github.io/schema/vega-lite/v5.json"
FONT_FAMILY = "Noto Sans CJK SC, Noto Sans CJK, Arial, sans-serif"


def vega_config_path_for_png(png_path: str | Path) -> Path:
    png = Path(png_path)
    return png.with_name(f"{png.stem}.vl.json")


def svg_path_for_png(png_path: str | Path) -> Path:
    return Path(png_path).with_suffix(".svg")


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _canonical_feature_id(value: Any) -> str:
    """Normalize CSV scalar IDs without turning distinct IDs into guesses."""
    if value is None or pd.isna(value):
        raise ValueError("feature ID is empty")
    text = str(value).strip()
    if not text:
        raise ValueError("feature ID is empty")
    if not re.fullmatch(r"[+-]?\d+\.0+", text):
        return text
    return text.split(".", 1)[0]


def _dimensions(plot_config: dict[str, Any]) -> tuple[int, int]:
    width, height = plot_config.get("figure_size") or [10.0, 8.0]
    return (
        max(360, min(1600, int(float(width) * 90))),
        max(280, min(1200, int(float(height) * 90))),
    )


def _axis(
    plot_config: dict[str, Any],
    axis_name: str,
    default_title: str,
    *,
    axis_type: str = "quantitative",
    zero: bool = False,
) -> dict[str, Any]:
    axes = plot_config.get("axes") or {}
    fs = plot_config.get("font_size") or {}
    language = pl.language_of(plot_config)
    title = pl.axis_text(axes.get(f"{axis_name}_title") or default_title, language)
    scale: dict[str, Any] = {"zero": zero}
    lower = _finite(axes.get(f"{axis_name}_min"))
    upper = _finite(axes.get(f"{axis_name}_max"))
    if lower is not None:
        scale["domainMin"] = lower
    if upper is not None:
        scale["domainMax"] = upper
    result: dict[str, Any] = {
        "type": axis_type,
        "title": title,
        "axis": {
            "titleFontSize": fs.get("axis", 12),
            "labelFontSize": fs.get("axis", 12),
        },
    }
    if axis_type == "quantitative":
        result["scale"] = scale
    return result


def _legend(plot_config: dict[str, Any], *, title: str | None = None) -> dict[str, Any] | None:
    legend = plot_config.get("legend") or {}
    if not legend.get("show", True):
        return None
    fs = plot_config.get("font_size") or {}
    orient = legend.get("position", "right")
    return {
        "title": pl.legend_text(title, pl.language_of(plot_config)) if title else title,
        "orient": orient,
        "labelFontSize": fs.get("legend", 11),
        "titleFontSize": fs.get("legend", 11),
    }


def _title_block(plot_config: dict[str, Any]) -> dict[str, Any]:
    fs = plot_config.get("font_size") or {}
    align = plot_config.get("title_align", "center")
    anchor_map = {"left": "start", "center": "middle", "right": "end"}
    return {
        "text": pl.title_for(
            plot_config.get("plot_type"), plot_config.get("title", ""), pl.language_of(plot_config)
        ),
        "font": FONT_FAMILY,
        "fontSize": fs.get("title", 16),
        "fontWeight": "bold",
        "anchor": anchor_map.get(align, "middle"),
        "align": align if align in {"left", "center", "right"} else "center",
    }


def _base_spec(plot_config: dict[str, Any], values: list[dict[str, Any]]) -> dict[str, Any]:
    width, height = _dimensions(plot_config)
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "width": width,
        "height": height,
        "background": "white",
        "padding": 12,
        "title": _title_block(plot_config),
        "data": {"values": values},
        "config": {
            "font": FONT_FAMILY,
            "axis": {
                "labelFont": FONT_FAMILY,
                "titleFont": FONT_FAMILY,
                "gridColor": "#e5e7eb",
                "domainColor": "#6b7280",
            },
            "legend": {
                "labelFont": FONT_FAMILY,
                "titleFont": FONT_FAMILY,
            },
            "view": {"stroke": None},
        },
    }


def _score_spec(
    plot_type: str,
    data_dir: Path,
    metadata_csv: Path | None,
    plot_config: dict[str, Any],
    *, scores_path: Path | None = None,
) -> dict[str, Any]:
    from agent_c.plotting.ggplot_score_plot import ggplot_axis_name, ggplot_title
    from agent_c.plotting.paper_plot_helpers import (
        ellipse_enabled,
        ellipse_polyline,
        ellipse_polyline_from_params,
        is_qc_label,
    )
    from agent_c.plotting.plot_renderer import score_color_meta
    from agent_c.plotting.plot_theme import resolve_score_style
    from agent_c.plotting.simca_score_plot import (
        SIMCA_ELLIPSE, SIMCA_SUBTITLE_SIZE,
        component_axis_label,
        hotelling_semi_axes,
        simca_title_lines,
    )

    from agent_c.plotting.plot_theme import scores_filename

    if scores_path is None:
        scores_path = resolve_plot_data_file(data_dir, scores_filename(plot_type))
    if scores_path is None:
        raise ValueError(f"缺少可核实的 {plot_type} 得分表")
    scores, groups, samples, axis_names = load_scores_and_groups(
        scores_path,
        metadata_csv,
        plot_config=plot_config,
    )
    roles = plot_config.get("_score_roles")
    single_component = scores.ndim == 2 and scores.shape[1] == 1 and plot_type in {"pca", "plsda"}
    if single_component:
        x_index, y_index = single_score_axis(plot_config), None
    else:
        x_index, y_index = score_component_indices(scores, plot_config)
    legend_title, color_type = score_color_meta(plot_config)
    language = pl.language_of(plot_config)
    localized_legend = pl.legend_text(legend_title, language)
    style = resolve_score_style(plot_config, plot_type=plot_type)
    if style == "original":
        from agent_c.plotting.original_score_plot import original_score_config
        plot_config = original_score_config(plot_config, plot_type)
    axes_cfg = plot_config.get("axes") or {}
    x_title = axis_names[x_index]
    y_title = (
        ("组别（显示分行，不是模型得分轴）" if language.startswith("zh")
         else "Group (display lanes; not a model score axis)")
        if single_component else axis_names[y_index]
    )
    if style == "ggplot":
        x_title = str(axes_cfg.get("x_title") or "").strip() or ggplot_axis_name(x_index, plot_type)
        if not single_component:
            y_title = str(axes_cfg.get("y_title") or "").strip() or ggplot_axis_name(y_index, plot_type)
    elif style == "simca":
        x_title = str(axes_cfg.get("x_title") or "").strip() or component_axis_label(x_index, plot_type)
        if not single_component:
            y_title = str(axes_cfg.get("y_title") or "").strip() or component_axis_label(y_index, plot_type)
    values = []
    for i in range(len(samples)):
        row: dict[str, Any] = {
            "x": float(scores[i, x_index]),
            "sample": str(samples[i]).replace(".mzML", "").replace(".mzml", ""),
        }
        if single_component:
            row["group"] = str(groups[i])
        else:
            row["y"] = float(scores[i, y_index])
        if color_type == "quantitative" and not single_component:
            try:
                row["color_value"] = float(groups[i])
            except (TypeError, ValueError):
                row["color_value"] = None
        elif color_type != "quantitative":
            row["group"] = str(groups[i])
        values.append(row)

    marks = plot_config.get("marks") or {}
    if color_type == "quantitative":
        color_encoding: dict[str, Any] = {
            "field": "color_value",
            "type": "quantitative",
            "scale": {"scheme": "viridis"},
            "legend": _legend(plot_config, title=legend_title),
        }
        tooltip = [
            {"field": "sample", "type": "nominal", "title": pl.text("sample", language)},
            {"field": "color_value", "type": "quantitative", "title": localized_legend, "format": ".4g"},
            {"field": "x", "type": "quantitative", "format": ".4g"},
            {"field": "y", "type": "quantitative", "format": ".4g"},
        ]
    else:
        ordered_groups = list(dict.fromkeys(str(group) for group in groups))
        palette = plot_config.get("palette") or {}
        resolved = semantic_color_map(ordered_groups, palette=palette, roles=roles)
        colors = [resolved[group] for group in ordered_groups]
        color_encoding = {
            "field": "group",
            "type": "nominal",
            "scale": {"domain": ordered_groups, "range": colors},
            "legend": _legend(plot_config, title=legend_title),
        }
        tooltip = [
            {"field": "sample", "type": "nominal", "title": pl.text("sample", language)},
            {"field": "group", "type": "nominal", "title": localized_legend},
            {"field": "x", "type": "quantitative", "format": ".4g"},
            {"field": "y", "type": "quantitative", "format": ".4g"},
        ]

    if single_component:
        group_axis_title = (
            "组别（显示分行，不是模型得分轴）" if language.startswith("zh")
            else "Group (display lanes; not a model score axis)"
        )
        group_order = list(dict.fromkeys(str(group) for group in groups))
        group_colors = semantic_color_map(group_order, palette=plot_config.get("palette"), roles=roles)
        point_encoding = {
            "x": {"field": "x", **_axis(plot_config, "x", x_title)},
            "y": {"field": "group", "type": "nominal", "title": group_axis_title,
                  "sort": group_order,
                  "axis": {"labelFontSize": (plot_config.get("font_size") or {}).get("axis", 12)}},
            "color": {"field": "group", "type": "nominal",
                      "scale": {"domain": group_order, "range": [group_colors[g] for g in group_order]},
                      "legend": None},
            "tooltip": [
                {"field": "sample", "type": "nominal", "title": pl.text("sample", language)},
                {"field": "group", "type": "nominal", "title": pl.legend_text(legend_title, language)},
                {"field": "x", "type": "quantitative", "format": ".4g",
                 "title": pl.axis_text(x_title, language)},
            ],
        }
    else:
        point_encoding = {
            "x": {"field": "x", **_axis(plot_config, "x", x_title)},
            "y": {"field": "y", **_axis(plot_config, "y", y_title)},
            "color": color_encoding,
            "tooltip": tooltip,
        }
    if color_type != "quantitative" and any(is_qc_label(g, roles) for g in groups):
        for row, group in zip(values, groups, strict=True):
            row["shape"] = "QC" if is_qc_label(group, roles) else "sample"
        point_encoding["shape"] = {"field": "shape", "type": "nominal", "legend": None,
                                   "scale": {"domain": ["sample", "QC"], "range": ["circle", "cross"]}}
    score_layers: list[dict[str, Any]] = []
    if not single_component and style in {"simca", "ggplot"} and color_type != "quantitative" and ellipse_enabled(plot_config):
        if style == "simca":
            # One origin-free Hotelling T2 ellipse, as in the SIMCA layout.
            params = hotelling_semi_axes(scores[:, x_index], scores[:, y_index])
            poly = ellipse_polyline_from_params(
                (params[0], params[1], 2 * params[2], 2 * params[3], 0.0)
            ) if params else []
            if poly:
                score_layers.append(
                    {
                        "data": {"values": poly},
                        "mark": {"type": "line", "color": SIMCA_ELLIPSE, "strokeWidth": 1.0},
                        "encoding": {
                            "x": {"field": "x", "type": "quantitative"},
                            "y": {"field": "y", "type": "quantitative"},
                            "order": {"field": "t", "type": "quantitative"},
                        },
                    }
                )
        else:
            for group in dict.fromkeys(str(g) for g in groups):
                if is_qc_label(group, roles):
                    continue
                mask = np.array([str(g) == group for g in groups])
                poly = ellipse_polyline(scores[mask, x_index], scores[mask, y_index])
                if len(poly) < 8:
                    continue
                score_layers.append(
                    {
                        "data": {"values": poly},
                        "mark": {
                            "type": "line",
                            "color": semantic_color_map(
                                [group], palette=plot_config.get("palette"), roles=roles
                            )[group],
                            "opacity": 0.35,
                            "strokeWidth": 1.2,
                        },
                        "encoding": {
                            "x": {"field": "x", "type": "quantitative"},
                            "y": {"field": "y", "type": "quantitative"},
                            "order": {"field": "t", "type": "quantitative"},
                        },
                    }
                )
    layers: list[dict[str, Any]] = score_layers + [
        {
            "mark": {
                "type": "point",
                "filled": True,
                "size": marks.get("size", 70),
                "opacity": marks.get("opacity", 0.85),
                "stroke": "white",
                "strokeWidth": 0.8,
            },
            "encoding": point_encoding,
        }
    ]
    if style == "ggplot" and not single_component and plot_config.get("size_by"):
        from agent_c.plotting.ggplot_score_plot import _point_area, resolve_ggplot_point_sizes

        sizes = resolve_ggplot_point_sizes(samples, metadata_csv, plot_config)
        if sizes is not None:
            numbers, column, breaks = sizes
            lo, hi = float(numbers.min()), float(numbers.max())
            for row, number in zip(values, numbers, strict=True):
                row["size_value"] = float(number)
            domain = sorted({lo, hi, *map(float, breaks)})
            layers[-1]["mark"].pop("size")
            point_encoding["size"] = {
                "field": "size_value", "type": "quantitative",
                "scale": {"domain": domain, "range": [_point_area(v, lo, hi) for v in domain]},
                "legend": _legend(plot_config, title=column),
            }
            point_encoding["tooltip"].append({"field": "size_value", "type": "quantitative", "title": column})
    if plot_config.get("show_sample_labels", True):
        label_y = (
            {"field": "group", "type": "nominal",
             "sort": list(dict.fromkeys(str(group) for group in groups))}
            if single_component else {"field": "y", "type": "quantitative"}
        )
        layers.append(
            {
                "mark": {
                    "type": "text",
                    "dy": -9,
                    "font": FONT_FAMILY,
                    "fontSize": (plot_config.get("font_size") or {}).get("label", 10),
                },
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": label_y,
                    "text": {"field": "sample", "type": "nominal"},
                },
            }
        )
    spec = _base_spec(plot_config, values)
    if style or single_component:
        # One payload drives the final PNG and SVG, so the preview and the
        # delivered figure cannot drift into two different score renderers.
        ratios = explained_variance_ratios(data_dir, plot_type, scores_path=scores_path)
        spec["usermeta"] = {
            "plot_type": plot_type,
            **({"score_style": style} if style else {}),
            "score_render": {
                "plot_type": plot_type,
                "style": style,
                "scores": scores.tolist(),
                "groups": [str(g) for g in groups],
                "group_roles": roles,
                "samples": [str(s) for s in samples],
                "axis_names": [str(name) for name in axis_names],
                "ratios_unit": "percent",
                "ratios": [None if not np.isfinite(v) else float(v) for v in ratios] or None,
                "metadata_csv": str(metadata_csv) if metadata_csv else None,
                **({"view_mode": "single_component_group_strip"} if single_component else {}),
            },
        }
    if style:
        if style == "ggplot":
            spec["title"] = {
                **spec["title"],
                "text": ggplot_title(plot_config, plot_type),
                "anchor": "start",
                "align": "left",
            }
            spec["config"]["view"] = {"stroke": "#111111", "strokeWidth": 1.0}
            spec["config"]["axis"]["grid"] = False
        elif style == "simca":
            line1, line2 = simca_title_lines(plot_config, plot_type, legend_title)
            spec["title"] = {
                **spec["title"],
                "text": line1,
                "subtitle": line2,
                "subtitleFontSize": SIMCA_SUBTITLE_SIZE,
                "anchor": "middle",
                "align": "center",
            }
            spec["config"]["view"] = {"stroke": "#7F7F7F", "strokeWidth": 0.8}
    if (not single_component and style in {"", "original"} and color_type != "quantitative"
            and publication_regions_requested(plot_config)):
        from agent_c.plotting.score_regions import score_regions

        xy = scores[:, [x_index, y_index]]
        region_config = score_region_config(plot_config)
        regions, region_audit = score_regions(xy, groups, region_config)
        region_layers = []
        for region in regions:
            group = region["group"]
            color = "#9BA3AA" if group is None else semantic_color_map([group], palette=plot_config.get("palette"), roles=roles)[group]
            region_layers.append({
                "data": {"values": [{"x": p[0], "y": p[1], "order": j}
                                    for j, p in enumerate(region["vertices"])]},
                "mark": {"type": "line", "color": color, "strokeWidth": .9,
                         "fill": color if region["method"] in {"hull", "ellipse_t"} else None,
                         "fillOpacity": .12},
                "encoding": {"x": {"field": "x", "type": "quantitative"},
                             "y": {"field": "y", "type": "quantitative"},
                             "order": {"field": "order", "type": "quantitative"}},
            })
        layers = region_layers + layers
        spec["usermeta"] = {
            **spec.get("usermeta", {}),
            "score_region_audit": region_audit,
            "score_region_config": region_config,
            "score_region_layers": [
                {"index": i, "group": r["group"], "method": r["method"]} for i, r in enumerate(regions)
            ],
            "components": [x_index + 1, y_index + 1],
            "axis_names": [axis_names[x_index], axis_names[y_index]],
        }
        spec["config"]["axis"]["grid"] = False
    spec["layer"] = layers
    return spec


def _volcano_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    from agent_c.plotting.volcano_data import (
        feature_label_column,
        load_volcano_frame,
        unclassified_label,
        significant_label_rows,
        volcano_label_top_n,
    )

    frame, y_title, p_cut, fc_cut = load_volcano_frame(data_dir, plot_config)
    plot_config = frame.attrs["label_layout_config"]
    language = pl.language_of(plot_config)
    x_title = frame.attrs.get("effect_label") or "Effect size"
    channel = str(plot_config.get("color_channel") or "").strip()
    color_type = str(plot_config.get("color_type") or "nominal")
    label_column = feature_label_column(frame)
    classified = frame.attrs["classification"] != "unclassified"
    has_selection = "_selected" in frame.columns

    values: list[dict[str, Any]] = []
    for _, row in frame.iterrows():
        item: dict[str, Any] = {
            "x": float(row["_x"]),
            "y": float(row["_y"]),
            "status": str(row["_status"]) if classified else None,
            "status_label": pl.value_text(str(row["_status"]), language) if classified else unclassified_label(language),
            "significant": bool(row["_significant"]) if classified else None,
        }
        if label_column:
            item["feature"] = str(row[label_column])
        for column in ("vip", "statistic", "pvalue", "padj", "log2FC", "neglog10p"):
            if column in frame.columns:
                value = _finite(row.get(column))
                if value is not None:
                    item[column] = value
        if has_selection:
            chosen = bool(row["_selected"]) if pd.notna(row["_selected"]) else False
            significant = bool(row["_significant"])
            item["selected"] = chosen
            # 三态如实区分：联合命中 / 未命中但单变量显著 / 未显著，
            # 不能把所有未命中者（含未显著点）都标成“仅单变量显著”。
            if chosen:
                item["selection"] = "Joint selected"
            elif significant:
                item["selection"] = "Univariate only"
            else:
                item["selection"] = "Not significant"
            item["selection_label"] = pl.value_text(item["selection"], language)
        values.append(item)

    tooltip: list[dict[str, Any]] = []
    if label_column:
        tooltip.append({"field": "feature", "type": "nominal", "title": pl.text("feature", language)})
    tooltip.extend([
        {"field": "x", "type": "quantitative", "format": ".4g", "title": pl.axis_text(x_title, language)},
        {"field": "y", "type": "quantitative", "format": ".4g", "title": pl.axis_text(y_title, language)},
        {"field": "status_label", "type": "nominal",
         "title": pl.text("univariate_significance", language)},
    ])
    if has_selection:
        tooltip.append({"field": "selection_label", "type": "nominal",
                        "title": pl.text("joint_vip_selection", language)})
    for column, title in (("padj", "FDR"), ("pvalue", "p-value"), ("vip", "VIP")):
        if column in frame.columns:
            tooltip.append({"field": column, "type": "quantitative", "format": ".3g", "title": title})

    colors = plot_config.get("colors") or {}
    marks = plot_config.get("marks") or {}
    spec = _base_spec(plot_config, values)
    point_mark = {
        "type": "point",
        "filled": True,
        "size": marks.get("size", 70),
        "opacity": marks.get("opacity", 0.85),
    }
    use_quant = color_type == "quantitative" or channel in {"log2FC", "neglog10p", "log2fc"}
    if use_quant:
        field = "neglog10p" if channel in {"neglog10p", "neglog10", ""} else "log2FC"
        if channel in {"log2FC", "log2fc", "fc"}:
            field = "log2FC"
        elif channel in {"neglog10p", "neglog10"}:
            field = "neglog10p"
        point_encoding = {
            "x": {"field": "x", **_axis(plot_config, "x", x_title)},
            "y": {"field": "y", **_axis(plot_config, "y", y_title)},
            "color": {
                "field": field,
                "type": "quantitative",
                "scale": {"scheme": "redyellowblue"},
                "legend": _legend(plot_config, title=field),
            },
            "tooltip": tooltip,
        }
    else:
        point_encoding = {
            "x": {"field": "x", **_axis(plot_config, "x", x_title)},
            "y": {"field": "y", **_axis(plot_config, "y", y_title)},
            "color": {
                "field": "status_label",
                "type": "nominal",
                "scale": {
                    "domain": [
                        pl.value_text("Upregulated", language),
                        pl.value_text("Downregulated", language),
                        pl.value_text("Not significant", language),
                    ],
                    "range": [
                        colors.get("upregulated", colors.get("significant", "#E64B35")),
                        colors.get("downregulated", "#4DBBD5"),
                        colors.get("nonsignificant", "#B0B0B0"),
                    ],
                },
                "legend": _legend(plot_config, title=None),
            },
            "tooltip": tooltip,
        }
    if not classified:
        point_encoding["color"] = {"value": colors.get("nonsignificant", "#808894")}
        spec["title"]["subtitle"] = unclassified_label(language)
    elif not use_quant:
        scale = point_encoding["color"]["scale"]
        scale["domain"].append(pl.value_text("Significant", language))
        scale["range"].append("#8064a2")
        observed = {row["status_label"] for row in values}
        entries = [(key, color) for key, color in zip(scale["domain"], scale["range"]) if key in observed]
        scale["domain"] = [key for key, _ in entries]
        scale["range"] = [color for _, color in entries]
    layers: list[dict[str, Any]] = []
    threshold_color = colors.get("threshold_color", "#d62728")
    zero_color = colors.get("zero_line_color", "#6b7280")
    # x=0 参考线始终存在；可选的 |FC| 阈值线只在 producer 启用时叠加。
    layers.append(
        {
            "data": {"values": [{"threshold": 0.0}]},
            "mark": {"type": "rule", "color": zero_color, "strokeWidth": 1.0},
            "encoding": {"x": {"field": "threshold", "type": "quantitative"}},
        }
    )
    if fc_cut is not None and fc_cut > 0:
        layers.append(
            {
                "data": {"values": [{"threshold": -fc_cut}, {"threshold": fc_cut}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [6, 4],
                    "strokeWidth": 1.5,
                    "color": threshold_color,
                },
                "encoding": {"x": {"field": "threshold", "type": "quantitative"}},
            }
        )
    if p_cut is not None:
        layers.append(
            {
                "data": {"values": [{"threshold": -np.log10(max(p_cut, 1e-300))}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [6, 4],
                    "strokeWidth": 1.5,
                    "color": threshold_color,
                },
                "encoding": {"y": {"field": "threshold", "type": "quantitative"}},
            }
        )
    areas = volcano_point_areas(frame)
    if areas is not None:
        for item, area in zip(values, areas, strict=True):
            item["vip_area"] = float(area)
        point_mark.pop("size", None)
        point_encoding["size"] = {"field": "vip_area", "type": "quantitative", "scale": None, "legend": None}
    layers.append({"mark": point_mark, "encoding": point_encoding})
    if has_selection:
        # 联合筛选只加描边区分，颜色仍按单变量显著性，FDR-only 命中不会被隐藏。
        point_mark["strokeWidth"] = 1.4
        point_encoding["stroke"] = {
            "field": "selection_label",
            "type": "nominal",
            "scale": {
                "domain": [
                    pl.value_text("Joint selected", language),
                    pl.value_text("Univariate only", language),
                    pl.value_text("Not significant", language),
                ],
                "range": [colors.get("selected_color", "#111827"), "#ffffff", "#ffffff"],
            },
            "legend": _legend(plot_config, title=pl.text("joint_vip_selection", language)),
        }
    labels = significant_label_rows(frame, volcano_label_top_n(plot_config), plot_config)
    if labels:
        layers.append({
            "data": {"values": labels},
            "mark": {"type": "rule", "color": "#999999", "strokeWidth": .6},
            "encoding": {
                "x": {"field": "x", **_axis(plot_config, "x", x_title)},
                "y": {"field": "y", **_axis(plot_config, "y", y_title)},
                "x2": {"field": "leader_x"}, "y2": {"field": "leader_y"},
            },
        })
        layers.append(
            {
                "data": {"values": labels},
                "mark": {
                    "type": "text",
                    "font": FONT_FAMILY,
                    "fontSize": (plot_config.get("font_size") or {}).get("label", 10),
                    "align": "center",
                    "baseline": "middle",
                    "color": "#333333",
                },
                "encoding": {
                    "x": {"field": "label_x", **_axis(plot_config, "x", x_title)},
                    "y": {"field": "label_y", **_axis(plot_config, "y", y_title)},
                    "text": {"field": "text", "type": "nominal"},
                },
            }
        )
    # Share fixed data-derived domains across points, reference lines and labels.
    for layer in layers:
        for axis in ("x", "y"):
            channel_spec = (layer.get("encoding") or {}).get(axis)
            if channel_spec is not None:
                bounds = plot_config["axes"]
                channel_spec["scale"] = {"zero": False, "nice": False,
                    "domain": [bounds[f"{axis}_min"], bounds[f"{axis}_max"]]}
                channel_spec.setdefault("axis", {})["tickCount"] = 5
    spec["layer"] = layers
    spec["usermeta"] = {
        "moa_axes": frame.attrs.get("rendered_axes") or {},
        "reference_metric": frame.attrs["reference_metric"],
        "supports_log2fc_reference": frame.attrs["supports_log2fc_reference"],
        "reference_lines": frame.attrs["reference_lines"],
        "n_points": int(len(frame)),
        "classification": frame.attrs["classification"],
        "n_significant": frame.attrs["coverage"]["total_significant"],
        **frame.attrs["coverage"],
        "n_joint_selected": frame.attrs["coverage"].get("total_selected"),
        "label_count": len(labels),
        "layout": {"figure_size": plot_config["figure_size"], "axes": plot_config["axes"]},
    }
    spec["config"]["axis"]["grid"] = False
    return spec


def _family_size_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    nodes = resolve_plot_data_file(data_dir, "network_nodes.csv")
    if nodes is None:
        raise ValueError("缺少 network_nodes.csv / fbmn_nodes.csv")
    labels, sizes, _defaults = _family_size_payload(
        nodes, language=pl.language_of(plot_config)
    )
    palette = plot_config.get("palette") or {}
    resolved = semantic_color_map(labels, palette=palette)
    values = [
        {"family": label, "count": int(size), "color": resolved[label], "order": i}
        for i, (label, size) in enumerate(zip(labels, sizes))
    ]
    spec = _base_spec(plot_config, values)
    family_count_axis = _axis(plot_config, "y", "Number of Nodes", zero=True)
    family_count_axis["scale"]["domainMax"] = max(sizes, default=1) * 1.15
    family_count_axis["axis"].update(grid=False, domain=False, ticks=False)
    spec["layer"] = [
        {
            "mark": {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85)},
            "encoding": {
                "x": {
                    "field": "family",
                    **_axis(plot_config, "x", "Molecular Family", axis_type="nominal"),
                    "sort": {"field": "order", "order": "ascending"},
                    "axis": {
                        "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                        "labelFontSize": min(8, (plot_config.get("font_size") or {}).get("label", 10)),
                        "labelAngle": -65,
                        "labelOffset": 24,
                        "ticks": False,
                        "domain": False,
                        **({"labelExpr": f"datum.label === {json.dumps(labels[-1], ensure_ascii=False)} ? 'Others' : datum.label"}
                           if labels and str(labels[-1]).casefold().startswith(("others (", "其他（")) else {}),
                    },
                },
                "y": {"field": "count", **family_count_axis},
                "color": {"field": "color", "type": "nominal", "scale": None, "legend": None},
                "tooltip": [
                    {"field": "family", "type": "nominal"},
                    {"field": "count", "type": "quantitative"},
                ],
            },
        },
        {
            "mark": {
                "type": "text",
                "dy": -8,
                "font": FONT_FAMILY,
                "fontSize": (plot_config.get("font_size") or {}).get("label", 10),
            },
            "encoding": {
                "x": {"field": "family", "type": "nominal", "sort": {"field": "order"}},
                "y": {"field": "count", "type": "quantitative"},
                "text": {"field": "count", "type": "quantitative"},
            },
        },
    ]
    return spec


def _precursor_mass_diff_values(data_dir: Path) -> list[float]:
    nodes_path = resolve_plot_data_file(data_dir, "network_nodes.csv")
    edges_path = resolve_plot_data_file(data_dir, "network_edges.csv")
    if nodes_path is None or edges_path is None:
        raise ValueError("缺少 network/fbmn nodes 或 edges CSV，无法计算前体质量差")
    nodes = pd.read_csv(nodes_path, dtype={"feature_id": "string"})
    edges = pd.read_csv(edges_path, dtype={"source": "string", "target": "string"})
    if "feature_id" not in nodes.columns or "precursor_mz" not in nodes.columns:
        raise ValueError("nodes CSV 缺少 feature_id / precursor_mz")
    if "source" not in edges.columns or "target" not in edges.columns:
        raise ValueError("edges CSV 缺少 source / target")
    mz_map = {
        _canonical_feature_id(feature_id): float(precursor_mz)
        for feature_id, precursor_mz in zip(nodes["feature_id"].tolist(), nodes["precursor_mz"].tolist())
        if pd.notna(precursor_mz) and float(precursor_mz) > 0
    }
    diffs: list[float] = []
    for source, target in zip(edges["source"].tolist(), edges["target"].tolist()):
        a = mz_map.get(_canonical_feature_id(source))
        b = mz_map.get(_canonical_feature_id(target))
        if a is None or b is None:
            raise ValueError("前体质量差连线找不到对应的节点质量")
        delta = abs(a - b)
        diffs.append(delta)
    return displayed_mass_differences(diffs)


def _histogram_spec(
    plot_type: str,
    data_dir: Path,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    if plot_type == "degree_hist":
        nodes = resolve_plot_data_file(data_dir, "network_nodes.csv")
        if nodes is None:
            raise ValueError("缺少 network_nodes.csv / fbmn_nodes.csv")
        values_array = network_degrees(pd.read_csv(nodes, dtype={"degree": str}))
        x_title, y_title = "Degree", "Number of Nodes"
        rules = [("Mean", float(np.mean(values_array)), "threshold_color")]
    elif plot_type == "precursor_mass_diff":
        values_array = _precursor_mass_diff_values(data_dir)
        x_title, y_title = "Δm/z (Da)", "Frequency"
        rules = [
            ("Median", float(np.median(values_array)) if values_array else 0.0, "median_color"),
        ]
    else:
        edges = resolve_plot_data_file(data_dir, "network_edges.csv")
        if edges is None:
            raise ValueError("缺少 network_edges.csv / fbmn_edges.csv")
        frame = pd.read_csv(edges)
        if "cosine" not in frame.columns:
            raise ValueError("edges CSV 缺少 cosine 列")
        values_array = frame["cosine"].dropna().astype(float).tolist()
        x_title, y_title = "Cosine Similarity", "Number of Edges"
        rules = []
        limit = recorded_limit(frame, "min_cosine")
        if limit is not None:
            rules.append(("Threshold", limit, "threshold_color"))
        if values_array:
            rules.append(("Median", float(np.median(values_array)), "median_color"))
    values = [{"value": value} for value in values_array if _finite(value) is not None]
    x_axis = _axis(plot_config, "x", x_title)
    if not values:
        raise ValueError("直方图没有有效数据")
    colors = plot_config.get("colors") or {}
    language = pl.language_of(plot_config)
    bins = (plot_config.get("histogram") or {}).get("bins", 40)
    layers: list[dict[str, Any]] = [
        {
            "mark": {
                "type": "bar",
                "color": colors.get("histogram_color", "#4c72b0"),
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
            },
            "encoding": {
                "x": {
                    "field": "value",
                    "bin": {"maxbins": bins},
                    **x_axis,
                },
                "y": {
                    "aggregate": "count",
                    **_axis(plot_config, "y", y_title, zero=True),
                },
                "tooltip": [{"aggregate": "count", "type": "quantitative",
                             "title": pl.text("count", language)}],
            },
        }
    ]
    for label, value, color_key in rules:
        layers.append(
            {
                "data": {"values": [{"rule": value, "label": pl.rule_label(label, value, language)}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [6, 4],
                    "strokeWidth": 2,
                    "color": colors.get(color_key, "#d62728"),
                },
                "encoding": {
                    "x": {"field": "rule", "type": "quantitative"},
                    "tooltip": [{"field": "label", "type": "nominal"}],
                },
            }
        )
    spec = _base_spec(plot_config, values)
    spec["layer"] = layers
    return spec


def vip_reference_layer(threshold: float, colors: dict) -> dict:
    return {
        "data": {"values": [{"threshold": threshold, "label": f"VIP = {threshold:g}"}]},
        "mark": {"type": "rule", "strokeDash": [5, 4], "strokeWidth": 1.4,
                 "color": colors.get("threshold_color", "#666666")},
        "encoding": {"x": {"field": "threshold", "type": "quantitative"},
                     "tooltip": [{"field": "label", "type": "nominal"}]},
    }


def _vip_bar_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    from agent_c.plotting.plot_renderer import load_vip_display_frame
    top = load_vip_display_frame(data_dir, plot_config)
    values = [
        {"feature": str(row["Feature"]), "vip": float(row["VIP"]), "order": index}
        for index, (_, row) in enumerate(top.iterrows())
    ]
    colors = plot_config.get("colors") or {}
    bar_color = colors.get("bar_color", "#3C5488")
    spec = _base_spec(plot_config, values)
    spec["mark"] = {
        "type": "bar",
        "color": bar_color,
        "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
    }
    spec["encoding"] = {
        "y": {
            "field": "feature",
            **_axis(plot_config, "y", "Feature", axis_type="nominal"),
            "sort": {"field": "order", "order": "ascending"},
        },
        "x": {"field": "vip", **_axis(plot_config, "x", "VIP", zero=True)},
        "tooltip": [
            {"field": "feature", "type": "nominal"},
            {"field": "vip", "type": "quantitative", "format": ".3f"},
        ],
    }
    from agent_c.plotting.plot_theme import vip_threshold_from_config
    threshold = vip_threshold_from_config(plot_config)
    if threshold is not None:
        spec["layer"] = [{"mark": spec.pop("mark"), "encoding": spec.pop("encoding")},
                         vip_reference_layer(threshold, colors)]
    return rank_spec(spec, plot_config)


def _rf_importance_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    filename = str(plot_config.get("source_file") or "statistical_analysis_dl_result.csv")
    if Path(filename).name != filename or "\\" in filename:
        raise ValueError("RF source_file must be a filename within data_dir")
    source = data_dir / filename
    if not source.resolve().is_relative_to(data_dir.resolve()):
        raise ValueError("RF source_file must remain within data_dir")
    mapping = plot_config.get("field_mapping") or {"x": "feature_id", "y": "importance"}
    feature_column, value_column = mapping["x"], mapping["y"]
    frame = pd.read_csv(source, dtype={feature_column: str}, keep_default_na=False)
    if feature_column not in frame or value_column not in frame:
        raise ValueError("RF data is missing feature or importance columns")
    frame[feature_column] = frame[feature_column].str.strip()
    if frame[feature_column].eq("").any() or frame[feature_column].duplicated().any():
        raise ValueError("随机森林特征编号为空或重复")
    frame[value_column] = pd.to_numeric(frame[value_column], errors="raise")
    if not np.isfinite(frame[value_column]).all():
        raise ValueError("随机森林特征重要性存在无效值")
    sort_column = plot_config.get("sort_by") or value_column
    frame = frame.sort_values(sort_column, ascending=plot_config.get("sort_order", "desc") == "asc")
    limit = int(plot_config.get("limit") or (plot_config.get("marks") or {}).get("top_n") or 30)
    if limit < 1:
        raise ValueError("RF plot limit must be positive")
    values = [
        {"feature": str(row[feature_column]), "importance": float(row[value_column]), "order": index}
        for index, (_, row) in enumerate(frame.head(limit).iterrows())
    ]
    if not values:
        raise ValueError("RF data has no finite importance values")
    spec = _base_spec(plot_config, values)
    spec["mark"] = {"type": "bar", "color": (plot_config.get("colors") or {}).get("bar_color", "#3C5488")}
    spec["encoding"] = {
        "y": {"field": "feature", **_axis(plot_config, "y", feature_column, axis_type="nominal"),
              "sort": {"field": "order", "order": "ascending"}},
        "x": {"field": "importance", **_axis(plot_config, "x", value_column, zero=True)},
    }
    return rank_spec(spec, plot_config)


def _empty_selection_panel_spec(
    plot_config: dict[str, Any], evidence: dict[str, Any]
) -> dict[str, Any]:
    """Validated zero-hit differential panel: readable text instead of an empty heatmap."""
    language = pl.language_of(plot_config)
    lines = [str(evidence.get("message") or "No features meet the configured selection criteria")]
    lines.append(pl.text("selected_features_count", language,
                         count=int(evidence.get("selected_count", 0))))
    threshold_text = str(evidence.get("threshold_text") or "").strip()
    if threshold_text:
        lines.append(threshold_text)
    values = [
        {"label": text, "slot": len(lines) - index, "count": 0}
        for index, text in enumerate(lines)
    ]
    spec = _base_spec(plot_config, values)
    spec["layer"] = [
        {
            "mark": {
                "type": "text",
                "font": FONT_FAMILY,
                "fontSize": 18,
                "align": "center",
                "baseline": "middle",
            },
            "encoding": {
                "text": {"field": "label", "type": "nominal"},
                "y": {"field": "slot", "type": "quantitative", "axis": None},
                "x": {"datum": 0, "type": "quantitative", "axis": None},
            },
        }
    ]
    return spec


def _heatmap_vip_spec(data_dir: Path, plot_config: dict[str, Any], metadata_csv=None) -> dict[str, Any]:
    from agent_c.plotting.heatmap_data import load_heatmap_frame

    ranked = plot_config.get("heatmap_presentation") == "vip_ranked_columns"
    if ranked:
        from .vip_heatmap import ranked_vip_data
        frame, _, audit = ranked_vip_data(data_dir, plot_config, metadata_csv)
    else:
        frame = load_heatmap_frame(data_dir, plot_config)
    if frame.empty:
        evidence = frame.attrs.get("empty_differential_evidence")
        if not evidence:
            raise ValueError("热图矩阵无有效数值")
        return _empty_selection_panel_spec(plot_config, evidence)
    has_limit = "display_top_n" in plot_config or "top_n" in (plot_config.get("marks") or {})
    if not ranked and has_limit and frame.attrs.get("source_path", "").endswith("heatmap_top_vip_matrix.csv"):
        from .plot_theme import vip_display_top_n
        limit = vip_display_top_n(plot_config)
        path = data_dir / "vip_scores.csv"
        if path.is_file():
            ranks = pd.read_csv(path, dtype={"Feature": str}, keep_default_na=False)
            if not {"Feature", "VIP"} <= set(ranks) or ranks.Feature.duplicated().any():
                raise ValueError("VIP 表缺少唯一的特征编号或分数")
            ranks["VIP"] = pd.to_numeric(ranks["VIP"], errors="raise")
            ids = ranks.dropna(subset=["VIP"]).sort_values("VIP", ascending=False, kind="stable").Feature
            if not set(frame.index).issubset(set(ids)):
                raise ValueError("VIP 排名无法覆盖矩阵特征")
            frame = frame.loc[ids[ids.isin(frame.index)].head(limit).tolist()]
        else:
            frame = frame.head(limit)
    values: list[dict[str, Any]] = []
    for feature, row in frame.iterrows():
        for sample, value in row.items():
            number = _finite(value)
            if number is None:
                continue
            values.append(
                {
                    "feature": str(feature),
                    "sample": str(sample),
                    "value": number,
                }
            )
    if not values:
        raise ValueError("热图矩阵无有效数值")
    spec = _base_spec(plot_config, values)
    width, height = _dimensions(plot_config)
    spec["width"] = max(width, min(1400, 24 * max(8, frame.shape[1])))
    spec["height"] = max(height, min(1200, 18 * max(8, frame.shape[0])))
    spec["mark"] = "rect"
    spec["encoding"] = {
        "x": {
            "field": "sample", "sort": list(frame.columns),
            **_axis(plot_config, "x", "Sample", axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
                "labelAngle": -45,
            },
        },
        "y": {
            "field": "feature", "sort": list(frame.index),
            **_axis(plot_config, "y", "Feature", axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
            },
        },
        "color": {
            "field": "value",
            "type": "quantitative",
            "scale": {"scheme": {"RdBu_r": "redblue", "YlOrRd": "yelloworangered"}.get(plot_config.get("cmap"), plot_config.get("cmap") or "viridis"), "reverse": plot_config.get("cmap") == "RdBu_r"},
            "legend": _legend(
                plot_config,
                title=pl.axis_text(frame.attrs.get("value_label", "Intensity"),
                                   pl.language_of(plot_config)),
            ),
        },
        "tooltip": [
            {"field": "feature", "type": "nominal"},
            {"field": "sample", "type": "nominal"},
            {"field": "value", "type": "quantitative", "format": ".4g"},
        ],
    }
    if ranked:
        spec["usermeta"] = {"ranked_vip": audit}
        if audit["sample_groups"]:
            groups = dict(zip(audit["samples"], audit["sample_groups"], strict=True))
            for row in values:
                row["group"] = groups[row["sample"]]
            spec["encoding"]["tooltip"].append({"field": "group", "type": "nominal"})
    elif metadata_csv:
        meta = pd.read_csv(metadata_csv, dtype=str, keep_default_na=False)
        if not {"Sample", "Group"} <= set(meta):
            raise ValueError("样本表缺少 Sample 或 Group，无法核实热图分组")
        def key(value):
            return str(value).removesuffix(".mzML").removesuffix(".mzml")
        keys = meta["Sample"].map(key)
        if keys.duplicated().any() or any(meta[k].str.strip().eq("").any() for k in ("Sample", "Group")):
            raise ValueError("样本表重复或分组缺失")
        mapping = dict(zip(keys, meta["Group"]))
        for row in values:
            if key(row["sample"]) not in mapping:
                raise ValueError(f"样本表缺少热图样本 {row['sample']}")
            row["group"] = mapping[key(row["sample"])]
        spec["encoding"]["tooltip"].append({"field": "group", "type": "nominal"})
        spec["encoding"]["x"]["axis"]["labelExpr"] = (
            json.dumps({s: f"{s} ({mapping[key(s)]})" for s in frame.columns}, ensure_ascii=False)
            + "[datum.label]")
    return spec


def _join_topology_node_attrs(data_dir: Path, layout: pd.DataFrame) -> pd.DataFrame:
    """将 fbmn_nodes / enhanced_nodes / network_nodes 属性 join 到 layout。"""
    out = layout.copy()
    if out["node_id"].isna().any() or out["node_id"].duplicated().any():
        raise ValueError("布局表含缺失或重复的节点编号")
    out["node_id"] = out["node_id"].astype(str)
    path = resolve_plot_data_file(data_dir, "network_nodes.csv")
    if path is None:
        return out
    extra = resolve_plot_data_file(data_dir, "enhanced_nodes.csv")
    ids = None
    for node_path in dict.fromkeys(p for p in (path, extra) if p):
        nodes = pd.read_csv(node_path, dtype={"degree": str, "node_id": str, "feature_id": str, "id": str})
        id_col = next((c for c in ("feature_id", "node_id", "id") if c in nodes), None)
        if id_col is None or nodes[id_col].isna().any() or nodes[id_col].duplicated().any():
            raise ValueError(f"{node_path.name} 节点编号缺失或重复")
        nodes = nodes.set_index(id_col)
        if ids is None:
            ids = set(nodes.index)
            if not set(out["node_id"]) <= ids:
                raise ValueError("布局表与节点表编号不匹配")
        elif set(nodes.index) != ids:
            raise ValueError("增强节点表与原节点表编号不匹配")
        if "degree" in nodes:
            nodes["degree"] = network_degrees(nodes)
        for col in ("degree", "chemical_category", "category_confidence", "log2FC", "log2fc", "molecular_family"):
            if col not in nodes:
                continue
            key = "log2FC" if col == "log2fc" else col
            matched = out["node_id"].map(nodes[col])
            if key not in out:
                out[key] = matched
            elif key == "degree":
                if network_degrees(out) != matched.tolist():
                    raise ValueError("布局表与节点表的 degree 不一致")
            else:
                both = out[key].notna() & matched.notna()
                if (out.loc[both, key] != matched[both]).any():
                    raise ValueError(f"节点属性 {key} 不一致")
                out[key] = out[key].fillna(matched)
    return out


def _circular_family_layout(nodes: pd.DataFrame, id_col: str) -> pd.DataFrame:
    """可选布局，同家族聚成一圈，家族之间再排一圈。"""
    family_col = next((k for k in ("molecular_family", "family") if k in nodes), None)
    families = (
        list(dict.fromkeys(str(v) for v in nodes[family_col].fillna("singleton")))
        if family_col
        else ["all"]
    )
    rows: list[dict[str, Any]] = []
    for f_index, family in enumerate(families):
        angle = 2 * math.pi * f_index / max(1, len(families))
        cx, cy = math.cos(angle) * len(families), math.sin(angle) * len(families)
        members = (
            nodes[nodes[family_col].fillna("singleton").astype(str) == family]
            if family_col
            else nodes
        )
        count = max(1, len(members))
        for m_index, (_, row) in enumerate(members.iterrows()):
            theta = 2 * math.pi * m_index / count
            rows.append(
                {
                    "node_id": str(row[id_col]),
                    "x": cx + math.cos(theta) * math.sqrt(count) * 0.4,
                    "y": cy + math.sin(theta) * math.sqrt(count) * 0.4,
                }
            )
    return pd.DataFrame(rows)


def _derive_network_layout(data_dir: Path, plot_config: dict[str, Any]) -> pd.DataFrame:
    """B 的 FBMN 未落盘坐标时，从节点表与边表现算一份确定性布局。"""
    nodes_path = resolve_plot_data_file(data_dir, "network_nodes.csv")
    if nodes_path is None:
        raise ValueError("缺少 network_layout.csv，且无节点表可派生布局")
    nodes = pd.read_csv(nodes_path, dtype={"degree": str, "node_id": str, "feature_id": str, "id": str})
    if "degree" in nodes:
        nodes["degree"] = network_degrees(nodes)
    id_col = next((c for c in ("feature_id", "node_id", "id") if c in nodes.columns), None)
    if id_col is None:
        raise ValueError("节点表缺少 feature_id / node_id 列，无法派生布局")
    if nodes[id_col].isna().any() or nodes[id_col].duplicated().any():
        raise ValueError("网络节点编号为空或重复")
    all_nodes = set(nodes[id_col])
    hidden = 0
    if plot_config.get("hide_isolates") and "degree" in nodes:
        hidden = int(nodes["degree"].eq(0).sum())
        nodes = nodes.loc[nodes["degree"] > 0]
    max_nodes = int((plot_config.get("marks") or {}).get("top_n") or 1500)
    if len(nodes) > max_nodes:
        if "degree" in nodes.columns:
            nodes = nodes.nlargest(max_nodes, "degree")
        else:
            nodes = nodes.head(max_nodes)

    if nodes.empty:
        raise ValueError("没有符合显示要求的节点")
    edges_path = resolve_plot_data_file(data_dir, "network_edges.csv")
    edges = None
    if edges_path is not None:
        edges = pd.read_csv(edges_path, dtype={"source": str, "target": str})
        if not {"source", "target"}.issubset(edges.columns):
            raise ValueError("网络缺少连线起点或终点")
        if not (set(edges["source"]) | set(edges["target"])) <= all_nodes:
            raise ValueError("网络边表和节点编号不匹配")
    if plot_config.get("network_layout") == "family_ring":
        layout = _circular_family_layout(nodes, id_col)
        layout.attrs["isolate_counts"] = (hidden, len(all_nodes))
        return layout
    try:
        import networkx as nx
    except ImportError as exc:
        raise ValueError("缺少 network_layout.csv，且未安装 networkx 无法派生布局") from exc

    graph = nx.Graph()
    keep = {str(v) for v in nodes[id_col]}
    graph.add_nodes_from(sorted(keep))
    if edges is not None:
        for _, row in edges.iterrows():
            src, target = str(row["source"]), str(row["target"])
            if src in keep and target in keep:
                weight = _finite(row.get("cosine"))
                graph.add_edge(src, target, **({"weight": weight} if weight is not None else {}))
    if not graph:
        raise ValueError("没有符合显示要求的节点")
    positions = nx.spring_layout(graph, seed=42, weight="weight")
    layout = pd.DataFrame(
        [{"node_id": node, "x": float(xy[0]), "y": float(xy[1])} for node, xy in positions.items()]
    )
    layout.attrs["isolate_counts"] = (hidden, len(all_nodes))
    return layout


def _network_layout_frame(data_dir: Path, plot_config: dict[str, Any]) -> pd.DataFrame:
    """优先用 B 落盘的 network_layout.csv，否则从节点/边表现算。"""
    layout_path = resolve_plot_data_file(data_dir, "network_layout.csv")
    if layout_path is not None:
        layout = pd.read_csv(layout_path, dtype={"degree": str, "node_id": str, "feature_id": str, "id": str})
        if {"node_id", "x", "y"}.issubset(layout.columns):
            return layout
        if Path(layout_path).name == "network_layout.csv":
            raise ValueError("network_layout.csv 缺少 node_id / x / y 列")
    return _derive_network_layout(data_dir, plot_config)


def _network_topology_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    layout = _network_layout_frame(data_dir, plot_config)
    counts = layout.attrs.get("isolate_counts")
    layout = _join_topology_node_attrs(data_dir, layout)
    title = _title_block(plot_config)
    if plot_config.get("hide_isolates"):
        if "degree" not in layout:
            raise ValueError("缺少实际节点度，无法识别孤立节点")
        layout["degree"] = network_degrees(layout)
        hidden, total = counts or (int(layout["degree"].eq(0).sum()), len(layout))
        layout = layout.loc[layout["degree"] > 0]
        if hidden:
            label = "已隐藏孤立节点" if pl.language_of(plot_config) == "zh" else "Isolates hidden"
            title["subtitle"] = f"{label} {hidden}/{total}"
    if plot_config.get("network_layout") == "family_ring" and counts is None and not layout.empty:
        positions = _circular_family_layout(layout, "node_id").set_index("node_id")
        layout[["x", "y"]] = positions.loc[layout["node_id"], ["x", "y"]].to_numpy()
    if layout.empty or not np.isfinite(layout[["x", "y"]].to_numpy(dtype=float)).all():
        raise ValueError("网络图没有有效的节点坐标")

    color_by = str(plot_config.get("color_by") or "family").strip()
    if color_by == "Group" and "Group" not in layout:
        color_by = "family"
    has_degree = "degree" in layout
    size_by = str(plot_config.get("size_by") or "").strip()
    if has_degree or color_by == "degree" or size_by == "degree":
        layout["degree"] = network_degrees(layout)
    if color_by in {"molecular_family", "Family"}:
        color_by = "family"
    if color_by == "family" and "family" not in layout.columns and "molecular_family" in layout.columns:
        layout = layout.rename(columns={"molecular_family": "family"})
    if color_by not in layout.columns:
        # 回退 family → all
        if color_by != "family":
            raise ValueError(
                f"拓扑图着色列「{color_by}」不存在。可用列："
                + ", ".join(str(c) for c in layout.columns if c not in {"x", "y", "node_id"})
            )
        color_by = "family" if "family" in layout.columns else None

    color_type = str(plot_config.get("color_type") or "nominal")
    if color_by in {"degree", "log2FC"}:
        color_type = "quantitative"

    palette = plot_config.get("palette") or {}

    pos = {
        str(row["node_id"]): (_finite(row["x"]), _finite(row["y"]))
        for _, row in layout.iterrows()
    }
    edge_values: list[dict[str, Any]] = []
    edges_path = resolve_plot_data_file(data_dir, "network_edges.csv")
    if edges_path is not None:
        edges = pd.read_csv(edges_path, dtype={"source": str, "target": str})
        for _, row in edges.iterrows():
            source = str(row.get("source", ""))
            target = str(row.get("target", ""))
            p1 = pos.get(source)
            p2 = pos.get(target)
            if not p1 or not p2:
                if len(layout) >= int((plot_config.get("marks") or {}).get("top_n") or 1500):
                    continue
                raise ValueError(f"网络连线找不到节点 {source} / {target}")
            cosine = _finite(row.get("cosine"))
            width = max(.3, min(2.4, cosine * 2.2)) if cosine is not None else .6
            edge_values.append({"x": p1[0], "y": p1[1], "x2": p2[0], "y2": p2[1],
                                "edge_width": width, "cosine": cosine})

    node_values = []
    for _, row in layout.iterrows():
        x = _finite(row["x"])
        y = _finite(row["y"])
        if x is None or y is None:
            continue
        degree = int(row["degree"]) if has_degree else None
        size = max(20, min(220, degree * 25 + 15)) if has_degree else 20
        item: dict[str, Any] = {
            "x": x,
            "y": y,
            **({"degree": degree} if has_degree else {}),
            "size": size,
            "node_id": str(row["node_id"]),
        }
        if color_by:
            raw_val = row.get(color_by)
            if color_type == "quantitative":
                item["color_value"] = _finite(raw_val)
            else:
                item["color_group"] = "unknown" if pd.isna(raw_val) else str(raw_val)
        else:
            item["color_group"] = "all"
        node_values.append(item)

    marks = plot_config.get("marks") or {}
    layers: list[dict[str, Any]] = []
    if edge_values:
        layers.append(
            {
                "data": {"values": edge_values},
                "mark": {
                    "type": "rule",
                    "color": (plot_config.get("colors") or {}).get("edge_color", "#9ca3af"),
                    "opacity": 0.35,
                },
                "encoding": {
                    "strokeWidth": {"field": "edge_width", "type": "quantitative", "scale": None, "legend": None},
                    "x": {"field": "x", "type": "quantitative", "axis": None},
                    "y": {"field": "y", "type": "quantitative", "axis": None},
                    "x2": {"field": "x2"},
                    "y2": {"field": "y2"},
                },
            }
        )

    if color_type == "quantitative":
        color_encoding: dict[str, Any] = {
            "field": "color_value",
            "type": "quantitative",
            "scale": {"scheme": "viridis"},
            "legend": _legend(plot_config, title=color_by or "value"),
        }
        tooltip_extra = [
            {"field": "color_value", "type": "quantitative", "title": color_by or "value", "format": ".4g"}
        ]
    else:
        groups = list(dict.fromkeys(str(v.get("color_group", "all")) for v in node_values))
        resolved = semantic_color_map(groups, palette=palette)
        colors = [resolved[group] for group in groups]
        color_encoding = {
            "field": "color_group",
            "type": "nominal",
            "scale": {"domain": groups, "range": colors},
            "legend": _legend(plot_config, title=color_by or "Group"),
        }
        tooltip_extra = [{"field": "color_group", "type": "nominal", "title": color_by or "group"}]

    layers.append(
        {
            "data": {"values": node_values},
            "mark": {
                "type": "point",
                "filled": True,
                "opacity": marks.get("opacity", 0.85),
                "stroke": "white",
                "strokeWidth": 0.4,
            },
            "encoding": {
                "x": {"field": "x", "type": "quantitative", "axis": None},
                "y": {"field": "y", "type": "quantitative", "axis": None},
                "size": ({"field": "size", "type": "quantitative", "legend": None}
                         if has_degree else {"value": 20}),
                "color": color_encoding,
                "tooltip": [
                    {"field": "node_id", "type": "nominal"},
                    *tooltip_extra,
                    *([{"field": "degree", "type": "quantitative"}]
                      if has_degree and color_by != "degree" else []),
                ],
            },
        }
    )
    width, height = _dimensions(plot_config)
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": title,
        "background": "white",
        "padding": 12,
        "width": max(width, 640),
        "height": max(height, 640),
        "config": {"font": FONT_FAMILY, "view": {"stroke": None}},
        "layer": layers,
    }


def _pearson_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    edges = resolve_plot_data_file(data_dir, "network_edges.csv")
    if edges is None:
        raise ValueError("缺少 network_edges.csv / fbmn_edges.csv")
    frame = pd.read_csv(edges)
    if "pearson_r" not in frame.columns:
        raise ValueError("edges CSV 缺少 pearson_r 列")
    mask = pearson_mask(frame)
    subset = frame.loc[mask]
    if subset.empty:
        raise ValueError("没有可核实的 Pearson 相关系数，无法语义渲染")
    language = pl.language_of(plot_config)
    colors = plot_config.get("colors") or {}
    bins = (plot_config.get("histogram") or {}).get("bins", 30)
    hist_values = [{"value": float(v)} for v in subset["pearson_r"].tolist() if _finite(v) is not None]
    median = float(np.median(subset["pearson_r"].astype(float)))
    pearson_axis = _axis(plot_config, "x", "Pearson r")
    pearson_axis.setdefault("axis", {})["values"] = [-1.0, -0.5, 0.0, 0.5, 1.0]
    hist_layer = {
        "data": {"values": hist_values},
        "width": 360,
        "height": 280,
        "layer": [
            {
                "mark": {
                    "type": "bar",
                    "color": colors.get("histogram_color", "#9467bd"),
                    "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
                },
                "encoding": {
                    "x": {
                        "field": "value",
                        "bin": {"maxbins": bins},
                        **pearson_axis,
                    },
                    "y": {
                        "aggregate": "count",
                        **_axis(plot_config, "y", "Frequency", zero=True),
                    },
                },
            },
            {
                "data": {"values": [{"rule": median, "label": pl.rule_label(
                    "Median", median, language, precision=3)}]},
                "mark": {
                    "type": "rule",
                    "strokeDash": [2, 3],
                    "color": colors.get("median_color", "#ff7f0e"),
                },
                "encoding": {"x": {"field": "rule", "type": "quantitative"}},
            },
        ],
    }
    limit = recorded_limit(frame, "min_correlation")
    if limit is not None:
        hist_layer["layer"].append({
            "data": {"values": [{"rule": limit, "label": f"r = {limit:g}"}]},
            "mark": {"type": "rule", "color": colors.get("threshold_color", "#d62728")},
            "encoding": {"x": {"field": "rule", "type": "quantitative"}},
        })
    panels: list[dict[str, Any]] = [hist_layer]
    if "cosine" in subset.columns:
        scatter_values = []
        for _, row in subset.iterrows():
            cos = _finite(row.get("cosine"))
            pr = _finite(row.get("pearson_r"))
            if cos is None or pr is None:
                continue
            scatter_values.append({"cosine": cos, "pearson_r": pr})
        if scatter_values:
            panels.append(
                {
                    "data": {"values": scatter_values},
                    "width": 360,
                    "height": 280,
                    "mark": {
                        "type": "point",
                        "filled": True,
                        "size": 18,
                        "opacity": 0.35,
                        "color": colors.get("scatter_color", "#4c72b0"),
                    },
                    "encoding": {
                        "x": {"field": "cosine", **_axis(plot_config, "x", "Cosine Similarity")},
                        "y": {"field": "pearson_r", **_axis(plot_config, "y", "Pearson r")},
                        "tooltip": [
                            {"field": "cosine", "type": "quantitative", "format": ".3f"},
                            {"field": "pearson_r", "type": "quantitative", "format": ".3f"},
                        ],
                    },
                }
            )
    width, height = _dimensions(plot_config)
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": {
            "text": pl.title_for("pearson_hist",
                                 plot_config.get("title") or "Pearson Correlation Distribution",
                                 language),
            "font": FONT_FAMILY,
            "fontSize": (plot_config.get("font_size") or {}).get("title", 16),
            "anchor": plot_config.get("title_align") or "middle",
        },
        "background": "white",
        "config": {"font": FONT_FAMILY},
        "hconcat": panels,
        "width": width,
        "height": height,
    }


def _mass2motif_overview_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "mass2motifs.csv")
    if path is None:
        raise ValueError("缺少 mass2motifs.csv")
    frame = pd.read_csv(path, dtype={"motif_id": str})
    if "motif_id" not in frame.columns or "total_load" not in frame.columns:
        raise ValueError("mass2motifs.csv 缺少 motif_id / total_load")
    top_n = int((plot_config.get("marks") or {}).get("top_n") or 30)
    sub = frame.dropna(subset=["total_load"]).sort_values("total_load", ascending=False).head(max(5, top_n))
    values = []
    for index, (_, row) in enumerate(sub.iterrows()):
        values.append(
            {
                "motif": str(row["motif_id"]).replace("Motif_", "M"),
                "load": float(row["total_load"]),
                "n_spectra": float(row["n_top_spectra"]) if "n_top_spectra" in row and pd.notna(row["n_top_spectra"]) else None,
                "order": index,
            }
        )
    spec = _base_spec(plot_config, values)
    width, height = _dimensions(plot_config)
    spec["width"] = max(width, 520)
    spec["height"] = max(height, min(900, 18 * max(8, len(values))))
    spec["mark"] = {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.9)}
    channel = str(plot_config.get("color_channel") or "n_spectra").strip().lower()
    if channel in {"load", "total_load"} or any(v["n_spectra"] is None for v in values):
        color_field, color_title, scheme = "load", "Total Load", "blues"
    else:
        color_field, color_title, scheme = "n_spectra", "Representative spectra", "yelloworangered"
    spec["encoding"] = {
        "y": {
            "field": "motif",
            **_axis(plot_config, "y", "Mass2Motif", axis_type="nominal"),
            "sort": {"field": "order", "order": "ascending"},
        },
        "x": {"field": "load", **_axis(plot_config, "x", "Total Load", zero=True)},
        "color": {
            "field": color_field,
            "type": "quantitative",
            "scale": {"scheme": scheme},
            "legend": _legend(plot_config, title=color_title),
        },
        "tooltip": [
            {"field": "motif", "type": "nominal"},
            {"field": "load", "type": "quantitative", "format": ".3f"},
            {"field": "n_spectra", "type": "quantitative", "title": "Representative spectra"},
        ],
    }
    return spec


def _mass2motif_fragments_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "mass2motifs.csv")
    if path is None:
        raise ValueError("缺少 mass2motifs.csv")
    frame = pd.read_csv(path)
    if "top_fragments" not in frame.columns:
        raise ValueError("mass2motifs.csv 缺少 top_fragments")
    top_n = int((plot_config.get("marks") or {}).get("top_n") or 9)
    frag_n = int((plot_config.get("marks") or {}).get("top_frags") or 15)
    colors = plot_config.get("colors") or {}
    frag_color = colors.get("fragment_color", "#c0392b")
    values: list[dict[str, Any]] = []
    for _, row in frame.head(max(1, top_n)).iterrows():
        motif = str(row.get("motif_id") or "Motif")
        frags = motif_peaks(row["top_fragments"])[:frag_n]
        losses = motif_peaks(row.get("top_losses"))[:frag_n]
        for kind, peaks, sign in (("Fragment", frags, 1), ("Neutral loss", losses, -1)):
            for mass, probability in peaks:
                values.append({"motif": motif.replace("Motif_", "M"), "kind": kind,
                               "mz": mass, "probability": probability / peaks[0][1],
                               "height": sign * probability / peaks[0][1]})
    if not values:
        raise ValueError("无法解析 top_fragments JSON")
    kinds = list(dict.fromkeys(v["kind"] for v in values))
    width, height = _dimensions(plot_config)
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": _title_block(plot_config),
        "background": "white",
        "padding": 12,
        "config": {
            "font": FONT_FAMILY,
            "axis": {"labelFont": FONT_FAMILY, "titleFont": FONT_FAMILY},
            "view": {"stroke": None},
        },
        "data": {"values": values},
        "facet": {
            "field": "motif",
            "type": "nominal",
            "columns": min(3, top_n),
            "header": {"titleFontSize": 11, "labelFontSize": 10},
        },
        "spec": {
            "width": max(180, width // max(1, min(3, top_n))),
            "height": max(140, height // max(1, (top_n + 2) // 3)),
            "mark": {
                "type": "bar",
                "color": frag_color,
                "width": 2,
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
            },
            "encoding": {
                "color": {"field": "kind", "type": "nominal",
                          "scale": {"domain": kinds,
                                    "range": [frag_color if k == "Fragment" else colors.get("loss_color", "#27ae60")
                                              for k in kinds]}},
                "x": {"field": "mz", **_axis(plot_config, "x", "m/z or Δm/z (Da)")},
                "y": {"field": "height", **_axis(plot_config, "y", "Relative height", zero=True)},
                "tooltip": [
                    {"field": "kind", "type": "nominal"},
                    {"field": "mz", "type": "quantitative", "format": ".3f"},
                    {"field": "probability", "type": "quantitative", "format": ".3f"},
                ],
            },
        },
    }


def _motif_spectrum_heatmap_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "spectra_motif_scores.csv")
    if path is None:
        raise ValueError("缺少 spectra_motif_scores.csv")
    # The historical single-table format uses its first column as the spectrum ID.
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    frame = frame.set_index(frame.columns[0])
    frame.index = frame.index.str.strip()
    if frame.empty or frame.index.has_duplicates or "" in frame.index:
        raise ValueError("谱图编号为空或重复")
    motif_cols = [c for c in frame.columns if str(c).startswith("Motif_")]
    if not motif_cols:
        raise ValueError("spectra_motif_scores.csv 无 Motif_* 列")
    top_motifs = int((plot_config.get("marks") or {}).get("top_motifs") or 20)
    top_spectra = int((plot_config.get("marks") or {}).get("top_spectra") or 40)
    frame = frame[motif_cols].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(frame.to_numpy()).all() or (frame < 0).any().any():
        raise ValueError("关联权重应非负且有限")
    motif_sums = frame.sum(axis=0).sort_values(ascending=False)
    top_m = motif_sums.head(top_motifs).index.tolist()
    score = frame[top_m].sum(axis=1)
    top_s = score.nlargest(top_spectra).index.tolist()
    values: list[dict[str, Any]] = []
    for spectrum in top_s:
        for motif in top_m:
            number = _finite(frame.at[spectrum, motif])
            if number is None:
                continue
            values.append(
                {
                    "spectrum": str(spectrum),
                    "motif": str(motif).replace("Motif_", "M"),
                    "value": number,
                }
            )
    if not values:
        raise ValueError("Motif–spectrum 热图无有效数值")
    spec = _base_spec(plot_config, values)
    width, height = _dimensions(plot_config)
    spec["width"] = max(width, min(1400, 28 * len(top_m)))
    spec["height"] = max(height, min(1200, 16 * len(top_s)))
    spec["mark"] = "rect"
    spec["encoding"] = {
        "x": {
            "field": "motif",
            **_axis(plot_config, "x", "Mass2Motif", axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 8),
                "labelAngle": -90,
            },
        },
        "y": {
            "field": "spectrum",
            **_axis(plot_config, "y", "Spectrum", axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 7),
            },
        },
        "color": {
            "field": "value",
            "type": "quantitative",
            "scale": {"scheme": "yelloworangered"},
            "legend": _legend(plot_config, title="P(motif|spectrum)"),
        },
        "tooltip": [
            {"field": "spectrum", "type": "nominal"},
            {"field": "motif", "type": "nominal"},
            {"field": "value", "type": "quantitative", "format": ".4g"},
        ],
    }
    return spec


def _chemical_category_counts(data_dir: Path) -> pd.DataFrame:
    path = resolve_plot_data_file(data_dir, "chemical_class_distribution.csv")
    if path is None:
        raise ValueError("缺少 chemical_class_distribution.csv / enhanced_nodes.csv")
    frame = pd.read_csv(path)
    if "chemical_category" in frame.columns and "count_in_family" in frame.columns:
        grouped = (
            frame.groupby("chemical_category", as_index=False)["count_in_family"]
            .sum()
            .rename(columns={"count_in_family": "count"})
        )
        return grouped.sort_values("count", ascending=False)
    if "chemical_category" in frame.columns:
        counts = frame["chemical_category"].fillna("unknown").astype(str).value_counts().reset_index()
        counts.columns = ["chemical_category", "count"]
        return counts
    raise ValueError("化学类别数据缺少 chemical_category 列")


def _chemical_class_distribution_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    counts = _chemical_category_counts(data_dir)
    top_n = int((plot_config.get("marks") or {}).get("top_n") or 20)
    counts = counts.head(max(3, top_n))
    palette = plot_config.get("palette") or {}
    resolved = semantic_color_map([str(v) for v in counts["chemical_category"]], palette=palette)
    values = []
    for index, row in counts.iterrows():
        label = str(row["chemical_category"])
        values.append(
            {
                "category": label,
                "count": int(row["count"]),
                "color": resolved[label],
                "order": len(values),
            }
        )
    spec = _base_spec(plot_config, values)
    spec["mark"] = {
        "type": "bar",
        "opacity": (plot_config.get("marks") or {}).get("opacity", 0.9),
    }
    spec["encoding"] = {
        "x": {
            "field": "category",
            **_axis(plot_config, "x", "Chemical Class", axis_type="nominal"),
            "sort": {"field": "order", "order": "ascending"},
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
                "labelAngle": -35,
            },
        },
        "y": {"field": "count", **_axis(plot_config, "y", "Count", zero=True)},
        "color": {"field": "color", "type": "nominal", "scale": None, "legend": None},
        "tooltip": [
            {"field": "category", "type": "nominal"},
            {"field": "count", "type": "quantitative"},
        ],
    }
    return spec


def _family_chemical_consensus_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "chemical_class_distribution.csv")
    if path is None:
        raise ValueError("缺少 chemical_class_distribution.csv")
    frame = pd.read_csv(path)
    if not {"chemical_category", "molecular_family", "count_in_family"}.issubset(frame.columns):
        # enhanced_nodes 回退：按家族×类别计数
        if "chemical_category" in frame.columns and "molecular_family" in frame.columns:
            frame = (
                frame.groupby(["molecular_family", "chemical_category"], as_index=False)
                .size()
                .rename(columns={"size": "count_in_family"})
            )
        else:
            raise ValueError("化学共识数据缺少 molecular_family / chemical_category")
    top_families = (
        frame.groupby("molecular_family")["count_in_family"].sum().sort_values(ascending=False).head(15).index
    )
    sub = frame[frame["molecular_family"].isin(top_families)].copy()
    palette = plot_config.get("palette") or {}
    categories = list(dict.fromkeys(str(c) for c in sub["chemical_category"].tolist()))
    cat_colors = semantic_color_map(categories, palette=palette)
    values = []
    for _, row in sub.iterrows():
        cat = str(row["chemical_category"])
        values.append(
            {
                "family": str(row["molecular_family"]),
                "category": cat,
                "count": int(row["count_in_family"]),
                "color": cat_colors[cat],
            }
        )
    spec = _base_spec(plot_config, values)
    spec["mark"] = {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.9)}
    spec["encoding"] = {
        "x": {
            "field": "family",
            **_axis(plot_config, "x", "Molecular Family", axis_type="nominal"),
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 8),
                "labelAngle": -40,
            },
        },
        "y": {"field": "count", **_axis(plot_config, "y", "Nodes", zero=True), "stack": "zero"},
        "color": {
            "field": "category",
            "type": "nominal",
            "scale": {
                "domain": categories,
                "range": [cat_colors[c] for c in categories],
            },
            "legend": _legend(plot_config, title="Chemical Class"),
        },
        "tooltip": [
            {"field": "family", "type": "nominal"},
            {"field": "category", "type": "nominal"},
            {"field": "count", "type": "quantitative"},
        ],
    }
    return spec


def _annotation_propagation_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "enhanced_nodes.csv")
    if path is None:
        raise ValueError("缺少 enhanced_nodes.csv")
    frame = pd.read_csv(path)
    if "chemical_category" not in frame.columns:
        raise ValueError("enhanced_nodes.csv 缺少 chemical_category")
    colors = plot_config.get("colors") or {}
    direct_mask, propagated_mask = classification_sources(frame)
    direct, propagated = int(direct_mask.sum()), int(propagated_mask.sum())
    unknown = len(frame) - direct - propagated
    values = [
        {"source": "Direct", "source_label": pl.value_text("Direct", pl.language_of(plot_config)),
         "count": int(direct), "color": colors.get("direct", "#2CA02C")},
        {"source": "Propagated", "source_label": pl.value_text("Propagated", pl.language_of(plot_config)),
         "count": int(propagated), "color": colors.get("propagated", "#FF7F0E")},
        {"source": "Unknown", "source_label": pl.value_text("Unknown", pl.language_of(plot_config)),
         "count": max(0, int(unknown)), "color": colors.get("unknown", "#B0B0B0")},
    ]
    spec = _base_spec(plot_config, values)
    spec["mark"] = {"type": "bar", "opacity": (plot_config.get("marks") or {}).get("opacity", 0.9)}
    spec["encoding"] = {
        "x": {
            "field": "source_label",
            **_axis(plot_config, "x", "Annotation Source", axis_type="nominal"),
        },
        "y": {"field": "count", **_axis(plot_config, "y", "Nodes", zero=True)},
        "color": {"field": "color", "type": "nominal", "scale": None, "legend": None},
        "tooltip": [
            {"field": "source", "type": "nominal"},
            {"field": "count", "type": "quantitative"},
        ],
    }
    return spec


def _kegg_enrich_frame(data_dir: Path, plot_config=None) -> pd.DataFrame:
    from agent_c.pathway_evidence import KEGG_TABLES, _context, _ora
    from agent_c.identification_evidence import read_frame

    path = resolve_plot_data_file(data_dir, KEGG_TABLES[0])
    if path is None:
        raise ValueError("缺少当前 KEGG 富集结果表")
    frame = read_frame(path)
    if frame.empty:
        raise ValueError("当前 KEGG 富集结果表为空")
    if path.name == "kegg_compound_enrich.csv" and "ID" not in frame and "pathway_id" not in frame and "Description" in frame:
        frame["ID"] = frame.Description
    frame = _context(frame, plot_config or {}, [])
    out = _ora(frame, require_ratio=False)
    out["_neglog10"] = -np.log10(out.probability.clip(lower=1e-300))
    return out.sort_values(["probability", "pathway_id"], kind="stable")


def _kegg_enrich_spec(data_dir: Path, plot_config: dict[str, Any], *, mode: str) -> dict[str, Any]:
    from agent_c.pathway_evidence import metric_label

    frame = _kegg_enrich_frame(data_dir, plot_config)
    zh = pl.language_of(plot_config) == "zh"
    count_title = "命中数" if zh else "Hit count"
    ratio_title = "富集比例（命中数 / 通路大小）" if zh else "Rich factor (hits / pathway size)"
    marks = plot_config.get("marks") or {}
    top_n = int(marks.get("top_n") or plot_config.get("top_n") or 20)
    top = frame.head(max(1, top_n))
    metric = metric_label(top.probability_kind.iloc[0], zh)
    has_ratio = mode == "bubble" and "rich_factor" in top
    values = []
    for index, (_, row) in enumerate(top.iterrows()):
        label = row.pathway_name
        if row.pathway_id != label:
            label += "  ·  " + row.pathway_id
        values.append({
            "pathway": label, "count": int(row["count"]), "order": index,
            "neglog10": float(row["_neglog10"]), "probability": float(row.probability),
            **({"rich_factor": float(row.rich_factor)} if has_ratio else {}),
        })
    spec = _base_spec(plot_config, values)
    width, height = _dimensions(plot_config)
    spec["width"] = max(360, int(width * .72))
    spec["height"] = max(195, len(values) * 29, min(height, len(values) * 54))
    y = {"field": "pathway", **_axis(plot_config, "y", "Pathway", axis_type="nominal"),
         "sort": {"field": "order", "order": "ascending"}}
    if not (plot_config.get("axes") or {}).get("y_title"):
        y["title"] = None
    y["axis"].update(labelLimit=445, labelPadding=10, ticks=False, domain=False, grid=True,
                     labelFontSize=max(12, y["axis"]["labelFontSize"]))
    x = {"field": "count", **_axis(plot_config, "x", count_title, zero=True)}
    x["axis"].update(tickMinStep=1, format="d", titlePadding=10)
    if not has_ratio and top["count"].max() <= 8 and "domainMax" not in x["scale"]:
        x["axis"]["values"] = list(range(int(top["count"].max()) + 1))
    tooltip = [{"field": "pathway", "type": "nominal", "title": "通路" if zh else "Pathway"},
               {"field": "count", "type": "quantitative", "title": count_title, "format": "d"},
               {"field": "probability", "type": "quantitative", "title": metric, "format": ".3g"}]
    opacity = marks.get("opacity", .95)
    if mode == "bar":
        spec["mark"] = {"type": "bar", "color": (plot_config.get("colors") or {}).get("bar_color", "#267C96"),
                        "opacity": opacity, "size": 19}
        spec["encoding"] = {"y": y, "x": x, "tooltip": tooltip}
        return spec

    if has_ratio:
        x = {"field": "rich_factor", **_axis(plot_config, "x", ratio_title, zero=True)}
        x["axis"].update(format=".2~%", tickCount=5, titlePadding=10)
        x["scale"].setdefault("domainMax", min(1, max(.01, float(top.rich_factor.max()) * 1.10)))
        tooltip.append({"field": "rich_factor", "type": "quantitative", "title": ratio_title, "format": ".2%"})
    color_count = str(plot_config.get("color_channel", "")).lower() == "count"
    spec["usermeta"] = {"enrichment": {
        "x": x["field"], "size": "count" if has_ratio and not color_count else None,
        "color": "count" if color_count else f"−log10({top.probability_source.iloc[0]})",
        "shown": len(values), "total": len(frame),
    }}
    color_title = count_title if color_count else f"−log10({metric})"
    color_legend = _legend(plot_config, title=color_title)
    counts = sorted(set(int(n) for n in top["count"]))
    ticks = sorted({counts[0], counts[len(counts) // 2], counts[-1]})
    if color_legend:
        color_legend.update(gradientLength=94, gradientThickness=11, titlePadding=6)
        if color_count:
            color_legend.update(values=ticks, format="d")
    spec["mark"] = {"type": "point", "filled": True, "size": 190, "stroke": "#ffffff",
                    "strokeWidth": 1.1, "opacity": opacity, "clip": False}
    spec["encoding"] = {
        "y": y, "x": x, "tooltip": tooltip,
        "color": {
            "field": "count" if color_count else "neglog10", "type": "quantitative",
            "scale": {"range": ["#7ACBC5", "#267C96", "#38386D"], "zero": True},
            "legend": color_legend,
        },
    }
    if has_ratio and not color_count:
        legend = _legend(plot_config, title=count_title)
        if legend:
            legend.update(values=ticks, format="d", symbolFillColor="#526B7F", rowPadding=6)
        spec["encoding"]["size"] = {
            "field": "count", "type": "quantitative", "legend": legend,
            "scale": {"domain": [0, max(1, counts[-1])], "range": [0, 420]},
        }
    return spec


def _derive_fbmn_group_intensity(data_dir: Path, plot_config: dict[str, Any]) -> pd.DataFrame:
    """从 fbmn_nodes.csv 的 ``mean_<group>`` 列按分子家族聚合（B 只写节点表）。"""
    nodes_path = resolve_plot_data_file(data_dir, "fbmn_group_intensity.csv")
    if nodes_path is None:
        raise ValueError("缺少 FBMN 节点表，无法核对分组强度")
    top = int((plot_config.get("marks") or {}).get("top_n") or 8)
    stats = fbmn_group_stats(pd.read_csv(nodes_path, dtype={"molecular_family": str}), top)
    if stats.empty:
        raise ValueError("节点表中没有可比较的家族组强度")
    return stats


def _fbmn_group_intensity_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    path = resolve_plot_data_file(data_dir, "fbmn_group_intensity.csv")
    frame = pd.read_csv(path) if path and path.name == "fbmn_group_intensity.csv" else _derive_fbmn_group_intensity(data_dir, plot_config)
    required = {"molecular_family", "group", "mean_intensity"}
    if not required.issubset(frame.columns):
        raise ValueError("fbmn_group_intensity.csv 缺少 molecular_family / group / mean_intensity")
    palette = plot_config.get("palette") or {}
    groups = list(dict.fromkeys(str(g) for g in frame["group"].tolist()))
    group_colors = semantic_color_map(groups, palette=palette)
    values = []
    for _, row in frame.iterrows():
        group = str(row["group"])
        values.append(
            {
                "family": str(row["molecular_family"]),
                "group": group,
                "mean": float(row["mean_intensity"]),
                "std": float(row["std_intensity"]) if "std_intensity" in row and pd.notna(row.get("std_intensity")) else None,
                "rank": int(row["rank"]) if "rank" in row and pd.notna(row.get("rank")) else 0,
                "color": group_colors[group],
            }
        )
    spec = _base_spec(plot_config, values)
    spec["mark"] = {
        "type": "bar",
        "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
    }
    spec["encoding"] = {
        "x": {
            "field": "family",
            **_axis(plot_config, "x", "Molecular Family", axis_type="nominal"),
            "sort": {"field": "rank", "order": "ascending"},
            "axis": {
                "titleFontSize": (plot_config.get("font_size") or {}).get("axis", 12),
                "labelFontSize": (plot_config.get("font_size") or {}).get("label", 9),
                "labelAngle": -30,
            },
        },
        "y": {"field": "mean", **_axis(plot_config, "y", "Mean Intensity", zero=True)},
        "xOffset": {"field": "group", "type": "nominal"},
        "color": {
            "field": "group",
            "type": "nominal",
            "scale": {
                "domain": groups,
                "range": [group_colors[g] for g in groups],
            },
            "legend": _legend(plot_config, title="Group"),
        },
        "tooltip": [
            {"field": "family", "type": "nominal"},
            {"field": "group", "type": "nominal"},
            {"field": "mean", "type": "quantitative", "format": ".3g"},
            {"field": "std", "type": "quantitative", "format": ".3g"},
        ],
    }
    return spec


def _derive_mass2motif_network(
    data_dir: Path,
    plot_config: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """从 spectra_motif_scores.csv 宽表派生 motif–spectrum 二部图（B 只写打分矩阵）。"""
    path = resolve_plot_data_file(data_dir, "spectra_motif_scores.csv")
    if path is None:
        raise ValueError("缺少 mass2motif_network 节点/边表，且无 spectra_motif_scores.csv 可派生")
    scores = pd.read_csv(path, dtype=str)
    scores = scores.set_index(scores.columns[0], verify_integrity=True)
    motifs = [c for c in scores if c.startswith("Motif_")]
    if not motifs:
        raise ValueError("缺少 Motif_* 列")
    scores = scores[motifs].apply(pd.to_numeric, errors="raise")
    # 有原图记录时严格重放，否则仅展示实际非零关系，不推断旧筛选条件。
    settings = path.with_name("motif_network_display.json")
    threshold = None
    if settings.is_file():
        selection = json.loads(settings.read_text(encoding="utf-8"))
        motifs = selection["motifs"]
        threshold = float(selection["score_threshold"])
        spectra = selection["spectra"]
    else:
        spectra = scores.index[scores.gt(0).any(axis=1)].tolist()
    loads = scores[motifs].sum(axis=0, min_count=1)
    if not spectra or not motifs:
        raise ValueError("没有可展示的谱图关联")

    angle_step = 2 * math.pi / max(1, len(motifs))
    node_rows: list[dict[str, Any]] = []
    for index, motif in enumerate(motifs):
        node_rows.append(
            {
                "node_id": f"motif:{motif}",
                "label": str(motif),
                "node_type": "motif",
                "x": math.cos(index * angle_step) * 1.6,
                "y": math.sin(index * angle_step) * 1.6,
                "total_load": float(loads[motif]),
            }
        )
    spectrum_step = 2 * math.pi / max(1, len(spectra))
    for index, spectrum in enumerate(spectra):
        node_rows.append(
            {
                "node_id": f"spec:{spectrum}",
                "label": str(spectrum),
                "node_type": "spectrum",
                "x": math.cos(index * spectrum_step) * 3.2,
                "y": math.sin(index * spectrum_step) * 3.2,
                "total_load": float(scores.loc[spectrum, motifs].sum()),
            }
        )
    edge_rows: list[dict[str, Any]] = []
    for spectrum in spectra:
        for motif in motifs:
            score = _finite(scores.at[spectrum, motif])
            if score is None or (score < threshold if threshold is not None else score <= 0):
                continue
            edge_rows.append(
                {"spectrum_id": spectrum, "motif_id": motif, "score": score}
            )
    return pd.DataFrame(node_rows), pd.DataFrame(edge_rows)


def _mass2motif_network_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    nodes_path = resolve_plot_data_file(data_dir, "mass2motif_network_nodes.csv")
    edges_path = resolve_plot_data_file(data_dir, "mass2motif_network_edges.csv")
    if nodes_path and nodes_path.name == "spectra_motif_scores.csv":
        nodes_path = None
    if edges_path and edges_path.name == "spectra_motif_scores.csv":
        edges_path = None
    if nodes_path is None and edges_path is None:
        nodes, edges = _derive_mass2motif_network(data_dir, plot_config)
    elif nodes_path and edges_path:
        nodes = pd.read_csv(nodes_path, dtype={"node_id": str})
        edges = pd.read_csv(edges_path, dtype={"spectrum_id": str, "motif_id": str})
    else:
        raise ValueError("谱图网络节点表与边表不完整")
    if nodes.empty:
        raise ValueError("mass2motif_network_nodes.csv 为空")
    colors = plot_config.get("colors") or {}
    motif_color = colors.get("motif_color", "#E64B35")
    spectrum_color = colors.get("spectrum_color", "#4c72b0")
    edge_color = colors.get("edge_color", "#aaaaaa")

    node_values = []
    for _, row in nodes.iterrows():
        ntype = str(row.get("node_type") or "spectrum")
        load = _finite(row.get("total_load"))
        node_values.append(
            {
                "node_id": str(row["node_id"]),
                "label": str(row.get("label") or row["node_id"]),
                "node_type": ntype,
                "x": float(row["x"]),
                "y": float(row["y"]),
                "size": max(40, min(500, load * 40)) if ntype == "motif" and load is not None else 20,
                "color": motif_color if ntype == "motif" else spectrum_color,
            }
        )
    pos = {str(r["node_id"]): (float(r["x"]), float(r["y"])) for _, r in nodes.iterrows()}
    edge_values = []
    for _, row in edges.iterrows():
        src = f"spec:{row['spectrum_id']}"
        tgt = f"motif:{row['motif_id']}"
        if src not in pos or tgt not in pos:
            raise ValueError("网络连线缺少对应节点")
        x0, y0 = pos[src]
        x1, y1 = pos[tgt]
        score = _finite(row.get("score"))
        edge_values.append(
            {
                "x": x0,
                "y": y0,
                "x2": x1,
                "y2": y1,
                "score": score,
            }
        )
    width, height = _dimensions(plot_config)
    layers: list[dict[str, Any]] = []
    if edge_values:
        layers.append(
            {
                "data": {"values": edge_values},
                "mark": {
                    "type": "rule",
                    "color": edge_color,
                    "opacity": 0.35,
                    "strokeWidth": 0.5,
                },
                "encoding": {
                    "x": {"field": "x", "type": "quantitative", "axis": None},
                    "y": {"field": "y", "type": "quantitative", "axis": None},
                    "x2": {"field": "x2"},
                    "y2": {"field": "y2"},
                },
            }
        )
    layers.append(
        {
            "data": {"values": node_values},
            "mark": {"type": "point", "filled": True, "opacity": 0.9},
            "encoding": {
                "x": {"field": "x", "type": "quantitative", "axis": None},
                "y": {"field": "y", "type": "quantitative", "axis": None},
                "size": {"field": "size", "type": "quantitative", "legend": None},
                "color": {"field": "color", "type": "nominal", "scale": None, "legend": None},
                "shape": {
                    "field": "node_type",
                    "type": "nominal",
                    "scale": {"domain": ["motif", "spectrum"], "range": ["circle", "square"]},
                    "legend": _legend(plot_config, title="Node"),
                },
                "tooltip": [
                    {"field": "label", "type": "nominal"},
                    {"field": "node_type", "type": "nominal"},
                ],
            },
        }
    )
    # motif labels
    motif_labels = [v for v in node_values if v["node_type"] == "motif"]
    if motif_labels:
        layers.append(
            {
                "data": {"values": motif_labels},
                "mark": {
                    "type": "text",
                    "fontSize": (plot_config.get("font_size") or {}).get("label", 9),
                    "fontWeight": "bold",
                },
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": {"field": "y", "type": "quantitative"},
                    "text": {"field": "label", "type": "nominal"},
                },
            }
        )
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": _title_block(plot_config),
        "background": "white",
        "padding": 12,
        "width": max(width, 640),
        "height": max(height, 640),
        "config": {"font": FONT_FAMILY, "view": {"stroke": None}},
        "layer": layers,
    }


def _permutation_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    from agent_c.plotting.plsda_permutation import read_permutation

    source = resolve_plot_data_file(data_dir, "plsda_permutation.csv")
    if source is None:
        raise ValueError("缺少置换检验表")
    data = read_permutation(source)
    x_title = data["axis"]
    colors = plot_config.get("colors") or {}
    r2_color = colors.get("r2_color", "#9aa0a6")
    q2_color = colors.get("q2_color", "#1f2937")
    values: list[dict[str, Any]] = []
    for index, x in enumerate(data["x"]):
        for metric in ("R2Y", "Q2"):
            values.append({"x": float(x), "y": float(data[metric][index]), "metric": metric})
    layers: list[dict[str, Any]] = [
        {
            "mark": {
                "type": "point",
                "filled": True,
                "shape": "diamond",
                "size": (plot_config.get("marks") or {}).get("size", 60),
                "opacity": (plot_config.get("marks") or {}).get("opacity", 0.85),
            },
            "encoding": {
                "x": {"field": "x", **_axis(plot_config, "x", x_title)},
                "y": {"field": "y", **_axis(plot_config, "y", "R2Y / Q2")},
                "color": {
                    "field": "metric",
                    "type": "nominal",
                    "scale": {"domain": ["R2Y", "Q2"], "range": [r2_color, q2_color]},
                    "legend": _legend(plot_config, title="Metric"),
                },
                "tooltip": [
                    {"field": "metric", "type": "nominal"},
                    {"field": "x", "type": "quantitative", "format": ".3f"},
                    {"field": "y", "type": "quantitative", "format": ".3f"},
                ],
            },
        }
    ]
    for metric, color, actual in zip(("R2Y", "Q2"), (r2_color, q2_color), data["observed"] or ()):
        layers.append(
            {
                "data": {"values": [{"actual": actual, "label": pl.text("observed_value", pl.language_of(plot_config), metric=metric, value=actual)}]},
                "mark": {"type": "rule", "color": color, "strokeWidth": 1.5},
                "encoding": {
                    "y": {"field": "actual", "type": "quantitative"},
                    "tooltip": [{"field": "label", "type": "nominal"}],
                },
            }
        )
    spec = _base_spec(plot_config, values)
    spec["layer"] = layers
    return spec


def _oplsda_permutation_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """Render the actual ropls permMN contract, including its original first row."""
    colors = plot_config.get("colors") or {}
    path = data_dir / "statistical_analysis_simca_permutation.csv"
    frame = pd.read_csv(path)
    from src.plot_contract import supervised_permutation_schema

    required = ["sim", "R2Y(cum)", "Q2(cum)"]
    if frame.empty or supervised_permutation_schema(frame.columns) != "oplsda":
        raise ValueError("OPLS-DA permutation table requires real ropls sim/R2Y(cum)/Q2(cum) rows")
    if len(frame) < 2:
        raise ValueError("OPLS-DA permutation view is not applicable: no actual label permutations")
    numeric = frame[required].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(numeric.to_numpy()).all() or not np.isclose(numeric.iloc[0]["sim"], 1.0):
        raise ValueError("OPLS-DA permutation table requires finite values and the original model first (sim=1)")
    values = [{"similarity": float(row["sim"]), "value": float(row[col]),
               "metric": label,
               "model": "Original" if i == 0 else "Permuted",
               "model_label": pl.value_text("Original" if i == 0 else "Permuted",
                                            pl.language_of(plot_config))}
              for i, (_, row) in enumerate(numeric.iterrows())
              for col, label in (("R2Y(cum)", "R²Y (cumulative)"), ("Q2(cum)", "Q² (cumulative)"))]
    spec = _base_spec(plot_config, values)
    encoding = {
        "x": {"field": "similarity", **_axis(plot_config, "x", "Response similarity (sim)")},
        "y": {"field": "value", **_axis(plot_config, "y", "Cumulative model metric")},
        "color": {"field": "metric", "type": "nominal", "scale": {
                  "domain": ["R²Y (cumulative)", "Q² (cumulative)"],
                  "range": [colors.get("r2_color", "#4DBBD5"), colors.get("q2_color", "#E64B35")]},
                  "legend": _legend(plot_config, title="Metric")},
    }
    spec["layer"] = [
        {"transform": [{"filter": "datum.model === 'Original'"}],
         "mark": {"type": "rule", "strokeDash": [5, 4]},
         "encoding": {"y": encoding["y"], "color": encoding["color"]}},
        {"mark": {"type": "point", "filled": True, "size": 60},
         "encoding": {**encoding, "shape": {"field": "model_label", "type": "nominal"},
                      "tooltip": [{"field": name} for name in ("model_label", "metric", "similarity", "value")]}},
    ]
    spec["usermeta"] = {"model_type": "oplsda", "source_file": path.name,
                        "n_permutations": len(frame) - 1, "original_row": 1,
                        "x_semantics": "ropls response similarity sim; not permutation index",
                        "intercept_estimated": False}
    permuted = numeric.iloc[1:]
    intercepts = {}
    if len(permuted) >= 2 and permuted["sim"].nunique() >= 2:
        regression = []
        for column, label in (("R2Y(cum)", "R²Y (cumulative)"), ("Q2(cum)", "Q² (cumulative)")):
            slope, intercept = np.polyfit(permuted["sim"], permuted[column], 1)
            intercepts[column] = float(intercept)
            for x in (min(0., float(permuted["sim"].min())), max(0., float(permuted["sim"].max()))):
                regression.append({"similarity": x, "value": float(slope * x + intercept), "metric": label})
        spec["layer"].append({"data": {"values": regression}, "mark": {"type": "line", "strokeDash": [4, 3]},
                              "encoding": encoding})
        spec["usermeta"].update(intercept_estimated=True, regression_intercepts=intercepts,
                                regression_excludes_original=True)
    zh = pl.language_of(plot_config) == "zh"
    note = f"实际置换 {len(permuted)} 次" if zh else f"Actual permutations: {len(permuted)}"
    if intercepts:
        note += " · " + ("截距" if zh else "Intercepts") + f" R²Y = {intercepts['R2Y(cum)']:.3g}, Q² = {intercepts['Q2(cum)']:.3g}"
    spec["title"]["subtitle"] = note
    return spec


def _model_metric_lookup(frame: pd.DataFrame, *, plsda: bool) -> dict[str, float]:
    """Return only recognized metrics actually present in the producer table."""
    aliases = {
        "R2X": ("R2X(cum)", "R2X"),
        "R2Y": ("R2Y(cum)", "R2Y"),
        "Q2": ("Q2(cum)", "Q2"),
        "RMSEE": ("RMSEE",),
        "pR2Y": ("pR2Y",),
        "pQ2": ("pQ2",),
    }
    if plsda:
        if frame.empty or "component" not in frame:
            raise ValueError("PLS-DA metrics table is empty or lacks a component column")
        from agent_c.model_components import select_final_component_row

        row, _ = select_final_component_row(frame)
    else:
        if not {"metric", "value"} <= set(frame.columns):
            raise ValueError("OPLS-DA model summary requires metric/value rows")
        if frame["metric"].duplicated().any():
            raise ValueError("OPLS-DA model summary contains duplicate metric rows")
        row = frame.set_index("metric")["value"].to_dict()
    metrics: dict[str, float] = {}
    for label, names in aliases.items():
        for name in names:
            value = pd.to_numeric(row.get(name), errors="coerce")
            if pd.notna(value) and math.isfinite(float(value)):
                metrics[label] = float(value)
                break
    if not metrics:
        raise ValueError("No recognized model metrics were provided by this producer")
    return metrics


def _model_metrics_spec(
    data_path: Path, plot_type: str, plot_config: dict[str, Any]
) -> dict[str, Any]:
    """Bar panel of reported model-quality metrics, never a score plot."""
    frame = pd.read_csv(data_path)
    metrics = _model_metric_lookup(frame, plsda=plot_type == "plsda_model_metrics")
    values = [{"metric": label, "value": value} for label, value in metrics.items()]
    upper = max(0.0, *metrics.values())
    span = max(1e-12, upper - min(0.0, *metrics.values()))
    width, height = _dimensions(plot_config)
    language = pl.language_of(plot_config)
    label = "PLS-DA" if plot_type == "plsda_model_metrics" else "OPLS-DA"
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": {
            "text": pl.title_for(plot_type,
                                 plot_config.get("title") or f"{label} model metrics",
                                 language),
            "subtitle": pl.text("reported_values_only", language),
        },
        "width": width,
        "height": height,
        "data": {"values": values},
        "usermeta": {"model_type": "plsda" if plot_type == "plsda_model_metrics" else "oplsda",
                     "source_file": data_path.name, "reported_metrics": list(metrics)},
        "layer": [
            {
                "mark": {"type": "bar", "color": "#4C78A8", "tooltip": True},
                "encoding": {
                    "x": {"field": "metric", "type": "nominal", "axis": {"labelAngle": 0}},
                    "y": {
                        "field": "value",
                        "type": "quantitative",
                        "axis": {"title": pl.text("reported_model_metric", language), "grid": False},
                        "scale": {"zero": True, "domainMax": upper + .08 * span},
                    },
                    "tooltip": [
                        {"field": "metric", "type": "nominal"},
                        {"field": "value", "type": "quantitative", "format": ".4g"},
                    ],
                },
            },
            {
                "mark": {"type": "text", "dy": -6, "fontSize": 10},
                "encoding": {
                    "x": {"field": "metric", "type": "nominal"},
                    "y": {"field": "value", "type": "quantitative"},
                    "text": {"field": "value", "type": "quantitative", "format": ".4g"},
                },
            },
        ],
    }


def _pcatest_columns(
    frame: pd.DataFrame,
) -> tuple[str | None, str | None, str | None, str | None, str | None,
           str | None, str | None, str | None]:
    lookup = {str(column).strip().casefold(): str(column) for column in frame.columns}
    axis = next((lookup[name] for name in
                 ("axis", "component", "pc", "axis_id", "axis_index", "component_id",
                  "test", "test_name", "statistic_name")
                 if name in lookup), None)
    probability = next((lookup[name] for name in
                        ("p_value", "pvalue", "p", "p.value", "permutation_p", "perm_p",
                         "p_perm", "permutation_p_value")
                        if name in lookup), None)
    status = next((lookup[name] for name in
                   ("status", "tested", "tested_status", "applicable", "state")
                   if name in lookup), None)
    statistic = next((lookup[name] for name in
                      ("statistic", "test_statistic", "stat")
                      if name in lookup), None)
    observed = next((lookup[name] for name in
                     ("observed", "observed_statistic", "obs", "obs_statistic")
                     if name in lookup), None)
    n_exceed = next((lookup[name] for name in
                     ("n_exceed", "n_exceedances", "n_exceeded", "exceedances")
                     if name in lookup), None)
    n_distribution = next((lookup[name] for name in
                           ("n_distribution", "n_perm", "n_permutations",
                            "n_permutation", "n_perm_distribution", "n_samples")
                           if name in lookup), None)
    resolution = next((lookup[name] for name in
                       ("resolution", "p_resolution", "resolution_p")
                       if name in lookup), None)
    return axis, probability, status, statistic, observed, n_exceed, n_distribution, resolution


def _pcatest_number(value: Any) -> float | None:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric) or not math.isfinite(float(numeric)):
        return None
    return float(numeric)


def _pcatest_values(data_path: Path) -> list[dict[str, Any]]:
    frame = pd.read_csv(data_path)
    (axis, probability, status, statistic, observed,
     n_exceed_column, n_distribution_column, resolution_column) = _pcatest_columns(frame)
    if probability is None:
        raise ValueError("PCAtest table lacks a p-value column from the permutation distribution")
    untested_labels = {
        "not_tested", "not tested", "untested", "not applicable", "not_applicable",
        "na", "n/a", "skipped", "unavailable", "missing", "not_available",
    }
    rows: list[dict[str, Any]] = []
    for index, record in frame.iterrows():
        raw_p = _pcatest_number(record.get(probability))
        p_value = raw_p if raw_p is not None and 0 <= raw_p <= 1 else None
        axis_label = str(record.get(axis, index + 1)) if axis else str(index + 1)
        status_value = record.get(status) if status else None
        if isinstance(status_value, (bool, np.bool_)):
            status_label = "tested" if bool(status_value) else "not_tested"
        elif status_value is None or (isinstance(status_value, float) and pd.isna(status_value)):
            status_label = "tested" if p_value is not None else "not_tested"
        else:
            status_label = str(status_value).strip()
            if status_label.casefold() in {"nan", "none", ""}:
                status_label = "tested" if p_value is not None else "not_tested"
        is_untested = status_label.casefold() in untested_labels or status_label.casefold().startswith("not_")
        tested = p_value is not None and not is_untested
        n_exceed = _pcatest_number(record.get(n_exceed_column)) if n_exceed_column else None
        n_distribution = (_pcatest_number(record.get(n_distribution_column))
                          if n_distribution_column else None)
        resolution = _pcatest_number(record.get(resolution_column)) if resolution_column else None
        if resolution is None and n_distribution and n_distribution > 0:
            resolution = 1.0 / n_distribution
        statistic_value = _pcatest_number(record.get(statistic)) if statistic else None
        observed_value = _pcatest_number(record.get(observed)) if observed else None
        p_zero = bool(p_value == 0)
        display_capped = False
        display_floor_p = None
        display_note = ""
        if p_zero:
            if n_distribution and n_distribution > 0:
                display_floor_p = 1.0 / n_distribution
                display_note = f"0/{int(n_distribution)} permutations; raw p remains 0"
            elif resolution and resolution > 0:
                display_floor_p = resolution
                display_note = "raw p is 0; displayed at the reported resolution"
            if display_floor_p is not None:
                neglog10p = float(-math.log10(display_floor_p))
                display_capped = True
            else:
                neglog10p = None
                display_note = "raw p is 0; n_distribution/resolution unavailable"
        elif p_value is not None and p_value > 0:
            neglog10p = float(-math.log10(p_value))
        else:
            neglog10p = None
            display_note = "no testable p-value; axis marked untested"
        rows.append({
            "axis": axis_label,
            "p": p_value,
            "neglog10p": neglog10p,
            "status": status_label,
            "tested": tested,
            "p_zero": p_zero,
            "n_exceed": int(n_exceed) if n_exceed is not None else None,
            "n_distribution": int(n_distribution) if n_distribution is not None else None,
            "resolution": resolution,
            "statistic": statistic_value,
            "observed": observed_value,
            "display_capped": display_capped,
            "display_floor_p": display_floor_p,
            "display_note": display_note,
        })
    return rows


def _pcatest_spec(
    data_path: Path, plot_config: dict[str, Any], *, global_test: bool
) -> dict[str, Any]:
    values = _pcatest_values(data_path)
    language = pl.language_of(plot_config)
    for row in values:
        if row["tested"]:
            row["p_label"] = (f"{row['n_exceed']}/{row['n_distribution']}"
                if row.get("n_exceed") is not None and row.get("n_distribution")
                else f"p={row['p']:.4g}")
        else:
            row["p_label"] = pl.text("not_tested", language)
    width, height = _dimensions(plot_config)
    title = pl.title_for(
        "pcatest_global" if global_test else "pcatest_axes",
        plot_config.get("title") or
        ("PCAtest global structure test" if global_test else "PCAtest axis structure test"),
        language,
    )
    tested_n = sum(1 for row in values if row.get("tested"))
    untested_n = sum(1 for row in values if not row.get("tested"))
    zero_n = sum(1 for row in values if row.get("p_zero"))
    subtitle = [
        pl.text("pcatest_subtitle_short", language),
        pl.text("pcatest_zero_note", language),
        (pl.text("pcatest_counts", language, tested=tested_n, untested=untested_n, zero=zero_n)
         if tested_n else pl.text("pcatest_none", language)),
    ]
    if zero_n:
        subtitle.append(pl.text("pcatest_zero_detail", language, count=zero_n))
    if untested_n:
        subtitle.append(pl.text("pcatest_untested_detail", language, count=untested_n))
    if not tested_n:
        subtitle.append(pl.text("pcatest_no_result", language))
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": {"text": title, "subtitle": subtitle},
        "width": width,
        "height": height,
        "data": {"values": values},
        "usermeta": {"test_family": "pcatest", "source_file": data_path.name,
                     "tested_axes": tested_n,
                     "untested_axes": untested_n,
                     "zero_exceedance_axes": zero_n,
                     "display_rule": "raw p; p=0 is not replaced by a finite value",
                     "interpretation": "multivariate structure; not group differences"},
        "layer": [
            {"mark": {"type": "point", "filled": True, "size": 90,
                      "color": "#397D36", "tooltip": True}},
            *([{"mark": {"type": "text", "dy": -14, "fontSize": 12},
                "encoding": {"text": {"field": "p_label", "type": "nominal"}}}]
              if global_test or len(values) <= 10 else []),
        ],
        "encoding": {
            "x": {"field": "axis", "type": "nominal", "sort": [row["axis"] for row in values], "axis": {"title": pl.text("test" if global_test else "axis", language), "labelAngle": (0 if len(values) <= 10 else -45) if global_test else -90}},
            "y": {
                "field": "p",
                "type": "quantitative",
                "axis": {"title": pl.text("pcatest_p", language)},
                "scale": {"domain": [0, 1]},
            },
            "tooltip": [
                {"field": "axis", "type": "nominal"},
                {"field": "p", "type": "quantitative", "format": ".4g"},
                {"field": "status", "type": "nominal"},
                {"field": "tested", "type": "nominal"},
                {"field": "n_exceed", "type": "quantitative"},
                {"field": "n_distribution", "type": "quantitative"},
                {"field": "resolution", "type": "quantitative", "format": ".4g"},
                {"field": "display_capped", "type": "nominal"},
                {"field": "display_floor_p", "type": "quantitative", "format": ".4g"},
                {"field": "display_note", "type": "nominal"},
            ],
        },
    }


def _fella_pathway_spec(data_path: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    frame = pd.read_csv(data_path)
    required = {"node_id", "node_type", "name", "p_score"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError("FELLA result is missing required columns: " + ", ".join(missing))
    node_type = frame["node_type"].astype(str).str.strip().str.casefold()
    pathways = frame.loc[node_type.isin({"pathway", "pathways"})].copy()
    if pathways.empty:
        raise ValueError(
            "FELLA result has no pathway nodes; modules, enzymes and reactions are not pathway counts"
        )
    scores = pd.to_numeric(pathways["p_score"], errors="coerce")
    valid = scores.notna() & np.isfinite(scores)
    if not valid.any():
        raise ValueError("FELLA pathway rows have no finite p_score")
    if (scores[valid] < 0).any() or (scores[valid] > 1).any():
        raise ValueError("FELLA p_score must be a probability in [0, 1]")
    pathways = pathways.loc[valid].copy()
    pathways["_p_score"] = scores.loc[valid].astype(float)
    if "rank" in pathways.columns:
        ranks = pd.to_numeric(pathways["rank"], errors="coerce")
        pathways = pathways.assign(_rank=ranks).sort_values(
            ["_rank", "_p_score", "name"], kind="mergesort", na_position="last")
    else:
        pathways = pathways.sort_values(["_p_score", "name"], kind="mergesort")
    top_n = int((plot_config.get("marks") or {}).get("top_n") or 15)
    pathways = pathways.head(max(1, top_n))
    values = []
    for _, row in pathways.iterrows():
        p_score = float(row["_p_score"])
        values.append({
            "node_id": str(row["node_id"]),
            "name": str(row["name"]),
            "node_type": str(row["node_type"]),
            "p_score": p_score,
            "neglog10p": float(-math.log10(p_score)) if p_score > 0 else None,
            "p_zero": p_score == 0,
            "rank": None if pd.isna(row.get("rank")) else float(row.get("rank")),
        })
    width, height = _dimensions(plot_config)
    language = pl.language_of(plot_config)
    return {
        "$schema": VEGA_LITE_SCHEMA,
        "title": {
            "text": pl.title_for("fella_pathway_ranking",
                                 plot_config.get("title") or "FELLA pathway ranking",
                                 language),
            "subtitle": pl.text("fella_not_bh", language),
        },
        "width": width,
        "height": height,
        "data": {"values": values},
        "usermeta": {"analysis": "fella", "source_file": data_path.name,
                     "pathways_shown": len(values), "p_score_is_bh_fdr": False,
                     "direction": "not_reported"},
        "mark": {"type": "bar", "color": "#B07AA1", "tooltip": True},
        "encoding": {
            "y": {
                "field": "name",
                "type": "nominal",
                "sort": "-x",
                "axis": {"title": pl.text("pathway", language), "labelLimit": 450,
                         "labelFontSize": 11},
            },
            "x": {
                "field": "neglog10p",
                "type": "quantitative",
                "axis": {"title": pl.text("fella_p_score_log10", language)},
                "scale": {"zero": True},
            },
            "tooltip": [
                {"field": "name", "type": "nominal"},
                {"field": "node_id", "type": "nominal"},
                {"field": "p_score", "type": "quantitative", "format": ".4g"},
                {"field": "rank", "type": "quantitative"},
            ],
        },
    }


def _fella_subnetwork_spec(data_dir: Path, plot_config: dict[str, Any]) -> dict[str, Any]:
    """Display only the official FELLA result graph, never the database/MSMS graph."""
    spec = get_plot_spec("fella_subnetwork")
    paths = [resolve_plot_data_file(data_dir, name) for name in spec.data_files]
    if any(path is None for path in paths):
        raise ValueError("FELLA 子网络缺少官方节点、边或审计；不能用数据库全图替代")
    nodes_path, edges_path, audit_path = paths
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    provenance = (audit.get("display") or {}).get("subnetwork") or {}
    status = provenance.get("status")
    if status not in {"written", "empty", "scientific_empty"}:
        raise ValueError(f"FELLA 子网络未完成：{status}: {provenance.get('error')}")
    expected_generator = "not_run_empty_query" if status == "scientific_empty" else "FELLA::generateResultsGraph"
    if provenance.get("generator") != expected_generator:
        raise ValueError("FELLA 子网络缺少官方 generateResultsGraph 来源")
    for kind, path in (("nodes", nodes_path), ("edges", edges_path)):
        if Path(provenance.get(f"{kind}_csv") or "").resolve() != path.resolve():
            raise ValueError("FELLA 子网络审计与当前 producer 文件不一致")
        expected_hash = provenance.get(f"{kind}_sha256")
        if expected_hash and hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise ValueError("FELLA 子网络文件与审计 hash 不一致")
    nodes = pd.read_csv(nodes_path, dtype={"node_id": str})
    edges = pd.read_csv(edges_path, dtype={"source": str, "target": str})
    if not {"node_id", "node_type", "name", "p_score", "is_input"}.issubset(nodes.columns):
        raise ValueError("FELLA 子网络节点缺少完整分数/类型/输入化合物属性")
    if not {"source", "target", "edge_semantics"}.issubset(edges.columns):
        raise ValueError("FELLA 子网络边缺少端点或 KEGG 关系语义")
    if nodes["node_id"].isna().any() or nodes["node_id"].duplicated().any():
        raise ValueError("FELLA 子网络 node_id 为空或重复")
    ids = set(nodes["node_id"])
    if not set(edges["source"]).union(edges["target"]).issubset(ids):
        raise ValueError("FELLA 子网络边引用不存在的节点")
    if not edges["edge_semantics"].eq("KEGG knowledge propagation relation").all():
        raise ValueError("FELLA 子网络边必须为 KEGG 知识传播关系")
    for kind, count in (("nodes", len(nodes)), ("edges", len(edges))):
        if provenance.get(f"n_{kind}") != count:
            raise ValueError("FELLA 子网络节点/边数与审计不一致")
    if (status in {"empty", "scientific_empty"}) != nodes.empty:
        raise ValueError("FELLA 子网络空结果状态与节点表不一致")
    width, height = _dimensions(plot_config)
    language = pl.language_of(plot_config)
    layout_seed = int(plot_config.get("layout_seed", 42))
    label_budget = max(0, min(len(nodes), int(plot_config.get("label_budget", 12))))
    result = {
        "$schema": VEGA_LITE_SCHEMA, "width": width, "height": height,
        "title": {"text": pl.title_for("fella_subnetwork",
                                       plot_config.get("title") or "FELLA 结果子网络",
                                       language),
                  "subtitle": [pl.text("fella_edge_semantics", language),
                               pl.text("fella_not_bh", language)]},
        "config": {"font": FONT_FAMILY, "view": {"stroke": None}},
        "usermeta": {"analysis": "fella", "generator": provenance["generator"],
                     "status": status, "n_nodes": len(nodes), "n_edges": len(edges),
                     "source_files": [path.name for path in paths],
                     "display_parameters": provenance.get("parameters"),
                     "layout_seed": layout_seed, "layout_seed_scope": "display_only",
                     "label_budget": int(plot_config.get("label_budget", 12)),
                     "labelled_node_ids": [], "n_labelled_nodes": 0,
                     "edge_semantics": "KEGG knowledge propagation relation",
                     "p_score_is_bh_fdr": False, "direction": "not_reported"},
    }
    if nodes.empty:
        result.update(data={"values": [{"message": pl.text("fella_empty", language)}]},
                      mark={"type": "text", "fontSize": 17},
                      encoding={"text": {"field": "message", "type": "nominal"}})
        return result
    categories = {
        key: pl.text(f"node_{key}", language)
        for key in ("compound", "reaction", "enzyme", "module", "pathway")
    }
    if not nodes["node_type"].isin(categories).all():
        raise ValueError("FELLA 子网络包含未知节点类型")
    import networkx as nx

    graph = nx.Graph()
    graph.add_nodes_from(sorted(ids))
    graph.add_edges_from(sorted(zip(edges["source"], edges["target"])))
    positions = nx.spring_layout(graph, seed=layout_seed, weight=None)
    node_values = []
    for _, row in nodes.iterrows():
        score = _finite(row["p_score"])
        if score is not None and not 0 <= score <= 1:
            raise ValueError("FELLA p_score 必须在 [0, 1] 内")
        is_input = str(row["is_input"]).strip().casefold() in {"true", "1"}
        if is_input and row["node_type"] != "compound":
            raise ValueError("FELLA 输入节点必须为 compound")
        name = str(row["name"]) if pd.notna(row["name"]) else row["node_id"]
        xy = positions[row["node_id"]]
        node_values.append({"node_id": row["node_id"], "name": name,
                            "node_type": categories[row["node_type"]], "p_score": score,
                            "node_type_key": row["node_type"], "rank": _finite(row.get("rank")),
                            "is_input": is_input,
                            "input_role": (pl.text("fella_input_compound", language) if is_input
                                           else pl.text("fella_propagated_node", language)),
                            "x": float(xy[0]), "y": float(xy[1])})
    edge_values = [{"source": row["source"], "target": row["target"],
                    "x": float(positions[row["source"]][0]), "y": float(positions[row["source"]][1]),
                    "x2": float(positions[row["target"]][0]), "y2": float(positions[row["target"]][1])}
                   for _, row in edges.iterrows()]
    def label_priority(row: dict[str, Any]) -> tuple:
        priority = (0 if row["node_type_key"] == "pathway" else
                    1 if row["node_type_key"] == "module" else
                    2 if row["is_input"] else 3)
        return (priority, row["p_score"] if row["p_score"] is not None else math.inf,
                row["rank"] if row["rank"] is not None else math.inf, row["node_id"])

    selected = sorted(node_values, key=label_priority)[:label_budget]
    result["usermeta"].update(
        labelled_node_ids=[row["node_id"] for row in selected], n_labelled_nodes=len(selected),
        label_priority="pathway, module, input compound, other; p_score, rank, node_id",
        label_layout="two external columns; dashed display-only leader lines",
        label_budget_scope="display_only_all_nodes_and_edges_retained")
    # Keep the actual spring-layout coordinates intact. Label columns sit outside
    # the [-1, 1] node range, with deterministic vertical spacing in each column.
    # Long labels are shortened only here; full names remain in node tooltips/CSV.
    label_units = max(8, min(24, int(width * .18 / 6.5)))

    def short_label(row: dict[str, Any]) -> str:
        prefix = "★ " if row["is_input"] else ""
        units = len(prefix)
        characters = []
        for character in row["name"]:
            units += 1 if character.isascii() else 2
            if units > label_units:
                return prefix + "".join(characters) + "…"
            characters.append(character)
        return prefix + "".join(characters)

    by_x = sorted(selected, key=lambda row: (row["x"], row["node_id"]))
    split = (len(by_x) + 1) // 2
    label_values = []
    for side, group in (("left", by_x[:split]), ("right", by_x[split:])):
        ordered = sorted(group, key=lambda row: (-row["y"], row["node_id"]))
        for index, row in enumerate(ordered):
            label_values.append({**row, "label": short_label(row), "side": side,
                                 "label_x": -1.15 if side == "left" else 1.15,
                                 "label_y": (1.0 - 2.0 * index / (len(ordered) - 1)
                                             if len(ordered) > 1 else row["y"])})
    result["title"]["subtitle"].append(
        pl.text("fella_label_note", language, labelled=len(selected), total=len(nodes)))
    xy_encoding = {axis: {"field": axis, "type": "quantitative", "axis": None,
                          "scale": {"domain": [-2, 2] if axis == "x" else [-1.3, 1.3]}}
                   for axis in ("x", "y")}
    result["layer"] = [
        {"data": {"values": edge_values}, "mark": {"type": "rule", "color": "#A3ABB3", "opacity": .65},
         "encoding": {**xy_encoding, "x2": {"field": "x2"}, "y2": {"field": "y2"}}},
        {"data": {"values": node_values}, "mark": {"type": "point", "filled": True, "size": 150},
         "encoding": {**xy_encoding,
                      "color": {"field": "node_type", "type": "nominal",
                                "title": pl.text("fella_node_type", language)},
                      "shape": {"field": "input_role", "type": "nominal",
                                "title": pl.text("fella_input_marker", language),
                                "scale": {"domain": [pl.text("fella_input_compound", language),
                                                     pl.text("fella_propagated_node", language)],
                                          "range": ["diamond", "circle"]}},
                      "tooltip": [{"field": key, "type": "quantitative" if key == "p_score" else "nominal"}
                                  for key in ("node_id", "name", "node_type", "p_score", "input_role")]}},
        {"data": {"values": label_values},
         "mark": {"type": "rule", "color": "#738597", "opacity": .6, "strokeDash": [3, 4]},
         "encoding": {**xy_encoding, "x2": {"field": "label_x"}, "y2": {"field": "label_y"}}},
        *[{"data": {"values": [row for row in label_values if row["side"] == side]},
           "mark": {"type": "text", "align": "right" if side == "left" else "left",
                    "dx": -5 if side == "left" else 5, "fontSize": 11},
           "encoding": {"x": {**xy_encoding["x"], "field": "label_x"},
                        "y": {**xy_encoding["y"], "field": "label_y"},
                        "text": {"field": "label", "type": "nominal"},
                        "tooltip": [{"field": "node_id", "type": "nominal"},
                                    {"field": "name", "type": "nominal"}]}}
          for side in ("left", "right")],
    ]
    return result


def build_vegalite_spec(
    *,
    plot_type: str,
    data_dir: str | Path,
    metadata_csv: str | Path | None,
    plot_config: dict[str, Any],
) -> dict[str, Any]:
    """Build a self-contained Vega-Lite spec from source data and plot config."""
    data_path = Path(data_dir)
    if plot_type in TABLE_PLOT_TYPES:
        from .table_plots import build_table_spec

        return build_table_spec(plot_type, data_path, plot_config, metadata_csv=metadata_csv,
                                include_p=bool(plot_config.get("table_companion", True)))
    if plot_type == "fella_subnetwork":
        return _fella_subnetwork_spec(data_path, plot_config)
    if plot_type in {"oplsda_model_metrics", "plsda_model_metrics"}:
        spec = get_plot_spec(plot_type)
        source = resolve_plot_data_file(data_path, spec.data_files[0]) if spec else None
        if source is None:
            raise ValueError(f"Missing source table for {plot_type}")
        return _model_metrics_spec(source, plot_type, plot_config)
    if plot_type in {"pcatest_global", "pcatest_axes"}:
        spec = get_plot_spec(plot_type)
        source = resolve_plot_data_file(data_path, spec.data_files[0]) if spec else None
        if source is None:
            raise ValueError(f"Missing source table for {plot_type}")
        return _pcatest_spec(source, plot_config, global_test=plot_type == "pcatest_global")
    if plot_type == "fella_pathway_ranking":
        spec = get_plot_spec(plot_type)
        source = resolve_plot_data_file(data_path, spec.data_files[0]) if spec else None
        if source is None:
            raise ValueError("Missing pathway_analysis_fella_result.csv")
        return _fella_pathway_spec(source, plot_config)
    if plot_type == "rf_importance":
        return _rf_importance_spec(data_path, plot_config)
    if plot_type in {"pca", "plsda", "oplsda"}:
        return _score_spec(plot_type, data_path, Path(metadata_csv) if metadata_csv else None, plot_config)
    if plot_type == "plsda_permutation":
        return _permutation_spec(data_path, plot_config)
    if plot_type == "oplsda_permutation":
        return _oplsda_permutation_spec(data_path, plot_config)
    if plot_type == "volcano":
        return _volcano_spec(data_path, plot_config)
    if plot_type == "vip_bar":
        return _vip_bar_spec(data_path, plot_config)
    if plot_type == "heatmap_vip":
        return _heatmap_vip_spec(data_path, plot_config, metadata_csv)
    if plot_type == "family_size":
        return _family_size_spec(data_path, plot_config)
    if plot_type in {"degree_hist", "cosine_hist", "precursor_mass_diff"}:
        return _histogram_spec(plot_type, data_path, plot_config)
    if plot_type == "network_topology":
        return _network_topology_spec(data_path, plot_config)
    if plot_type == "pearson_hist":
        return _pearson_spec(data_path, plot_config)
    if plot_type == "mass2motif_association":
        from .motif_association import association_spec
        return association_spec(data_path, plot_config)
    if plot_type == "mass2motif_overview":
        return _mass2motif_overview_spec(data_path, plot_config)
    if plot_type == "mass2motif_fragments":
        return _mass2motif_fragments_spec(data_path, plot_config)
    if plot_type == "motif_spectrum_heatmap":
        return _motif_spectrum_heatmap_spec(data_path, plot_config)
    if plot_type == "chemical_class_distribution":
        return _chemical_class_distribution_spec(data_path, plot_config)
    if plot_type == "family_chemical_consensus":
        return _family_chemical_consensus_spec(data_path, plot_config)
    if plot_type == "annotation_propagation":
        return _annotation_propagation_spec(data_path, plot_config)
    if plot_type == "kegg_bubble":
        return _kegg_enrich_spec(data_path, plot_config, mode="bubble")
    if plot_type == "kegg_dotplot":
        return _kegg_enrich_spec(data_path, plot_config, mode="dot")
    if plot_type == "kegg_barplot":
        return _kegg_enrich_spec(data_path, plot_config, mode="bar")
    if plot_type == "fbmn_group_intensity":
        return _fbmn_group_intensity_spec(data_path, plot_config)
    if plot_type == "mass2motif_network":
        return _mass2motif_network_spec(data_path, plot_config)
    raise ValueError(f"暂不支持语义渲染: {plot_type}")


def write_semantic_metadata_files(
    *,
    png_path: str | Path,
    plot_config: dict[str, Any],
    vega_spec: dict[str, Any],
    instruction: str | None = None,
    source_rel: str | None = None,
    missing_only: bool = False,
    created: list[Path] | None = None,
) -> tuple[Path, Path]:
    """Return both paths and record each successful exclusive write, even on partial failure."""
    png = Path(png_path)
    png.parent.mkdir(parents=True, exist_ok=True)
    config_path = Path(plot_config_path_for_png(str(png)))
    vega_path = vega_config_path_for_png(png)

    payload = dict(plot_config)
    if instruction:
        payload["last_instruction"] = instruction
    if source_rel:
        payload["source_rel"] = source_rel

    for path, content in ((config_path, payload), (vega_path, vega_spec)):
        try:
            with path.open("x" if missing_only else "w", encoding="utf-8") as stream:
                json.dump(content, stream, ensure_ascii=False, indent=2)
        except FileExistsError:
            if not missing_only:
                raise
        else:
            if missing_only and created is not None:
                created.append(path)
    return config_path, vega_path


def is_vl_convert_available() -> bool:
    try:
        import vl_convert as vlc  # noqa: F401
    except ImportError:
        return False
    return True


def render_publication_score_spec(spec, config, png):
    """Use this save's selected scores and region layers for all output formats."""
    from agent_c.plotting.publication_scores import render_publication_scores

    meta = spec["usermeta"]
    rows = spec["data"]["values"]
    if meta["score_region_config"] != score_region_config(config):
        raise ValueError("得分图边界设置已变更，请重新生成预览")
    regions = []
    for item in meta["score_region_layers"]:
        layer = spec["layer"][item["index"]]
        vertices = [[p["x"], p["y"]] for p in layer["data"]["values"]]
        regions.append({"group": item["group"], "method": item["method"], "vertices": vertices})
    # The two columns in the preview are already selected and ordered.
    render_publication_scores(
        scores=np.asarray([[r["x"], r["y"]] for r in rows]),
        groups=[r["group"] for r in rows], sample_names=[r["sample"] for r in rows],
        axis_names=meta["axis_names"], plot_config={**config, "components": [1, 2]},
        geometry=(regions, meta["score_region_audit"], meta["components"]), output_path=png,
    )


def render_ranked_output(spec, config, png, data_dir, metadata_csv):
    audit = (spec.get("usermeta") or {}).get("ranked_vip")
    if audit is None:
        return False
    if data_dir is None:
        raise ValueError("VIP 排名热图需要已核实的输入目录")
    from .vip_heatmap import render_ranked_vip_heatmap

    render_ranked_vip_heatmap(data_dir, config, png, metadata_csv=metadata_csv, expected_audit=audit)
    return True


def render_score_output(spec: dict, config: dict, png: Path, *, data_dir=None) -> bool:
    """Render the selected score representation for preview or delivery."""
    meta = spec.get("usermeta") or {}
    payload = meta.get("score_render")
    style = meta.get("score_style")
    if isinstance(payload, dict) and (style or payload.get("view_mode") == "single_component_group_strip"):
        from agent_c.plotting.plot_renderer import render_score_plot_png_from_payload

        render_score_plot_png_from_payload(
            payload=payload, plot_config={**config, "score_style": style} if style else config,
            output_path=png, write_svg=True, data_dir=data_dir,
        )
        return True
    if "score_region_layers" in meta:
        from .plot_renderer import _score_metric_config
        verified = _score_metric_config(config, data_dir, config.get("plot_type"))
        render_publication_score_spec(spec, verified, png)
        return True
    return False


def write_semantic_outputs(
    *,
    png_path: str | Path,
    plot_config: dict[str, Any],
    vega_spec: dict[str, Any],
    instruction: str | None = None,
    source_rel: str | None = None,
    png_renderer: Any | None = None,
    export_other: Any | None = None,
    data_dir: str | Path | None = None,
    metadata_csv: str | Path | None = None,
) -> tuple[Path, Path, Path | None, Path]:
    """Write plot config, Vega-Lite JSON, SVG and PNG from one semantic spec."""
    png = Path(png_path)
    config_path, vega_path = write_semantic_metadata_files(
        png_path=png,
        plot_config=plot_config,
        vega_spec=vega_spec,
        instruction=instruction,
        source_rel=source_rel,
    )
    svg_path = svg_path_for_png(png)

    if render_ranked_output(vega_spec, plot_config, png, data_dir, metadata_csv):
        return config_path, vega_path, svg_path, png
    if render_score_output(vega_spec, plot_config, png, data_dir=data_dir):
        return config_path, vega_path, (svg_path if svg_path.is_file() else None), png

    if (export_other is not None and plot_config.get("plot_type") != "oplsda_permutation"
            and plot_config.get("plot_type") not in TABLE_PLOT_TYPES):
        svg = export_other(png, plot_config, vega_spec, png_renderer)
        return config_path, vega_path, svg, png

    try:
        from agent_c.plotting.journal_export import export_vegalite_figure

        export_vegalite_figure(vega_spec, png)
        return config_path, vega_path, svg_path, png
    except ImportError as exc:
        if png_renderer is None:
            raise RuntimeError("缺少 vl-convert-python，无法导出语义图表") from exc
    except Exception as exc:
        if png_renderer is None:
            raise RuntimeError(f"语义图表导出失败: {exc}") from exc

    png_renderer(png)
    return config_path, vega_path, None, png
