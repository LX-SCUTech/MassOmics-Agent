"""Prepare a single ranked matrix, then draw arbitrary pages with one shared scale."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from agent_c import heatmap_scope
from agent_c.heatmap_evidence import annotation_index, coverage, sample_design
from agent_c.plotting import plot_language as pl
from agent_c.results_inventory import table_delimiter
from agent_c.scientific_plot_data import ViewError, _apply_display
from src.table_contracts import table_sha256


class NoFigureData(ValueError):
    """The bound data are valid but cannot support the requested figure."""


def _read(table):
    digest = table_sha256(Path(table["path"]))
    if table.get("sha256") and table["sha256"] != digest:
        raise ValueError("Heatmap input changed since inventory")
    data = pd.read_csv(table["path"], sep=table_delimiter(table["path"]), dtype={"feature_id": str})
    for field, key in (("feature_namespace", "namespace"), ("contrast_id", "contrast_id")):
        if field in data and table.get(key) and not data[field].eq(table[key]).all():
            raise ValueError(f"Unbound heatmap {field}")
    return data, digest


def _matrix(inputs, stats, value):
    selected, abundance = inputs
    frame, selection_hash = _read(selected)
    if len(frame) != stats.get("n_selected", len(frame)):
        raise ValueError("Selection count disagrees with statistics")
    if frame.empty:
        raise NoFigureData("本次比较的显著特征表为空，无法绘制差异热图。")
    ranking = "padj" if stats.get("use_fdr") else "pvalue"
    frame[ranking] = pd.to_numeric(frame[ranking], errors="raise")
    if (not np.isfinite(frame[ranking]).all() or frame["feature_id"].isna().any()
            or frame["feature_id"].duplicated().any() or frame["feature_id"].str.strip().eq("").any()):
        raise ValueError("差异热图排序值无效或入选特征编号缺失、重复")
    ids = frame.sort_values([ranking, "feature_id"])["feature_id"]
    if value != "all":
        ids = ids.head(value)
    samples = stats["comparison_samples"]
    matrix, matrix_hash = _read(abundance)
    matrix = matrix.set_index("feature_id")
    if not matrix.index.is_unique:
        raise ValueError("丰度表中的特征编号重复，无法唯一对应热图行")
    for keys, axis, label in ((ids, matrix.index, "显著特征"), (samples, matrix.columns, "比较样本")):
        missing = [key for key in keys if key not in axis]
        if missing:
            raise ValueError("丰度表缺少" + label + "：" + ", ".join(map(str, missing[:10])))
    matrix = matrix.loc[ids, samples].astype(float)
    if (matrix.to_numpy() < 0).any():
        raise ValueError("差异热图要求线性丰度非负，不能对负值取 log1p")
    return matrix, dict(total_selected=len(frame), ranking=ranking, order="ascending, ties by feature_id",
                        source_sha256=[selection_hash, matrix_hash])


def _display(matrix, job, audit):
    lang = pl.language_of(job)
    transform = job.get("transform", "log1p")
    scale = job.get("row_scale", "none")
    natural = transform == "log1p"
    config = dict(transform="none" if natural else transform, row_scale=scale)
    try:
        values = _apply_display(np.log1p(matrix) if natural else matrix, config, audit)
    except ViewError as exc:
        raise ValueError(str(exc)) from exc
    low, high = float(values.to_numpy().min()), float(values.to_numpy().max())
    label = pl.text("linear_abundance", lang)
    steps = []
    if transform != "none":
        label = f"{transform}({label})"
        steps.append(transform)
    if scale == "zscore":
        bound = max(abs(low), abs(high)) or 1.0
        low, high = -bound, bound
        label = pl.text("row_zscore", lang) + " · " + label
        steps.append("zscore")
    elif low == high:
        high = low + max(abs(low) * .01, .01)
    audit.update(transform=transform, display_steps=steps, row_transform=" → ".join(steps) or "none",
                 color_scale=[low, high], colorbar_label=label, colormap="RdBu_r",
                 interpretation="within_feature_only" if scale == "zscore" else "abundance")
    return values


@dataclass
class Display:
    values: pd.DataFrame
    audit: dict
    pages: list
    page_rows: int

    def block(self, page):
        start = (page["page"] - 1) * self.page_rows
        return self.values.iloc[start:start + page["n_rows"]]

    def facts(self, page):
        keys = ("sample_ids", "sample_groups", "sample_roles", "display_steps", "colorbar_label",
                "color_scale", "colormap", "row_labels", "interpretation", "row_scale", "transform")
        return {**{key: self.audit[key] for key in keys}, **page}


def prepare(job, inputs, facts, page_rows, plan=None):
    stats = heatmap_scope.binding(inputs, facts)
    selected = inputs[0]
    limit = heatmap_scope.limit(job)
    matrix, audit = _matrix(inputs, stats, limit)
    size = heatmap_scope.counts(audit["total_selected"], limit, page_rows)
    if "display_scope" in job and any(job["display_scope"][k] != v for k, v in size.items()):
        raise ValueError("Heatmap scope changed since planning")
    audit.update(sample_design(stats, selected, facts, plan or {}))
    audit.update(features=min(page_rows, len(matrix)), collection_features=len(matrix), samples=len(matrix.columns),
                 row_labels="feature_id", contrast_id=selected.get("contrast_id"))
    values = _display(matrix, job, audit)
    annotations = annotation_index(facts, selected)
    pages = []
    lang = pl.language_of(job)
    low, high = audit["color_scale"]
    count = size["pages"]
    for i, start in enumerate(range(0, len(values), page_rows), 1):
        block = values.iloc[start:start + page_rows]
        title = job["title"]
        if count > 1:
            title = pl.page_title(title, page=i, total=count, rows=len(block), language=lang)
        elif len(block) < size["selected"]:
            title = pl.text("heatmap_top_n_title", lang, title=title, shown=len(block), total=size["selected"])
        pages.append(dict(page=i, feature_ids=block.index.tolist(), n_rows=len(block),
                          row_range=[start + 1, start + len(block)], title=title,
                          max_label_len=max(map(len, block.index)),
                          contrast=float(np.ptp(block.to_numpy(), axis=1).mean() / (high - low)),
                          annotation_coverage=coverage(block.index, annotations)))
    if count > 1:
        audit["page_count"] = count
    else:
        audit["page_facts"] = pages[0]
    return Display(values, audit, pages, page_rows)


def draw_page(job, values, path, page, audit, layout):
    import matplotlib.pyplot as plt
    from agent_c.plotting.paper_plot_helpers import save_figure_png_svg

    lang = pl.language_of(job)
    groups = audit["sample_groups"]
    roomy = layout == "roomy"
    width = max(9, len(values.columns) * (.62 if roomy else .46), page["max_label_len"] * .1 + 6)
    height = max(6, 3 + len(values) * (.34 if roomy else .27))
    fig = plt.figure(figsize=(width, height), layout="constrained")
    try:
        # Reserve vertical clearance for mixed-script PDF font extents above the group axis.
        fig.get_layout_engine().set(h_pad=.20)
        ax = fig.subplots()
        low, high = audit["color_scale"]
        m = ax.imshow(values, aspect="auto", interpolation="nearest", cmap=audit["colormap"], vmin=low, vmax=high)
        ax.set_xticks(range(len(values.columns)), values.columns, rotation=90, fontsize=10 if roomy else 9)
        ax.set_yticks(range(len(values)), values.index, fontsize=10 if roomy else 9)
        if groups:
            labels = [groups[s] for s in values.columns]
            edges = [0] + [i for i in range(1, len(labels)) if labels[i] != labels[i-1]] + [len(labels)]
            for x in edges[1:-1]:
                ax.axvline(x-.5, lw=1.8, color="white")
            top = ax.secondary_xaxis("top")
            top.set_xticks([(a + b - 1) / 2 for a, b in zip(edges, edges[1:])], [labels[a] for a in edges[:-1]])
            top.tick_params(length=0, pad=6, labelrotation=90 if len(edges) > 10 or roomy else 0)
            top.set_xlabel(pl.text("group", lang))
        fig.suptitle(page["title"], fontsize=14)
        bar = fig.colorbar(m, ax=ax, label=audit["colorbar_label"], shrink=.7)
        if audit["row_scale"] == "zscore":
            bar.set_ticks(np.linspace(low, high, 5))
            ax.set_xlabel(pl.text("relative_heatmap", lang))
        save_figure_png_svg(fig, path, dpi=200)
    finally:
        plt.close(fig)
