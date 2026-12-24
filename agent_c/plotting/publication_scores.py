"""Publication score panels and vector exports using shared score geometry."""

from __future__ import annotations

import json
import re
from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Polygon
from matplotlib.transforms import Bbox

from agent_c.plotting import plot_language as pl
from agent_c.plotting.plot_theme import score_axis_limits, score_region_config, semantic_color_map
from agent_c.plotting.paper_plot_helpers import is_qc_label
from agent_c.plotting.score_regions import score_regions

# Display order and exact labels for the model-quality metrics block. Nothing is
# inferred: a metric is shown only when the caller supplied a finite number.
_MODEL_METRIC_ORDER = ("R2X", "R2Y", "Q2", "RMSEE", "pR2Y", "pQ2")


def normalize_model_metrics(raw):
    """Return only finite, recognized metrics actually supplied by the caller."""
    if not isinstance(raw, dict):
        return {}
    lookup = {}
    for key, value in raw.items():
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if np.isfinite(number):
            lookup[str(key).strip().casefold()] = number
    return {label: lookup[label.casefold()] for label in _MODEL_METRIC_ORDER if label.casefold() in lookup}


def metrics_outside_title(metrics, title):
    """Keep requested title text and print each remaining metric only once."""
    return {key: value for key, value in metrics.items()
            if not re.search(rf"\b{key}\s*=", str(title or ""), flags=re.I)}


def format_model_metrics(metrics):
    return "  ".join(
        f"{label}=" + (f"{value:.3g}" if label.startswith("p") else f"{value:.3f}")
        for label, value in metrics.items()
    )


