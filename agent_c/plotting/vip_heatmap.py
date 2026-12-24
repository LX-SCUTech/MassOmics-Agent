"""VIP 排名热图。只调整展示顺序，保留矩阵中的实际数值。"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.colors import to_rgb
from matplotlib.patches import Patch
import numpy as np

from . import plot_language as pl
from .heatmap_data import load_heatmap_frame
from .metadata_csv import align_metadata, load_metadata_frame, match_color_by_column
from .paper_plot_helpers import save_figure_png_svg
from .plot_edit_registry import resolve_plot_data_file
from .plot_fonts import cjk_fontproperties
from .plot_renderer import load_vip_display_frame
from .plot_theme import semantic_color_map


def _sample_groups(metadata_csv, samples):
    if metadata_csv is None:
        return []
    frame = load_metadata_frame(metadata_csv)
    column = match_color_by_column("Group", columns=list(frame.columns), fallback=False)
    if not column:
        return []
    labels = align_metadata(frame, samples)[column]
    if labels.isna().any() or labels.str.strip().str.casefold().eq("unknown").any():
        raise ValueError("VIP 热图的样本分组不完整")
    return labels.tolist()


def ranked_vip_data(data_dir, config, metadata_csv=None):
    """Return the displayed matrix, column tree and matching labels for all outputs."""
    from scipy.cluster.hierarchy import leaves_list, linkage

    root = Path(data_dir)
    if config.get("source_file") not in (None, "", "heatmap_top_vip_matrix.csv"):
        raise ValueError("VIP 排名布局需要本次 VIP 热图矩阵")
    if config.get("cluster_rows"):
        raise ValueError("VIP 排名布局保持特征排名，不能同时对行聚类")
    for name in ("heatmap_top_vip_matrix.csv", "vip_scores.csv"):
        source = resolve_plot_data_file(root, name)
        if source is None or source.name != name or source.is_symlink():
            raise ValueError(f"缺少可核实的 VIP 热图输入 {name}")
    frame = load_heatmap_frame(root, config)
    top = load_vip_display_frame(root, config)
    chosen = top["Feature"].tolist()
    present = [key for key in chosen if key in frame.index]
    if not present:
        raise ValueError("VIP 排名与热图矩阵没有可匹配的特征")
    frame = frame.loc[present]
    tree = None
    if config.get("cluster_columns", True) and len(frame.columns) > 1:
        tree = linkage(frame.to_numpy(dtype=float).T, method="average", metric="euclidean")
        frame = frame.iloc[:, leaves_list(tree)]
    samples = frame.columns.tolist()
    groups = _sample_groups(metadata_csv, samples)
    audit = dict(
        layout="vip_ranked_columns", feature_ids=present, samples=samples,
        n_features=len(present), n_samples=len(samples),
        selection="top VIP features present in the bound matrix",
        missing_from_matrix=[key for key in chosen if key not in frame.index],
        row_order="VIP descending", cluster_rows=False, cluster_columns=tree is not None,
        display_distance="euclidean" if tree is not None else None,
        display_linkage="average" if tree is not None else None,
        groups=list(dict.fromkeys(groups)), sample_groups=groups,
        source_sha256=frame.attrs["source_sha256"], scale=frame.attrs.get("value_label", "stored"),
        already_feature_autoscaled=None, rezscored=False,
    )
    return frame, tree, audit


def render_ranked_vip_heatmap(data_dir, plot_config, output_path, *, metadata_csv=None, expected_audit=None):
    from scipy.cluster.hierarchy import dendrogram

    frame, tree, audit = ranked_vip_data(data_dir, plot_config, metadata_csv)
    if expected_audit is not None and expected_audit != audit:
        raise ValueError("VIP 热图排序、分组或矩阵已变化，请重新预览")
    cfg = plot_config
    lang = pl.language_of(cfg)
    zh = lang == "zh"
    fs = cfg.get("font_size") or {}
    groups, labels = audit["groups"], audit["sample_groups"]
    palette = semantic_color_map(groups, palette=cfg.get("palette"), semantic_order=sorted(groups),
                                 colors=["#E64B35", "#4DBBD5", "#00A087", "#3C5488",
                                         "#F39B7F", "#8491B4", "#91D1C2", "#DC0000"])
    show_bar = bool(labels and cfg.get("sample_group_bar", True))
    show_legend = bool(labels and cfg.get("show_group_legend", True))
    rows, cols = frame.shape
    angle = 45
    font = cjk_fontproperties(size=fs.get("label", 8))
    legend_font = cjk_fontproperties(size=fs.get("legend", 8))
    label_pt = font.get_size_in_points()
    legend_pt = legend_font.get_size_in_points()
    # Measure in physical units. Labels keep their point sizes when the canvas grows.
    from matplotlib.backends.backend_agg import RendererAgg
    renderer = RendererAgg(1, 1, 144)

    def extent(text, prop=font):
        w, h, _ = renderer.get_text_width_height_descent(str(text), prop, False)
        return w / 144, max(h / 144, prop.get_size_in_points() / 72)

    lengths, heights = zip(*(extent(name) for name in frame.columns))
    sin, cos = np.sin(np.radians(angle)), np.cos(np.radians(angle))
    pitch = (max(heights) + 3 / 72) / sin
    width = max(2.7, cols * max(.28, pitch))
    height = max(1.35, rows * max(.28, (label_pt + 4) / 72))
    left = .16 + max(max(extent(name)[0] for name in frame.index),
                     max(lengths) * cos + max(heights) * sin)
    bottom = .60 + max(lengths) * sin + max(heights) * cos
    right = .55 + (4 * label_pt + 2 * fs.get("axis", 8)) / 72
    tree_h = .78 if tree is not None else 0
    bar_h = .14 if show_bar else 0
    legend_h = 0
    if show_legend:
        cell = max(extent(group, legend_font)[0] for group in groups) + 5 * legend_pt / 72
        width = max(width, cell)
        ncol = min(len(groups), max(1, int(width / cell)))
        legend_h = .15 + (1 + np.ceil(len(groups) / ncol)) * 1.65 * legend_pt / 72
    header = bar_h + tree_h + legend_h + .28 + fs.get("title", 12) * 1.6 / 72
    needed = (left + width + right, bottom + height + header)
    size = cfg.get("figure_size")
    if not size or cfg.get("figure_size_source") == "default":
        size = [max(a, b) for a, b in zip(size or needed, needed)]
    elif any(a < b for a, b in zip(size, needed)):
        import warnings
        warnings.warn("指定的 VIP 热图尺寸可能使文字拥挤，建议至少 %.2f × %.2f 英寸" % needed,
                      UserWarning, stacklevel=2)
    fig_w, fig_h = max(size[0], needed[0]), max(size[1], needed[1])
    width, height = fig_w - left - right, fig_h - bottom - header
    top = bottom + height
    fig = plt.figure(figsize=size, facecolor="white")
    out = Path(output_path)

    def box(x, y, w, h):
        return fig.add_axes([x / fig_w, y / fig_h, w / fig_w, h / fig_h])

    try:
        if audit["missing_from_matrix"]:
            title = f"VIP 排名中可匹配的 {rows} 个特征" if zh else f"{rows} matched VIP features"
        else:
            title = f"VIP 排名前 {rows} 的特征" if zh else f"Top {rows} VIP features"
        requested = str(cfg.get("title") or "").strip()
        if requested and not pl.generic_title("heatmap_vip", requested):
            title = requested
        fig.suptitle(pl.title_for("heatmap_vip", title, lang), y=1 - .08 / fig_h,
                     fontproperties=cjk_fontproperties(size=fs.get("title", 12), bold=True))
        ax = box(left, bottom, width, height)
        values = frame.to_numpy(dtype=float)
        limit = float(np.percentile(np.abs(values), 98)) or 1.
        im = ax.imshow(values, aspect="auto", interpolation="nearest",
                       cmap=cfg.get("cmap") or "RdBu_r", vmin=-limit, vmax=limit)
        ax.set_yticks(range(rows), frame.index, fontproperties=font)
        ax.set_xticks(range(cols), frame.columns, rotation=angle, ha="right", fontproperties=font)
        ax.tick_params(length=0, pad=2)
        for spine in ax.spines.values():
            spine.set_visible(False)
        if labels and cfg.get("color_sample_labels"):
            for tick, group in zip(ax.get_xticklabels(), labels, strict=True):
                tick.set_color(palette[group])
        if show_bar:
            bar = box(left, top + .03, width, .10)
            bar.imshow([[to_rgb(palette[g]) for g in labels]],
                       aspect="auto", interpolation="nearest")
            bar.axis("off")
        if tree is not None:
            tree_ax = box(left, top + bar_h + .04, width, tree_h)
            dendrogram(tree, ax=tree_ax, no_labels=True, color_threshold=0, above_threshold_color="#888888")
            tree_ax.axis("off")
        if show_legend:
            legend = box(left, top + bar_h + tree_h + .04, width, legend_h)
            legend.axis("off")
            legend.legend(handles=[Patch(facecolor=palette[g], label=g) for g in groups],
                          title=pl.text("group", lang), ncol=ncol, frameon=False,
                          loc="center", prop=legend_font)
        cbar = fig.colorbar(im, cax=box(left + width + .14, bottom, .22, height))
        cbar.ax.tick_params(labelsize=fs.get("label", 7))
        cbar.set_label(pl.text("stored_value", lang), fontproperties=cjk_fontproperties(size=fs.get("axis", 8)))
        if zh:
            note = "行按 VIP 降序排列，不聚类。"
            note += "列按欧氏距离和平均连接法聚类，仅用于展示。" if tree is not None else "列保持原顺序。"
            note += "\n保留矩阵原值，未重复标准化。颜色表示相对水平，不代表显著性。"
        else:
            note = "Rows follow VIP rank and are not clustered. "
            note += "Columns use Euclidean distance and average linkage for display." if tree is not None else "Columns retain input order."
            note += "\nValues are unchanged. Color shows relative level, not significance."
        fig.text(.02, .08 / fig_h, note, va="bottom", color="#555555", fontproperties=cjk_fontproperties(size=7.5))
        save_figure_png_svg(fig, out, dpi=300, bbox_inches="tight", write_pdf=True)
    finally:
        plt.close(fig)
    out.with_name("heatmap_top_vip_feature_ids.txt").write_text("\n".join(audit["feature_ids"]) + "\n", encoding="utf-8")
    out.with_suffix(".audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return out
