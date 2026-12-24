"""区分外观修改和统计阈值修改。Agent C 不重算 VIP 或 P 值。"""
from __future__ import annotations

from typing import Any

STYLE_KEYS = {
    "colors",
    "palette",
    "font_size",
    "legend",
    "title",
    "title_align",
    "figure_size",
    "marks", "axes", "reference_lines", "vip_threshold",
    "cmap", "score_style", "score_region", "sample_label_mode", "show_group_summary",
    "show_sample_labels", "heatmap_presentation", "display_top_n", "cluster_columns",
    "sample_group_bar", "show_group_legend", "color_sample_labels", "network_layout", "hide_isolates",
}
ANALYSIS_KEYS = {"thresholds", "log2fc_threshold", "padj_threshold", "pvalue_threshold"}
def classify_plot_patch(patch: dict[str, Any] | None) -> dict[str, Any]:
    """Style edits do not recompute. Threshold edits are marked, but still do not recompute statistics."""
    style: dict[str, Any] = {}
    analysis: dict[str, Any] = {}
    for key, value in (patch or {}).items():
        if key in STYLE_KEYS or str(key).endswith("_color"):
            style[key] = value
        elif key in ANALYSIS_KEYS:
            analysis[key] = value
    if analysis:
        kind = "analysis"
    elif style:
        kind = "style"
    else:
        kind = "other"
    return {"kind": kind, "recompute": False, "style": style, "analysis": analysis}