def _place_labels(ax, xy, labels, colors, fontsize, obstacle_xy=None, radii=None):
    """Plan all labels before drawing; retry orderings when a crowded anchor is blocked."""
    from agent_c.quality_gates.collision_detection import segment_intersects_rect

    ax.figure.canvas.draw()
    renderer = ax.figure.canvas.get_renderer()
    scale = ax.figure.dpi / 72
    anchors = ax.transData.transform(xy)
    obstacles = ax.transData.transform(xy if obstacle_xy is None else obstacle_xy)
    point_boxes = np.asarray([
        Bbox.from_bounds(x - 6 * scale, y - 6 * scale, 12 * scale, 12 * scale).extents
        for x, y in obstacles
    ]).reshape(-1, 4)
    base_strokes = []
    for line in ax.lines:
        vertices = line.get_transform().transform(line.get_xydata())
        base_strokes.extend((tuple(a), tuple(b)) for a, b in zip(vertices[:-1], vertices[1:]))
    for patch in ax.patches:
        if patch.get_edgecolor()[-1] and patch.get_linewidth():
            vertices = patch.get_transform().transform(patch.get_path().vertices)
            base_strokes.extend((tuple(a), tuple(b)) for a, b in zip(vertices[:-1], vertices[1:]))
    texts, sizes = [], []
    for point, label, color in zip(xy, labels, colors):
        text = ax.text(*point, label, ha="center", va="center", fontsize=fontsize, color=color, zorder=5)
        box = text.get_window_extent(renderer)
        # Multiline group summaries have separate PDF text spans whose font
        # extents exceed Agg's tight glyph box. Reserve those line extents so
        # a contour cannot cross the second line (the actual group count).
        height_margin = 2.1 if "\n" in label else 1.40
        sizes.append(np.array([box.width * 1.12 + 2 * scale, box.height * height_margin + 2 * scale]))
        texts.append(text)
    offsets = [
        np.array([r * np.cos(a), r * np.sin(a)])
        for r in (radii or (12, 16, 21, 27, 34, 42, 52, 64, 78))
        for a in np.linspace(0, 2 * np.pi, 128 if any("\n" in label for label in labels) else 32, endpoint=False)
    ]
    density = (np.linalg.norm(anchors[:, None, :] - anchors[None, :, :], axis=2) < 25 * scale).sum(axis=1)
    orders = [
        sorted(range(len(labels)), key=lambda i: (-density[i], i)),
        sorted(range(len(labels)), key=lambda i: (-density[i], -i)),
        list(range(len(labels))),
        list(reversed(range(len(labels)))),
    ]
    winner, winner_cost = None, float("inf")
    for order in orders:
        # Cache geometry once per placement, rather than rebuilding every box
        # and checking every contour segment for each candidate label.
        boxes = np.empty((len(point_boxes) + len(labels), 4))
        boxes[:len(point_boxes)] = point_boxes
        strokes = np.empty((len(base_strokes) + len(labels), 2, 2))
        strokes[:len(base_strokes)] = np.asarray(base_strokes).reshape(-1, 2, 2)
        stroke_bounds = np.empty((len(strokes), 4))
        stroke_bounds[:len(base_strokes), :2] = strokes[:len(base_strokes)].min(axis=1)
        stroke_bounds[:len(base_strokes), 2:] = strokes[:len(base_strokes)].max(axis=1)
        placements = {}
        for index in order:
            n_placed = len(placements)
            occupied = boxes[len(point_boxes):len(point_boxes) + n_placed]
            all_boxes = boxes[:len(point_boxes) + n_placed]
            n_strokes = len(base_strokes) + n_placed
            bounds = stroke_bounds[:n_strokes]
            anchor, size = anchors[index], sizes[index]
            best = None
            for offset in offsets:
                center = anchor + offset * scale
                lo, hi = center - size / 2, center + size / 2
                box = Bbox.from_extents(*lo, *hi)
                delta = center - anchor
                edge = center - delta * min(size / 2 / np.maximum(np.abs(delta), 1e-9))
                direction = delta / max(np.linalg.norm(delta), 1e-9)
                line = (tuple(anchor + direction * 4 * scale), tuple(edge - direction * 3 * scale))
                # Bbox.overlaps includes boundary contact. Keep that rule and
                # use broad-phase bounds only to exclude impossible crossings;
                # every remaining crossing uses the original exact predicate.
                overlap = np.count_nonzero(
                    (all_boxes[:, 0] <= hi[0]) & (all_boxes[:, 2] >= lo[0])
                    & (all_boxes[:, 1] <= hi[1]) & (all_boxes[:, 3] >= lo[1])
                )
                line_lo = np.minimum(*line)
                line_hi = np.maximum(*line)
                text_candidates = (
                    (occupied[:, 0] <= line_hi[0]) & (occupied[:, 2] >= line_lo[0])
                    & (occupied[:, 1] <= line_hi[1]) & (occupied[:, 3] >= line_lo[1])
                )
                crossed_text = sum(segment_intersects_rect(line, rect) for rect in occupied[text_candidates])
                stroke_candidates = (
                    (bounds[:, 0] <= hi[0]) & (bounds[:, 2] >= lo[0])
                    & (bounds[:, 1] <= hi[1]) & (bounds[:, 3] >= lo[1])
                ) | ~np.isfinite(bounds).all(axis=1)
                crossed_stroke = sum(
                    segment_intersects_rect(segment, (box.x0, box.y0, box.x1, box.y1))
                    for segment in strokes[:n_strokes][stroke_candidates]
                )
                outside = not ax.bbox.contains(*lo) or not ax.bbox.contains(*hi)
                cost = (
                    overlap * 1e10 + crossed_text * 1e9 + crossed_stroke * 1e8 + outside * 1e11 + float(offset @ offset)
                )
                if best is None or cost < best[0]:
                    best = (cost, center, box, line, offset)
            placements[index] = best
            boxes[len(point_boxes) + n_placed] = best[2].extents
            strokes[n_strokes] = best[3]
            stroke_bounds[n_strokes, :2] = strokes[n_strokes].min(axis=0)
            stroke_bounds[n_strokes, 2:] = strokes[n_strokes].max(axis=0)
        total = sum(p[0] for p in placements.values())
        if total < winner_cost:
            winner, winner_cost = placements, total
        if total < 1e7:
            break
    audit = []
    for index, (point, label, color, text) in enumerate(zip(xy, labels, colors, texts)):
        cost, center, box, line, offset = winner[index]
        text.set_position(ax.transData.inverted().transform(center))
        segment = ax.transData.inverted().transform(np.asarray(line))
        ax.plot(*segment.T, color=color, linewidth=0.45, alpha=0.65, zorder=2)
        audit.append(
            {
                "sample": label,
                "source_index": index,
                "anchor": point.tolist(),
                "offset_points": offset.tolist(),
                "label_position": list(text.get_position()),
                "leader_line": True,
                "leader_endpoints": segment.tolist(),
                "placement_cost": float(cost),
            }
        )
    return audit


