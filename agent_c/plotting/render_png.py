"""MassOmics Agent C 的 PNG 回退渲染（不依赖网页 plot_edit_service）。

语义图优先走 Vega-Lite（vl-convert）；失败时用 matplotlib 画 PCA/火山图/VIP/热图。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from agent_c.plotting.plot_edit_registry import get_plot_spec, resolve_plot_data_file
from agent_c.plotting.plot_renderer import (
    _family_size_payload,
    build_echarts_bar,
    build_echarts_histogram,
    build_echarts_option,
    build_echarts_volcano,
    load_scores_and_groups,
    render_cosine_hist_png,
    render_degree_hist_png,
    render_family_size_png,
    render_score_plot_png,
    render_volcano_plot_png,
    score_color_meta,
)
from agent_c.plotting.metadata_csv import resolve_metadata_csv


class PlotEditError(RuntimeError):
    """出图失败（缺数据或尚未支持 matplotlib 回退）。"""


def _color_keys_for_plot(
    plot_type: str,
    data_dir: Path,
    upload_dir: Path,
    plot_config: dict[str, Any] | None = None,
) -> list[str]:
    if plot_type in ("pca", "plsda", "oplsda"):
        spec = get_plot_spec(plot_type)
        if not spec:
            return []
        scores_path = data_dir / spec.data_files[0]
        try:
            metadata_csv = resolve_metadata_csv(upload_dir)
        except FileNotFoundError:
            return []
        cfg = dict(plot_config) if isinstance(plot_config, dict) else {}
        _, groups, _, _ = load_scores_and_groups(scores_path, metadata_csv, plot_config=cfg)
        if isinstance(plot_config, dict):
            plot_config["color_by"] = cfg.get("color_by", plot_config.get("color_by"))
            plot_config["color_type"] = cfg.get("color_type", plot_config.get("color_type"))
            plot_config["cluster"] = cfg.get("cluster")
        _legend, color_type = score_color_meta(cfg)
        if color_type == "quantitative":
            return []
        seen: set[str] = set()
        ordered: list[str] = []
        for g in groups:
            gs = str(g)
            if gs not in seen:
                seen.add(gs)
                ordered.append(gs)
        return ordered
    if plot_type == "volcano":
        return ["upregulated", "downregulated", "nonsignificant", "threshold_color"]
    if plot_type == "family_size":
        nodes = resolve_plot_data_file(data_dir, "network_nodes.csv")
        if nodes is None:
            return []
        labels, _, _ = _family_size_payload(nodes)
        return labels
    if plot_type in ("degree_hist", "cosine_hist", "precursor_mass_diff", "pearson_hist"):
        return ["histogram_color", "threshold_color", "median_color", "scatter_color"]
    if plot_type == "vip_bar":
        return ["bar_color"]
    if plot_type == "mass2motif_overview":
        return []
    if plot_type == "mass2motif_fragments":
        return ["fragment_color", "loss_color"]
    if plot_type in ("motif_spectrum_heatmap", "heatmap_vip"):
        return []
    if plot_type in ("chemical_class_distribution", "family_chemical_consensus"):
        try:
            from agent_c.plotting.semantic_plot_renderer import _chemical_category_counts

            if plot_type == "chemical_class_distribution":
                counts = _chemical_category_counts(data_dir)
                return [str(v) for v in counts["chemical_category"].tolist()]
            path = resolve_plot_data_file(data_dir, "chemical_class_distribution.csv")
            if path is None:
                return []
            frame = pd.read_csv(path)
            if "chemical_category" in frame.columns:
                return list(dict.fromkeys(str(v) for v in frame["chemical_category"].fillna("unknown")))
        except Exception:
            return []
        return []
    if plot_type == "annotation_propagation":
        return ["direct", "propagated", "unknown"]
    if plot_type in ("kegg_bubble", "kegg_dotplot"):
        return []
    if plot_type == "kegg_barplot":
        return ["bar_color"]
    if plot_type == "fbmn_group_intensity":
        try:
            path = resolve_plot_data_file(data_dir, "fbmn_group_intensity.csv")
            if path is None:
                return []
            frame = pd.read_csv(path)
            if "group" in frame.columns:
                return list(dict.fromkeys(str(v) for v in frame["group"].tolist()))
        except Exception:
            return []
        return []
    if plot_type == "mass2motif_network":
        return ["motif_color", "spectrum_color", "edge_color"]
    if plot_type == "network_topology":
        layout = data_dir / "network_layout.csv"
        if layout.is_file():
            frame = pd.read_csv(layout)
            if "family" in frame.columns:
                return list(dict.fromkeys(str(v) for v in frame["family"].fillna("singleton")))
        return []
    return []


def _render_vip_bar_png(data_dir: Path, plot_config: dict[str, Any], output_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    csv_path = data_dir / "vip_scores.csv"
    if not csv_path.is_file():
        raise PlotEditError("缺少 vip_scores.csv")
    from agent_c.plotting.plot_renderer import load_vip_display_frame, vip_axis_labels
    top = load_vip_display_frame(data_dir, plot_config).iloc[::-1]
    colors = plot_config.get("colors") or {}
    bar_color = colors.get("bar_color", "#3C5488")
    fs = plot_config.get("font_size") or {}
    labels = vip_axis_labels(data_dir, top["Feature"])
    fig_w, fig_h = plot_config.get("figure_size") or [8.0, max(6.0, 0.28 * len(top) + 1.2)]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)))
    # Category keys stay the feature tokens so display ranking tests still see IDs.
    from agent_c.plotting.plot_renderer import format_feature_token
    tokens = [format_feature_token(v) for v in top["Feature"]]
    ax.barh(tokens, top["VIP"].astype(float), color=bar_color)
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=fs.get("label", 8))
    ax.set_xlabel("VIP", fontsize=fs.get("axis", 12))
    ax.set_ylabel("Feature (name / m/z / RT / ID)", fontsize=fs.get("axis", 10))
    ax.set_title(str(plot_config.get("title") or "VIP Scores"), fontsize=fs.get("title", 16))
    fig.tight_layout()
    from agent_c.plotting.journal_export import export_matplotlib_figure

    export_matplotlib_figure(fig, output_path)
    plt.close(fig)


def _render_heatmap_vip_png(data_dir: Path, plot_config: dict[str, Any], output_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    from agent_c.plotting.volcano_data import load_heatmap_frame

    frame = load_heatmap_frame(data_dir, plot_config)
    fs = plot_config.get("font_size") or {}
    fig_w, fig_h = plot_config.get("figure_size") or [9.0, 7.0]
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)))
    data = frame.to_numpy(dtype=float)
    im = ax.imshow(data, aspect="auto", cmap="RdBu_r")
    ax.set_xticks(np.arange(frame.shape[1]))
    ax.set_xticklabels(list(frame.columns.astype(str)), rotation=45, ha="right", fontsize=fs.get("label", 8))
    ax.set_yticks(np.arange(frame.shape[0]))
    ax.set_yticklabels(list(frame.index.astype(str)), fontsize=fs.get("label", 8))
    ax.set_title(str(plot_config.get("title") or "Top VIP Heatmap"), fontsize=fs.get("title", 16))
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    from agent_c.plotting.journal_export import export_matplotlib_figure

    export_matplotlib_figure(fig, output_path)
    plt.close(fig)


def _raise_no_fallback(plot_type: str) -> dict[str, Any]:
    raise PlotEditError(f"缺少可从当前数据重绘的 Matplotlib 回退: {plot_type}")


def _render_and_build_echarts(
    *,
    plot_type: str,
    data_dir: Path,
    upload_dir: Path,
    plot_config: dict[str, Any],
    output_path: Path,
) -> dict[str, Any]:
    spec = get_plot_spec(plot_type)
    if not spec:
        raise PlotEditError(f"未知图类型: {plot_type}")

    if plot_type == "rf_importance":
        import matplotlib.pyplot as plt

        from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec

        semantic = build_vegalite_spec(
            plot_type=plot_type, data_dir=data_dir, metadata_csv=None, plot_config=plot_config
        )
        values = semantic["data"]["values"]
        figure, axis = plt.subplots(figsize=plot_config.get("figure_size") or [8, 6])
        try:
            axis.barh([row["feature"] for row in values], [row["importance"] for row in values],
                      color=semantic["mark"]["color"])
            axis.invert_yaxis()
            axis.set_xlabel(semantic["encoding"]["x"]["title"])
            axis.set_ylabel(semantic["encoding"]["y"]["title"])
            axis.set_title(str(plot_config.get("title") or "Feature Importance"))
            figure.tight_layout()
            figure.savefig(output_path, dpi=200)
        finally:
            plt.close(figure)
        return {}

    if plot_type in ("pca", "plsda", "oplsda"):
        scores_path = data_dir / spec.data_files[0]
        metadata_csv = resolve_metadata_csv(upload_dir)
        scores, groups, samples, axis_names = load_scores_and_groups(
            scores_path, metadata_csv, plot_config=plot_config
        )
        if plot_type == "pca":
            from agent_c.plotting.plot_renderer import drop_pca_blank_samples

            scores, groups, samples = drop_pca_blank_samples(scores, groups, samples)
        render_score_plot_png(
            scores=scores,
            groups=groups,
            sample_names=samples,
            axis_names=axis_names,
            plot_config=plot_config,
            output_path=output_path,
        )
        return build_echarts_option(
            scores=scores,
            groups=groups,
            sample_names=samples,
            axis_names=axis_names,
            plot_config=plot_config,
        )

    if plot_type == "volcano":
        volcano_csv = resolve_plot_data_file(data_dir, spec.data_files[0])
        if volcano_csv is None:
            raise PlotEditError("缺少 volcano_results.csv / differential_feature_table.csv")
        render_volcano_plot_png(volcano_csv, plot_config, output_path)
        return build_echarts_volcano(volcano_csv, plot_config)

    if plot_type == "vip_bar":
        _render_vip_bar_png(data_dir, plot_config, output_path)
        return {}

    if plot_type == "heatmap_vip":
        _render_heatmap_vip_png(data_dir, plot_config, output_path)
        return {}

    if plot_type == "family_size":
        nodes_csv = resolve_plot_data_file(data_dir, "network_nodes.csv")
        if nodes_csv is None:
            raise PlotEditError("缺少 network_nodes.csv / fbmn_nodes.csv")
        labels, sizes, colors = _family_size_payload(nodes_csv)
        palette = plot_config.get("palette") or {}
        for i, label in enumerate(labels):
            if label in palette:
                colors[i] = palette[label]
        render_family_size_png(nodes_csv, plot_config, output_path)
        return build_echarts_bar(labels, sizes, colors, plot_config)

    if plot_type == "degree_hist":
        nodes_csv = resolve_plot_data_file(data_dir, "network_nodes.csv")
        if nodes_csv is None:
            raise PlotEditError("缺少 network_nodes.csv / fbmn_nodes.csv")
        render_degree_hist_png(nodes_csv, plot_config, output_path)
        df = pd.read_csv(nodes_csv)
        degrees = df["degree"].dropna().astype(float).tolist() if "degree" in df.columns else [1.0] * len(df)
        avg = float(sum(degrees) / len(degrees)) if degrees else 0.0
        return build_echarts_histogram(
            degrees,
            plot_config,
            x_name="Degree",
            vlines=[(avg, "Mean", plot_config.get("colors", {}).get("threshold_color", "#d62728"))],
        )

    if plot_type == "cosine_hist":
        edges_csv = resolve_plot_data_file(data_dir, "network_edges.csv")
        if edges_csv is None:
            raise PlotEditError("缺少 network_edges.csv / fbmn_edges.csv")
        render_cosine_hist_png(edges_csv, plot_config, output_path)
        df = pd.read_csv(edges_csv)
        cosines = df["cosine"].dropna().astype(float).tolist()
        import numpy as np

        median = float(np.median(cosines)) if cosines else 0.0
        return build_echarts_histogram(
            cosines,
            plot_config,
            x_name="Cosine",
            vlines=[
                (0.7, "Threshold", plot_config.get("colors", {}).get("threshold_color", "#d62728")),
                (median, "Median", plot_config.get("colors", {}).get("median_color", "#ff7f0e")),
            ],
        )

    if plot_type == "precursor_mass_diff":
        return _raise_no_fallback(plot_type)

    if plot_type == "network_topology":
        return _raise_no_fallback(plot_type)

    return _raise_no_fallback(plot_type)
