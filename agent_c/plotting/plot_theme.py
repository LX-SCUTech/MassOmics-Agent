"""作图主题与 plot_config 结构（Web Agent 改图闭环）。"""
from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from typing import Any

from agent_c.plotting.paper_plot_helpers import is_qc_label
from agent_c.plotting.plot_edit_registry import (
    agent_editable_stems,
    get_plot_spec,
    plot_type_from_stem,
)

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

AGENT_EDITABLE_STEMS = agent_editable_stems()

DEFAULT_FONT_SIZES = {
    "title": 16,
    "axis": 12,
    "legend": 11,
    "label": 10,
}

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

# 与 mixOmics / Agent B 统计默认一致（p<0.05, |log2FC|>=1）
DEFAULT_VOLCANO_THRESHOLDS: dict[str, float] = {"p": 0.05, "log2fc": 1.0}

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
    order_index = {str(key): i for i, key in enumerate(semantic_order or [])}
    resolved: dict[str, str] = {}
    for label in ordered:
        explicit = _valid_color(palette.get(label))
        if explicit:
            resolved[label] = explicit
            continue
        if label in order_index:
            resolved[label] = SEMANTIC_PALETTE[order_index[label] % len(SEMANTIC_PALETTE)]
            continue
        if _looks_like_qc(label):
            resolved[label] = qc_color
            continue
        resolved[label] = SEMANTIC_PALETTE[_stable_color_index(label, len(SEMANTIC_PALETTE))]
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
    spec = get_plot_spec(plot_type)
    return spec.default_title if spec else plot_type


# --------------------------------------------------------------------------- score style
#
# PCA / PLS-DA score figures have two visual styles.  The style only changes the
# layout, never the scores, the groups, the palette or the statistics.
#
# Precedence, in order:
#   1. an explicit ``score_style`` (``simca`` / ``ggplot``; ``ggplot2`` is
#      accepted as an alias and normalised to ``ggplot``);
#   2. an explicitly requested ``publication_style`` scientific audit panel
#      (retained unchanged, including ``score_region``);
#   3. the SIMCA style as the default for newly rendered PCA / PLS-DA figures.
#
# OPLS-DA is not style-scoped: its score view keeps the existing renderer.
SCORE_STYLE_SIMCA = "simca"
SCORE_STYLE_GGPLOT = "ggplot"
DEFAULT_SCORE_STYLE = SCORE_STYLE_SIMCA
SCORE_STYLE_VALUES = (SCORE_STYLE_SIMCA, SCORE_STYLE_GGPLOT)
SCORE_STYLE_PLOT_TYPES = frozenset({"pca", "plsda"})
_SCORE_STYLE_ALIASES = {
    "simca": SCORE_STYLE_SIMCA,
    "simca14": SCORE_STYLE_SIMCA,
    "ggplot": SCORE_STYLE_GGPLOT,
    "ggplot2": SCORE_STYLE_GGPLOT,
}


def normalize_score_style(value: Any) -> str:
    """Return ``simca`` / ``ggplot``, or ``""`` when no style was requested."""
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


def resolve_score_style(plot_config: dict[str, Any] | None, *, plot_type: str) -> str:
    """Effective score style for ``plot_type``; ``""`` means "use the existing path".

    Only PCA / PLS-DA are style-scoped.  ``""`` is returned when the caller
    explicitly requested the ``publication_style`` audit panel and no explicit
    ``score_style`` was given, so that contract keeps its own renderer.
    """
    cfg = plot_config if isinstance(plot_config, dict) else {}
    if str(plot_type or "").strip().casefold() not in SCORE_STYLE_PLOT_TYPES:
        return ""
    explicit = normalize_score_style(cfg.get("score_style"))
    if explicit:
        return explicit
    if cfg.get("publication_style"):
        return ""
    return DEFAULT_SCORE_STYLE


def resolve_volcano_thresholds(plot_config: dict[str, Any] | None) -> dict[str, float]:
    """火山图阈值：优先 plot_config，否则用 mixOmics 默认。"""
    cfg = plot_config or {}
    thr_in = cfg.get("thresholds") if isinstance(cfg.get("thresholds"), dict) else {}
    out: dict[str, float] = {}
    if isinstance(thr_in, dict):
        for key in ("p", "log2fc", "padj"):
            val = thr_in.get(key)
            if isinstance(val, (int, float)):
                out[key] = float(val)
    if "p" not in out and "padj" not in out:
        out["p"] = DEFAULT_VOLCANO_THRESHOLDS["p"]
    if "log2fc" not in out:
        out["log2fc"] = DEFAULT_VOLCANO_THRESHOLDS["log2fc"]
    return out