def _place_group_summaries(ax, xy, groups, palette, fontsize, display_names):
    """Place compact group labels at real group centroids for dense overview panels."""
    labels, centers, texts, colors = [], [], [], []
    for group in dict.fromkeys(groups):
        mask = np.asarray(groups) == group
        center = np.mean(xy[mask], axis=0)
        label = f"{display_names.get(group, group)}\nn={int(mask.sum())}"
        labels.append({"group": group, "n": int(mask.sum()), "center": center.tolist()})
        centers.append(center)
        texts.append(label)
        colors.append(palette[group])
    placed = _place_labels(ax, np.asarray(centers), texts, colors, fontsize, obstacle_xy=xy,
                           radii=(12, 16, 21, 27, 34, 42, 52, 64, 78, 96, 116, 140, 168, 200))
    for record, placement in zip(labels, placed):
        record.update(placement)
    return labels


def _resolve_label_mode(ax, samples, fontsize, config):
    """Budget automatic labels by their rendered area, without removing score points."""
    requested = config.get("sample_label_mode")
    if requested is None:
        requested = "all" if config.get("show_sample_labels", True) else "none"
    if requested not in {"auto", "all", "none", "group_summary"}:
        raise ValueError("sample_label_mode must be auto, all, none, or group_summary")
    audit = {"requested": requested, "resolved": requested, "reason": "explicit_or_legacy_choice"}
    if requested == "auto":
        ax.figure.canvas.draw()
        renderer = ax.figure.canvas.get_renderer()
        scale = ax.figure.dpi / 72
        area = 0.0
        for sample in samples:
            text = ax.text(0, 0, sample, fontsize=fontsize)
            box = text.get_window_extent(renderer)
            area += (box.width * 1.12 + 2 * scale) * (box.height * 1.40 + 2 * scale)
            text.remove()
        coverage = area / max(ax.bbox.width * ax.bbox.height, 1)
        # This is a presentation space budget, independent of inferential/QA thresholds.
        dense = len(samples) > 32 or coverage > 0.12
        audit.update(resolved="group_summary" if dense else "all",
                     reason="dense_sample_labels" if dense else "labels_fit_display_budget",
                     protected_label_area_fraction=float(coverage),
                     display_area_budget=0.12, display_sample_budget=32)
    return audit


