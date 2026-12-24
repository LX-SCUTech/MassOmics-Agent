"""Readable VIP heatmap presentation; no selection, scaling or ordering changes."""

from __future__ import annotations


def vip_heatmap_display(config=None):
    result = dict(config or {})
    fonts = result.get("font_size") if isinstance(result.get("font_size"), dict) else {}
    result.update(
        heatmap_presentation="vip_publication",
        sample_group_bar=False,
        group_annotation="sample_labels_only",
        show_group_legend=False,
        color_sample_labels=False,
        font_size={**fonts, **{key: max(minimum, float(fonts.get(key) or minimum))
                              for key, minimum in {"title": 14, "axis": 11, "legend": 11, "label": 11}.items()}},
    )
    return result
