"""C 和网页绘图共用的样式与配置。"""
from __future__ import annotations

import hashlib
import math
import re
from copy import deepcopy
from typing import Any

from agent_c.plotting.paper_plot_helpers import DEFAULT_ELLIPSE_LEVEL, ellipse_enabled, is_qc_label
from agent_c.plotting.plot_edit_registry import TABLE_PLOT_TYPES, WEB_REGISTRY, get_plot_spec
from agent_c.plotting.vip_heatmap_style import vip_heatmap_display

_TABLE_OPTIONS = ("metrics", "assays", "attributes", "show_significance_letters", "y_unit", "y_title", "cmap")

DEFAULT_PALETTE = [
    "#E64B35",
    "#4DBBD5",
    "#00A087",
    "#3C5488",
    "#F39B7F",
    "#8491B4",
]

# 跨图语义配色的候选池；标签稳定映射，避免子图内重新索引造成同组异色。
SEMANTIC_PALETTE = DEFAULT_PALETTE + [
    "#1f77b4",
    "#aec7e8",
    "#ff7f0e",
    "#ffbb78",
    "#2ca02c",
    "#98df8a",
    "#d62728",
    "#ff9896",
    "#9467bd",
    "#c5b0d5",
    "#8c564b",
    "#c49c94",
    "#e377c2",
    "#f7b6d2",
    "#bcbd22",
    "#dbdb8d",
    "#17becf",
    "#9edae5",
]

DEFAULT_FONT_SIZES = {
    "title": 16,
    "axis": 12,
    "legend": 11,
    "label": 10,
}

COMPACT_FONT_SIZES = {"title": 14, "axis": 11, "legend": 10, "label": 9}
DEFAULT_FIGURE_SIZE = [10.0, 8.0]

DEFAULT_AXES = {
    "x_title": "",
    "y_title": "",
    "x_min": None,
    "x_max": None,
    "y_min": None,
    "y_max": None,
}

DEFAULT_LEGEND = {
    "show": True,
    "position": "right",
}

DEFAULT_MARKS = {
    "size": 70,
    "opacity": 0.85,
}

DEFAULT_HISTOGRAM = {
    "bins": 40,
}

DEFAULT_TITLE_ALIGN = "center"