def draw_score_panel(ax, scores, groups, sample_names, axis_names, config, *, geometry=None):
    values = np.asarray(scores, dtype=float)
    from agent_c.plotting.plot_renderer import score_component_indices

    indices = score_component_indices(values, config)
    components = [index + 1 for index in indices]
    xy = values[:, indices]
    groups = [str(g) for g in groups]
    samples = [str(s).replace(".mzML", "").replace(".mzml", "") for s in sample_names]
    if len(samples) != len(xy):
        raise ValueError("Score sample labels do not match score rows")
    region_cfg = score_region_config(config)
    if geometry is None:
        regions, audit = score_regions(xy, groups, region_cfg)
    else:
        regions, source_audit, components = geometry
        audit = dict(source_audit)
    palette = semantic_color_map(groups, palette=config.get("palette"), roles=config.get("_score_roles"))
    ordered = list(dict.fromkeys(groups))
    display_names = config.get("group_labels") or {}
    fs = config.get("font_size") or {}
    extent = np.vstack([xy] + [np.asarray(r["vertices"]) for r in regions])
    lo, hi = extent.min(axis=0), extent.max(axis=0)
    span = np.maximum(hi - lo, 1.0)
    axes = config.get("axes") or {}
    for i, (axis, margin, set_limits) in enumerate((("x", .08, ax.set_xlim), ("y", .12, ax.set_ylim))):
        automatic = (lo[i] - margin * span[i], hi[i] + margin * span[i])
        set_limits(*score_axis_limits(axes, axis, automatic))
    aspect = config.get("score_aspect", "equal")
    if aspect == "equal":
        ax.set_aspect("equal", adjustable="box")
    else:
        ratio = float(aspect)
        if not np.isfinite(ratio) or ratio <= 0:
            raise ValueError("score_aspect must be equal or a positive width/height ratio")
        ax.set_aspect("auto")
        ax.set_box_aspect(1 / ratio)
    ax.figure.canvas.draw()
    for region in regions:
        vertices = np.asarray(region["vertices"])
        group = region["group"]
        method = region["method"]
        if group is None:
            ax.plot(*vertices.T, color="#9BA3AA", linewidth=0.8, zorder=0)
        elif method in {"hull", "ellipse_t"}:
            # Ellipse fill stays intentionally minimal; the outline carries the shape.
            fill_alpha = 0.10 if method == "ellipse_t" else 0.12
            ax.add_patch(
                Polygon(vertices, facecolor=palette[group], alpha=fill_alpha, edgecolor="none", zorder=1)
            )
            ax.plot(*vertices.T, color=palette[group], linewidth=0.7, alpha=0.7, zorder=1)
        elif len(vertices) >= 2:
            ax.plot(*vertices.T, color=palette[group], linewidth=0.7, alpha=0.7, zorder=1)
    padding = float(region_cfg.get("padding_points", 0))
    if not np.isfinite(padding) or padding < 0 or padding > 12:
        raise ValueError("Descriptive group-region padding must be 0–12 points")
    if padding and region_cfg.get("groups") == "hull":
        from scipy.spatial import ConvexHull

        angle = np.linspace(0, 2 * np.pi, 33)[:-1]
        offsets = np.column_stack([np.cos(angle), np.sin(angle)]) * padding * ax.figure.dpi / 72
        for group in ordered:
            group_points = xy[np.asarray(groups) == group]
            screen_points = ax.transData.transform(group_points)
            expanded = (screen_points[:, None, :] + offsets).reshape(-1, 2)
            boundary = ax.transData.inverted().transform(expanded[ConvexHull(expanded).vertices])
            ax.add_patch(
                Polygon(
                    boundary, facecolor=palette[group], edgecolor=palette[group], linewidth=0.7, alpha=0.16, zorder=1
                )
            )
        audit["display_padding_points"] = padding
        audit["display_padding_note"] = "Visual padding around observed ranges; no probability or confidence meaning"
    marks = config.get("marks") or {}
    symbols = ["o", "s", "^", "D", "v", "P", "X"]
    for i, group in enumerate(ordered):
        mask = np.asarray(groups) == group
        is_qc = is_qc_label(group, config.get("_score_roles"))
        label = display_names.get(group, group)
        ax.scatter(
            *xy[mask].T,
            s=marks.get("size", 34),
            c=palette[group],
            marker="P" if is_qc else symbols[i % len(symbols)],
            edgecolors="white",
            linewidths=0.45,
            alpha=marks.get("opacity", 0.95),
            label=label,
            zorder=3,
        )
    if config.get("show_zero_axes", True):
        ax.axhline(0, color="#C3C7CA", lw=0.65, zorder=0)
        ax.axvline(0, color="#C3C7CA", lw=0.65, zorder=0)
    language = pl.language_of(config)
    ax.set_xlabel(pl.axis_text(axis_names[indices[0]], language), fontsize=fs.get("axis", 10))
    ax.set_ylabel(pl.axis_text(axis_names[indices[1]], language), fontsize=fs.get("axis", 10))
    title = config.get("title", "")
    if title and config.get("plot_type"):
        title = pl.title_for(config["plot_type"], title, language)
    ax.set_title(title, loc="left", fontsize=fs.get("title", 12), fontweight="bold", pad=10)
    ax.tick_params(labelsize=fs.get("axis", 9), width=0.6, length=3)
    for spine in ax.spines.values():
        spine.set_linewidth(0.65)
        spine.set_color("#596169")
    ax.grid(False)
    if (config.get("legend") or {}).get("show", True):
        legend_title = config.get("legend_title", "Group")
        if language == "zh":
            legend_title = {"Analysis group": "分析分组", "Original group": "原始分组"}.get(legend_title, legend_title)
        else:
            legend_title = {"分析分组": "Analysis group", "原始分组": "Original group", "组别": "Group"}.get(
                legend_title, legend_title)
        ax.legend(
            title=pl.legend_text(legend_title, language),
            loc="upper left",
            bbox_to_anchor=(1.01, 1.02),
            frameon=False,
            fontsize=fs.get("legend", 9),
            title_fontsize=fs.get("legend", 9),
            handletextpad=0.4,
            borderaxespad=0,
            labelspacing=0.6,
        )
    label_audit = []
    group_summary_audit = []
    label_mode = _resolve_label_mode(ax, samples, fs.get("label", 8), config)
    if config.get("show_group_summary", label_mode["resolved"] == "group_summary"):
        group_summary_audit = _place_group_summaries(
            ax, xy, groups, palette, fs.get("label", 8), display_names
        )
    if label_mode["resolved"] == "all":
        label_audit = _place_labels(ax, xy, samples, [palette[g] for g in groups], fs.get("label", 8))
    audit.update(
        samples=samples,
        coordinates=xy.tolist(),
        components=components,
        groups_per_sample=groups,
        label_positions=label_audit,
        group_summaries=group_summary_audit,
        sample_label_mode=label_mode,
        score_aspect=aspect,
        score_region={
            "global": region_cfg.get("global", "none"),
            "groups": region_cfg.get("groups", "none"),
            "level": audit["level"],
        },
        regions=[{"group": r["group"], "method": r["method"], "vertices": r["vertices"]} for r in regions],
        limits={"x": list(ax.get_xlim()), "y": list(ax.get_ylim())},
        note="Observed scores unchanged; regions are descriptive, not significance tests.",
    )
    return audit