def sanitize_volcano_plot_patch(patch: dict[str, Any] | None) -> dict[str, Any]:
    """火山图 patch：禁止 metadata color_by；保留 thresholds。"""
    out = dict(patch or {})
    for key in ("color_by", "color_type", "cluster", "palette", "color_channel", "facet", "size_by"):
        out.pop(key, None)
    colors = out.get("colors")
    if isinstance(colors, dict):
        if "significant" in colors and "upregulated" not in colors:
            colors["upregulated"] = colors["significant"]
        if "significant" in colors and "downregulated" not in colors:
            colors.setdefault("downregulated", DEFAULT_COLORS["downregulated"])
    if out.get("thresholds") is None:
        out.pop("thresholds", None)
    return out


def plot_config_path_for_png(png_path: str) -> str:
    from pathlib import Path

    p = Path(png_path)
    return str(p.with_name(f"{p.stem}.plot_config.json"))


def echarts_config_path_for_png(png_path: str) -> str:
    from pathlib import Path

    p = Path(png_path)
    return str(p.with_name(f"{p.stem}.echarts.json"))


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


def normalize_plot_config(
    raw: dict[str, Any] | None,
    *,
    plot_type: str,
    color_keys: list[str] | None = None,
) -> dict[str, Any]:
    """合并默认值与用户/Agent 提供的 plot_config。"""
    color_keys = color_keys or []
    if plot_type == "vip_bar":
        vip_display_top_n(raw)
    palette_in = (raw or {}).get("palette") if isinstance(raw, dict) else None
    palette: dict[str, str] = {}
    if isinstance(palette_in, dict):
        for key, val in palette_in.items():
            color = _valid_color(val)
            if color:
                palette[str(key)] = color

    for key in color_keys:
        if _looks_like_qc(key):
            # QC/Blank 角色优先固定中性色，避免与生物等级共用色序。
            palette.setdefault(str(key), QC_NEUTRAL_COLOR)
        else:
            # 默认色由标签稳定决定，保证同一语义组在不同图/不同行序下同色。
            palette.setdefault(str(key), semantic_color_map([str(key)])[str(key)])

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
        font_size.update(title=14, axis=11, legend=10, label=9)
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
    comp_in = (raw or {}).get("components") if isinstance(raw, dict) else None
    if isinstance(comp_in, (list, tuple)) and len(comp_in) >= 2:
        try:
            components = [int(comp_in[0]), int(comp_in[1])]
        except (TypeError, ValueError):
            pass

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
        for key in ("x_min", "x_max", "y_min", "y_max"):
            value = axes_in.get(key)
            if value is None or value == "":
                axes[key] = None
            elif isinstance(value, (int, float)):
                axes[key] = float(value)
    for lo, hi in (("x_min", "x_max"), ("y_min", "y_max")):
        if axes[lo] is not None and axes[hi] is not None and axes[lo] >= axes[hi]:
            axes[lo] = None
            axes[hi] = None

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

    color_by = "Group"
    if isinstance(raw, dict) and isinstance(raw.get("color_by"), str) and raw["color_by"].strip():
        color_by = raw["color_by"].strip()

    color_type = "nominal"
    if isinstance(raw, dict) and raw.get("color_type") in {"nominal", "quantitative"}:
        color_type = raw["color_type"]

    cluster = None
    if isinstance(raw, dict) and isinstance(raw.get("cluster"), dict):
        method = str(raw["cluster"].get("method") or "").lower()
        if method in {"kmeans", "k-means", "cluster"}:
            n_val = raw["cluster"].get("n", raw["cluster"].get("k", 3))
            try:
                n_clusters = max(2, min(12, int(n_val)))
            except (TypeError, ValueError):
                n_clusters = 3
            cluster = {"method": "kmeans", "n": n_clusters}
            color_by = "Cluster"
            color_type = "nominal"

    thresholds = None
    if isinstance(raw, dict) and isinstance(raw.get("thresholds"), dict):
        thr: dict[str, float] = {}
        for key in ("p", "log2fc", "padj"):
            val = raw["thresholds"].get(key)
            if isinstance(val, (int, float)):
                thr[key] = float(val)
        thresholds = thr or None

    if plot_type == "volcano":
        thresholds = resolve_volcano_thresholds({"thresholds": thresholds})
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
        "components": components,
        "show_sample_labels": show_labels,
        "axes": axes,
        "legend": legend,
        "marks": marks,
        "histogram": histogram,
        "color_by": color_by,
        "color_type": color_type,
        "cluster": cluster,
        "thresholds": thresholds,
        "color_channel": color_channel,
        "ellipse": None,
        "show_grid": None,
        "size_by": None,
    }
    if isinstance(raw, dict) and "ellipse" in raw:
        if isinstance(raw["ellipse"], dict):
            config["ellipse"] = {"show": bool(raw["ellipse"].get("show", True))}
        elif raw["ellipse"] is not None:
            config["ellipse"] = bool(raw["ellipse"])
    if isinstance(raw, dict) and "show_grid" in raw:
        config["show_grid"] = bool(raw["show_grid"])
    if isinstance(raw, dict) and isinstance(raw.get("size_by"), str):
        config["size_by"] = raw["size_by"].strip()
    if plot_type in SCORE_STYLE_PLOT_TYPES:
        explicit_style = normalize_score_style((raw or {}).get("score_style") if isinstance(raw, dict) else None)
        if explicit_style:
            config["score_style"] = explicit_style
            config["score_style_source"] = "explicit"
        elif isinstance(raw, dict) and raw.get("publication_style"):
            # The publication audit panel is only used when it was asked for.
            config["score_style"] = ""
            config["score_style_source"] = "publication_style"
        else:
            config["score_style"] = DEFAULT_SCORE_STYLE
            config["score_style_source"] = "default"
    for key in (
        "field_mapping", "transforms", "statistical_method", "output_file", "evidence_refs",
        "source_artifact", "source_file", "sort_by", "sort_order", "limit",
        "publication_style", "score_region", "legend_title", "group_labels", "sample_label_mode",
        "show_group_summary", "score_aspect", "model_metrics", "model_metric_sources",
        "pca_sample_scope",
        "annotation_scope", "row_label", "display_top_n", "page_size",
        "selection", "transform", "row_scale", "sample_group_bar", "group_samples",
        "cluster_rows", "cluster_columns", "cluster_method", "auto_page",
    ):
        if isinstance(raw, dict) and key in raw:
            config[key] = deepcopy(raw[key])
    return config


