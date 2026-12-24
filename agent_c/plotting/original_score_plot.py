"""Descriptive PCA and PLS-DA panels on the observed scores and group IDs."""

from __future__ import annotations

import numpy as np
import pandas as pd

from agent_c.plotting import plot_language as pl
from agent_c.plotting.plot_theme import (
    COMPACT_FONT_SIZES, SCORE_STYLE_ORIGINAL, SCORE_STYLE_PLOT_TYPES, overlay_plot_defaults,
    score_display_options,
)


def original_score_config(config, plot_type):
    """Apply the original presentation before generic defaults or a saved edit."""
    options = score_display_options(config or {})
    if plot_type not in SCORE_STYLE_PLOT_TYPES:
        raise ValueError("原版得分图仅支持 PCA 和 PLS-DA")
    if options.get("color_type") == "quantitative" or options.get("ungrouped"):
        raise ValueError("原版得分图需要真实分组和分类着色")
    language = pl.language_of(options)
    title = str(options.get("title_requested") or options.get("title") or "").strip()
    if not title or pl.generic_title(plot_type, title):
        title = ("PCA" if plot_type == "pca" else "PLS-DA") + " Scores Plot"
    cfg = overlay_plot_defaults({
        "score_region": {"global": "covariance", "groups": "hull", "level": .95, "padding_points": 5},
        "show_zero_axes": True, "legend_title": "Group", "score_aspect": 1.5,
        "font_size": COMPACT_FONT_SIZES, "figure_size": [7.1, 5.0],
        "marks": {"size": 34, "opacity": .95},
    }, options)
    cfg.update(publication_style=True, score_style=SCORE_STYLE_ORIGINAL, language=language,
               title=pl.title_for(plot_type, title, language))
    if "show_sample_labels" in cfg:
        cfg.setdefault("sample_label_mode", "all" if cfg["show_sample_labels"] else "none")
    else:
        cfg.setdefault("sample_label_mode", "group_summary")
    cfg["show_sample_labels"] = cfg["sample_label_mode"] == "all"
    # The panel resolves automatic density itself. An explicit summary switch wins.
    if cfg["sample_label_mode"] != "auto":
        cfg.setdefault("show_group_summary", cfg["sample_label_mode"] == "group_summary")
    return cfg


def original_axis_names(axis_names, ratios, plot_type, n_components):
    """The shared renderer supplies fractions. Leave missing percentages unlabelled."""
    labels = []
    for i in range(n_components):
        prefix = ("PC" if plot_type == "pca" else "LV") + str(i + 1)
        value = ratios[i] if ratios is not None and i < len(ratios) else None
        if value is not None and np.isfinite(value) and 0 <= value <= 1:
            labels.append(f"{prefix} ({'X ' if plot_type != 'pca' else ''}{float(value):.2%})")
        else:
            labels.append(str(axis_names[i]) if i < len(axis_names) and axis_names[i] else prefix)
    return labels


def render_original_score_png(*, scores, groups, sample_names, axis_names, plot_config,
                              output_path, plot_type, ratios=None, write_svg=True):
    from agent_c.plotting.plot_renderer import score_component_indices
    from agent_c.plotting.publication_scores import render_publication_scores

    config = original_score_config(plot_config, plot_type)
    if any(pd.isna(g) or str(g).strip().casefold() in {"", "unknown"} for g in groups):
        raise ValueError("原版得分图缺少可核实的分组")
    values = np.asarray(scores, dtype=float)
    indices = score_component_indices(values, config)
    labels = original_axis_names(axis_names, ratios, plot_type, values.shape[1])
    for key, index in zip(("x_title", "y_title"), indices):
        title = str((config.get("axes") or {}).get(key) or "").strip()
        if title:
            labels[index] = title
    return render_publication_scores(scores=values, groups=groups, sample_names=sample_names,
                                     axis_names=labels, plot_config=config, output_path=output_path,
                                     write_svg=write_svg)