DEFAULT_COLORS = {
    "histogram_color": "#4c72b0",
    "threshold_color": "#d62728",
    "median_color": "#ff7f0e",
    "scatter_color": "#4c72b0",
    "significant": "#E64B35",
    "upregulated": "#E64B35",
    "downregulated": "#4DBBD5",
    "nonsignificant": "#B0B0B0",
    "bar_color": "#3C5488",
    "fragment_color": "#c0392b",
    "loss_color": "#27ae60",
    "direct": "#2CA02C",
    "propagated": "#FF7F0E",
    "edge_color": "#aaaaaa",
    "motif_color": "#E64B35",
    "spectrum_color": "#4c72b0",
}

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def _valid_color(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    color = value.strip()
    return color if _HEX_COLOR_RE.fullmatch(color) else None


# QC / 质量控制样本在所有图中使用同一中性色，避免被当作某个生物等级。
QC_NEUTRAL_COLOR = "#7F7F7F"

_looks_like_qc = is_qc_label


def _stable_color_index(label: str, size: int) -> int:
    """由标签本身决定调色板下标，与同图其它标签、出现顺序无关。"""
    if size <= 0:
        return 0
    digest = hashlib.sha1(str(label).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % size


def semantic_color_map(
    labels: Any,
    *,
    palette: dict[str, str] | None = None,
    semantic_order: list[str] | None = None,
    qc_color: str = QC_NEUTRAL_COLOR,
    roles: dict[str, str] | None = None,
    colors: list[str] | None = None,
) -> dict[str, str]:
    """按语义组 ID 分配颜色，保证同语义组跨图同色、行序变化不变色。

    - 显式用户/项目 palette 优先（保留用户配色）。
    - 有项目级 ``semantic_order`` 时按其下标取色，否则用标签的稳定散列下标，
      因此同一标签在不同子图、不同行序下都得到相同颜色。
    - QC/Blank/Pool 角色未显式配色时固定中性色。
    """
    ordered: list[str] = []
    for label in labels or []:
        text = str(label)
        if text not in ordered:
            ordered.append(text)
    palette = palette if isinstance(palette, dict) else {}
    colors = colors or SEMANTIC_PALETTE
    order_index = {str(key): i for i, key in enumerate(semantic_order or [])}
    resolved: dict[str, str] = {}
    for label in ordered:
        explicit = _valid_color(palette.get(label))
        if explicit:
            resolved[label] = explicit
            continue
        if _looks_like_qc(label, roles):
            resolved[label] = qc_color
            continue
        index = order_index.get(label)
        resolved[label] = colors[_stable_color_index(label, len(colors)) if index is None else index % len(colors)]
    return resolved


def table_palette(labels, palette):
    """Keep explicit colors and distinguish categories that share an automatic color."""
    labels = sorted(set(labels))
    resolved = semantic_color_map(labels, palette=palette)
    used = set(palette.values())
    for label, color in resolved.items():
        if label in palette:
            continue
        if color in used:
            resolved[label] = next((c for c in SEMANTIC_PALETTE if c not in used), color)
        used.add(resolved[label])
    return resolved


def scores_filename(plot_type: str) -> str:
    if plot_type == "pca":
        return "pca_scores.csv"
    if plot_type == "plsda":
        return "plsda_scores.csv"
    if plot_type == "oplsda":
        return "oplsda_scores.csv"
    return ""


def default_title(plot_type: str) -> str:
    spec = get_plot_spec(plot_type) or WEB_REGISTRY.get_plot_spec(plot_type)
    return spec.default_title if spec else plot_type


# --------------------------------------------------------------------------- score style
#
# PCA / PLS-DA score styles change the
# layout, never the scores, the groups, the palette or the statistics.
#
# Precedence, in order:
#   1. an explicit ``score_style`` (``original`` / ``simca`` / ``ggplot``; ``ggplot2`` is
#      accepted as an alias and normalised to ``ggplot``);
#   2. explicit publication panel or region options for categorical scores;
#   3. original for grouped scores, SIMCA for continuous or ungrouped scores.
#
# OPLS-DA is not style-scoped: its score view keeps the existing renderer.
SCORE_STYLE_ORIGINAL = "original"
SCORE_STYLE_SIMCA = "simca"
SCORE_STYLE_GGPLOT = "ggplot"
DEFAULT_SCORE_STYLE = SCORE_STYLE_ORIGINAL
SCORE_STYLE_VALUES = (SCORE_STYLE_ORIGINAL, SCORE_STYLE_SIMCA, SCORE_STYLE_GGPLOT)
SCORE_STYLE_PLOT_TYPES = frozenset({"pca", "plsda"})
_SCORE_STYLE_ALIASES = {
    "original": SCORE_STYLE_ORIGINAL,
    "publication": SCORE_STYLE_ORIGINAL,
    "simca": SCORE_STYLE_SIMCA,
    "simca14": SCORE_STYLE_SIMCA,
    "ggplot": SCORE_STYLE_GGPLOT,
    "ggplot2": SCORE_STYLE_GGPLOT,
}


def normalize_score_style(value: Any) -> str:
    """Normalize a score style or return an empty string when unspecified."""
    if value is None or isinstance(value, bool):
        return ""
    text = str(value).strip().casefold()
    if not text:
        return ""
    if text not in _SCORE_STYLE_ALIASES:
        raise ValueError(
            f"score_style must be one of {sorted(SCORE_STYLE_VALUES)} (got {value!r})"
        )
    return _SCORE_STYLE_ALIASES[text]


DEFAULT_SCORE_REGION = {
    "global": "none", "groups": "ellipse_t", "level": DEFAULT_ELLIPSE_LEVEL, "padding_points": 5,
}


def score_region_config(config):
    """Resolve publication options without changing stored user choices."""
    region = {**DEFAULT_SCORE_REGION, **(config.get("score_region") or {})}
    if not ellipse_enabled(config):
        region["global"] = "none"
        if region["groups"] == "ellipse_t":
            region["groups"] = "none"
    if region["groups"] != "hull":
        region.pop("padding_points", None)
    if region["global"] != "covariance" and region["groups"] != "ellipse_t":
        region.pop("level", None)
    return region


def publication_regions_requested(config):
    """A saved default region block must not change the chosen style."""
    if config.get("color_type") == "quantitative":
        return False
    if "publication_style" in config:
        return bool(config["publication_style"])
    return bool(config.get("score_region")) and config.get("score_style_source") != "default"


def resolve_score_style(plot_config: dict[str, Any] | None, *, plot_type: str, static: bool = False) -> str:
    """Effective score style for ``plot_type``; ``""`` means "use the existing path".

    Only PCA / PLS-DA are style-scoped.  ``""`` is returned when the caller
    requested the publication panel or region options without an explicit style.
    """
    cfg = plot_config if isinstance(plot_config, dict) else {}
    if str(plot_type or "").strip().casefold() not in SCORE_STYLE_PLOT_TYPES:
        return ""
    explicit = normalize_score_style(cfg.get("score_style"))
    categorical = cfg.get("color_type") != "quantitative" and not cfg.get("ungrouped")
    if explicit:
        if explicit == SCORE_STYLE_ORIGINAL and not categorical:
            if cfg.get("score_style_source") == "default":
                return SCORE_STYLE_SIMCA
            raise ValueError("原版得分图需要真实分组和分类着色")
        return explicit
    if categorical and publication_regions_requested(cfg):
        return ""
    return DEFAULT_SCORE_STYLE if categorical else SCORE_STYLE_SIMCA


def resolve_volcano_thresholds(plot_config: dict[str, Any] | None) -> dict[str, float]:
    """只读取明确给出的阈值。无来源时不推定统计规则。"""
    raw = (plot_config or {}).get("thresholds")
    if not isinstance(raw, dict):
        return {}
    return {k: float(v) for k, v in raw.items()
            if k in {"p", "padj", "log2fc"} and type(v) in (int, float)}


def sanitize_volcano_plot_patch(patch: dict[str, Any] | None) -> dict[str, Any]:
    """仅保留显示设置，禁止改图时重定统计条件。"""
    out = dict(patch or {})
    for key in ("color_by", "color_type", "cluster", "palette", "color_channel", "facet", "size_by"):
        out.pop(key, None)
    colors = out.get("colors")
    if isinstance(colors, dict):
        if "significant" in colors and "upregulated" not in colors:
            colors["upregulated"] = colors["significant"]
        if "significant" in colors and "downregulated" not in colors:
            colors.setdefault("downregulated", DEFAULT_COLORS["downregulated"])
    for key in ("thresholds", "pvalue_threshold", "padj_threshold", "log2fc_threshold", "vip_threshold"):
        out.pop(key, None)
    return out


def plot_config_path_for_png(png_path: str) -> str:
    from pathlib import Path

    p = Path(png_path)
    return str(p.with_name(f"{p.stem}.plot_config.json"))


def cluster_count(cluster: dict[str, Any]) -> int:
    """只使用明确指定的聚类数。可实现的上限取决于真实得分。"""
    value = cluster.get("n", cluster.get("k"))
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if type(value) is not int or value < 2:
        raise ValueError("请明确指定聚类数，至少为 2。")
    return value


def vip_display_top_n(plot_config: dict[str, Any] | None) -> int:
    """One VIP display limit for every backend; never a selection threshold."""
    config = plot_config or {}
    marks = config.get("marks") if isinstance(config.get("marks"), dict) else {}
    values = {key: value for key, value in (("display_top_n", config.get("display_top_n")),
                                           ("marks.top_n", marks.get("top_n")))
              if (key == "display_top_n" and key in config) or (key == "marks.top_n" and "top_n" in marks)}
    for key, value in values.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"VIP {key} must be a positive integer, got {value!r}")
    if len(set(values.values())) > 1:
        raise ValueError("VIP display_top_n conflicts with marks.top_n; provide one explicit display limit")
    return next(iter(values.values()), 30)


def score_components(value: Any, *, allow_single: bool = False) -> list[int]:
    if not isinstance(value, (tuple, list)) or len(value) not in ((1, 2) if allow_single else (2,)):
        raise ValueError("请核对得分图的成分数量")
    result = []
    for item in value:
        if isinstance(item, str) and item.strip().isdecimal():
            item = int(item.strip())
        if type(item) is not int or item < 1 or item in result:
            raise ValueError("得分图成分号须为互不重复的正整数")
        result.append(item)
    return result


def vip_threshold_from_config(plot_config: dict[str, Any] | None) -> float | None:
    """VIP 线仅供显示，不代表统计筛选条件。"""
    cfg = plot_config or {}
    marks = cfg.get("marks") if isinstance(cfg.get("marks"), dict) else {}
    value = cfg.get("vip_threshold")
    if value is None:
        value = marks.get("vip_threshold")
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("VIP 参考线须为非负有限数值")
    return float(value)


def score_axis_limits(axes, axis, automatic=(None, None), *, label="得分图"):
    """Validate supplied bounds first, then check one-sided edits against the drawn data."""
    limits = []
    for suffix, default in zip(("_min", "_max"), automatic):
        value = axes.get(axis + suffix)
        if value is None or value == "":
            value = default
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{label} {axis} 轴范围须为有限数值")
        limits.append(float(value) if value is not None else None)
    lower, upper = limits
    if lower is not None and upper is not None and lower >= upper:
        raise ValueError(f"{label} {axis} 轴最小值须小于最大值")
    return lower, upper


# Track only presentation fields supplied by the program. In older saved
# configs without provenance, every present value is kept as a user choice.
_SCORE_DISPLAY_FIELDS = (
    "figure_size", "show_sample_labels", "sample_label_mode", "legend_title", "score_aspect",
    "ellipse", "marks.ellipse", "marks.size", "marks.opacity",
    "font_size.title", "font_size.axis", "font_size.legend", "font_size.label",
    "score_region.global", "score_region.groups", "score_region.level", "score_region.padding_points",
)


def _supplied(options, field):
    section, _, name = field.partition(".")
    if not name:
        return section in options
    return isinstance(options.get(section), dict) and name in options[section]


def _score_defaults(options, changes):
    previous = options.get("score_default_fields") or ()
    return [field for field in _SCORE_DISPLAY_FIELDS if not _supplied(changes, field)
            and (not _supplied(options, field) or field in previous)]


def score_display_options(options):
    """Remove only documented automatic fields when selecting another score presentation."""
    explicit = deepcopy(options)
    defaults = explicit.pop("score_default_fields", ()) or ()
    for field in _SCORE_DISPLAY_FIELDS:
        if field in defaults and _supplied(explicit, field):
            section, _, name = field.partition(".")
            if name:
                explicit[section].pop(name)
            else:
                explicit.pop(section)
    return explicit


_VIP_DISPLAY_KEYS = ("heatmap_presentation", "group_annotation", "show_group_legend", "color_sample_labels")


def _vip_config(options):
    # Adding the default group bar switch must not change legacy rich labels.
    defaults = vip_heatmap_display()
    if options.get("heatmap_presentation") == "vip_ranked_columns":
        defaults.update(sample_group_bar=True, show_group_legend=True, group_annotation="direct")
    if not any(k in options for k in ("annotation_scope", "row_label", "display_top_n", "page_size", "sample_group_bar")):
        defaults["row_label"] = "annotated"
    return overlay_plot_defaults(defaults, options)


def _comparison_name(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请指定通路结果中已有的比较组")
    return value.strip()


def normalize_plot_config(
    raw: dict[str, Any] | None,
    *,
    plot_type: str,
    color_keys: list[str] | None = None,
) -> dict[str, Any]:
    """合并默认值与用户/Agent 提供的 plot_config。"""
    color_keys = color_keys or []
    if plot_type in SCORE_STYLE_PLOT_TYPES:
        raw = raw or {}
        style = resolve_score_style(raw, plot_type=plot_type)
        chosen = normalize_score_style(raw.get("score_style"))
        origin = "explicit" if chosen and raw.get("score_style_source") != "default" else "default"
        if style == SCORE_STYLE_ORIGINAL:
            from agent_c.plotting.original_score_plot import original_score_config

            raw = original_score_config(raw, plot_type)
        elif chosen == SCORE_STYLE_ORIGINAL:
            raw = {**raw, "publication_style": False}
    if plot_type == "heatmap_vip" or (
        plot_type == "annotated_heatmap" and (raw or {}).get("heatmap_presentation") == "vip_publication"
    ):
        raw = _vip_config(raw or {})
    if plot_type in {"vip_bar", "heatmap_vip"}:
        vip_display_top_n(raw)
    palette_in = (raw or {}).get("palette") if isinstance(raw, dict) else None
    palette: dict[str, str] = {}
    if isinstance(palette_in, dict):
        for key, val in palette_in.items():
            color = _valid_color(val)
            if color:
                palette[str(key)] = color

    roles = raw.get("_score_roles") if isinstance(raw, dict) else None
    if plot_type in TABLE_PLOT_TYPES:
        palette.update(table_palette(color_keys, palette))
    else:
        palette.update(semantic_color_map(color_keys, palette=palette, roles=roles))

    colors = dict(DEFAULT_COLORS)
    colors_in = (raw or {}).get("colors") if isinstance(raw, dict) else None
    if isinstance(colors_in, dict):
        for key, val in colors_in.items():
            color = _valid_color(val)
            if color:
                colors[str(key)] = color

    font_in = (raw or {}).get("font_size") if isinstance(raw, dict) else None
    font_size = dict(DEFAULT_FONT_SIZES)
    if plot_type == "volcano":
        font_size.update(COMPACT_FONT_SIZES)
    if isinstance(font_in, dict):
        for key in font_size:
            val = font_in.get(key)
            if isinstance(val, (int, float)) and val > 0:
                font_size[key] = int(val)

    figsize_in = (raw or {}).get("figure_size") if isinstance(raw, dict) else None
    figure_size = [6.0, 4.8] if plot_type == "volcano" else list(DEFAULT_FIGURE_SIZE)
    if (
        isinstance(figsize_in, (list, tuple))
        and len(figsize_in) >= 2
        and float(figsize_in[0]) > 0
        and float(figsize_in[1]) > 0
    ):
        figure_size = [float(figsize_in[0]), float(figsize_in[1])]

    components = [1, 2]
    if plot_type in {"pca", "plsda", "oplsda"} and "components" in (raw or {}):
        components = score_components(raw["components"], allow_single=plot_type in SCORE_STYLE_PLOT_TYPES)

    title = default_title(plot_type)
    if isinstance(raw, dict) and isinstance(raw.get("title"), str) and raw["title"].strip():
        title = raw["title"].strip()

    show_labels = True
    if isinstance(raw, dict) and "show_sample_labels" in raw:
        show_labels = bool(raw["show_sample_labels"])

    axes = dict(DEFAULT_AXES)
    axes_in = (raw or {}).get("axes") if isinstance(raw, dict) else None
    if isinstance(axes_in, dict):
        for key in ("x_title", "y_title"):
            if isinstance(axes_in.get(key), str):
                axes[key] = axes_in[key].strip()
        for axis in ("x", "y"):
            lo, hi = axis + "_min", axis + "_max"
            if plot_type in SCORE_STYLE_PLOT_TYPES or plot_type == "oplsda":
                axes[lo], axes[hi] = score_axis_limits(axes_in, axis)
            elif plot_type in {"vip_bar", "rf_importance"} and axis == "x":
                axes[lo], axes[hi] = score_axis_limits(axes_in, axis, label="排名图")
            else:
                for key in (lo, hi):
                    if isinstance(axes_in.get(key), (int, float)):
                        axes[key] = float(axes_in[key])
                if axes[lo] is not None and axes[hi] is not None and axes[lo] >= axes[hi]:
                    axes[lo] = axes[hi] = None

    legend = dict(DEFAULT_LEGEND)
    legend_in = (raw or {}).get("legend") if isinstance(raw, dict) else None
    if isinstance(legend_in, dict):
        if "show" in legend_in:
            legend["show"] = bool(legend_in["show"])
        if legend_in.get("position") in {"left", "right", "top", "bottom"}:
            legend["position"] = legend_in["position"]

    marks = dict(DEFAULT_MARKS)
    if plot_type == "volcano":
        marks["size"] = 36
    marks_in = (raw or {}).get("marks") if isinstance(raw, dict) else None
    if isinstance(marks_in, dict):
        size = marks_in.get("size")
        opacity = marks_in.get("opacity")
        if isinstance(size, (int, float)):
            marks["size"] = max(4, min(400, int(size)))
        if isinstance(opacity, (int, float)):
            marks["opacity"] = max(0.05, min(1.0, float(opacity)))

    histogram = dict(DEFAULT_HISTOGRAM)
    histogram_in = (raw or {}).get("histogram") if isinstance(raw, dict) else None
    if isinstance(histogram_in, dict) and isinstance(histogram_in.get("bins"), (int, float)):
        histogram["bins"] = max(5, min(100, int(histogram_in["bins"])))

    title_align = DEFAULT_TITLE_ALIGN
    if isinstance(raw, dict) and raw.get("title_align") in {"left", "center", "right"}:
        title_align = raw["title_align"]

    color_by = "family" if plot_type == "network_topology" else "Group"
    if isinstance(raw, dict) and isinstance(raw.get("color_by"), str) and raw["color_by"].strip():
        color_by = raw["color_by"].strip()

    color_type = "nominal"
    if isinstance(raw, dict) and raw.get("color_type") in {"nominal", "quantitative"}:
        color_type = raw["color_type"]

    cluster = None
    if isinstance(raw, dict) and isinstance(raw.get("cluster"), dict):
        method = str(raw["cluster"].get("method") or "").lower()
        if method in {"kmeans", "k-means", "cluster"}:
            n_clusters = cluster_count(raw["cluster"])
            cluster = {"method": "kmeans", "n": n_clusters}
            color_by = "Cluster"
            color_type = "nominal"

    thresholds = None if plot_type == "volcano" else resolve_volcano_thresholds(raw) or None
    if plot_type == "volcano":
        color_by = ""
        color_type = "nominal"
        cluster = None
        color_channel = None
    else:
        color_channel = None
        if isinstance(raw, dict) and isinstance(raw.get("color_channel"), str) and raw["color_channel"].strip():
            color_channel = raw["color_channel"].strip()

    # marks.top_n 等扩展字段
    if isinstance(marks_in, dict):
        for extra in ("top_n", "top_frags", "top_motifs", "top_spectra"):
            val = marks_in.get(extra)
            if (isinstance(val, (int, float)) and not isinstance(val, bool)
                    and (val > 0 or (extra == "top_n" and plot_type == "volcano" and val == 0))):
                marks[extra] = int(val)

    config = {
        "version": 2,
        "plot_type": plot_type,
        "title": title,
        "title_align": title_align,
        "palette": palette,
        "colors": colors,
        "font_size": font_size,
        "figure_size": figure_size,
        **({"figure_size_source": "default" if not figsize_in or raw.get("figure_size_source") == "default"
            else "explicit"} if plot_type == "heatmap_vip" else {}),
        "components": components,
        "show_sample_labels": show_labels,
        "axes": axes,
        "legend": legend,
        "marks": marks,
        "histogram": histogram,
        "color_by": color_by,
        "color_type": color_type,
        "cluster": cluster,
        **({"reference_lines": deepcopy((raw or {}).get("reference_lines", {}))}
           if plot_type == "volcano" else {"thresholds": thresholds}),
        "color_channel": color_channel,
        "ellipse": None,
        "show_grid": None,
        "size_by": None,
    }
    if plot_type != "volcano":
        options = raw or {}
        if "hide_isolates" in options:
            config["hide_isolates"] = None if options["hide_isolates"] is None else bool(options["hide_isolates"])
        if isinstance(options.get("cmap"), str):
            config["cmap"] = options["cmap"].strip()
        columns = options.get("annotation_columns")
        if isinstance(columns, (list, tuple)):
            config["annotation_columns"] = [str(x) for x in columns if str(x).strip()]
    if isinstance(raw, dict) and "ellipse" in raw:
        if isinstance(raw["ellipse"], dict):
            config["ellipse"] = {"show": bool(raw["ellipse"].get("show", True))}
        elif raw["ellipse"] is not None:
            config["ellipse"] = bool(raw["ellipse"])
    if isinstance(marks_in, dict) and "ellipse" in marks_in:
        marks["ellipse"] = marks_in["ellipse"]
    if plot_type == "vip_bar":
        config["vip_threshold"] = vip_threshold_from_config(raw)
    if isinstance(raw, dict) and raw.get("show_grid") is not None:
        config["show_grid"] = bool(raw["show_grid"])
    if isinstance(raw, dict) and isinstance(raw.get("size_by"), str):
        config["size_by"] = raw["size_by"].strip()
    if plot_type in {"kegg_bubble", "kegg_dotplot", "kegg_barplot"} and "comparison" in (raw or {}):
        config["comparison"] = _comparison_name(raw["comparison"])
    if plot_type in SCORE_STYLE_PLOT_TYPES:
        if style != SCORE_STYLE_ORIGINAL:
            automatic = _score_defaults(raw, {})
            if automatic:
                config["score_default_fields"] = automatic
        config["score_style"] = style
        config["score_style_source"] = origin if style else "publication_style"
        if not style:
            config["publication_style"] = True
        if raw.get("ungrouped"):
            config["ungrouped"] = True
    if plot_type == "network_topology":
        layout = (raw or {}).get("network_layout", "auto")
        if layout not in ("auto", "family_ring"):
            raise ValueError("请选择原有布局或家族环形布局")
        config["network_layout"] = layout
    for key in (
        "field_mapping", "transforms", "statistical_method", "output_file", "evidence_refs",
        "source_artifact", "source_file", "sort_by", "sort_order", "limit",
        "publication_style", "score_region", "legend_title", "group_labels", "sample_label_mode",
        "show_group_summary", "show_zero_axes", "score_aspect", "model_metrics", "model_metric_sources",
        "pca_sample_scope", "language",
        "annotation_scope", "row_label", "display_top_n", "page_size",
        "selection", "transform", "row_scale", "sample_group_bar", "group_samples",
        "cluster_rows", "cluster_columns", "cluster_method", "auto_page", *_VIP_DISPLAY_KEYS,
    ):
        if isinstance(raw, dict) and key in raw:
            config[key] = deepcopy(raw[key])
    if plot_type in TABLE_PLOT_TYPES:
        for key in (*_TABLE_OPTIONS, "source_table", "table_companion"):
            if key in (raw or {}):
                config[key] = deepcopy(raw[key])
    return config


def merge_plot_config(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    if base.get("plot_type") in SCORE_STYLE_PLOT_TYPES and "score_default_fields" in base:
        merged["score_default_fields"] = _score_defaults(base, patch)
    if base.get("plot_type") == "volcano" or "reference_lines" in base:
        patch = sanitize_volcano_plot_patch(patch)
    else:
        for key in ("hide_isolates", "network_layout", "cmap", "annotation_columns"):
            if key in patch:
                merged[key] = deepcopy(patch[key])
    if base.get("plot_type") in TABLE_PLOT_TYPES:
        for key in _TABLE_OPTIONS:
            if key in patch:
                merged[key] = deepcopy(patch[key])
        if base["plot_type"] == "relative_abundance_heatmap" and (patch.get("source_file") or patch.get("source_table")):
            requested = patch.get("source_file") or patch["source_table"]
            if patch.get("source_table") and patch["source_table"] != requested:
                raise ValueError("改图不能指定两张相对丰度表")
            previous = base.get("source_file") or base.get("source_table")
            if previous and previous != requested:
                raise ValueError("改图不能更换已绑定的相对丰度表")
            merged["source_file"] = requested
    if base.get("plot_type") == "heatmap_vip" and "heatmap_presentation" in patch:
        if patch["heatmap_presentation"] != base.get("heatmap_presentation"):
            defaults = _vip_config({"heatmap_presentation": patch["heatmap_presentation"]})
            for key in ("sample_group_bar", "show_group_legend", "group_annotation"):
                merged[key] = defaults[key]
    if base.get("plot_type") in {"vip_bar", "heatmap_vip"}:
        vip_display_top_n(patch)
        marks = patch.get("marks") if isinstance(patch.get("marks"), dict) else {}
        for key, alias in (("display_top_n", "top_n"), ("vip_threshold", "vip_threshold")):
            if key in patch and isinstance(merged.get("marks"), dict):
                merged["marks"].pop(alias, None)
            if alias in marks:
                merged.pop(key, None)
        if "vip_threshold" in patch:
            merged["vip_threshold"] = patch["vip_threshold"]
    if "reference_lines" in patch:
        changes = patch["reference_lines"]
        if not isinstance(changes, dict):
            raise ValueError("请核对火山图参考线设置")
        references = dict(merged.get("reference_lines", {}))
        for key, value in changes.items():
            if value is None:
                references.pop(key, None)
            else:
                references[key] = value
        merged["reference_lines"] = references
    if base.get("plot_type") in {"kegg_bubble", "kegg_dotplot", "kegg_barplot"} and "comparison" in patch:
        comparison = _comparison_name(patch["comparison"])
        if "comparison" in base and comparison != _comparison_name(base["comparison"]):
            raise ValueError("改图不能更换原图的比较组")
        merged["comparison"] = comparison
    for key in ("language", "show_zero_axes", "publication_style", "legend_title", "group_labels",
                "sample_label_mode", "show_group_summary", "score_aspect", "pca_sample_scope",
                "annotation_scope", "row_label", "display_top_n", "page_size",
                "selection", "transform", "row_scale", "sample_group_bar", "group_samples",
                "cluster_rows", "cluster_columns", "cluster_method", "auto_page", *_VIP_DISPLAY_KEYS):
        if key in patch:
            merged[key] = deepcopy(patch[key])
    # A style edit is explicit and therefore outranks the saved/default style;
    # any other edit (e.g. a title change) keeps the current style untouched.
    requested_style = normalize_score_style(patch.get("score_style"))
    if requested_style:
        if requested_style != SCORE_STYLE_ORIGINAL and base.get("score_style") == SCORE_STYLE_ORIGINAL:
            merged["publication_style"] = False
        merged["score_style"] = requested_style
        merged["score_style_source"] = "explicit"
    elif base.get("score_style_source") in {"default", "publication_style"}:
        if "publication_style" in patch or (patch.get("score_region") and base.get("score_style") != SCORE_STYLE_ORIGINAL):
            enabled = publication_regions_requested(patch)
            merged["publication_style"] = enabled
            merged["score_style"] = "" if enabled else DEFAULT_SCORE_STYLE
            merged["score_style_source"] = "publication_style" if enabled else "default"
    if isinstance(patch.get("size_by"), str):
        merged["size_by"] = patch["size_by"].strip()
    for key in ("ellipse", "show_grid"):
        if key in patch:
            merged[key] = deepcopy(patch[key])
    if isinstance(patch.get("score_region"), dict):
        merged["score_region"] = {**(merged.get("score_region") or {}), **deepcopy(patch["score_region"])}
    if not patch:
        return merged
    if isinstance(patch.get("title"), str) and patch["title"].strip():
        merged["title"] = patch["title"].strip()
    if patch.get("title_align") in {"left", "center", "right"}:
        merged["title_align"] = patch["title_align"]
    if isinstance(patch.get("palette"), dict):
        merged.setdefault("palette", {})
        for key, val in patch["palette"].items():
            color = _valid_color(val)
            if color:
                merged["palette"][str(key)] = color
    if isinstance(patch.get("colors"), dict):
        merged.setdefault("colors", dict(DEFAULT_COLORS))
        for key, val in patch["colors"].items():
            color = _valid_color(val)
            if color:
                merged["colors"][str(key)] = color
    if isinstance(patch.get("font_size"), dict):
        merged.setdefault("font_size", dict(DEFAULT_FONT_SIZES))
        for key, val in patch["font_size"].items():
            if isinstance(val, (int, float)) and val > 0:
                merged["font_size"][str(key)] = int(val)
    if isinstance(patch.get("figure_size"), (list, tuple)) and len(patch["figure_size"]) >= 2:
        merged["figure_size"] = [float(patch["figure_size"][0]), float(patch["figure_size"][1])]
        if base.get("plot_type") == "heatmap_vip":
            merged["figure_size_source"] = "explicit"
    if "components" in patch:
        merged["components"] = score_components(patch["components"], allow_single=base.get("plot_type") in SCORE_STYLE_PLOT_TYPES)
    if "show_sample_labels" in patch:
        merged["show_sample_labels"] = bool(patch["show_sample_labels"])
    if merged.get("score_style") == SCORE_STYLE_ORIGINAL:
        if "show_sample_labels" in patch and "sample_label_mode" not in patch:
            merged["sample_label_mode"] = "all" if merged["show_sample_labels"] else "none"
        if ("show_sample_labels" in patch or "sample_label_mode" in patch) and "show_group_summary" not in patch:
            merged.pop("show_group_summary", None)
    if isinstance(patch.get("color_by"), str) and patch["color_by"].strip():
        merged["color_by"] = patch["color_by"].strip()
        # 换字段时清空旧 palette 键，避免残留 Group 色干扰
        if "palette" not in patch:
            merged["palette"] = {}
        # 切回 metadata 列时清除聚类配置（除非 patch 同时带了 cluster）
        if "cluster" not in patch:
            merged["cluster"] = None
    if patch.get("color_type") in {"nominal", "quantitative"}:
        merged["color_type"] = patch["color_type"]
    if "cluster" in patch:
        if patch["cluster"] is None:
            merged["cluster"] = None
        elif isinstance(patch["cluster"], dict):
            method = str(patch["cluster"].get("method") or "").lower()
            if method in {"kmeans", "k-means", "cluster"}:
                n_clusters = cluster_count(patch["cluster"])
                merged["cluster"] = {"method": "kmeans", "n": n_clusters}
                merged["color_by"] = "Cluster"
                merged["color_type"] = "nominal"
                if "palette" not in patch:
                    merged["palette"] = {}
            else:
                merged["cluster"] = None
    if isinstance(patch.get("thresholds"), dict):
        base_thr = merged.get("thresholds") if isinstance(merged.get("thresholds"), dict) else {}
        thr = dict(base_thr)
        for key, val in patch["thresholds"].items():
            if isinstance(val, (int, float)):
                thr[str(key)] = float(val)
        merged["thresholds"] = thr
    if isinstance(patch.get("color_channel"), str) and patch["color_channel"].strip():
        merged["color_channel"] = patch["color_channel"].strip()
    for section in ("axes", "legend", "marks", "histogram"):
        if isinstance(patch.get(section), dict):
            merged.setdefault(section, {})
            merged[section].update(patch[section])
    return merged


def overlay_plot_defaults(defaults: dict, hint: dict | None) -> dict:
    """按配置分区补齐缺项，输入及嵌套列表不与新配置共用。"""
    merged = deepcopy(defaults)
    if "figure_size_source" in defaults and (hint or {}).get("figure_size"):
        merged["figure_size_source"] = "explicit"
    if "score_default_fields" in defaults:
        merged["score_default_fields"] = _score_defaults(defaults, hint or {})
    for key, value in (hint or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(deepcopy(value))
        else:
            merged[key] = deepcopy(value)
    return merged


def initial_plot_defaults(plot_type: str) -> dict:
    """首次编辑专用的样式差异，通用选项交给 normalize_plot_config。"""
    settings = {"font_size": dict(COMPACT_FONT_SIZES)}
    if plot_type in {"pca", "plsda"}:
        settings["score_default_fields"] = list(_SCORE_DISPLAY_FIELDS)
        settings.update(figure_size=[7.2, 5.8], legend=dict(DEFAULT_LEGEND),
                        marks={"opacity": 0.88, "ellipse": True},
                        show_sample_labels=False, ellipse=True)
    elif plot_type == "volcano":
        settings.update(legend=dict(DEFAULT_LEGEND), marks={"top_n": 8}, colors={"threshold_color": "#666666"})
    elif plot_type == "vip_bar":
        settings.update(figure_size=[7.5, 6.2], colors={"threshold_color": "#666666"})
    elif plot_type == "heatmap_vip":
        settings.update(figure_size=[9.0, 7.0], figure_size_source="default", cmap="RdBu_r", font_size=vip_heatmap_display()["font_size"])
    elif plot_type in {"cosine_hist", "degree_hist"}:
        settings.update(figure_size=[7.2, 4.8], colors={"histogram_color": "#4DBBD5", "threshold_color": "#E64B35"})
    elif plot_type == "family_size":
        settings.update(figure_size=[8.0, 4.8])
    elif plot_type == "network_topology":
        settings.update(figure_size=[8.5, 7.5], colors={"edge_color": "#c8c8c8"}, hide_isolates=True)
    elif plot_type == "kegg_bubble":
        settings.update(figure_size=[8.0, 6.5])
    elif plot_type == "constituent_bar":
        settings.update(figure_size=[10.0, 4.0])
    elif plot_type in {"relative_abundance_heatmap", "hca_heatmap", "correlation_heatmap"}:
        settings["cmap"] = {"relative_abundance_heatmap": "YlOrRd", "hca_heatmap": "viridis",
                            "correlation_heatmap": "RdBu_r"}[plot_type]
    elif plot_type not in {"bioactivity_bar", "sensory_scores", "plsda_permutation"}:
        return settings
    settings.update(title_align="left", show_grid=False)
    return settings


def publication_config(plot_type: str, hint: dict | None = None) -> dict:
    defaults = {}
    if (plot_type in SCORE_STYLE_PLOT_TYPES
            and resolve_score_style(hint, plot_type=plot_type) == SCORE_STYLE_ORIGINAL):
        from agent_c.plotting.original_score_plot import original_score_config

        cfg = original_score_config(hint, plot_type)
        if not (hint or {}).get("score_style"):
            cfg["score_style_source"] = "default"
        return cfg
    if plot_type in {"pca", "plsda", "oplsda"}:
        defaults = {
            "publication_style": True,
            # Descriptive bivariate-t group ellipse from R ggplot2::stat_ellipse;
            # no global Gaussian contour by default. Explicit "hull" hints win.
            "score_region": DEFAULT_SCORE_REGION,
            "show_sample_labels": True,
            "sample_label_mode": "auto",
            "score_aspect": 1.5,
            "figure_size": [7.1, 4.0],
            "font_size": {"title": 11, "axis": 9, "legend": 8, "label": 8},
            "marks": {"size": 34, "opacity": 0.95},
            "legend_title": "Group" if plot_type == "pca" else "Analysis group",
        }
    elif plot_type == "annotated_heatmap":
        defaults = {
            "annotation_scope": "all_selected",
            "row_label": "feature_id",
            "display_top_n": 30,
            "page_size": 35,
            "sample_group_bar": True,
        }
    elif plot_type in {"annotated_network", "chemical_class_bar"}:
        defaults = {"publication_style": True, "classification_level": "category"}
        if plot_type == "annotated_network":
            defaults.update(
                focus_metric="auto",
                focus_top_n=8,
                max_structures=4,
                show_class_distribution=False,
                figure_size=[7.2, 5.5],
                require_structures=False,
            )
    merged = overlay_plot_defaults(defaults, hint)
    if plot_type in SCORE_STYLE_PLOT_TYPES:
        merged["score_default_fields"] = _score_defaults(hint or {}, {})
    if plot_type in {"pca", "plsda", "oplsda"} and "show_sample_labels" in (hint or {}) and "sample_label_mode" not in (hint or {}):
        # A user's explicit boolean retains its meaning over the automatic default.
        merged["sample_label_mode"] = "all" if hint["show_sample_labels"] else "none"
    if merged.get("color_type") == "quantitative" and "publication_style" not in (hint or {}):
        # The categorical publication panel has no continuous-color legend contract.
        merged["publication_style"] = False
    given = hint or {}
    if (plot_type in SCORE_STYLE_PLOT_TYPES and not publication_regions_requested(given)
            and (not given.get("score_style") or given.get("score_style_source") == "default")):
        # New score figures use the Web-selectable layout; explicitly requested
        # scientific publication regions retain their existing rendering path.
        merged["score_style"] = resolve_score_style(given, plot_type=plot_type)
        merged["score_style_source"] = "default"
        merged["publication_style"] = False
    return merged