def merge_plot_config(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key in ("publication_style", "legend_title", "group_labels", "sample_label_mode", "show_group_summary", "score_aspect", "pca_sample_scope",
                "annotation_scope", "row_label", "display_top_n", "page_size",
                "selection", "transform", "row_scale", "sample_group_bar", "group_samples",
                "cluster_rows", "cluster_columns", "cluster_method", "auto_page"):
        if key in patch:
            merged[key] = deepcopy(patch[key])
    # A style edit is explicit and therefore outranks the saved/default style;
    # any other edit (e.g. a title change) keeps the current style untouched.
    requested_style = normalize_score_style(patch.get("score_style"))
    if requested_style:
        merged["score_style"] = requested_style
        merged["score_style_source"] = "explicit"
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
    if isinstance(patch.get("components"), (list, tuple)) and len(patch["components"]) >= 2:
        merged["components"] = [int(patch["components"][0]), int(patch["components"][1])]
    if "show_sample_labels" in patch:
        merged["show_sample_labels"] = bool(patch["show_sample_labels"])
    if patch.get("title_align") in {"left", "center", "right"}:
        merged["title_align"] = patch["title_align"]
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
                n_val = patch["cluster"].get("n", patch["cluster"].get("k", 3))
                try:
                    n_clusters = max(2, min(12, int(n_val)))
                except (TypeError, ValueError):
                    n_clusters = 3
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

_DIFF_SKIP_KEYS = frozenset({"source_rel", "instruction", "updated_at", "created_at"})


def diff_plot_config(
    before: dict | None,
    after: dict | None,
) -> dict:
    """比较两份 plot_config，返回 changed / added / removed。"""
    before = before if isinstance(before, dict) else {}
    after = after if isinstance(after, dict) else {}
    keys = sorted(set(before) | set(after))
    changed = {}
    added = {}
    removed = {}
    for key in keys:
        if key in _DIFF_SKIP_KEYS:
            continue
        if key not in before:
            added[key] = after.get(key)
            continue
        if key not in after:
            removed[key] = before.get(key)
            continue
        bv, av = before.get(key), after.get(key)
        if bv == av:
            continue
        if isinstance(bv, dict) and isinstance(av, dict):
            nested = {}
            for nk in sorted(set(bv) | set(av)):
                if bv.get(nk) != av.get(nk):
                    nested[nk] = {"from": bv.get(nk), "to": av.get(nk)}
            if nested:
                changed[key] = nested
        else:
            changed[key] = {"from": bv, "to": av}
    return {
        "changed": changed,
        "added": added,
        "removed": removed,
        "summary": _format_config_diff_summary(changed, added, removed),
    }


def _format_config_diff_summary(changed, added, removed) -> str:
    parts = []
    for key, val in changed.items():
        if isinstance(val, dict) and "from" in val and "to" in val:
            parts.append(f"{key}: {val['from']!r} → {val['to']!r}")
        elif isinstance(val, dict):
            for nk, nv in val.items():
                if isinstance(nv, dict) and "from" in nv:
                    parts.append(f"{key}.{nk}: {nv['from']!r} → {nv['to']!r}")
                else:
                    parts.append(f"{key}.{nk}")
        else:
            parts.append(str(key))
    for key in added:
        parts.append(f"+{key}")
    for key in removed:
        parts.append(f"-{key}")
    return "；".join(parts) if parts else "无字段变化"