def _region_notes(audit, zh):
    notes = []
    drawn = audit["regions"]
    if not any(r["method"] in {"covariance", "ellipse_t"} for r in drawn):
        return notes
    percent = 100 * audit["level"]
    if any(r["method"] == "covariance" for r in drawn):
        notes.append(f"{percent:g}% 高斯得分轮廓（描述性）" if zh
                     else f"{percent:g}% Gaussian score contour (descriptive)")
    count = sum(r["method"] == "ellipse_t" for r in drawn)
    if count:
        total = len(audit["groups"])
        if count < total:
            notes.append(f"{percent:g}% 二元 t 分布组椭圆（描述性，仅 {count}/{total} 组）" if zh
                         else f"{percent:g}% bivariate-t ellipses (descriptive, {count} of {total} groups)")
        else:
            notes.append(f"{percent:g}% 二元 t 分布组椭圆（描述性）" if zh
                         else f"{percent:g}% bivariate-t group ellipse (R ggplot2::stat_ellipse, descriptive)")
    return notes


def render_publication_scores(*, scores, groups, sample_names, axis_names, plot_config, output_path,
                              geometry=None, write_svg=True):
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    zh = pl.language_of(plot_config) == "zh"
    metrics = normalize_model_metrics(plot_config.get("model_metrics"))
    remaining = metrics_outside_title(metrics, plot_config.get("title"))
    metric_line = (("模型指标：" if zh else "Model metrics: ") + format_model_metrics(remaining)) if remaining else None
    # Reserve a clear band below the axes so the metrics and notes are never clipped.
    bottom = (0.34 if metric_line else 0.26) if zh else (0.30 if metric_line else 0.18)
    from agent_c.plotting.plot_fonts import configure_matplotlib_cjk
    from fontTools.ttLib import TTFont
    from matplotlib import font_manager

    labels = (plot_config.get("title"), plot_config.get("legend_title"), plot_config.get("group_labels"))
    needs_cjk = zh or any(pl.has_cjk(label) for seq in (groups, sample_names, axis_names, labels) for label in seq)
    family = configure_matplotlib_cjk() if needs_cjk else "DejaVu Sans"
    font_path = font_manager.findfont(font_manager.FontProperties(family=family))
    with TTFont(font_path, fontNumber=0, lazy=True) as font:
        pdf_fonttype = 3 if "CFF " in font or "CFF2" in font else 42
    with mpl.rc_context({"font.family": family, "svg.fonttype": "none", "pdf.fonttype": pdf_fonttype}):
        fig, ax = plt.subplots(figsize=plot_config.get("figure_size", [7.1, 5.0]))
        try:
            fig.subplots_adjust(left=0.11, right=0.78, bottom=bottom, top=0.89)
            audit = draw_score_panel(ax, scores, groups, sample_names, axis_names, plot_config, geometry=geometry)
            footer_notes = _region_notes(audit, zh)
            note_y = 0.045
            for note in footer_notes:
                fig.text(0.11, note_y, note, fontsize=8, color="#56616A", va="bottom", ha="left")
                note_y += 0.045
            if metric_line:
                fig.text(0.11, 0.16, metric_line, fontsize=8, color="#56616A", va="bottom", ha="left")
            audit["model_metrics"] = metrics
            audit["model_metrics_text"] = metric_line
            audit["footer_notes"] = footer_notes
            from agent_c.plotting.journal_export import export_matplotlib_figure

            report = export_matplotlib_figure(fig, out, bbox_inches=None, copy_svg=True, write_svg=write_svg)
            outputs = {"png": str(out), "svg": report["preview_svg"], "pdf": report["pdf"]}
            audit["outputs"] = outputs
            out.with_suffix(".render_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2))
        finally:
            plt.close(fig)
    return out
